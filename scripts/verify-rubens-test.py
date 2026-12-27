#!/usr/bin/env python3
"""Exercise rubens-test on the host with disposable shell sections."""
import fcntl
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def exercise(work):
    source = ROOT / "glue/tools"
    checks = work / "tools/checks"
    checks.mkdir(parents=True)
    shutil.copy2(source / "rubens-test", checks.parent)
    shutil.copy2(source / "checks/run.inc", checks)
    entry = work / "rubens-test"
    entry.symlink_to(checks.parent / entry.name)

    def run(*args, status=0):
        result = subprocess.run([entry, *args], cwd=work, text=True, timeout=8,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if result.returncode != status:
            raise AssertionError(result.stdout)
        return result.stdout

    run(status=2)
    # Each participant needs its peer to have started. Serial dispatch times out.
    for name, peer in [("first", "second"), ("second", "first")]:
        (checks / f"{name}.sh").write_text(f"""
touch {name}
while [ ! -e {peer} ]; do sleep 0.02; done
check {name} true
""")
    assert run("--list").splitlines() == ["first", "second"]
    assert not (work / "first").exists()
    output = run("-j", "2", "--timeout", "3")
    assert output.index("OK    first") < output.index("[second]")
    assert "2/2 sections passed" in output
    (checks / "broken.sh").write_text("check bad false\ncheck continued true\n")
    (checks / "slow.sh").write_text("sleep 30\n")
    (checks / "empty.sh").write_text("# no checks\n")
    output = run("--timeout", "1", status=1)
    assert "FAIL  bad" in output and "OK    continued" in output
    assert "FAIL  timed out" in output and "FAIL  empty" in output
    assert "2/5 sections passed" in output
    assert "1/1 sections passed" in run("-j", "1", "first", "first")
    run("../unknown", status=2)
    run("-j", "0", status=2)
    print("PASS discovery, symlink, parallelism, output order, failures, timeout and selection")

    (checks / "mode.sh").write_text('check "$check_mode" true\n')
    assert "OK    default" in run("mode")
    assert "OK    full" in run("--full", "mode")
    lock = os.open(checks, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert "another full test" in run("--full", "mode", status=2)
    finally:
        os.close(lock)
    print("PASS opt-in active checks and exclusion of overlapping full runs")

    # Match the full ISP graph on a host without video hardware. Number the nodes
    # out of order and put the CCD at index zero to catch positional probes.
    def fixture(name, content):
        content = content.replace("/sys/class/video4linux/", "./nodes/")
        content = content.replace("/sys/class/remoteproc/", "./processors/")
        content = content.replace("/proc/device-tree/soc@0/camisp@1a000000", "./camisp")
        content = content.replace("/sys/class/leds/white:flash", "./flash")
        content = content.replace("/mnt/sysmod/glue", "./glue")
        content = content.replace("/lib/firmware/remoteproc_scp", "./remoteproc_scp")
        content = content.replace("/run/systemd/user/", "./run/systemd/user/")
        content = content.replace("/run/rubens-camera/", "./run/rubens-camera/")
        content = content.replace("/sys/bus/platform/drivers/", "./drivers/")
        content = content.replace("/sys/class/misc/", "./misc/")
        content = content.replace("/proc/interrupts", "./interrupts")
        content = content.replace("/run/rubens-vendor/", "./vendor/")
        (checks / name).write_text(content.replace("/dev/", "./dev/"))

    for name in ("run.inc", "camera.sh", "video.sh"):
        fixture(name, (source / "checks" / name).read_text())
    for name in ("dev", "camisp", "flash"):
        (work / name).mkdir()
    (work / "camisp/mediatek,ccd").touch()
    (work / "remoteproc_scp").write_text("fixture")
    (work / "dev/mtk_ccd").symlink_to("/dev/null")
    (work / "dev/dma_heap").mkdir()
    (work / "dev/dma_heap/mtk_mm").symlink_to("/dev/null")
    for lib in ("libcamera/lib/libcamera.so.0.7", "libcamera/lib/libcamera-base.so.0.7",
                "spa-0.2/libcamera/libspa-libcamera.so"):
        path = work / "glue" / lib
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("fixture")
    shutil.copytree(ROOT / "src/rubens-camera/glue/run", work / "run")
    for conf in (work / "run/systemd/user").glob("*/70-rubens-camera.conf"):
        conf.write_text(conf.read_text().replace("/mnt/sysmod/glue", "./glue"))
    nodes = {"video17": "mtk-cam camsv-2 main-stream", "video3": "mtk-vcp-dec",
             "video25": "mtk-vcodec-enc", "v4l-subdev7": "dw9768 8-000c"}
    for i, output in enumerate(("yuvo-1", "sv-imgo-1", "meta-input", "partial-meta-0",
                                "partial-meta-1", "partial-meta-2")):
        nodes[f"video{30 + i}"] = f"mtk-cam raw-0 {output}"
    for i in range(4):
        nodes[f"v4l-subdev{19 - i}"] = f"sensor{i}"
    for node, label in nodes.items():
        directory = work / "nodes" / node
        directory.mkdir(parents=True)
        (directory / "name").write_text(label + "\n")
        (work / "dev" / node).symlink_to("/dev/null")
        if label.startswith("sensor"):
            (directory / "device").mkdir()
            (directory / "device/rubens_awb").write_text("1 2 3 4 5 6 7 8\n")
    data = work / "nodes/v4l-subdev19/device/rubens_focus"
    data.write_text("10 653 1000 361\n")
    for index, name in [(0, "remoteproc_ccd"), (7, "mt6895-vcp")]:
        directory = work / "processors" / f"remoteproc{index}"
        directory.mkdir(parents=True)
        (directory / "name").write_text(name + "\n")
        (directory / "state").write_text("offline\n")
    assert "2/2 sections passed" in run("camera", "video")
    (work / "camisp/mediatek,camsv-only").touch()
    (work / "camisp/mediatek,ccd").unlink()
    output = run("camera", status=1)
    assert "FAIL  Full ISP graph" in output and "FAIL  ISP CCD link" in output
    (work / "camisp/mediatek,camsv-only").unlink()
    (work / "camisp/mediatek,ccd").touch()
    (work / "processors/remoteproc7/state").write_text("crashed\n")
    (work / "nodes/v4l-subdev16/name").write_text("sensor0\n")
    output = run("camera", "video", status=1)
    assert "FAIL  Camera sensor3" in output and "FAIL  VCP remoteproc" in output
    print("PASS full ISP graph, rejection of direct RAW, distinct sensors and VCP lookup by name")

    # Exercise the real focus check with valid, marginal and corrupt records.
    (work / "nodes/v4l-subdev16/name").write_text("sensor3\n")
    camera = (checks / "camera.sh").read_text()
    focus = camera[camera.index("focus_calibration()"):camera.index("for sensor_id in")]
    (checks / "focus.sh").write_text(focus + "check focus focus_calibration\n")
    for record, status in [("10 653 1000 361", 0), ("3 393 1000 361", 0),
                           ("2 653 1000 361", 1), ("10 392 1000 361", 1),
                           ("10 1024 1000 361", 1), ("10 653 10 361", 1),
                           ("10 653 1000 0", 1), ("10 653 invalid 361", 1)]:
        data.write_text(record + "\n")
        run("focus", status=status)
    print("PASS focus calibration boundaries and malformed fields")

    fixture("npu.sh", (source / "checks/npu.sh").read_text())
    assert "npu" in run("--list").splitlines()
    apu = work / "drivers/mt6895-apusys"
    m4u = work / "drivers/mtk-iommu-mt6895"
    for client, unit in [("190e1000.apu", "19010000.iommu"), ("apu-data", "19015000.iommu")]:
        (m4u / unit / "power").mkdir(parents=True)
        (m4u / unit / "power/runtime_status").write_text("suspended\n")
        (apu / client / "iommu_group").mkdir(parents=True)
        (apu / client / "iommu").mkdir()
        (apu / client / "iommu/device").symlink_to(m4u / unit)
    misc = work / "misc/apusys"
    misc.mkdir(parents=True)
    (misc / "device").symlink_to(apu / "190e1000.apu")
    (misc / "dev").write_text("1:3\n")  # /dev/null on Linux
    (work / "dev/apusys").symlink_to("/dev/null")
    (work / "dev/dma_heap/system").symlink_to("/dev/null")
    irqs = work / "interrupts"
    irqs.write_text(" 31: 0 0 GICv3 624 Level apu-mbox\n 72: 0 0 GICv3 571 Level apu-wdt\n")
    run("npu")
    (m4u / "19010000.iommu/power/runtime_status").write_text("active\n")
    irqs.write_text(" 31: 8 1 GICv3 624 Level apu-mbox\n 72: 0 0 GICv3 571 Level apu-wdt\n")
    run("npu")
    (misc / "dev").write_text("10:261\n")
    (m4u / "19010000.iommu/power/runtime_status").write_text("error\n")
    data_link = apu / "apu-data/iommu/device"
    data_link.unlink()
    data_link.symlink_to(m4u / "19010000.iommu")
    irqs.write_text(" 72: 0 1 GICv3 571 Level apu-wdt\n")
    output = run("npu", status=1)
    for label in ("APUSYS control device", "APU code IOMMU", "APU data IOMMU",
                  "APU mailbox IRQ", "APU watchdog clear"):
        assert f"FAIL  {label}" in output, output
    print("PASS NPU registration, runtime power, DMA domains and interrupts")

    def section(name):
        code = (source / "checks" / f"{name}.sh").read_text()
        for prefix in ("/sys/class/", "/sys/bus/", "/proc/sys/"):
            code = code.replace(prefix, "." + prefix)
        return code

    (checks / "i2c.sh").write_text(section("i2c"))
    (checks / "i2c.py").write_text('import sys\nprint("raw", sys.argv[1])\n')
    i2c = work / "sys/bus/i2c"
    for bus, name, driver in (
        ("1-0042", "fsa4480", "fsa4480"), ("1-005a", "aw8697", "aw8697-haptics"),
        ("2-0010", "imgsensor1", "imgsensor"), ("2-002d", "imgsensor3", "imgsensor"),
        ("3-0028", "sn110t", "nxp-nci_i2c"), ("4-0037", "imgsensor2", "imgsensor"),
        ("5-0034", "mt6375", "mt6375"), ("6-0034", "tfa9874", "speaker_amp"),
        ("6-0035", "tfa9874", "speaker_amp"), ("6-0063", "ktd2687", "ktd2687"),
        ("7-0055", "bq28z610", "bq27xxx-battery"), ("8-000c", "dw9800v", "dw9768"),
        ("8-0010", "imgsensor0", "imgsensor"), ("9-0035", "fan53870", "fan53870-regulator"),
        *((f"5-{bank}", "dummy", "dummy") for bank in ["001a", "003f", "004a", "004e", "0064"]),
    ):
        device = i2c / "devices" / bus
        device.mkdir(parents=True)
        (device / "name").write_text(name + "\n")
        target = i2c / "drivers" / driver
        target.mkdir(parents=True, exist_ok=True)
        (device / "driver").symlink_to(target)
    output = run("i2c")
    assert output.count("OK    I2C") == 19 and "raw" not in output
    output = run("--full", "i2c")
    assert "raw combined" in output and "raw split" in output
    (i2c / "devices/5-004e/driver").unlink()
    output = run("--full", "i2c", status=1)
    assert "FAIL  I2C 5-004e" in output and "raw combined" not in output
    print("PASS 19 I2C bindings, read-only default and raw transfer guard")

    def put(name, value):
        path = work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value + "\n")

    (checks / "power.sh").write_text(section("power"))
    put("sys/class/thermal/thermal_zone1/temp", "31000")
    (work / "sys/class/power_supply/mtk-master-charger").mkdir(parents=True)
    battery = "sys/class/power_supply/bq28z610-0/"
    for name, value in {"present": 1, "charge_control_start_threshold": 75,
                        "charge_control_end_threshold": 80, "capacity": 0,
                        "voltage_now": 3900000, "temp": 210}.items():
        put(battery + name, str(value))
    run("power")
    put(battery + "capacity", "101")
    put(battery + "voltage_now", "0")
    put(battery + "temp", "invalid")
    output = run("power", status=1)
    for label in ("capacity", "voltage", "temperature"):
        assert f"FAIL  Battery {label}" in output, output
    print("PASS battery readings and invalid telemetry")

    (checks / "usb.sh").write_text(section("usb"))
    put("sys/class/typec/port0/data_role", "host [device]")
    put("sys/class/typec/port0/power_role", "source [sink]")
    assert "SKIP" in run("usb")
    put("sys/class/udc/controller/state", "configured")
    put("sys/class/net/usb0/statistics/rx_errors", "0")
    put("sys/class/net/usb0/statistics/tx_errors", "0")
    run("usb")
    put("sys/class/typec/port0/data_role", "[host] device")
    put("sys/class/net/usb0/statistics/tx_errors", "1")
    output = run("usb", status=1)
    assert "FAIL  Type-C data role" in output and "FAIL  USB network TX errors" in output

    (checks / "kernel.sh").write_text("journalctl() { cat messages; }\n" + section("kernel"))
    put("proc/sys/kernel/tainted", "0")
    gpu = "panthor 13000000.gpu: [drm] "
    healthy = "\n".join((
        "ramoops: ready", "pit_debug: 1",
        gpu + "XAGA-OOM: grown cs0 ret=0 va=0x80000fc00200",
        gpu + "XAGA-OOM: grown cs0 ret=-12 va=0x0",  # -ENOMEM at max_chunks
        gpu + "Firmware protected mode entry is not supported, ignoring",
        "other-device: job timeout: 100 ms",
    ))
    put("messages", healthy)
    run("kernel")
    gpu_faults = (
        "Failed to extend the tiler heap",
        "Failed to extend the tiler heap ret=-22 pid=1266 comm=plasmashell csg=7 cs=0",
        "job timeout: pid=2300, comm=tiler, seqno=3",
        "*ERROR* FW ping timeout, scheduling a reset",
        "CSG slot 7 progress timeout",
        "CSG 3 update request timedout",
        "CS_FATAL: pid=1266, comm=plasmashell",
        "CS_FAULT: pid=1266, comm=plasmashell",
        "GPU Fault in protected mode",
        "Unhandled Page fault in AS1 at VA 0x0000000000000040",
        "Failed to boot MCU (status=fatal)",
        "Failed to request GPUEB GPU power-on: -110",
        "Soft reset timeout",
    )
    for line in ("BUG: bad", "Oops: bad", "mtk-i2c: transfer timeout", "DMA warm reset timeout",
                 *(gpu + msg for msg in gpu_faults)):
        put("messages", line)
        output = run("kernel", status=1)
        assert "FAIL  Boot log" in output and line in output, output
    put("messages", healthy)
    put("proc/sys/kernel/tainted", "512")
    assert "FAIL  Kernel untainted" in run("kernel", status=1)
    print("PASS USB, error counters, taint, kernel faults and Panthor errors vs heap fallback")


def verify_transfers():
    probe = runpy.run_path(str(ROOT / "glue/tools/checks/i2c.py"))
    cases = list(probe["samples"](False))
    assert len(cases) == 43 and sum(length <= 16 for _, _, _, length, _ in cases) == 37
    assert len(list(probe["samples"](True))) == 8
    check = probe["validate"]
    check(b"\xcf\x29\x75\x63", 0, b"\xcf\x29")
    check(b"\x00\x00", 0, (0, 100))
    for data, expected in [(b"\0", b"\x72"), (b"\xa5", b"\x72"), (b"\x09", b"\x72"),
                           (b"\x01\x00", (3000, 4800))]:
        try:
            check(data, 0xa5, expected)
        except ValueError:
            continue
        raise AssertionError(data)
    for split, counts in [(True, [1, 1]), (False, [2])]:
        with patch("fcntl.ioctl", side_effect=counts) as ioctl:
            probe["read"](1, 0x42, 0, 17, 0xa5, split)
            assert [call.args[2].count for call in ioctl.call_args_list] == counts
            assert all(call.args[1] == 0x0707 for call in ioctl.call_args_list)
    with patch("fcntl.ioctl", return_value=1):
        try:
            probe["read"](1, 0x42, 0, 17, 0xa5, False)
        except OSError as exc:
            assert "incomplete" in str(exc)
        else:
            raise AssertionError("short combined transfer accepted")
    print("PASS I2C transaction formats, response validation and sample coverage")


if __name__ == "__main__":
    scratch = ROOT / "workspace/build"
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as work:
        exercise(Path(work))
    verify_transfers()
