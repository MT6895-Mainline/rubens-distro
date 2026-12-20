# Building

## Prerequisites

- **Kernel sources** live in `kernel/linux/`. The build keeps the compiled `Image`, device trees and kernel modules in `workspace/build/linux-mt6895/` by default.
- **Firmware and base system**: the four pinned firmware files ship with the repository; no stock or reference images are needed. You also need a Debian 13 arm64 base rootfs (`RUBENS_BASE`). See [firmware sources and layout](../firmware/README.md) · [base boot image](../boot/base/README.md).
- **Host dependencies** include an AArch64 toolchain (cross or native), CMake 3.16 or newer, Meson, Ninja, pkg-config, GLib build tools, `e2fsprogs`, `kmod`, `make`, `cpio`, `gzip`, `python3`, `tar` and `xz`. The default cross build uses Clang++, AArch64 GNU binutils and `qemu-aarch64-static`. Native arm64 builds need the GLib, GUsb, JSON-GLib and libusb development packages. Building the rootfs on a non-arm64 host additionally requires `binfmt_misc` support (the `chroot` and F2FS packing steps call `sudo`). More details in [host environment and rootfs configuration](ROOTFS.md).

## Build commands

Run from the repository root:

```sh
git submodule update --init --recursive

# 1. Set the base rootfs path
export RUBENS_BASE=/home/u57u/Projects/sirius-distro/workspace/build/base

# 2. Build the targets you need
./build.sh initrd         # initramfs -> workspace/build/initrd.cpio.gz
./build.sh boot           # U-Boot    -> build/boot.img
./build.sh linux          # kernel Image, DTBs and modules only
./build.sh kernel         # sysmod    -> build/kernel-<version>.img and .tar.xz (alias: sysmod)
./build.sh rootfs-gnome   # GNOME image -> build/debian-trixie-rubens-gnome-<YYYYMMDD>.simg
./build.sh rootfs-server  # Server image -> build/debian-trixie-rubens-server-<YYYYMMDD>.simg
```

Use `./build.sh linux` for kernel development. The Rubens device tree enables the full ISP. To produce a flashable `cust` image, use `./build.sh kernel` or its alias `./build.sh sysmod`. Both run the kernel build and then package sysmod.

During packaging, `kernel/build-kernel-img.py` builds and installs the device services and libraries.

- The [HiFi3 decoder](../glue/README.md#hifi3-audio-decoding) uses the shared arm64 SDK. Native builds need `libgstreamer1.0-dev`, `libgstreamer-plugins-base1.0-dev`, `libavcodec-dev` and `libavutil-dev`. If reusing a kernel configuration from before the decoder was added, run `kernel/linux/scripts/config --file workspace/build/linux-mt6895/.config -e MTK_ADSP_DECODER` before building. Adjust the path for a custom `KERNEL_OUT`.
- The [cellular modem](MODEM.md) uses `src/mtk-ccci-userspace` and `src/modemmanager-mtk-soc`. Both use the `mt6895-xiaomi-rubens` branch. Native builds also need development packages for D-Bus, GUdev, Polkit and systemd. Cross builds use the shared arm64 sysroot by default or a Meson cross file supplied through `MODEM_CROSS_FILE`.
- [teed-mt6895](https://github.com/MT6895-Mainline/teed-mt6895) includes the daemon and four trusted applications. The [FPC1022 libfprint driver](https://github.com/MT6895-Mainline/libfprint/tree/fpc1022) includes a drop-in for Debian's fprintd. Both share the Debian arm64 sysroot with VA-API by default. Set `FPRINT_CROSS_FILE` to use a custom Meson cross file.
- The [camera runtime](CAMERA.md#build--deploy) includes libcamera and its matching PipeWire SPA plugin. Packaging builds the plugin against a temporary SDK from the same build. Use `./build.sh libcamera` or `./build.sh libspa-libcamera` to export standalone development artifacts.

Rootfs images are tagged with the build date (`YYYYMMDD`); there is no custom tag.

Common options and maintenance targets:

- `./build.sh all`: builds `initrd`, `boot`, `kernel`, `rootfs-gnome` and `rootfs-server` in order.
- `./build.sh rootfs-server --no-tmp`: skip `/tmp` and keep the assembled rootfs in `workspace/build/rootfs/` for inspection.
- `./build.sh clean`: remove intermediate build directories and the release artifacts in `build/` (keeps firmware, the base system, `workspace/build/linux-mt6895/`, logs, etc.).

The `sysmod` version number is derived automatically from the latest numeric version heading and the `Unreleased` entry in `CHANGELOG.md`; U-Boot reads the extlinux configuration from `cust` by default. More technical details in [boot flow](../boot/README.md) · [device services and reference image audit](../glue/README.md).

## Post-build verification

Run the following on the build host to verify the packaged artifacts:

```sh
kernel/verify-phase1.sh build/kernel-0.1+.img
scripts/verify-rootfs.sh
```
