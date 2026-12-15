# Rubens device services

The initrd mounts cust read-only at `/mnt/sysmod` and binds its firmware and matching module tree into userdata. The rootfs hook installs the systemd generator and ALSA card links. The generator reads ABI 1 records from `/mnt/sysmod/glue/manifest`. Its early setup service links the packaged udev, kmod, networkd and tmpfiles config into `/run`, leaving system-wide overrides under `/etc` available. Scripts live in `/mnt/sysmod/glue/scripts`. The optional updater uses local images with `-f` and looks for future online releases under `MT6895-Mainline/rubens-distro`. It checks that the currently mounted store is the physical partition labelled `cust`.

Both Debian 13 builders install the common device packages and run `rootfs/install-glue.sh` after APT finishes. systemd-networkd matches the CDC NCM interface by `Type=gadget`, takes over the initrd USB address 172.16.42.1/16 and serves 172.16.42.2 to the attached host. Desktop audio uses alsa-ucm-conf, alsa-utils, PipeWire and WirePlumber. [Rootfs configuration](../docs/ROOTFS.md)

## Reference Debian image

The audit covered the complete `/etc`, `/usr/local`, `/root`, firmware and UCM2 trees, the vendor systemd system units, udev rules, modprobe and modules-load directories. Package file lists, conffile records and MD5 manifests were used to identify local additions and modified packaged files in the extracted directories. The local audit index is `workspace/build/reference/inventory.txt`.

| Snapshot component | Phase 1 disposition |
| --- | --- |
| `cam-camera.service` and `cam-four-nodes.service` | The two local system units run `/root/cam_boot.sh` and `/root/zz_boot_four_nodes.sh`. The second is wanted by the first. The scripts depend on a previous kernel, board overlays and diagnostic programs. |
| `/root` and camera restore archives | 632 shell/Python scripts and 37 .ko files, including ISP, CCD, regulator/clock and sensor experiments. 36 modules report `7.2.0-g0b8dd2e87b3d-dirty`, one reports Android 5.10.198. The Phase 1 kernel is `7.2.0-g80d38270aacd`. There was no installed `/usr/lib/modules` tree. |
| Local executables | Goodix scripts and old camera captures stay with the reference image. The old `k50-refocus` camera helper was removed. |
| Local configuration | Snapshot-specific items include `apt/apt.conf.d/99-k50`, `systemd/logind.conf.d/10-k50-power.conf`, GDM with autologin disabled, a Hotspot NM profile, and a root-by-label fstab. The four snapshot sleep target masks ship with the glue layer. The rootfs builders supply flavor-specific logind and GDM settings. The local udev and modprobe directories have no custom rules. The modules-load link points to an empty/comment-only `/etc/modules`. |
| Audio | The MediaTek UCM aliases use identical HiFi files. Both card filenames now resolve to one configuration. Speaker uses PCM 2 through DL2/I2S3/TFA9874, headphones PCM 0 and mic PCM 1. The K50-rootfs overlay also supplied a speaker/headphones example. |
| Backlight and charging | The native Rubens panel driver registers `/sys/class/backlight/l11a` with a maximum brightness of 4095. `bq28z610-0` exposes native `charge_control_start_threshold` / `charge_control_end_threshold` in kernel, toggling charging via `mtk-master-charger` (`F_CHG_EN` while keeping `F_BUCK_EN`). `90-rubens-charge-limit.rules` sets `ENV{CHARGE_LIMIT}="75,80"` for UPower on non-DMI ARM64. |
| Wi-Fi, Bluetooth and USB | Firmware is available before and after switch_root. The K50-rootfs BlueZ LE workaround waits for controller power with a bounded oneshot. The kernel reads six Bluetooth address bytes in little-endian order. USB keeps its initrd interface name. The early 01-rubens-usb.network rule selects the gadget by type; NetworkManager handles Wi-Fi. |
| zram and crash records | The zram control script and conditional service are supplied. The existing kernel disables CONFIG_ZRAM. The initrd preserves expdb for crash collection. The reference C init clears its first four bytes unconditionally; the Rubens header and collection workflow still require hardware validation. |

The sanitized image README's checksum differs from the accompanying list. Both binary image hashes match. The full filesystem audit also avoids carrying snapshot accounts, host keys and device identifiers into the build.

## MT6895 upstream and hardware prerequisites

- **Audio quirks.** Upstream has an xaga-specific headset microphone switch and UCM profile. The K50 profile uses the actual Rubens mixer names and routing from its snapshot. [MT6895 quirks](https://github.com/MT6895-Mainline/quirks)
- **VCP and VA-API.** `./build.sh sysmod` builds `src/vaapi-mtk-vcp` and packages the driver alongside the Rubens V4L2 codec modules. The build needs an arm64 Linux C toolchain targeting Debian trixie with glibc, Linux UAPI, libva and libdrm development headers. It uses `cc` on arm64 and `aarch64-linux-gnu-gcc` on other hosts. For a cross SDK, place its compiler wrapper at `$SCRATCH/vaapi-cc` or set `VAAPI_CC` to override the compiler command. At boot, `rubens-vendor-firmware` stages the matching stock VCP firmware and systemd-tmpfiles links the backend into Debian's DRI directory under both `mtk_vcp` and the render node's DRM name, `panthor`. Both rootfs flavors include `vainfo`. Run `vainfo --display drm --device /dev/dri/renderD128` to list the profiles. [Rubens VA-API driver](https://github.com/MT6895-Mainline/vaapi-mtk-vcp/tree/rubens)
- **Camera.** First identify the Rubens media graph and obtain matching drivers for its sensors. Build the selected libcamera pipeline with Meson/Ninja in the target rootfs and check enumeration with `cam -l`. Upstream targets xaga. [MT6895 libcamera](https://github.com/MT6895-Mainline/libcamera)
- **Fingerprint.** The tested Rubens uses FPC1542 L11 (HWID 0x1e22). The SPI transport, hardware-backed fingerprint HAL and Gatekeeper enrollment flow are available to GNOME via fprintd. [Rubens FPC integration](https://github.com/rubens-mt6895-mainline/k50-fingerprint)
- **TEE.** The Rubens kernel builds `drivers/tee/teei/isee.ko` with `CONFIG_MICROTRUST_TEE_SUPPORT=m`. The fingerprint service loads it before starting the stock `teei_daemon`.
- **Early boot.** Upstream initramfs provided the nvdata filenames, partition defaults and timing of firmware requests. The Rubens kernel's own provisioning helper documents its BT byte order. [MT6895 initramfs](https://github.com/MT6895-Mainline/initramfs)

## Rubens Bionic runtime

The sysmod builder includes the 32-bit and 64-bit Android 14 Bionic runtime and VNDK 31 support libraries from `bionic/rubens-android14.tar.xz`. This 3.8 MiB archive was prepared from Rubens OS2.0.10.0.ULNCNXM. It includes the platform notices and both APEX notices under `system/etc`. Device executables, trusted applications and vendor libraries are loaded from the handset's active slot.

```sh
./build.sh sysmod
```

To regenerate the runtime from the factory image, set `RUBENS_STOCK_SUPER` to its `images/super.img` and run `./build.sh bionic`. This uses simg2img, lpunpack, unzip, readelf and read-only EROFS/ext4 mounts. A sparse super image needs about 11 GiB of temporary space. The resulting `workspace/build/rubens-bionic.tar.xz` takes precedence on subsequent builds.

On the handset, inspect dependencies of a vendor executable or run its help path with a private vendor mount.

```sh
sudo /mnt/sysmod/glue/scripts/rubens-bionic list ccci_fsd
sudo /mnt/sysmod/glue/scripts/rubens-bionic run teei_daemon -h
```

The stock daemon prints usage and exits with status 1. Both commands run as UID 65534 in private mount and PID namespaces with three basic character devices. The ISEE transport and its current hardware-test status are described in the [Rubens ISEE notes](https://github.com/57UU/linux-rubens/blob/port/rubens-clean/drivers/tee/teei/README.md).
