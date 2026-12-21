#!/usr/bin/env python3
"""Check Rubens GPU timestamps, GPU/DRAM and VCORE/ACP clocks, or GPU OPPs."""
import argparse
from contextlib import ExitStack
import ctypes
import fcntl
import mmap
from pathlib import Path
import signal
import struct
import time


GPU = Path("/sys/class/devfreq/13000000.gpu")
ACP = Path("/sys/kernel/debug/clk/mcu_acp_sel")
# Ordered by the AP's VCORE request. Other clients may raise the physical rail.
PROFILE = (
    (575, "univpll_d4_d4", 156000000),
    (600, "mainpll_d4_d2", 273000000),
    (650, "univpll_d6", 416000000),
    (725, "univpll_d5", 499200000),
    (750, "mainpll_d4", 546000000),
)
# Test either side of 400 MHz and 600 MHz, including downshifts.
STEPS = (219, 385, 402, 590, 616, 950, 590, 402, 385, 950, 219)


def timestamp(drm):
    # Panthor arm64 UAPI. Request GPU ticks and CLOCK_MONOTONIC_RAW together.
    dev_query = 0xc0106440
    timestamp_info = 2
    gpu, cpu_raw, freq = 1 << 0, 2 << 1, 1 << 6
    layout = struct.Struct("<QQQIIQQQ")
    info = ctypes.create_string_buffer(layout.size)
    layout.pack_into(info, 0, 0, 0, 0, gpu | cpu_raw | freq, 0, 0, 0, 0)
    query = struct.pack("<IIQ", timestamp_info, layout.size, ctypes.addressof(info))
    fcntl.ioctl(drm, dev_query, query)
    hz, ticks, _, _, _, _, sec, nsec = layout.unpack(info)
    return hz, ticks, sec * 1_000_000_000 + nsec


def check_timestamp():
    with open("/dev/dri/renderD128", "rb") as drm:
        hz, start, t0 = timestamp(drm)
        time.sleep(0.2)
        end_hz, end, t1 = timestamp(drm)
    if not hz or end_hz != hz or t1 <= t0 or end <= start:
        raise SystemExit(f"Invalid GPU timestamp samples: {start} -> {end} ticks, "
                         f"{hz} -> {end_hz} Hz, elapsed {t1 - t0} ns")
    measured = (end - start) * 1_000_000_000 / (t1 - t0)
    print(f"GPU timestamp {measured:.0f} Hz (Panthor reports {hz} Hz)")
    if abs(measured - hz) > hz * 0.005:
        raise SystemExit("GPU timestamp rate differs from Panthor by more than 0.5%")


def read32(page, offset):
    return struct.unpack_from("<I", page, offset)[0]


def sample(dvfsrc, topckgen, target=None):
    # A regulator transition can straddle separate MMIO and sysfs reads.
    # Retry transient mismatches, but fail if they persist.
    deadline = time.monotonic() + 1
    while True:
        gpu = int((GPU / "cur_freq").read_text())
        req = read32(dvfsrc, 0x18)
        step, floor = (req >> 4) & 7, (req >> 12) & 15
        mux = (read32(topckgen, 0x160) >> 24) & 7
        parent = (ACP / "clk_parent").read_text().strip()
        rate = int((ACP / "clk_rate").read_text())
        minimum = 8 if gpu >= 600000000 else 6 if gpu >= 400000000 else 0
        # The encoder can independently vote for a higher floor.
        dram_ok = floor >= minimum if target is None else floor == minimum
        stable = req == read32(dvfsrc, 0x18) and gpu == int((GPU / "cur_freq").read_text())
        if (stable and (target is None or gpu == target) and dram_ok
                and step < len(PROFILE) and mux == step + 1
                and (parent, rate) == PROFILE[step][1:]):
            return gpu, floor, PROFILE[step][0], parent, rate
        if time.monotonic() >= deadline:
            raise RuntimeError(f"GPU {gpu} Hz (target {target}), DRAM floor {floor} "
                               f"(expected {minimum}), VCORE step {step}, "
                               f"ACP mux {mux} {parent} {rate} Hz")
        time.sleep(0.02)


def report(row):
    gpu, floor, mv, parent, rate = row
    print(f"GPU {gpu / 1e6:g} MHz  DRAM floor {floor}  VCORE request {mv} mV  "
          f"ACP {parent} {rate / 1e6:g} MHz", flush=True)


def sweep(dvfsrc, topckgen):
    governor = GPU / "governor"
    original = governor.read_text().strip()
    available = (GPU / "available_governors").read_text().split()
    rates = {int(s) for s in (GPU / "available_frequencies").read_text().split()}
    if original != "simple_ondemand" or "userspace" not in available:
        raise RuntimeError("Expected simple_ondemand with the userspace governor available")
    if any(mhz * 1000000 not in rates for mhz in STEPS):
        raise RuntimeError("Unexpected Rubens GPU OPP table")
    try:
        governor.write_text("userspace")
        for mhz in STEPS:
            target = mhz * 1000000
            (GPU / "userspace/set_freq").write_text(str(target))
            time.sleep(0.1)
            report(sample(dvfsrc, topckgen, target))
    finally:
        governor.write_text(original)


def interrupt(signum, frame):
    raise SystemExit(128 + signum)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--timestamp", action="store_true",
                      help="compare GPU timestamps with the CPU clock through Panthor")
    mode.add_argument("--sweep", action="store_true",
                      help="temporarily switch GPU OPPs. Stop video encoding first")
    mode.add_argument("--watch", type=int, metavar="SECONDS", default=0,
                      help="report changes while another application runs")
    args = parser.parse_args()
    if args.watch < 0:
        parser.error("watch duration must be non-negative")
    if b"xiaomi,rubens" not in Path("/proc/device-tree/compatible").read_bytes().split(b"\0"):
        parser.error("MT6895 Rubens only")
    if args.timestamp:
        check_timestamp()
        return
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGHUP, interrupt)
    with ExitStack() as stack:
        mem = stack.enter_context(open("/dev/mem", "rb", buffering=0))

        def registers(base):
            return stack.enter_context(mmap.mmap(mem.fileno(), 4096, mmap.MAP_SHARED,
                                                 mmap.PROT_READ, offset=base))

        dvfsrc, topckgen = registers(0x1c00f000), registers(0x10000000)
        if args.sweep:
            sweep(dvfsrc, topckgen)
            return
        end = time.monotonic() + args.watch
        last = None
        while True:
            row = sample(dvfsrc, topckgen)
            if row != last:
                report(row)
                last = row
            if time.monotonic() >= end:
                return
            time.sleep(0.05)


if __name__ == "__main__":
    main()
