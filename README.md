# rubens-distro

Linux distribution project for the Xiaomi Redmi K50 (`rubens`, MT6895): build the boot image, the system image and a Debian 13 (Trixie) arm64 root filesystem.

- After the first clone, initialize the submodules first: `git submodule update --init --recursive`

```text
boot/       U-Boot packing script
firmware/   device firmware
rootfs/     Debian 13 (GNOME / Orbital Server) root filesystem build and packing scripts
src/        Device components
kernel/     sysmod image packing, verification scripts and the kernel submodule
glue/       Device-coupled userspace layer (systemd units ...): packed into the cust partition
scripts/    Host-side helper scripts
docs/       Documentation
```

## Partitions and Image Formats

| Partition | Linux device node | Artifact |
| --- | --- | --- |
| `boot` | `/dev/disk/by-partlabel/boot_a` or `/dev/disk/by-partlabel/boot_b` | `build/boot.img` (U-Boot) |
| `cust` | `/dev/disk/by-partlabel/cust` | `build/kernel-<version>.img` |
| `userdata` | `/dev/disk/by-partlabel/userdata` | `build/debian-trixie-rubens-<flavor>-<YYYYMMDD>.simg` |

### Why Choose `cust`

`cust` (`/dev/disk/by-partlabel/cust`) originally held regional customizations in MIUI/HyperOS. It has no calibration, baseband, or device IDs.
Unlike `super` (which uses dynamic partitions and is hard to mount), `cust` is a plain partition of about 2 GiB. It easily fits the kernel, initrd, modules, and device glue.
Keeping system files here lets you update without wiping `userdata`, and you can flash it via fastboot, U-Boot, or Linux.

### Required Stock Partitions

At runtime the system depends on the following stock partitions **read-only** (their original data must be kept):

| Stock partition                   | Purpose                                                                                                |
| -------------------------------- | ------------------------------------------------------------------------------------------------------ |
| `super` (`vendor_a` / `vendor_b`) | Mounted read-only by `rubens-vendor-firmware.service`; provides stock firmware for Wi-Fi / Bluetooth / connectivity subsystem, GPU, haptics, amplifier, etc. ([firmware notes](firmware/README.md)) |
| `vcp_a` / `vcp_b`                | Read read-only by `rubens-vendor-firmware.service`; provides the VCP video codec firmware                |
| `nvdata` (`/dev/disk/by-partlabel/nvdata`)           | Mounted read-only by initrd; provides factory Wi-Fi calibration and the Bluetooth MAC address             |

> [!WARNING]
> Flashing `userdata` erases all data on that partition. Also back up the factory calibration/baseband partitions beforehand, just in case (`persist`, `nvram`, `nvdata`, `modem`, `expdb`).

<a id="flashing"></a>

## 刷机指南

> [!NOTE]
> 以下命令适用于已解锁的 Redmi K50。

提供 **GNOME**（默认通过 GDM 自动登录桌面，也内置 Orbital）和 **Server**（开机直接进入 Orbital）两种 rootfs。

\*：Orbital 是一个轻量的[服务器面板](https://github.com/AthBe1337/Orbital)，为无桌面环境的系统提供基本的管理功能。

### 通过 fastboot 刷入 `boot`、`userdata` 与 `cust`

进入**fastboot**，确认机型为 `rubens`，`fastboot flash boot` 会写入当前活动 boot 槽位：

```sh
fastboot flash boot boot.img
fastboot flash userdata debian-trixie-rubens-server-<YYYYMMDD>.simg
fastboot flash cust kernel-0.1+.img
fastboot reboot
```

### Extra Content

- 运行 `sudo rubens-uboot-fastboot`，重启后进入 U-Boot fastboot
- `sudo reboot bootloader` 则进入原厂 fastboot。
- USB 以太网使用 CDC NCM，手机端 `172.16.42.1`，主机端 `172.16.42.2`。
- 默认用户名 `rubens`，密码 `1234`。
- if you want to enable KVM, refer to [ENABLE_KVM.md](docs/ENABLE_KVM.md)

## 系统更新（Update）

设备驱动、固件与耦合服务均打包在 `cust` 分区中，日常升级内核或设备服务无需重刷根文件系统，直接在手机的 Linux 系统中执行：

```sh
# 在线检查并下载最新 GitHub Release（加 -p 通过 https://gh-proxy.com/ 代理下载）
sudo rubens-kernel-update.py
# sudo rubens-kernel-update.py -p

# 使用本地镜像或归档离线升级（支持 .img 与 .tar.xz）
sudo rubens-kernel-update.py -f kernel-<version>.tar.xz
```

更新器会校验并暂存镜像，在系统关机时完成写入。

## Status


| Components | Status | Note |
| --- | --- | --- |
| CPU | Working | |
| GPU | Working | |
| NPU | Partial | [APUSYS on Rubens](docs/NPU.md) · Dual-core MDLA inference verified, MVPU discovery only |
| UFS | Working | |
| Display | Working | |
| Backlight | Working | |
| USB/USB-C | Working | PD 9V/3A |
| Thermal | Working | |
| Touchscreen | Working | |
| Buttons | Working | |
| Battery | Working | with threshold control |
| Flash LED | Working | |
| Speaker | Working | |
| Earpiece | Working | |
| Headphone | Working | |
| Haptics | Working | |
| Microphone | Working | |
| Bluetooth | Working | |
| Wi-Fi | Working | |
| Modem | Untested | No `/dev/wwan*` or `/dev/ccci*` |
| GPS/GNSS | Untested | `conninfra` `GPS=[0]`, no `/dev/gnss*` |
| IR TX | Working | |
| Camera | Working | |
| TEE  | Working | Microtrust ISEE |
| KVM  | Working | refer to [ENABLE_KVM.md](docs/ENABLE_KVM.md) |
| Fingerprint | Working | |
| SIM tray | Working | |
| Video codec | Working |  V4L2 and VCP |
| Sleep | Broken | |

### Sensors

| Sensor | Status |
| --- | --- |
| Accelerometer | Working |
| Gyroscope | Working |
| Magnetometer | Working |
| Compass | Working |
| Ambient light | Working |
| Step counter | Working |
| Proximity | No IIO channel |

## Switching Between Orbital and GNOME

On the GNOME image, use `systemctl set-default` to choose between the Orbital dashboard and GNOME at boot. The Server image includes only Orbital.

```sh
sudo systemctl set-default rubens-server.target   # Boot straight into Orbital
sudo systemctl set-default graphical.target       # Restore booting into the GNOME desktop
```

## In-House Services and Tools

At boot, systemd-tmpfiles links the [device commands](glue/tmpfiles.d/rubens-commands.conf) from `/mnt/sysmod/glue/scripts/` and `/mnt/sysmod/glue/tools/` into `/usr/local/bin`. Updating `cust` is enough to add new commands.

Choose one of the alternatives separated by `|`.

```text
sudo rubens-test                         # Read-only hardware and service checks in parallel
rubens-test --list                       # List available sections
sudo rubens-test npu                     # Check APUSYS and vendor libraries without waking the NPU
sudo rubens-test camera video            # Run only camera and video checks
rubens-charge status                     # Show the current charge thresholds
sudo rubens-charge enable|disable        # Toggle the charge limit (default stop 80%, resume 75%)
sudo rubens-wifi-auto on|off|status      # Wi-Fi reconnect watchdog (every 5 minutes)
sudo rubens-wifi-add SSID [PASSWORD]     # Connect and save the Wi-Fi configuration
sudo rubens-zram start|stop|status       # Control zram swap for the current boot
sudo rubens-screen on|off|toggle|status  # Control the L11A backlight
sudo safe-reboot                         # Sync and reboot through systemd to apply any staged update
```

## Building

Refer to [docs/BUILDING.md](docs/BUILDING.md).

## Reference

Thanks to the following projects and materials:

- vendor Android kernel (MT6895, LineageOS 23.0): <https://github.com/ProjectRubens/android_kernel_xiaomi_mt6895>
- device tree for Redmi K50 (rubens): <https://github.com/Redmi-K50/device_xiaomi_rubens> , based on <https://github.com/wbs306/device_xiaomi_xaga>
- kernel upstream for MT6895: <https://github.com/MT6895-Mainline/linux> (branch `mt6895-xiaomi-rubens-rolling`)
- MT6895 initramfs (early boot / `nvdata` reference): <https://github.com/MT6895-Mainline/initramfs>

### Other upstream dependencies

- U-Boot: <https://github.com/MT6895-Mainline/u-boot> (branch `rubens/bringup`)
- VA-API driver for MTK VCP: <https://github.com/MT6895-Mainline/vaapi-mtk-vcp> (branch `rubens`, based on [libva](https://github.com/intel/libva))
- TEE daemon (`teed-mt6895`): <https://github.com/MT6895-Mainline/teed-mt6895>
- libfprint (FPC1022 driver): <https://github.com/MT6895-Mainline/libfprint> (branch `fpc1022`)
- libcamera (Rubens ISP 7.1 pipeline): <https://github.com/MT6895-Mainline/libcamera>
- PipeWire SPA libcamera plugin: [PipeWire 1.4.2](https://deb.debian.org/debian/pool/main/p/pipewire/pipewire_1.4.2.orig.tar.bz2) (with Rubens patches in `src/libspa-libcamera/`)
- Orbital (server panel): <https://github.com/AthBe1337/Orbital> (packaged fork: <https://github.com/57UU/Orbital>, branch `sirius/auto-screen-off`)
- base system: Debian 13 (Trixie) arm64
