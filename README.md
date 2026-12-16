# rubens-distro

Linux distribution project for the Xiaomi Redmi K50 (`rubens`, MT6895): build the boot image, the system image and a Debian 13 (Trixie) arm64 root filesystem.

- After the first clone, initialize the submodules first: `git submodule update --init --recursive`

```text
boot/       U-Boot packing script
firmware/   device firmware
rootfs/     Debian 13 (GNOME / Orbital Server) root filesystem build and packing scripts
src/        In-house sources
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

- 运行 `sudo /mnt/sysmod/glue/scripts/rubens-uboot-fastboot`，重启后进入 U-Boot fastboot
- `sudo reboot bootloader` 则进入原厂 fastboot。
- USB 以太网使用 CDC NCM，手机端 `172.16.42.1`，主机端 `172.16.42.2`。
- 默认用户名 `rubens`，密码 `1234`。
- if you want to enable KVM, refer to [ENABLE_KVM.md](docs/ENABLE_KVM.md)

## 系统更新（Update）

设备驱动、固件与耦合服务均打包在 `cust` 分区中，日常升级内核或设备服务无需重刷根文件系统，直接在手机的 Linux 系统中执行：

```sh
# 在线检查并下载最新 GitHub Release（加 -p 通过 https://gh-proxy.com/ 代理下载）
sudo /mnt/sysmod/glue/scripts/rubens-kernel-update.py
# sudo /mnt/sysmod/glue/scripts/rubens-kernel-update.py -p

# 使用本地镜像或归档离线升级（支持 .img 与 .tar.xz）
sudo /mnt/sysmod/glue/scripts/rubens-kernel-update.py -f kernel-<version>.tar.xz
```

更新器会校验并暂存镜像，在系统关机时完成写入。

## Status

> [!NOTE]
> Migration to mainline kernel is in progress.

| Components | Status | Note |
| --- | --- | --- |
| CPU | Working | |
| GPU | Working | |
| UFS | Working | |
| Display | Working | |
| Backlight | Working | |
| USB/USB-C | Working | PD 9V/3A |
| Thermal | Working | |
| Touchscreen | Working | |
| Buttons | Working | |
| Battery | Working | |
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
| Camera | Partial | `cam_cap` registers `/dev/video0..3` (IMX582/IMX596/S5K4H7/GC02M1); sensor power/MCLK/init pending |
| TEE  | Working | Microtrust ISEE |
| KVM  | Working | refer to [ENABLE_KVM.md](docs/ENABLE_KVM.md) |
| Fingerprint | Partial | Enrollment works on the FPC1542 L11 with Debian fprintd and [MT6895 libfprint](https://github.com/MT6895-Mainline/libfprint/tree/fpc1022). GNOME lock-screen authentication has encountered a busy reader after enrollment. |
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

The GNOME rootfs also ships the Orbital panel, so you can switch with the following commands:

Note that the Server flavor does not come with GNOME.

```sh
sudo systemctl isolate server.target       # Stop GDM, start Orbital
sudo systemctl isolate graphical.target    # Stop Orbital, start GDM
```

Change the default boot target (`server.target` is an alias of `rubens-server.target`):

```sh
sudo systemctl set-default rubens-server.target   # Boot straight into Orbital
sudo systemctl set-default graphical.target       # Restore booting into the GNOME desktop
```

## In-House Services and Tools

Device scripts are mounted with `sysmod` at `/mnt/sysmod/glue/scripts/`; systemd services and timers are assembled automatically by `rubens-glue-setup.service` during early boot:

```sh
sudo /mnt/sysmod/glue/scripts/rubens-test                  # Read-only hardware and service self-test (cust, firmware, backlight, ALSA, etc.)
sudo /mnt/sysmod/glue/scripts/rubens-wifi-auto on|off|status # Wi-Fi reconnect watchdog (timer checks every 5 minutes, on by default)
sudo /mnt/sysmod/glue/scripts/rubens-wifi-add SSID [PASSWORD] # Connect headlessly and save the Wi-Fi configuration
sudo /mnt/sysmod/glue/scripts/rubens-zram start|stop|status   # zram swap (lz4, 50% of RAM, enabled at boot by default)
sudo /mnt/sysmod/glue/scripts/rubens-screen on|off|toggle|status # Control the L11A panel backlight (/sys/class/backlight/l11a)
sudo /mnt/sysmod/glue/scripts/safe-reboot                  # Safe reboot through systemd after sync (makes sure a staged kernel update is applied)
```

## Building

Refer to [docs/BUILDING.md](docs/BUILDING.md).

## Reference

Thanks to the following projects and materials:

- vendor Android kernel (MT6895, LineageOS 23.0): <https://github.com/ProjectRubens/android_kernel_xiaomi_mt6895>
- device tree for Redmi K50 (rubens): <https://github.com/Redmi-K50/device_xiaomi_rubens> , based on <https://github.com/wbs306/device_xiaomi_xaga>
- kernel upstream for MT6895: <https://github.com/MT6895-Mainline/linux>

### Other upstream dependencies

- U-Boot: <https://github.com/MT6895-Mainline/u-boot> (branch `rubens/bringup`)
- Orbital (server panel): <https://github.com/AthBe1337/Orbital>
- base system: Debian 13 (Trixie) arm64
