#!/usr/bin/env python3
"""Sample Rubens hardware ISP streams over PipeWire without saving images."""
import argparse
import fcntl
import json
import math
import statistics
import subprocess
import time
from pathlib import Path


def check_media(data, width, height, front, source, frames):
    """Decode a still and a live video in memory, checking their portrait dimensions."""
    jpeg = [
        "fdsrc", "fd=0", "!", "rawvideoparse", "format=nv12", f"width={width}",
        f"height={height}", "framerate=30/1", "!", "videoflip",
        "video-direction=90l" if front else "video-direction=90r",
        "!", "videoconvert", "!", "video/x-raw,format=I420", "!", "jpegenc",
    ]
    video = source + [
        "!", "videoflip", "video-direction=auto", "!", "videoconvert",
        "!", "video/x-raw,format=I420", "!", "queue", "!", "vp8enc", "deadline=1",
        "threads=7", "cpu-used=12", "token-partitions=2", "target-bitrate=4000000",
        "!", "webmmux", "streamable=true",
    ]
    for codec, pipeline, count in [("mjpeg", jpeg, 1), ("vp8", video, frames)]:
        encoded = subprocess.run(
            ["gst-launch-1.0", "-q"] + pipeline + ["!", "fdsink", "fd=1", "sync=false"],
            input=data if codec == "mjpeg" else None, stdout=subprocess.PIPE,
            timeout=15 + count // 10, check=True,
        ).stdout
        info = json.loads(subprocess.check_output([
            "ffprobe", "-v", "error", "-select_streams", "v", "-count_frames",
            "-show_entries", "stream=width,height,nb_read_frames,codec_name",
            "-of", "json", "pipe:0",
        ], input=encoded, timeout=15 + count // 10))["streams"][0]
        if (info["codec_name"], info["width"], info["height"],
                int(info["nb_read_frames"])) != (codec, height, width, count):
            raise RuntimeError(f"Unexpected portrait {codec} stream {info}")
        print(f"  {codec} {height}x{width}, {len(encoded)} bytes, {count} decoded frames", flush=True)


def report_chroma(data, width, height):
    """Measure a central neutral target. Positive U moves towards blue, positive V towards red."""
    chroma = width * height
    values = []
    for y in range(height // 4 & ~1, height * 3 // 4, 8):
        for x in range(width // 4 & ~1, width * 3 // 4, 8):
            if 48 <= data[y * width + x] <= 220:
                offset = chroma + (y // 2) * width + x
                values.append((data[offset] - 128, data[offset + 1] - 128))
    if not values:
        print("  No unclipped central samples")
        return
    u, v = zip(*values)
    print(f"  Centre median chroma U {statistics.median(u):+.1f}, V {statistics.median(v):+.1f}"
          f" from {len(values)} samples", flush=True)


def capture(node, frames, media, neutral):
    props = node["info"]["props"]
    name = props["node.name"]
    fmt = next(f for f in node["info"]["params"]["EnumFormat"] if f.get("format") == "NV12")
    width, height = (fmt["size"][k] for k in ("width", "height"))
    print(f'{props["node.description"]} {name} {width}x{height} NV12', flush=True)
    source = [
        "pipewiresrc", f"target-object={name}", f"num-buffers={frames}",
        "stream-properties=props,media.type=Video,media.category=Capture",
        "!", "video/x-raw,format=NV12",
    ]
    command = [
        "timeout", "-k", "3", str(12 + frames // 10), "gst-launch-1.0", "-q",
        *source, "!", "fdsink", "fd=1", "sync=false",
    ]
    ysize = width * height
    total = ysize * 3 // 2
    previous = None
    changes = 0
    means, contrast, chroma, times = [], [], [], []
    with subprocess.Popen(command, stdout=subprocess.PIPE) as proc:
        for i in range(frames):
            data = proc.stdout.read(total)
            if len(data) != total:
                raise RuntimeError(f"{name} frame {i} received {len(data)} of {total} bytes")
            times.append(time.monotonic())
            luma = data[:ysize:1009]
            if previous is not None and luma != previous:
                changes += 1
            previous = luma
            mean = statistics.fmean(luma)
            means.append(mean)
            contrast.append(math.sqrt(statistics.fmean((v - mean)**2 for v in luma)))
            chroma.append(statistics.fmean(abs(v - 128) for v in data[ysize::509]))
        extra = proc.stdout.read(1)
        if proc.wait() or extra:
            raise RuntimeError("Unexpected NV12 stream length or pipeline error")
    skip = frames // 4
    fps = (frames - 1 - skip) / (times[-1] - times[skip])
    print(f"{frames} frames, {fps:.2f} fps after warmup, {changes}/{frames - 1} changes,"
          f" Y mean {statistics.mean(means[skip:]):.1f}, Y stdev {statistics.mean(contrast[skip:]):.1f},"
          f" UV distance {statistics.mean(chroma[skip:]):.1f}", flush=True)
    if not changes or max(contrast) == 0:
        raise RuntimeError("Static or empty image, check lighting and lens")
    if neutral:
        report_chroma(data, width, height)
    if media:
        check_media(data, width, height, props["api.libcamera.path"] == "rubens:1", source, frames)


def idle_resources(process, ccd):
    """Count idle session resources in the same PipeWire process after each close."""
    deadline = time.monotonic() + 6
    while True:
        workers = []
        for comm in (process / "task").glob("*/comm"):
            try:
                if comm.read_text().startswith("xccd-"):
                    workers.append(comm)
            except FileNotFoundError:
                continue
        if not workers and ccd.read_text().strip() == "offline":
            break
        if time.monotonic() >= deadline:
            raise RuntimeError("CCD did not go idle after closing the stream")
        time.sleep(0.1)
    time.sleep(0.2)
    entries = list((process / "fdinfo").iterdir())
    buffers = 0
    for entry in entries:
        try:
            buffers += "mtk_ccd_remoteproc" in entry.read_text()
        except FileNotFoundError:
            pass  # Transient unrelated file descriptor.
    stacks = sum(line.split() == ["Size:", "8192", "kB"]
                 for line in (process / "smaps").read_text().splitlines())
    print(f"  PipeWire pid={process.name} fds={len(entries)} CCD buffers={buffers} "
          f"8 MiB mappings={stacks}", flush=True)
    if buffers:
        raise RuntimeError("CCD DMA-BUF descriptors remained open after stream stop")
    return stacks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("camera", nargs="*", type=int, help="Sensor number, default all four")
    parser.add_argument("-n", type=int, default=60, help="Frames per camera")
    parser.add_argument("--media", action="store_true",
                        help="Round-trip JPEG and WebM in RAM with GStreamer and FFmpeg")
    parser.add_argument("--neutral", action="store_true",
                        help="Report centre chroma with a neutral grey card filling the centre")
    parser.add_argument("--reopen", type=int, default=0, metavar="N",
                        help="Repeat capture N rounds, checking PipeWire for session leaks")
    args = parser.parse_args()
    if args.n < 4:
        parser.error("Specify at least four frames")
    if args.reopen < 0:
        parser.error("Specify a non-negative number of rounds")
    ccd = next(p.with_name("state") for p in Path("/sys/class/remoteproc").glob("*/name")
               if p.read_text().strip() == "remoteproc_ccd")
    with ccd.open() as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.error("another Rubens camera test is running")
        run_tests(args, ccd)


def run_tests(args, ccd):
    graph = json.loads(subprocess.check_output(["pw-dump"]))
    cameras = {}
    for node in graph:
        props = node.get("info", {}).get("props", {})
        path = props.get("api.libcamera.path", "")
        # Test the four live cameras separately from the slower photo source.
        if props.get("media.class") == "Video/Source" and path.startswith("rubens:"):
            sensor = path.removeprefix("rubens:")
            if sensor.isdecimal():
                cameras[int(sensor)] = node
    if args.reopen:
        pid = subprocess.check_output(["systemctl", "--user", "show", "-p", "MainPID",
                                       "--value", "pipewire.service"], text=True).strip()
        process = Path("/proc") / pid
    for cycle in range(args.reopen or 1):
        for sensor in args.camera or range(4):
            if sensor not in cameras:
                raise SystemExit(f"Missing PipeWire camera rubens:{sensor}")
            capture(cameras[sensor], args.n, args.media, args.neutral)
            if args.reopen:
                stacks = idle_resources(process, ccd)
                # Warm each camera once before comparing thread stack counts.
                if cycle == 0:
                    baseline = stacks
                elif stacks > baseline + 1:
                    raise RuntimeError("Growing number of 8 MiB mappings after warmup")


if __name__ == "__main__":
    main()
