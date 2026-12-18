#!/usr/bin/env python3
"""Exercise rubens-test on the host with disposable shell sections."""
from pathlib import Path
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def exercise(work):
    source = ROOT / "glue/scripts"
    checks = work / "scripts/checks"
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

    # Match the RAW graph on a host without video hardware. Number the nodes
    # out of order and put the CCD at index zero to catch positional probes.
    def fixture(name, content):
        content = content.replace("/sys/class/video4linux/", "./nodes/")
        content = content.replace("/sys/class/remoteproc/", "./processors/")
        content = content.replace("/proc/device-tree/soc@0/camisp@1a000000", "./camisp")
        content = content.replace("/sys/class/leds/white:flash", "./flash")
        (checks / name).write_text(content.replace("/dev/", "./dev/"))

    for name in ("run.inc", "camera.sh", "video.sh"):
        fixture(name, (source / "checks" / name).read_text())
    for name in ("dev", "camisp", "flash"):
        (work / name).mkdir()
    (work / "camisp/mediatek,camsv-only").touch()
    nodes = {"video17": "mtk-cam camsv-2 main-stream", "video3": "mtk-vcp-dec",
             "video25": "mtk-vcodec-enc"}
    for i in range(4):
        nodes[f"v4l-subdev{19 - i}"] = f"sensor{i}"
    for node, label in nodes.items():
        directory = work / "nodes" / node
        directory.mkdir(parents=True)
        (directory / "name").write_text(label + "\n")
        (work / "dev" / node).symlink_to("/dev/null")
    for index, name in [(0, "remoteproc_ccd"), (7, "mt6895-vcp")]:
        directory = work / "processors" / f"remoteproc{index}"
        directory.mkdir(parents=True)
        (directory / "name").write_text(name + "\n")
        (directory / "state").write_text("offline\n")
    assert "2/2 sections passed" in run("camera", "video")
    (work / "processors/remoteproc7/state").write_text("crashed\n")
    (work / "nodes/v4l-subdev16/name").write_text("sensor0\n")
    output = run("camera", "video", status=1)
    assert "FAIL  Camera sensor3" in output and "FAIL  VCP remoteproc" in output
    print("PASS direct RAW graph, distinct sensors and VCP lookup by name")

    # Exercise the real focus check with valid, marginal and corrupt records.
    (work / "nodes/v4l-subdev16/name").write_text("sensor3\n")
    camera = (checks / "camera.sh").read_text()
    focus = camera[camera.index("focus_calibration()"):camera.index("for sensor_id in")]
    (checks / "focus.sh").write_text(focus + "check focus focus_calibration\n")
    data = work / "nodes/v4l-subdev19/device/rubens_focus"
    data.parent.mkdir()
    for record, status in [("10 653 1000 361", 0), ("3 393 1000 361", 0),
                           ("2 653 1000 361", 1), ("10 392 1000 361", 1),
                           ("10 1024 1000 361", 1), ("10 653 10 361", 1),
                           ("10 653 1000 0", 1), ("10 653 invalid 361", 1)]:
        data.write_text(record + "\n")
        run("focus", status=status)
    print("PASS focus calibration boundaries and malformed fields")


if __name__ == "__main__":
    scratch = ROOT / "workspace/build"
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as work:
        exercise(Path(work))
