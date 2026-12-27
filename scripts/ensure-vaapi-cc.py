#!/usr/bin/env python3
"""Prepare the Debian arm64 SDK shared by the sysmod components."""
import lzma
import os
import platform
import subprocess
import tempfile
import urllib.request
from pathlib import Path

PACKAGES = {
    "libasound2-dev", "libasound2t64",
    "libgstreamer1.0-dev", "libgstreamer1.0-0",
    "libgstreamer-plugins-base1.0-dev", "libgstreamer-plugins-base1.0-0",
    "libavcodec-dev", "libavcodec61", "libavutil-dev", "libavutil59",
    "libcap2", "libdbus-1-dev", "libdbus-1-3", "libgudev-1.0-dev", "libgudev-1.0-0",
    "libpolkit-gobject-1-dev", "libpolkit-gobject-1-0", "libsystemd-dev", "libsystemd0",
    "libudev-dev",
    "libc6",
    "libc6-dev",
    "linux-libc-dev",
    "libva-dev",
    "libva2",
    "libva-drm2",
    "libdrm-dev",
    "libdrm-common",
    # libfprint's platform driver needs GIO and GUsb, including the private
    # pkg-config requirements used when generating GLib headers.
    "libglib2.0-dev", "libgio-2.0-dev", "libglib2.0-0t64",
    "libgusb-dev", "libgusb2", "libusb-1.0-0-dev", "libusb-1.0-0",
    "libjson-glib-dev", "libjson-glib-1.0-0", "libsysprof-capture-4-dev",
    "libffi-dev", "libffi8", "libpcre2-dev", "libpcre2-8-0",
    "libmount-dev", "libmount1", "libblkid-dev", "libblkid1",
    "libselinux1-dev", "libselinux1", "libsepol-dev", "libudev1",
    "zlib1g-dev", "zlib1g", "libatomic1", "libgcc-s1", "libstdc++6",
}


def host_cc_ready() -> bool:
    probe = "#include <stdlib.h>\n#include <va/va.h>\n"
    res = subprocess.run(
        ["aarch64-linux-gnu-gcc", "-E", "-x", "c", "-"],
        input=probe,
        text=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return res.returncode == 0


def main() -> None:
    if platform.machine() in ("aarch64", "arm64"):
        return
    distro = Path(__file__).resolve().parents[1]
    scratch = Path(os.environ.get("SCRATCH", distro / "workspace/build")).resolve()
    vaapi_cc = scratch / "vaapi-cc"
    sysroot = scratch / "vaapi-sysroot"
    if (os.environ.get("FPRINT_CROSS_FILE") and os.environ.get("MODEM_CROSS_FILE")
            and (sysroot / "usr/include/gstreamer-1.0/gst/audio/gstaudiodecoder.h").is_file()
            and (sysroot / "usr/include/aarch64-linux-gnu/libavcodec/avcodec.h").is_file()
            and (sysroot / "usr/lib/aarch64-linux-gnu/pkgconfig/alsa.pc").is_file()
            and (sysroot / "usr/lib/aarch64-linux-gnu/pkgconfig/gio-unix-2.0.pc").is_file()
            and (os.environ.get("VAAPI_CC") or vaapi_cc.is_file() or host_cc_ready())):
        return
    manifest = sysroot / ".packages"
    if vaapi_cc.is_file() and manifest.is_file() and PACKAGES <= set(manifest.read_text().splitlines()):
        return

    needed = PACKAGES - set(manifest.read_text().splitlines()) if manifest.is_file() else PACKAGES
    mirror = os.environ.get("RUBENS_MIRROR", "https://mirrors.tuna.tsinghua.edu.cn").rstrip("/")
    if not mirror.endswith("/debian"):
        mirror = f"{mirror}/debian"
    sysroot.mkdir(parents=True, exist_ok=True)
    print(f"Preparing Debian arm64 sysroot in {sysroot} ...", flush=True)
    with urllib.request.urlopen(f"{mirror}/dists/trixie/main/binary-arm64/Packages.xz") as r:
        data = lzma.decompress(r.read()).decode("utf-8", errors="replace")

    found = {}
    for block in data.split("\n\n"):
        pkg = fn = None
        for line in block.splitlines():
            if line.startswith("Package: "):
                pkg = line[9:].strip()
            elif line.startswith("Filename: "):
                fn = line[10:].strip()
        if pkg in needed and fn:
            found[pkg] = fn

    missing = needed - found.keys()
    if missing:
        raise RuntimeError(f"Missing packages in Debian trixie arm64 index: {sorted(missing)}")

    with tempfile.TemporaryDirectory(dir=scratch) as td:
        tmp = Path(td)
        for pkg, fn in sorted(found.items()):
            deb = tmp / f"{pkg}.deb"
            print(f"  fetching {pkg}...", flush=True)
            urllib.request.urlretrieve(f"{mirror}/{fn}", deb)
            extract_dir = tmp / pkg
            extract_dir.mkdir()
            subprocess.run(["ar", "x", str(deb)], cwd=extract_dir, check=True)
            data_tar = next(extract_dir.glob("data.tar.*"))
            subprocess.run(["tar", "-xf", str(data_tar), "-C", str(sysroot)], check=True)

    lib_link = sysroot / "lib"
    if not lib_link.exists() and not lib_link.is_symlink():
        lib_link.symlink_to("usr/lib")

    # Meson also links a C++ compiler probe for libfprint.
    libdir = sysroot / "usr/lib/aarch64-linux-gnu"
    for link, target in (("libgcc_s.so", "libgcc_s.so.1"), ("libstdc++.so", "libstdc++.so.6")):
        if not (libdir / link).exists():
            (libdir / link).symlink_to(target)

    atomic_stub = sysroot / "usr/lib/aarch64-linux-gnu/libatomic_asneeded.a"
    if not atomic_stub.exists():
        subprocess.run(["aarch64-linux-gnu-ar", "rcs", str(atomic_stub)], check=True)

    vaapi_cc.write_text(
        f"""#!/usr/bin/env bash
SYSROOT={sysroot}
exec aarch64-linux-gnu-gcc \\
    --sysroot="$SYSROOT" \\
    -B"$SYSROOT/usr/lib/aarch64-linux-gnu" \\
    -isystem "$SYSROOT/usr/include/aarch64-linux-gnu" \\
    -isystem "$SYSROOT/usr/include" \\
    -L"$SYSROOT/usr/lib/aarch64-linux-gnu" \\
    -L"$SYSROOT/lib/aarch64-linux-gnu" \\
    -Wl,-rpath-link,"$SYSROOT/lib/aarch64-linux-gnu" \\
    -Wl,-rpath-link,"$SYSROOT/usr/lib/aarch64-linux-gnu" \\
    "$@"
"""
    )
    vaapi_cc.chmod(0o755)
    manifest.write_text("".join(f"{pkg}\n" for pkg in sorted(PACKAGES)))
    print(f"Created {vaapi_cc}", flush=True)


if __name__ == "__main__":
    main()
