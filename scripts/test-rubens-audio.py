#!/usr/bin/env python3
"""Run on Rubens. Exercise automatic GStreamer selection without playing sound."""
from array import array
from pathlib import Path
import math
import os
import subprocess
import tempfile


COUNTERS = Path("/sys/class/misc/mt6895-adsp/device/batches")


def count(codec):
    values = COUNTERS.read_text().split()
    return int(values[values.index(codec) + 1])


def run(*args):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE, timeout=30).stdout


def verify(directory, codec, rate, bitrate):
    mp3 = codec == "mp3"
    path = directory / ("sample.mp3" if mp3 else "sample.aac")
    pcm = directory / "output.pcm"
    # Different swept tones detect channel swaps and silence at batch joins.
    source = ("aevalsrc=0.15*sin(2*PI*(337*t+80*t*t))|"
              f"0.21*sin(2*PI*(933*t+45*t*t)):s={rate}:d=4.31")
    ffmpeg = ["ffmpeg", "-nostdin", "-v", "error", "-y"]
    options = (["-c:a", "libmp3lame", "-write_xing", "0", "-id3v2_version", "0"]
               if mp3 else ["-c:a", "aac", "-f", "adts"])
    run(*ffmpeg, "-f", "lavfi", "-i", source, *options, "-b:a", f"{bitrate}k", path)
    reference = array("h", run(*ffmpeg, "-i", path, "-f", "s16le", "-"))
    before = count(codec)
    log = run("gst-launch-1.0", "-v", "filesrc", f"location={path}", "!",
              "decodebin", "!", "filesink", f"location={pcm}")
    batches = count(codec) - before
    if b"RubensDecoder" not in log or batches <= 0:
        raise RuntimeError(f"{codec} did not use the DSP")
    decoded = array("h", pcm.read_bytes())
    if len(decoded) != len(reference) or not decoded:
        raise RuntimeError(f"{codec} sample count {len(decoded)}, expected {len(reference)}")
    error = sum((x - y) ** 2 for x, y in zip(decoded, reference))
    signal = sum(x * x for x in reference)
    relative = math.sqrt(error / signal)
    if relative > 0.01:
        raise RuntimeError(f"{codec} relative RMS error {relative:.3%}")
    print(f"PASS  {codec} {rate} Hz {bitrate} kb/s  {batches} DSP batches  "
          f"{len(decoded) // 2} stereo frames  relative RMS error {relative:.3%}")


def main():
    if not os.access("/dev/mt6895-adsp", os.R_OK | os.W_OK):
        raise SystemExit("No access to /dev/mt6895-adsp")
    with tempfile.TemporaryDirectory(prefix="rubens-audio.", dir="/tmp") as tmp:
        for rate in (44100, 48000):
            for codec, rates in (("mp3", (32, 128, 320)), ("aac_lc", (64, 128, 256))):
                for bitrate in rates:
                    verify(Path(tmp), codec, rate, bitrate)


if __name__ == "__main__":
    main()
