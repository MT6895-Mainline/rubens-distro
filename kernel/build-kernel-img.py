#!/usr/bin/env python3
"""Build the Rubens cust filesystem and its single-image release archive."""
import hashlib
import json
import locale
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tarfile
from tempfile import NamedTemporaryFile, TemporaryDirectory

DISTRO = Path(__file__).resolve().parents[1]
DTB = "mt6895-xiaomi-rubens.dtb"
CAPACITY = 2 * 1024**3


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def image_version(changelog: Path) -> str:
    text = re.sub(r"<!--.*?(?:-->|\Z)", "", changelog.read_text(), flags=re.DOTALL)
    sections = re.split(r"(?m)^[ \t]*##[ \t]+", text)[1:]
    release = None
    pending = False
    for section in sections:
        title, _, body = section.partition("\n")
        words = title.split()
        if not words:
            continue
        heading = words[0].removeprefix("[").split("]", 1)[0]
        if heading.lower() == "unreleased":
            pending |= any(
                line.strip(" \t_*+-") and not re.match(r"\s*#+(?:\s|$)", line)
                for line in body.splitlines()
            )
        elif release is None:
            match = re.fullmatch(r"[vV]?(\d+\.\d+(?:\.\d+)?(?:[-+][A-Za-z0-9][A-Za-z0-9.+-]*)?)", heading)
            if match:
                release = match[1]
    if release is None:
        raise ValueError(f"{changelog}: no numbered release heading")
    return release + ("+" if pending else "")


def install(source, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, dest)
    dest.chmod(0o644)


def git_stamp(path: Path):
    """Return {'commit': sha, 'dirty': bool} for a git worktree, or None."""
    try:
        commit = subprocess.check_output(
            ["git", "-C", str(path), "rev-parse", "HEAD"],
            stderr=subprocess.DEVNULL, text=True).strip()
        status = subprocess.check_output(
            ["git", "-C", str(path), "status", "--porcelain"],
            stderr=subprocess.DEVNULL, text=True).strip()
        return {"commit": commit, "dirty": bool(status)}
    except (OSError, subprocess.CalledProcessError):
        return None


def cache_dir_for(work: Path, name: str) -> Path:
    return work.parent / "sysmod-cache" / name


def cache_key(sources, extra: str = "", *, files=()):
    """Combine clean submodule revisions, build options and local input files."""
    if os.environ.get("FORCE_BUILD") == "1":
        return None
    stamps = {}
    for src in sources:
        st = git_stamp(src)
        if st is None or st["dirty"]:
            return None
        stamps[str(src.relative_to(DISTRO))] = st["commit"]
    digest = hashlib.sha256(extra.encode())
    for path in sorted(files):
        digest.update(b"\0" + os.fsencode(path) + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return {"sources": stamps, "key": digest.hexdigest()[:16]}


def cache_hit(cache: Path, expected, required) -> bool:
    if expected is None:
        return False
    stamp = cache / ".stamp"
    out = cache / "out"
    if not stamp.is_file() or not out.is_dir():
        return False
    if any(not (out / rel).exists() for rel in required):
        return False
    try:
        return json.loads(stamp.read_text()) == expected
    except (OSError, ValueError):
        return False


def cache_save(cache: Path, expected):
    if expected is None:
        (cache / ".stamp").unlink(missing_ok=True)
        return
    cache.mkdir(parents=True, exist_ok=True)
    (cache / ".stamp").write_text(json.dumps(expected, sort_keys=True) + "\n")


def cache_label(expected) -> str:
    return ",".join(f"{Path(k).name}@{v[:7]}" for k, v in expected["sources"].items())


def sync_file(source: Path, dest: Path):
    """Copy source to dest only when missing or content changed (preserves mtime)."""
    if dest.is_file() and dest.read_bytes() == source.read_bytes():
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, dest)


def arm64_cc(work):
    wrapper = work.parent / "vaapi-cc"
    if os.environ.get("VAAPI_CC"):
        return os.environ["VAAPI_CC"]
    if wrapper.is_file():
        return shlex.quote(str(wrapper))
    return "cc" if platform.machine() in ("aarch64", "arm64") else "aarch64-linux-gnu-gcc"


def stage_powerkey(glue, work):
    source = DISTRO / "src/rubens-powerkey/rubens-powerkey.c"
    dest = glue / "libexec/rubens-powerkey"
    dest.parent.mkdir(parents=True, exist_ok=True)
    run(arm64_cc(work), "-O2", "-Wall", "-Wextra", "-o", dest, source)
    dest.chmod(0o755)


def stage_call_audio(glue, work):
    source = DISTRO / "src/rubens-call-audio"
    dest = glue / "libexec/rubens-call-audio"
    dest.parent.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    if platform.machine() not in ("aarch64", "arm64"):
        sdk = work.parent / "vaapi-sysroot"
        env["PKG_CONFIG_SYSROOT_DIR"] = str(sdk)
        env["PKG_CONFIG_LIBDIR"] = os.pathsep.join((
            str(sdk / "usr/lib/aarch64-linux-gnu/pkgconfig"), str(sdk / "usr/share/pkgconfig")))
        env.pop("PKG_CONFIG_PATH", None)
    flags = subprocess.check_output(
        ["pkg-config", "--cflags", "--libs", "gio-unix-2.0", "gio-2.0", "glib-2.0", "alsa"],
        env=env, text=True)
    run(*shlex.split(arm64_cc(work)), "-O2", "-Wall", "-Wextra", "-o", dest,
        source / "rubens-call-audio.c", source / "handset.c", *shlex.split(flags))
    dest.chmod(0o755)


def stage_adsp(glue, work):
    sdk = work.parent / "vaapi-sysroot" / "usr"
    includes = []
    if platform.machine() in ("aarch64", "arm64"):
        includes = shlex.split(subprocess.check_output(
            ["pkg-config", "--cflags", "gstreamer-audio-1.0", "libavcodec", "libavutil"],
            text=True))
    else:
        includes = [f"-I{sdk / path}" for path in (
            "include/gstreamer-1.0", "include/glib-2.0",
            "lib/aarch64-linux-gnu/glib-2.0/include")]
    kernel_src = Path(os.environ.get("KERNEL_SRC", DISTRO / "kernel/linux"))
    dest = glue / "gstreamer-1.0/libgstmt6895adsp.so"
    dest.parent.mkdir(parents=True, exist_ok=True)
    run(arm64_cc(work), "-O2", "-Wall", "-Wextra", "-fPIC", "-shared", "-Wl,-z,defs",
        *includes, "-iquote", kernel_src / "include/uapi/linux",
        DISTRO / "src/gst-mt6895-adsp/gstmt6895adsp.c", "-o", dest,
        "-lgstaudio-1.0", "-lgstreamer-1.0", "-lgobject-2.0", "-lglib-2.0",
        "-lavcodec", "-lavutil")


def stage_gps_bridge(glue, work):
    source = DISTRO / "src/mt6895-gps-bridge"
    if not (source / "Makefile").is_file():
        return
    build = work / "gps-bridge-build"
    build.mkdir(parents=True, exist_ok=True)
    cc = arm64_cc(work)
    run(cc, "-O2", "-Wall", "-Wextra", "-o", build / "mt6895-gps-bridge",
        source / "mt6895-gps-bridge.c", "-lutil")
    run("clang", "--target=aarch64-linux-gnu", "-O2", "-fPIC", "-shared",
        "-nostdlib", "-ffreestanding", "-fno-stack-protector", "-fuse-ld=lld",
        "-o", build / "libmnld_shim.so", source / "mnld_shim.c")
    (glue / "libexec").mkdir(exist_ok=True)
    (glue / "lib").mkdir(exist_ok=True)
    shutil.copy2(build / "mt6895-gps-bridge", glue / "libexec/mt6895-gps-bridge")
    shutil.copy2(build / "libmnld_shim.so", glue / "lib/libmnld_shim.so")


def stage_teed(glue, work):
    source = DISTRO / "src/teed-mt6895"
    if not (source / "CMakeLists.txt").is_file():
        raise ValueError("initialize src/teed-mt6895 with git submodule update --init src/teed-mt6895")
    cc = arm64_cc(work)
    cache = cache_dir_for(work, "teed-mt6895")
    out = cache / "out"
    key = cache_key([source], extra=f"cc={cc}")
    if cache_hit(cache, key, ("libexec/teed", "share/thh")):
        print(f"[cache hit] teed-mt6895 ({cache_label(key)})")
    else:
        build = cache / "build"
        prefix = work / "teed-install"
        run("cmake", "-S", source, "-B", build,
            "-DCMAKE_SYSTEM_NAME=Linux", "-DCMAKE_SYSTEM_PROCESSOR=aarch64",
            "-DCMAKE_INSTALL_PREFIX=/mnt/sysmod/glue", "-DCMAKE_INSTALL_BINDIR=libexec",
            "-DTEED_DATA_DIR=/var/lib/rubens-isee/vendor/thh",
            "-DTEED_PERSIST_DIR=/var/lib/rubens-isee/persist",
            env={**os.environ, "CC": cc})
        run("cmake", "--build", build, "--parallel")
        run("cmake", "--install", build, "--prefix", prefix)
        shutil.rmtree(out, ignore_errors=True)
        (out / "libexec").mkdir(parents=True, exist_ok=True)
        shutil.copy2(prefix / "libexec/teed", out / "libexec/teed")
        shutil.copytree(prefix / "share/thh", out / "share/thh")
        cache_save(cache, key)
    # Glue provides the Rubens unit. Only install the daemon and its trusted applications.
    (glue / "libexec").mkdir(exist_ok=True)
    shutil.copy2(out / "libexec/teed", glue / "libexec/teed")
    shutil.copytree(out / "share/thh", glue / "share/thh")


def arm64_cross_file(work):
    sdk = work.parent / "vaapi-sysroot"
    cross = work.parent / "sysmod-cache/arm64.ini"
    cross.parent.mkdir(parents=True, exist_ok=True)
    cross.write_text(f"""[binaries]
c = {shlex.split(arm64_cc(work))!r}
cpp = ['clang++', '--target=aarch64-linux-gnu', '--sysroot={sdk}']
ar = 'aarch64-linux-gnu-ar'
strip = 'aarch64-linux-gnu-strip'
pkg-config = 'pkg-config'
exe_wrapper = ['qemu-aarch64-static', '-L', '{sdk}']

[host_machine]
system = 'linux'
cpu_family = 'aarch64'
cpu = 'aarch64'
endian = 'little'

[properties]
needs_exe_wrapper = true
sys_root = '{sdk}'
pkg_config_libdir = ['{sdk}/usr/lib/aarch64-linux-gnu/pkgconfig', '{sdk}/usr/share/pkgconfig']
""")
    return cross


def meson_config(work, source, cross_env, *options):
    args = ["--buildtype=release", "--wrap-mode=nodownload", *options]
    files = []
    if platform.machine() not in ("aarch64", "arm64"):
        cross = Path(cross_env) if cross_env else arm64_cross_file(work)
        args.extend(["--cross-file", str(cross)])
        if cross.is_file():
            files.append(cross)
    config = json.dumps([platform.machine(), arm64_cc(work), os.environ.get("CC"), args])
    return cache_key([source], extra=config, files=files), args


def stage_libfprint(glue, work):
    source = DISTRO / "src/libfprint"
    if not (source / "libfprint/drivers/fpc1022/fpc1022.c").is_file():
        raise ValueError("initialize the FPC driver with git submodule update --init src/libfprint")
    lib = "libfprint-2.so.2"
    cross_env = os.environ.get("FPRINT_CROSS_FILE", "")
    cache = cache_dir_for(work, "libfprint")
    out = cache / "out"
    key, args = meson_config(
        work, source, cross_env, "-Ddrivers=fpc1022", "-Ddoc=false", "-Dintrospection=false",
        "-Dgtk-examples=false", "-Dinstalled-tests=false", "-Dudev_hwdb=disabled", "-Dudev_rules=disabled")
    if cache_hit(cache, key, (lib,)):
        print(f"[cache hit] libfprint ({cache_label(key)})")
    else:
        # Meson remembers the toolchain in its build directory. Cache only the outputs.
        build = work / "libfprint-build"
        run("meson", "setup", build, source, *args)
        run("meson", "compile", "-C", build, "fprint-2:shared_library")
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True, exist_ok=True)
        shutil.copy2(build / "libfprint" / lib, out / lib)
        cache_save(cache, key)
    install(out / lib, glue / "libexec/fprint" / lib)
    install(source / "COPYING", glue / "libexec/fprint/COPYING")


def stage_vaapi(stage, work):
    source = DISTRO / "src/vaapi-mtk-vcp"
    driver = "mtk_vcp_drv_video.so"
    cc = arm64_cc(work)
    cache = cache_dir_for(work, "vaapi-mtk-vcp")
    out = cache / "out"
    key = cache_key([source], extra=f"cc={cc}")
    if cache_hit(cache, key, (driver,)):
        print(f"[cache hit] vaapi-mtk-vcp ({cache_label(key)})")
    else:
        build = cache / "build"
        build.mkdir(parents=True, exist_ok=True)
        sync_file(source / "Makefile", build / "Makefile")
        for path in source.glob("va_mtkvcp*"):
            if path.suffix in (".h", ".c"):
                sync_file(path, build / path.name)
        run("make", "-C", build, f"CC={cc}", driver)
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True, exist_ok=True)
        shutil.copy2(build / driver, out / driver)
        cache_save(cache, key)
    install(out / driver, stage / "lib/dri" / driver)
    install(source / "LICENSE", stage / "lib/dri/vaapi-mtk-vcp.LICENSE")


def write_glue_manifest(glue: Path):
    """Write the schema v1 records in the order expected by the glue generator."""
    for name in ("ABI", "scripts/rubens-kernel-glue", "units.enable"):
        if not (glue / name).is_file():
            raise ValueError(f"missing {glue / name}")
    abi = b"".join((glue / "ABI").read_bytes().split())
    if not abi.isdigit():
        raise ValueError(f"bad {glue / 'ABI'} content: {abi!r}")
    lines = [f"abi {abi.decode('ascii')}"]

    def visible_entries(directory, pattern="*"):
        # Shell globs skip dotfiles and the subsequent -e test skips dangling links.
        entries = (p for p in directory.glob(pattern) if not p.name.startswith(".") and p.exists())
        return sorted(entries, key=lambda p: locale.strxfrm(p.name))

    units = glue / "units"
    unit_lines = [f"unit units/{p.name}" for p in visible_entries(units) if not p.name.endswith(".d")]
    # Schema v1 also emits the unit section's newline when the section is empty.
    lines.extend(sorted(unit_lines, key=os.fsencode) or [""])
    for directory in visible_entries(units, "*.d"):
        if directory.is_dir():
            for conf in visible_entries(directory, "*.conf"):
                lines.append(f"dropin {directory.stem} units/{directory.name}/{conf.name}")

    with (glue / "units.enable").open("rb") as enables:
        for raw in enables:
            if not raw.endswith(b"\n"):  # A shell read loop consumes complete lines.
                break
            fields = re.findall(r"[^ \t]+", os.fsdecode(raw[:-1]))
            if not fields or fields[0].startswith("#"):
                continue
            unit = fields[0]
            if len(fields) < 2:
                raise ValueError(f"units.enable: incomplete line for '{unit}'")
            if not (glue / f"units/{unit}").is_file():
                raise ValueError(f"units.enable: missing unit {unit}")
            lines.append(f"wants {fields[1]} {unit}")

    for source in ("udev/rules.d", "modules-load.d", "modprobe.d", "tmpfiles.d", "network"):
        dest = "systemd/network" if source == "network" else source
        for entry in visible_entries(glue / source):
            lines.append(f"run {dest} {source}/{entry.name}")

    # Unlike the globs, find -type f includes dotfiles and never follows links.
    runtime = glue / "run"
    if runtime.is_dir() and not runtime.is_symlink():
        files = (p.relative_to(runtime) for p in runtime.rglob("*") if stat.S_ISREG(p.lstat().st_mode))
        for path in sorted(files, key=os.fsencode):
            relative = str(path).rstrip(" \t")  # Match read -r on each sorted path.
            dest = relative.rpartition("/")[0] or "."
            lines.append(f"run {dest} run/{relative}")

    manifest = glue / "manifest"
    with NamedTemporaryFile(dir=glue, delete=False) as tmp:
        tmp.write(os.fsencode("\n".join(lines) + "\n"))
        os.fchmod(tmp.fileno(), 0o644)
    os.replace(tmp.name, manifest)
    print(f"glue manifest: {manifest}", flush=True)


def stage_modem(glue, work, kernel):
    """Keep the AT/MIPC plugin, MM daemon, owner and kernel in the same image."""
    owner = DISTRO / "src/mtk-ccci-userspace"
    mm = DISTRO / "src/modemmanager-mtk-soc"
    scripts = owner / "src/mtk_ccci_userspace"
    if not (scripts / "rubens.properties").is_file() or not (mm / "meson.build").is_file():
        raise ValueError("initialize the Rubens CCCI and ModemManager submodules")
    bundle = glue / "modem"
    # Ship the same compatibility package used for new rootfs builds.
    # Rebuild independently of the cached ModemManager binaries.
    run("bash", DISTRO / "rootfs/build-modemmanager-deb.sh", bundle / "rubens-modemmanager.deb")
    service = bundle / "owner"
    for name in ("start_owner.py", "mdinit.py", "at_cfun.py", "qqc_rpc_sar.py", "rubens.properties"):
        install(scripts / name, service / name)
    install(kernel / "include/config/kernel.release", service / "kernel.release")
    install(owner / "LICENSE", service / "LICENSE")

    prefix = "/mnt/sysmod/glue/modem"
    cross_env = os.environ.get("MODEM_CROSS_FILE", "")
    bin_paths = ("sbin/ModemManager", "bin/mmcli", "lib/libmm-glib.so.0",
                 "lib/ModemManager/libmm-plugin-mtk-soc.so",
                 "lib/ModemManager/libmm-plugin-generic.so")
    policy_names = ("org.freedesktop.ModemManager1.conf", "org.freedesktop.ModemManager1.policy")
    cache = cache_dir_for(work, "modemmanager-mtk-soc")
    out = cache / "out"
    key, args = meson_config(
        work, mm, cross_env, "--prefix=" + prefix, "--libdir=lib", "--sysconfdir=etc", "--datadir=share",
        "-Dstrip=true", "-Dudevdir=/usr/lib/udev", "-Ddbus_policy_dir=/etc/dbus-1/system.d",
        "-Dsystemdsystemunitdir=no", "-Dsystemd_journal=true", "-Dsystemd_suspend_resume=true",
        "-Dauto_features=disabled", "-Dplugin_mtk_soc=enabled", "-Dplugin_generic=enabled",
        "-Dqmi=false", "-Dqrtr=false", "-Dmbim=false", "-Dintrospection=false", "-Dvapi=false",
        "-Dman=false", "-Dgtk_doc=false", "-Dbash_completion=false", "-Dexamples=false")
    if cache_hit(cache, key, (*bin_paths, *policy_names)):
        print(f"[cache hit] modemmanager-mtk-soc ({cache_label(key)})")
    else:
        build = work / "modemmanager-build"
        run("meson", "setup", build, mm, *args)
        run("meson", "compile", "-C", build, "-j", str(min(os.cpu_count() or 1, 16)))
        stage = work / "mm-install"
        run("meson", "install", "--no-rebuild", "-C", build, "--destdir", stage)
        files = stage / prefix.lstrip("/")
        shutil.rmtree(out, ignore_errors=True)
        for path in bin_paths:
            install(files / path, out / path)
            if path.startswith(("sbin/", "bin/")):
                (out / path).chmod(0o755)
        # polkit's pkg-config path may be prefixed with the cross sysroot.
        for name in policy_names:
            (file,) = stage.rglob(name)
            install(file, out / name)
        cache_save(cache, key)
    for path in bin_paths:
        install(out / path, bundle / path)
        if path.startswith(("sbin/", "bin/")):
            (bundle / path).chmod(0o755)
    for name in policy_names:
        install(out / name, bundle / name)
    for name in ("COPYING", "COPYING.LIB"):
        install(mm / name, bundle / name)


def stage_camera(glue, work):
    """Build the Rubens libraries and SPA plugin against the same private SDK."""
    source = DISTRO / "src/libcamera"
    if not (source / "meson.build").is_file():
        raise ValueError("initialize src/libcamera with git submodule update --init src/libcamera")
    cam_libs = ("libcamera.so.0.7", "libcamera-base.so.0.7")
    spa_files = ("libspa-libcamera.so", "COPYING")
    required = tuple(f"libcamera/lib/{n}" for n in cam_libs) + tuple(f"libspa-libcamera/{n}" for n in spa_files)
    cross_env = os.environ.get("LIBCAMERA_CROSS_FILE", "")
    cache = cache_dir_for(work, "libcamera")
    out = cache / "out"
    script = DISTRO / "scripts/build-libcamera.sh"
    spa = DISTRO / "src/libspa-libcamera"
    inputs = [script, *(path for path in spa.rglob("*") if path.is_file())]
    key = cache_key([source], extra=f"cross={cross_env};arch={platform.machine()}", files=inputs)
    if cache_hit(cache, key, required):
        print(f"[cache hit] libcamera ({cache_label(key)})")
    else:
        prefix = work / "camera-install"
        run("bash", script, "sysmod", cwd=DISTRO,
            env={**os.environ, "SCRATCH": str(work.parent), "OUT_DIR": str(prefix)})
        shutil.rmtree(out, ignore_errors=True)
        for name in cam_libs:
            install(prefix / "libcamera/lib" / name, out / "libcamera/lib" / name)
        for name in spa_files:
            install(prefix / "libspa-libcamera" / name, out / "libspa-libcamera" / name)
        cache_save(cache, key)
    for name in cam_libs:
        install(out / "libcamera/lib" / name, glue / "libcamera/lib" / name)
    for name in spa_files:
        install(out / "libspa-libcamera" / name, glue / "spa-0.2/libcamera" / name)
    shutil.copytree(DISTRO / "src/rubens-camera/glue", glue, dirs_exist_ok=True)
    # The CCD remoteproc is backed by the userspace composer. ccd_load()
    # ignores the contents but remoteproc requires a non-empty firmware file.
    (glue.parent / "lib/firmware/remoteproc_scp").write_text("Rubens userspace CCD transport\n")


def stage_npu_mt6895(glue, work):
    """System-level NeuroPilot 6 daemon, optional bionic mvpud, client lib and socket units."""
    source = DISTRO / "src/npu-mt6895"
    if not (source / "Makefile").is_file():
        raise ValueError("initialize the NPU submodule with git submodule update --init src/npu-mt6895")
    host_cc = os.environ.get("HOST_CC") or arm64_cc(work)
    bins = ("npud", "run-npud", "npu-cli", "test-npu", "npu-neuropilot")
    hdrs = ("npu_mt6895.h", "npu_types.h")
    required = (*bins, "libnpu-mt6895.so.2", *hdrs)
    cache = cache_dir_for(work, "npu-mt6895")
    out = cache / "out"
    key = cache_key([source], extra=f"host_cc={host_cc}")
    if cache_hit(cache, key, required):
        print(f"[cache hit] npu-mt6895 ({cache_label(key)})")
    else:
        # Keep both objects and exports private to this sysmod cache.
        build = cache / "build"
        prefix = work / "npu-install"
        run("bash", DISTRO / "scripts/build-npu-mt6895.sh", cwd=DISTRO,
            env={**os.environ, "SCRATCH": str(build), "OUT_DIR": str(prefix),
                 "HOST_CC": host_cc})
        npu = prefix / "npu-mt6895"
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True, exist_ok=True)
        for name in required:
            shutil.copy2(npu / name, out / name)
        for name in ("mvpud", "run-mvpud"):
            if (npu / name).is_file():
                shutil.copy2(npu / name, out / name)
        cache_save(cache, key)
    libexec = glue / "libexec/npu-mt6895"
    libexec.mkdir(parents=True, exist_ok=True)
    (libexec / "libapuwareutils_v2.mtk.so").unlink(missing_ok=True)
    for name in bins:
        shutil.copy2(out / name, libexec / name)
        (libexec / name).chmod(0o755)
    (glue / "lib/libnpu-mt6895.so.1").unlink(missing_ok=True)
    install(out / "libnpu-mt6895.so.2", glue / "lib/libnpu-mt6895.so.2")
    link = glue / "lib/libnpu-mt6895.so"
    if link.exists() or link.is_symlink():
        link.unlink()
    link.symlink_to("libnpu-mt6895.so.2")
    (glue / "include/npu_proto.h").unlink(missing_ok=True)
    for hdr in hdrs:
        install(out / hdr, glue / "include" / hdr)
    for suffix in ("socket", "service"):
        name = f"npu-mt6895.{suffix}"
        install(source / "systemd" / name, glue / "units" / name)
    with (glue / "units.enable").open("a") as units:
        units.write("npu-mt6895.socket sockets.target\n")
    if (out / "mvpud").is_file() and (out / "run-mvpud").is_file():
        for name in ("mvpud", "run-mvpud"):
            shutil.copy2(out / name, libexec / name)
            (libexec / name).chmod(0o755)
        for suffix in ("socket", "service"):
            name = f"mvpu-mt6895.{suffix}"
            install(source / "systemd" / name, glue / "units" / name)
        with (glue / "units.enable").open("a") as units:
            units.write("mvpu-mt6895.socket sockets.target\n")


def check_kernel_image(kernel, image):
    source = Path(os.environ.get("KERNEL_SRC", DISTRO / "kernel/linux"))
    release = (kernel / "include/config/kernel.release").read_text().strip()
    expected = subprocess.check_output(
        ["make", "-s", "--no-print-directory", "-C", source, f"O={kernel}",
         "ARCH=arm64", "LLVM=1", "kernelrelease"], text=True).strip()
    if release != expected:
        raise ValueError(f"stale kernel build in {kernel}: found {release}, expected {expected}")
    # Successive builds of a dirty tree can share the same kernel release.
    header = (kernel / "include/generated/utsversion.h").read_text()
    version = re.fullmatch(r'#define UTS_VERSION "(.+)"', header.strip())
    if not version:
        raise ValueError(f"invalid UTS_VERSION in {kernel}/include/generated/utsversion.h")
    banner = rb"Linux version " + re.escape(release.encode()) + rb" [^\n\0]+ "
    if not re.search(banner + re.escape(version[1].encode()) + rb"\n", image.read_bytes()):
        raise ValueError(f"stale {image}: expected Linux {release} {version[1]}")

    # .config can be newer than the last successful link.
    embedded = subprocess.check_output([source / "scripts/extract-ikconfig", image])
    if embedded != (kernel / ".config").read_bytes():
        raise ValueError(f"stale {image}: embedded configuration differs from {kernel / '.config'}")
    print(f"Packaging Linux {release} {version[1]} from {kernel}", flush=True)


def stage_boot(stage, kernel, initrd, version):
    boot = stage / "boot"
    image = kernel / "arch/arm64/boot/Image"
    with image.open("rb") as f:
        header = f.read(64)
        f.seek(int.from_bytes(header[60:64], "little"))
        if header[56:60] != b"ARMd" or header[:2] != b"MZ" or f.read(4) != b"PE\0\0":
            raise ValueError(f"{image} must be an ARM64 EFI-stub kernel")
    check_kernel_image(kernel, image)
    install(image, boot / "Image")
    install(kernel / "arch/arm64/boot/dts/mediatek" / DTB, boot / "dtb" / DTB)
    install(initrd, boot / "initrd.cpio.gz")
    (boot / "efi").mkdir()
    os.link(boot / "Image", boot / "efi/BOOTAA64.EFI")
    (boot / "rubens-version").write_text(f"v{version}\n")
    args = (DISTRO / "boot/bootargs").read_text().strip()
    template = (DISTRO / "boot/extlinux.conf").read_text()
    if not args or "\n" in args or "@BOOTARGS@" not in template:
        raise ValueError("invalid bootargs or extlinux template")
    (boot / "extlinux").mkdir()
    (boot / "extlinux/extlinux.conf").write_text(template.replace("@BOOTARGS@", args))
    (boot / "bootenv.txt").write_text(f"bootargs={args}\n")


def stage_modules(stage, kernel):
    config = (kernel / ".config").read_text().splitlines()
    for option in ("CONFIG_EROFS_FS=y", "CONFIG_EROFS_FS_ZIP=y", "CONFIG_BLK_DEV_DM=y",
                   "CONFIG_MTK_COMBO_USERSPACE_INIT=y"):
        if option not in config:
            raise ValueError(f"stock vendor mount requires {option} in the prepared kernel")
    for option in ("CONFIG_MICROTRUST_TEE_SUPPORT=y", 'CONFIG_MICROTRUST_TEE_VERSION="400"',
                   "CONFIG_MICROTRUST_TZ_DRIVER=y", "CONFIG_MICROTRUST_VFS_DRIVER=y",
                   "CONFIG_MICROTRUST_KEYMASTER_DRIVER=y", "CONFIG_MICROTRUST_FP_DRIVER=y",
                   "CONFIG_FPC1022_TEE=y"):
        if option not in config:
            raise ValueError(f"Rubens TEEI 400 requires {option} in the prepared kernel")
    builtins = (kernel / "modules.builtin").read_text().splitlines()
    if "kernel/drivers/tee/teei/400/isee.ko" not in builtins:
        raise ValueError("Microtrust TEEI 400 is missing from modules.builtin")
    if "kernel/drivers/input/fingerprint/fpc/fpc1022_tee.ko" not in builtins:
        raise ValueError("FPC1022 TEE is missing from modules.builtin")
    if "kernel/drivers/misc/mediatek/mt6895-adsp.ko" not in builtins:
        raise ValueError("HiFi3 audio decoder is missing from modules.builtin")

    # Kbuild lists objects in link order. Ignore stale .ko files from previous configurations.
    order = (kernel / "modules.order").read_text().splitlines()
    modules = [Path(entry).with_suffix(".ko") for entry in order]
    apusys = Path("drivers/misc/mediatek/apusys/mtk-apusys.ko")
    apusys_builtin = "CONFIG_MTK_APUSYS_MT6895=y" in config
    apusys_module = "CONFIG_MTK_APUSYS_MT6895=m" in config
    if apusys_builtin == apusys_module:
        raise ValueError("Rubens requires CONFIG_MTK_APUSYS_MT6895=y or =m")
    if apusys_builtin != (f"kernel/{apusys}" in builtins):
        raise ValueError(f"modules.builtin disagrees with CONFIG_MTK_APUSYS_MT6895 for kernel/{apusys}")
    apusys_entries = [entry for entry, path in zip(order, modules) if path == apusys]
    if apusys_module != bool(apusys_entries):
        raise ValueError(f"modules.order disagrees with CONFIG_MTK_APUSYS_MT6895 for {apusys}")
    if apusys_module and apusys_entries not in ([str(apusys.with_suffix(".o"))], [str(apusys)]):
        raise ValueError(f"expected one entry for {apusys} in modules.order, found {apusys_entries}")
    for protocol in ("rfcomm", "bnep"):
        module = Path(f"net/bluetooth/{protocol}/{protocol}.ko")
        if f"CONFIG_BT_{protocol.upper()}=y" not in config and module not in modules:
            raise ValueError(f"build Bluetooth {protocol} support before packaging")
    for module in ("drivers/gpu/drm/panthor/panthor.ko", "drivers/input/misc/aw8697.ko",
                   "sound/soc/codecs/tfa98xx/snd-soc-tfa98xx.ko",
                   "sound/soc/mediatek/mt6895/mt6895-mt6368.ko"):
        if Path(module) not in modules:
            raise ValueError(f"build the matching Rubens modules before packaging: missing {module}")
    release = (kernel / "include/config/kernel.release").read_text().strip()
    dest = stage / "lib/modules" / release
    dest.mkdir(parents=True)
    for path in modules:
        if path.is_absolute() or ".." in path.parts or not (kernel / path).is_file():
            raise ValueError(f"invalid or missing module in modules.order: {path}")
        module = kernel / path
        magic = subprocess.check_output(["modinfo", "-F", "vermagic", module], text=True).split()
        if not magic or magic[0] != release:
            raise ValueError(f"{module}: expected vermagic for {release}")
        install(module, dest / "kernel" / path)
    for name in ("modules.builtin", "modules.builtin.modinfo"):
        if (kernel / name).is_file():
            install(kernel / name, dest / name)
    (dest / "modules.order").write_text("".join(f"kernel/{path}\n" for path in modules))
    run(os.environ.get("DEPMOD", "depmod"), "-b", stage, release)


def main():
    os.umask(0o022)
    locale.setlocale(locale.LC_COLLATE, "")
    scratch = Path(os.environ.get("SCRATCH", DISTRO / "workspace/build")).resolve()
    kernel = Path(os.environ.get("KERNEL_OUT", scratch / "linux-mt6895")).resolve()
    initrd = Path(os.environ.get("INITRD", scratch / "initrd.cpio.gz"))
    if not initrd.is_file():
        raise ValueError(f"missing {initrd}, run ./build.sh initrd")
    version = image_version(DISTRO / "CHANGELOG.md")
    out_dir = Path(os.environ.get("OUT_DIR", DISTRO / "build"))
    out = Path(os.environ.get("OUT", out_dir / f"kernel-{version}.img")).resolve()
    if out.suffix != ".img":
        raise ValueError("OUT must name an .img file")
    out.parent.mkdir(parents=True, exist_ok=True)
    scratch.mkdir(parents=True, exist_ok=True)
    archive = out.with_suffix(".tar.xz")
    with TemporaryDirectory(dir=scratch, prefix="sysmod.") as tmp, TemporaryDirectory(dir=out.parent) as export:
        work = Path(tmp)
        stage = work / "tree"
        stage.mkdir()
        stage_boot(stage, kernel, initrd, version)
        run(sys.executable, DISTRO / "firmware/stage.py", "--stage", stage / "lib/firmware")
        glue = stage / "glue"
        shutil.copytree(DISTRO / "glue", glue, symlinks=True)
        stage_camera(glue, work)
        stage_powerkey(glue, work)
        stage_call_audio(glue, work)
        stage_adsp(glue, work)
        stage_teed(glue, work)
        stage_gps_bridge(glue, work)
        stage_libfprint(glue, work)
        stage_npu_mt6895(glue, work)
        stage_modem(glue, work, kernel)
        for keyfile in glue.glob("run/NetworkManager/system-connections/*.nmconnection"):
            keyfile.chmod(0o600)
        runtime = scratch / "rubens-bionic.tar.xz"
        if not runtime.is_file():
            runtime = DISTRO / "bionic/rubens-android14.tar.xz"
        with tarfile.open(runtime) as archive_file:
            archive_file.extractall(stage / "bionic", filter="data")
        extra_libs = DISTRO / "bionic/libs"
        if extra_libs.is_dir():
            for lib_archive in sorted(extra_libs.glob("*.tar.xz")):
                with tarfile.open(lib_archive) as archive_file:
                    archive_file.extractall(stage / "bionic", filter="data")
        stage_modules(stage, kernel)
        stage_vaapi(stage, work)
        write_glue_manifest(glue)
        img = Path(export) / out.name
        # mkfs sees the staging user's files as uid/gid 0 within a user namespace.
        root = [] if os.geteuid() == 0 else ["unshare", "-Ur", "--"]
        run(*root, "mkfs.ext4", "-q", "-F", "-b", "4096", "-m", "0", "-J", "size=4",
            "-E", "root_owner=0:0,no_copy_xattrs", "-L", os.environ.get("IMG_LABEL", "rubens_sysmod"),
            "-d", stage, img, os.environ.get("IMG_SIZE", "384M"))
        run("resize2fs", "-M", img)
        run("e2fsck", "-n", "-f", img)
        if img.stat().st_size > CAPACITY:
            raise ValueError("sysmod image exceeds the 2 GiB cust partition")
        tar = Path(export) / archive.name
        run("tar", "-I", "xz -T2", "--owner=0", "--group=0", "-cf", tar, "-C", img.parent, "--", img.name)
        img.replace(out)
        tar.replace(archive)
    print(out, archive, sep="\n")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"build-kernel-img: {error}")
