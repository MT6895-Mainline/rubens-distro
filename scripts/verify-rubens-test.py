#!/usr/bin/env python3
"""Exercise rubens-test on the host with disposable shell sections."""
from pathlib import Path
import shutil
import subprocess
import tempfile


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
    vendor = work / "vendor/lib64"
    vendor.mkdir(parents=True)
    for lib in ("libapu_mdw.so", "libneuron_runtime.5.so"):
        (vendor / lib).write_text("fixture")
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
    (vendor / "libneuron_runtime.5.so").unlink()
    output = run("npu", status=1)
    for label in ("APUSYS control device", "APU code IOMMU", "APU data IOMMU",
                  "APU mailbox IRQ", "APU watchdog clear", "Vendor Neuron runtime"):
        assert f"FAIL  {label}" in output, output
    assert "OK    Vendor APU middleware" in output
    print("PASS NPU registration, runtime power, DMA domains, interrupts and vendor libraries")


if __name__ == "__main__":
    scratch = ROOT / "workspace/build"
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as work:
        exercise(Path(work))
