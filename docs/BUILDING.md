# Building Rubens

Use a Linux host with LLVM, an AArch64 toolchain, CMake, Meson, Ninja and pkg-config.
Linux 7.4 builds also need Rust, `rust-src`, libclang and the `bindgen` executable for Android Binder and binderfs.
With libclang 22 or later, use `bindgen-cli` 0.72.1 or later.
Cross builds prepare the [arm64 sysroot](../scripts/ensure-vaapi-cc.py) automatically. Provide `qemu-aarch64-static` and a [libcamera cross file](CAMERA.md#build--deploy).

The sysmod and rootfs targets use GNU tar, gzip and GNU ar to build the [ModemManager compatibility package](../rootfs/build-modemmanager-deb.sh). The host can build it without a Debian chroot or `dpkg-deb`.

Native arm64 builds of the GNOME cellular audio helper need the ALSA and GLib development headers (`libasound2-dev`, `libglib2.0-dev` and `libgio-2.0-dev` on Debian 13). To test the C helper on the build host, run `python3 -B scripts/test-rubens-call-audio.py` with a C compiler, GIO development headers, Python GI bindings and `dbus-daemon` installed. The tests use private D-Bus services and simulated audio hardware.

For a full build, prepare a [Debian 13 arm64 base tree](ROOTFS.md#host-and-inputs) in `workspace/build/base/` or set `RUBENS_BASE` to its path. Run both commands from the repository root.

```sh
git submodule update --init --recursive
./build.sh all
```

## Individual targets

| Command | Output |
| --- | --- |
| `./build.sh initrd` | `workspace/build/initrd.cpio.gz` |
| `./build.sh boot` | `build/boot.img` |
| `./build.sh linux` | Kernel, device trees and modules in `workspace/build/linux-mt6895/` |
| `./build.sh kernel` or `./build.sh sysmod` | Flashable `cust` image in `build/kernel-<version>.img` and its `.tar.xz` archive |
| `./build.sh rootfs-gnome` | GNOME image in `build/debian-trixie-rubens-gnome-<YYYYMMDD>.simg` |
| `./build.sh rootfs-server` | Server image in `build/debian-trixie-rubens-server-<YYYYMMDD>.simg` |

On a fresh checkout, build `initrd` and `kernel` in order before either rootfs target. Rebuild `initrd` after changing `boot/bootargs`.
Each kernel build applies `kernel/linux/arch/arm64/configs/rubens.config` automatically.

Run `./build.sh --help` for all targets and options.
