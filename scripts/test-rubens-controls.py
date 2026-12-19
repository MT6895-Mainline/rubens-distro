#!/usr/bin/env python3
"""Check Rubens controls through the matching libcamera cam tool without saving frames."""
import argparse
import fcntl
import os
import re
import statistics
import subprocess
import tempfile
from pathlib import Path


NATIVE = ("4000x3000", "2592x1952", "1600x1200", "3264x2448")


def sample_luma(command, sensor, count, env):
    """Keep only a sparse luminance mean for each frame and cam's text output."""
    size = (1604, 1600, 1600, 1604)[sensor] * 1200
    reader, writer = os.pipe()
    command.append(f"--file=/proc/self/fd/{writer}")
    means = []
    with os.fdopen(reader, "rb") as pixels, os.fdopen(os.memfd_create("cam-log"), "w+") as log:
        with subprocess.Popen(command, stdout=log, env=env, pass_fds=(writer,)) as proc:
            os.close(writer)
            for i in range(count):
                frame = pixels.read(size * 3 // 2)
                if len(frame) != size * 3 // 2:
                    raise RuntimeError(f"rubens:{sensor} incomplete NV12 frame {i}")
                means.append(statistics.fmean(frame[:size:1501]))
            if proc.wait():
                raise RuntimeError(f"rubens:{sensor} cam failed")
        log.seek(0)
        return log.read(), means


def capture(cam, sensor, count, script, timing=False):
    if subprocess.run(["fuser", "-s", "/dev/mtk_ccd"]).returncode == 0:
        raise RuntimeError("CCD still open in another process, including idle PipeWire")
    env = {**os.environ, "LIBCAMERA_LOG_LEVELS": "*:WARN"}
    with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml") as stream:
        stream.write("frames:\n" + script)
        stream.flush()
        command = [
            "timeout", "-k", "3", str(count // 10 + 10), cam, "-c", f"rubens:{sensor}",
            "-s", "role=viewfinder,pixelformat=NV12",
            "--strict-formats", "--list-properties", f"--capture={count}",
            "--metadata", "--script", stream.name,
        ]
        if timing:
            output, means = sample_luma(command, sensor, count, env)
        else:
            output = subprocess.check_output(command, text=True, env=env)
            means = []
    native = NATIVE[sensor]
    if f"ScalerCropMaximum = (0, 0)/{native}" not in output:
        raise RuntimeError(f"rubens:{sensor} expected full {native} sensor coordinates")
    frames = [dict(re.findall(r"^\s*(\w+) = (.+)$", block, re.M))
              for block in output.split("cam0-stream0 seq:")[1:]]
    if len(frames) != count:
        raise RuntimeError(f"rubens:{sensor} got {len(frames)} of {count} frames")
    timestamps = [int(f["SensorTimestamp"]) for f in frames]
    if any(b <= a for a, b in zip(timestamps, timestamps[1:])):
        raise RuntimeError(f"rubens:{sensor} non-monotonic sensor timestamps")
    return frames, means


def check_timing(cam, sensor):
    # With eight in-flight requests the old handler changed metadata seven
    # frames early. A stable scene also catches an incorrect sensor delay.
    script = """  - 0:
      AeEnable: false
      AwbEnable: false
      ExposureTime: 20000
      AnalogueGain: 8.0
  - 20:
      ExposureTime: 2500
  - 35:
      ExposureTime: 20000
  - 50:
      AnalogueGain: 1.5
  - 65:
      AnalogueGain: 8.0
  - 80:
      ExposureTime: 2500
  - 95:
      ExposureTime: 20000
"""
    frames, means = capture(cam, sensor, 112, script, timing=True)
    for i, frame in enumerate(frames[2:], 2):
        exposure = 2500 if 20 <= i < 35 or 80 <= i < 95 else 20000
        gain = 1.5 if 50 <= i < 65 else 8.0
        if (abs(int(frame["ExposureTime"]) - exposure) > 20 or
                abs(float(frame["AnalogueGain"]) - gain) > 0.05):
            raise RuntimeError(f"rubens:{sensor} incorrect exposure metadata at frame {i}")
    for i in (20, 35, 50, 65, 80, 95):
        before = statistics.median(means[i-6:i-2])
        after = statistics.median(means[i+2:i+6])
        if abs(after - before) < 5:
            raise RuntimeError(f"rubens:{sensor} insufficient brightness change at {i}, "
                               "use a steady, evenly lit subject")
        for j in range(i-2, i+2):
            if (abs(means[j] - after) < abs(means[j] - before)) != (j >= i):
                raise RuntimeError(f"rubens:{sensor} image out of sync at {j}, "
                                   f"expected change at {i}, Y={means[j]:.1f}")
    print(f"rubens:{sensor} six exposure/gain transitions matched NV12 and metadata")


def check(sensor, frames):
    manual = frames[12]
    gains = [tuple(map(float, f["ColourGains"].strip("[] ").split(","))) for f in frames]
    if any(len(pair) != 2 or not all(0.5 < value < 4 for value in pair) for pair in gains):
        raise RuntimeError(f"rubens:{sensor} invalid red/blue gains")
    if len(set(gains[:64])) != 1:
        raise RuntimeError(f"rubens:{sensor} white balance changed while disabled")
    # A two-frame lock is shorter than the ISP queue. Resume at the held
    # gains even if the pre-lock frames suggested further corrections.
    if len(set(gains[86:90])) != 1:
        raise RuntimeError(f"rubens:{sensor} white balance jumped across a short lock")
    for i, (prev, curr) in enumerate(zip(gains, gains[1:]), 1):
        if any(abs(b / a - 1) > 0.012 for a, b in zip(prev, curr)):
            raise RuntimeError(f"rubens:{sensor} AWB step at frame {i}: {prev} -> {curr}")
    print(f"rubens:{sensor} final R/B gains {gains[-1][0]:.2f}/{gains[-1][1]:.2f}")
    for i, frame in enumerate(frames):
        auto = "false" if i < 64 else "true"
        awb = "false" if 87 <= i < 89 else auto
        if frame["AeEnable"] != auto or frame["AwbEnable"] != awb:
            raise RuntimeError(f"rubens:{sensor} AE/AWB state out of sync at frame {i}")
        expected = f"(0, 0)/{NATIVE[sensor]}"
        if not sensor and i == 72:
            expected = "(800, 600)/2400x1800"
        if frame["ScalerCrop"] != expected:
            raise RuntimeError(f"rubens:{sensor} wrong crop at frame {i}: {frame['ScalerCrop']}")
        if not sensor and i in (72, 73):
            # The same sensor window clips to the zoomed view for one frame.
            window = "(800, 600)/600x500" if i == 72 else "(400, 300)/1000x800"
            if window not in frame.get("AfWindows", ""):
                raise RuntimeError(f"wrong zoom focus window at frame {i}: {frame.get('AfWindows')}")
    if not (manual["AeEnable"] == manual["AwbEnable"] == "false"
            and abs(int(manual["ExposureTime"]) - 14000) <= 20
            and abs(float(manual["AnalogueGain"]) - 4) < 0.05
            and frames[-1]["AeEnable"] == frames[-1]["AwbEnable"] == "true"):
        raise RuntimeError(f"rubens:{sensor} exposure or white balance controls failed")
    if sensor:
        if any("AfState" in f or "LensPosition" in f for f in frames):
            raise RuntimeError(f"rubens:{sensor} advertises focus on a fixed lens")
        print(f"rubens:{sensor} manual and automatic exposure, AWB, fixed lens OK")
        return
    for i, frame in enumerate(frames):
        mode = "0" if i < 90 else "1" if i < 168 else "2"
        if frame["AfMode"] != mode:
            raise RuntimeError(f"AF mode out of sync at frame {i}")
        if (frame["AfPauseState"] != "0") != (183 <= i < 239):
            raise RuntimeError(f"AF pause out of sync at frame {i}")
    for i, position in [(12, 1.), (25, 1.), (31, 5.), (44, 5.), (50, 9.)]:
        if abs(float(frames[i]["LensPosition"]) - position) > 0.05:
            raise RuntimeError(f"Manual lens test at {position} D failed")
    for mode in ("1", "2"):
        scan = [f for f in frames if f["AfMode"] == mode]
        states = {f["AfState"] for f in scan}
        if "1" not in states or "2" not in states or "3" in states:
            raise RuntimeError(f"AF mode {mode} failed to focus, states {sorted(states)}")
        if not all("1400x1000" in f.get("AfWindows", "") for f in scan):
            raise RuntimeError("AF window was not applied")
        lock = next(f for f in scan if f["AfState"] == "2")
        print(f"rubens:0 AF mode {mode} focused at {float(lock['LensPosition']):.2f} D")
    if {f["AfPauseState"] for f in frames} != {"0", "1", "2"} or frames[-1]["AfPauseState"] != "0":
        raise RuntimeError("Continuous AF deferred pause or resume failed")
    print("rubens:0 manual lens, AF window, pause/resume, AE and AWB OK")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cam", default="cam", help="Path to the Rubens libcamera cam binary")
    parser.add_argument("--timing", action="store_true",
                        help="Check actual exposure transitions with a steady lit subject")
    args = parser.parse_args()
    ccd = next(name.with_name("state") for name in Path("/sys/class/remoteproc").glob("*/name")
               if name.read_text().strip() == "remoteproc_ccd")
    with ccd.open() as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.error("another Rubens camera test is running")
        run_tests(args, ccd)


def run_tests(args, ccd):
    failures = []
    for sensor in range(4):
        if ccd.read_text().strip() != "offline":
            raise RuntimeError("CCD already in use")
        script = """  - 0:
      AeEnable: false
      ExposureTime: 14000
      AnalogueGain: 4.0
      AwbEnable: false
"""
        if not sensor:
            script += """      AfMode: 0
      LensPosition: 1.0
  - 26:
      LensPosition: 5.0
  - 45:
      LensPosition: 9.0
"""
        script += """  - 64:
      AeEnable: true
      AwbEnable: true
"""
        if not sensor:
            script += """  - 72:
      ScalerCrop: [[800, 600, 2400, 1800]]
      AfMetering: 1
      AfWindows: [[400, 300, 1000, 800]]
"""
        script += """  - 87:
      AwbEnable: false
  - 89:
      AwbEnable: true
"""
        if not sensor:
            script += """  - 90:
      AfMode: 1
      AfMetering: 1
      AfWindows: [[1300, 1000, 1400, 1000]]
      AfTrigger: 0
  - 168:
      AfMode: 2
  - 183:
      AfPause: 1
  - 239:
      AfPause: 2
"""
        frames, _ = capture(args.cam, sensor, 110 if sensor else 265, script)
        try:
            check(sensor, frames)
        except RuntimeError as error:
            failures.append(f"rubens:{sensor} {error}")
        if args.timing:
            try:
                check_timing(args.cam, sensor)
            except RuntimeError as error:
                failures.append(str(error))
    if failures:
        raise SystemExit("\n".join(failures))


if __name__ == "__main__":
    main()
