#!/usr/bin/env python3
"""Check IMX582 preview and both R16 phase planes without saving images."""
import argparse
import fcntl
import os
from pathlib import Path
import re
import subprocess
import zlib


PREVIEW = 1604 * 1200 * 3 // 2
PLANE = 496 * 1488 * 2
FRAME = PREVIEW + 2 * PLANE
STREAM = re.compile(r"cam0-stream(\d+) seq: (\d+) bytesused: ([\d/]+)")


def check_frame(frame, line, index, seen):
    # cam writes streams and lists them in the same request-buffer order.
    streams = STREAM.findall(line)
    if sorted(s for s, _, _ in streams) != ["0", "1", "2"]:
        raise RuntimeError(f"Missing stream at frame {index}")
    offset = 0
    for stream, seq, sizes in streams:
        if int(seq) != index:
            raise RuntimeError(f"Stream {stream} frame {index} returned sequence {seq}")
        size = sum(map(int, sizes.split("/")))
        if size != (PREVIEW if stream == "0" else PLANE):
            raise RuntimeError(f"Stream {stream} frame {index} returned {size} bytes")
        if stream != "0":
            data = frame[offset:offset + size]
            samples = data.cast("H")[::997]
            if max(samples) > 1023 or max(samples) == 0:
                raise RuntimeError(f"Empty or malformed phase plane {stream} at {index}")
            key = zlib.crc32(data)
            if key in seen:
                raise RuntimeError(f"Repeated plane {stream} at {index}, first at {seen[key]}")
            seen[key] = (index, stream)
        offset += size


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cam", default="cam", help="Path to the matching Rubens cam binary")
    parser.add_argument("-n", type=int, default=120, help="Number of frame sets")
    args = parser.parse_args()
    if args.n < 2:
        parser.error("Use at least two frames")
    ccd = next(p.with_name("state") for p in Path("/sys/class/remoteproc").glob("*/name")
               if p.read_text().strip() == "remoteproc_ccd")
    with ccd.open() as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.error("another Rubens camera test is running")
        if (ccd.read_text().strip() != "offline" or
                subprocess.run(["fuser", "-s", "/dev/mtk_ccd"]).returncode == 0):
            parser.error("CCD in use, including by an idle PipeWire process")
        capture(args)


def capture(args):
    reader, writer = os.pipe()
    command = [
        "timeout", "-k", "3", str(10 + args.n // 8), args.cam, "-c", "rubens:0",
        "-s", "role=viewfinder,pixelformat=NV12", "-s", "role=raw,pixelformat=R16",
        "-s", "role=raw,pixelformat=R16", "--strict-formats", f"--capture={args.n}",
        f"--file=/proc/self/fd/{writer}",
    ]
    seen = {}
    with os.fdopen(reader, "rb") as pixels, subprocess.Popen(
            command, stdout=subprocess.PIPE, text=True, pass_fds=(writer,),
            env={**os.environ, "LIBCAMERA_LOG_LEVELS": "*:WARN"}) as proc:
        os.close(writer)
        try:
            for i in range(args.n):
                frame = pixels.read(FRAME)
                if len(frame) != FRAME:
                    raise RuntimeError(f"Incomplete set at frame {i}")
                line = next((s for s in proc.stdout if "cam0-stream" in s), "")
                check_frame(memoryview(frame), line, i, seen)
            if proc.wait():
                raise RuntimeError("cam failed")
        finally:
            if proc.poll() is None:
                proc.terminate()
    print(f"{args.n} matched sets, {len(seen)} distinct nonempty 496x1488 R16 planes")


if __name__ == "__main__":
    main()
