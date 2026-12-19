# Rubens device services

The initrd mounts cust read-only at `/mnt/sysmod` and binds its firmware and matching module tree into userdata. The rootfs hook installs the systemd generator and ALSA card links. The generator reads ABI 1 records from `/mnt/sysmod/glue/manifest`. Its early setup service links the packaged udev, kmod, networkd and tmpfiles config into `/run`, leaving system-wide overrides under `/etc` available. System scripts live in `/mnt/sysmod/glue/scripts` and standalone tools live in `/mnt/sysmod/glue/tools`. The optional updater uses local images with `-f` and looks for future online releases under `MT6895-Mainline/rubens-distro`. It checks that the currently mounted store is the physical partition labelled `cust`.

Both Debian 13 builders install the common device packages and run `rootfs/install-glue.sh` after APT finishes. systemd-networkd matches the CDC NCM interface by `Type=gadget`, takes over the initrd USB address 172.16.42.1/16 and serves 172.16.42.2 to the attached host. Desktop audio uses alsa-ucm-conf, alsa-utils, PipeWire and WirePlumber. [Rootfs configuration](../docs/ROOTFS.md)

To expose a command on the default user PATH, add its executable to `tools/` (or `scripts/` if it also backs a systemd service) and an `L` entry to [rubens-commands.conf](tmpfiles.d/rubens-commands.conf). At boot, systemd-tmpfiles creates the link under `/usr/local/bin` and preserves existing local overrides. Early boot services use absolute paths so they can run before these links exist.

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
- **Camera.** The Rubens kernel exposes all four sensors through the ISP7.1 CAMSV media graph. See [Camera capture](#camera-capture) for the tested RAW10 modes.
- **Fingerprint.** The built-in FPC1022 TEE driver probes the FPC1542 L11 (HWID `0x1e22`) on SPI3 using the Rubens VFP supply. Debian's fprintd loads the [MT6895 libfprint driver](https://github.com/MT6895-Mainline/libfprint/tree/fpc1022) from `/mnt/sysmod/glue/libexec/fprint`. Its systemd drop-in grants access to `/dev/teei_fp` and `/dev/isee_tee0`. The new driver uses `/var/lib/fprint/fpc1022.db`. Templates from the earlier Android HAL are not migrated.
- **TEE.** The kernel includes Microtrust TEEI 400. At boot, `teed.service` runs [teed-mt6895](https://github.com/MT6895-Mainline/teed-mt6895) from `/mnt/sysmod/glue/libexec/teed`. The four trusted applications ship under `/mnt/sysmod/glue/share/thh/ta`. The kernel reads the sensor ID before teed loads the secure SPI driver.
- **Early boot.** Upstream initramfs provided the nvdata filenames, partition defaults and timing of firmware requests. The Rubens kernel's own provisioning helper documents its BT byte order. [MT6895 initramfs](https://github.com/MT6895-Mainline/initramfs)

## Hardware self-test

`sudo rubens-test` runs read-only sections in parallel. It prints each section as a block in selection order and exits with status 1 if any section fails or times out. A full run uses alphabetical order, four workers and a 15 second limit per section.

```sh
rubens-test --list
sudo rubens-test
sudo rubens-test npu
sudo rubens-test camera video
sudo rubens-test -j 1 --timeout 30 power input
```

Add a POSIX shell file to [tools/checks](tools/checks). Its filename without `.sh` becomes the section name. Each section runs in a fresh shell with the helpers from [run.inc](tools/checks/run.inc). Use `check 'ALSA card' test -r /proc/asound/card0/id` or pass a shell function to `check`. A failed check allows the rest of its section to run. An empty section fails. Keep streaming, writes and other active diagnostics separate. Run `python3 scripts/verify-rubens-test.py` in the repository to exercise the dispatcher without a phone.

The camera section detects the graph from the running device tree. Both builds check the four sensor subdevices and CAMSV. On ISP builds it also checks the cached module calibrations, lens, RAW outputs, CCD, private libraries and desktop service configuration. The VCP and CCD checks look up remote processors by name. Offline is normal when idle.

The NPU section checks the APUSYS character device, code and data IOMMUs, system DMA heap, mailbox and watchdog interrupts, and the stock APU middleware and Neuron libraries. It leaves `/dev/apusys` unopened so an idle NPU stays asleep. For active command, memory reclamation and convolution tests, see the [MT6895 APUSYS selftests](../kernel/linux/tools/testing/selftests/mtk-apusys/README.rst).

## Camera capture

The following commands apply to the standard CAMSV kernel. The [Rubens hardware ISP build](../docs/CAMERA.md) uses CAM_RAW and provides NV12 video through PipeWire.

The camera modules load from sysmod at boot. `sudo rubens-test` checks for four sensor subdevices and a CAMSV capture node. The test leaves the cameras off.

For a capture test, use `cam` from Debian’s `libcamera-tools`. Run `cam -l` to find the camera number for each sensor. The order can change at boot. This example selects the main camera by its sensor name and streams 32 frames without saving images.

```sh
camera=$(cam -l | sed -n "s/^\([0-9][0-9]*\): 'sensor0'.*/\1/p")
cam -c "$camera" -s role=raw,width=4000,height=3000,pixelformat=SBGGR10_CSI2P --strict-formats --capture=32
```

| Sensor | Camera | Resolution | libcamera format | Bytes per line |
| --- | --- | --- | --- | --- |
| sensor0 | IMX582 main | 4000 × 3000 | SBGGR10_CSI2P | 5008 |
| sensor1 | IMX596 front | 2592 × 1952 | SRGGB10_CSI2P | 3248 |
| sensor2 | GC02M1 macro | 1600 × 1200 | SRGGB10_CSI2P | 2000 |
| sensor3 | S5K4H7 ultrawide | 3264 × 2448 | SGRBG10_CSI2P | 4080 |

These modes deliver packed Bayer data with a 16-byte aligned stride. Color processing, automatic exposure and autofocus still need validation.

## FFmpeg hardware decode

Both rootfs flavors install FFmpeg. Use `-hwaccel vaapi` to enable hardware decode and `-hwaccel_output_format vaapi` to keep decoded frames in hardware surfaces. The self-test uses `/dev/dri/renderD128` by default. Set `RUBENS_DRM_DEV` to select a different render node for the test.

```sh
ffmpeg -hwaccel vaapi -hwaccel_output_format vaapi -i video.mp4 -an -f null -
ffmpeg -hwaccel vaapi -hwaccel_output_format vaapi -i video.mp4 -an -vf 'hwmap=mode=read+direct,format=drm_prime' -f null -
ffmpeg -hwaccel vaapi -hwaccel_output_format vaapi -i video.mp4 -an -vf 'hwdownload,format=nv12' -f rawvideo frames.nv12
rubens-vcodec-test
```

The first two examples keep 8-bit H.264, HEVC and MPEG-2 in MM21 on Rubens. The second exports DMA-BUFs with the MediaTek tiling modifier. The third downloads linear pixels for CPU filters. VP9 uses NV12. HEVC Main10 uses P010 and requires `format=p010le` for downloads. Set `MTK_VCP_VA_CAPTURE=nv12` for clients that require linear capture.

On Rubens, V4L2 NV12 and NV12M capture use the MediaTek MML driver to convert MM21 while the VCP decodes the next frame. MML normally uses two MDPSYS1 pipes for coded widths of 1280 pixels or more. Smaller frames usually use one pipe. Direct MM21 export skips conversion. A download from an existing tiled VA surface still uses the CPU. For repeated linear downloads or a V4L2 encoder, request NV12 at decoder setup so the kernel can overlap conversion with decoding.

```sh
MTK_VCP_VA_CAPTURE=nv12 ffmpeg -hwaccel vaapi -i input.mp4 -an -pix_fmt nv12 -c:v h264_v4l2m2m -b:v 12M output.mp4
cat /sys/bus/platform/devices/1f800000.mml/mm21_frames
```

The counter increments once per frame after all selected pipes finish. By default MML requests immediate completion. Set `MTK_VCP_VA_OP_RATE` to an explicit target in frames per second to give the MML driver a frame deadline through the V4L2 decode operation rate control. Unavailable hardware, unsuitable buffer layouts and conversion failures fall back to software. Set `mtk_vcp_vdec.mml_detile=0` to disable the hardware conversion for comparisons.

## TEE storage and diagnostics

The service uses `/var/lib/rubens-isee/vendor/thh` for Linux state and maps persist requests to `/var/lib/rubens-isee/persist`. Its private device namespace exposes only the TEE configuration and VFS devices in addition to systemd's standard pseudo-devices. Raw storage and UFS RPMB are unavailable. Operations requiring hardware RPMB remain unverified.

```sh
systemctl status teed.service
journalctl -b -u teed.service
```

## Rubens Bionic runtime

The sysmod builder includes the 32-bit and 64-bit Android 14 Bionic runtime and VNDK 31 support libraries from `bionic/rubens-android14.tar.xz`. This 3.8 MiB archive was prepared from Rubens OS2.0.10.0.ULNCNXM. It includes the platform notices and both APEX notices under `system/etc`. Device executables, trusted applications and vendor libraries are loaded from the handset's active slot.

```sh
./build.sh sysmod
```

To regenerate the runtime from the factory image, set `RUBENS_STOCK_SUPER` to its `images/super.img` and run `./build.sh bionic`. This uses simg2img, lpunpack, unzip, readelf and read-only EROFS/ext4 mounts. A sparse super image needs about 11 GiB of temporary space. The resulting `workspace/build/rubens-bionic.tar.xz` takes precedence on subsequent builds.

On the handset, inspect dependencies of a vendor executable or run its help path with a private vendor mount.

```sh
sudo rubens-bionic list ccci_fsd
sudo rubens-bionic run teei_daemon -h
```
