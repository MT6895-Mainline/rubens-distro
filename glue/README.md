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
- **Camera.** The Rubens kernel exposes all four sensors through the full ISP 7.1 graph. See [Camera capture](#camera-capture) for an NV12 streaming test.
- **Fingerprint.** The built-in FPC1022 TEE driver probes the FPC1542 L11 (HWID `0x1e22`) on SPI3 using the Rubens VFP supply. Debian's fprintd loads the [MT6895 libfprint driver](https://github.com/MT6895-Mainline/libfprint/tree/fpc1022) from `/mnt/sysmod/glue/libexec/fprint`. Its systemd drop-in grants access to `/dev/teei_fp` and `/dev/isee_tee0`. The new driver uses `/var/lib/fprint/fpc1022.db`. Templates from the earlier Android HAL are not migrated.
- **TEE.** The kernel includes Microtrust TEEI 400. At boot, `teed.service` runs [teed-mt6895](https://github.com/MT6895-Mainline/teed-mt6895) from `/mnt/sysmod/glue/libexec/teed`. The four trusted applications ship under `/mnt/sysmod/glue/share/thh/ta`. The kernel reads the sensor ID before teed loads the secure SPI driver.
- **Early boot.** Upstream initramfs provided the nvdata filenames, partition defaults and timing of firmware requests. The Rubens kernel's own provisioning helper documents its BT byte order. [MT6895 initramfs](https://github.com/MT6895-Mainline/initramfs)

## Hardware self-test

`sudo rubens-test` runs read-only sections in parallel with four workers and a 15 second limit per section. It prints each section as a block in selection order and exits with status 1 if any section fails or times out. Without a selection it runs all sections in alphabetical order.

```sh
rubens-test --list
sudo rubens-test
sudo rubens-test npu
sudo rubens-test camera video
sudo rubens-test -j 1 --timeout 30 power input
sudo rubens-test i2c power usb kernel
sudo rubens-test --full
sudo rubens-test --full i2c
sudo rubens-test --full wireless
```

The default `i2c` section checks 19 client names and driver bindings, including the five secondary MT6375 addresses. `power` reads battery capacity, voltage and temperature. `usb` checks Type-C roles and the cumulative RX/TX error counters on usb0. It expects device and sink roles for a configured gadget and reports skipped checks when disconnected. `kernel` checks the taint mask and scans the current boot's kernel journal for faults and DMA or I²C timeouts. It also flags Panthor queue and firmware timeouts, GPU faults and failed tiler heap extensions. Reaching a heap limit and falling back to incremental rendering is allowed.

Use `--full` with the peripherals idle. It runs sections serially with a 60 second default timeout per section. When running all sections it checks the kernel log last. The following extra checks run only when their section is selected.

- `i2c` uses i2c-dev on buses 1, 5 and 7 after checking the board and client bindings. It runs 21,500 combined reads and 800 reads with separate register selection, covering both sides of the 16-byte boundary. The only bytes written are register indexes. It checks receive buffers, FSA4480 and MT6375 identifiers, and BQ28Z610 readings. Avoid concurrent bus access, especially during separate transfers.
- `wireless` powers the SN110T on and off three times without scanning for tags. An already powered controller is left untouched and the check reports failure.

Add a POSIX shell file to [tools/checks](tools/checks). Its filename without `.sh` becomes the section name. Each section runs in a fresh shell with the helpers from [run.inc](tools/checks/run.inc). Use `check 'ALSA card' test -r /proc/asound/card0/id` or pass a shell function to `check`. A failed check allows the rest of its section to run. An empty section fails. Gate active diagnostics on `[ "$check_mode" = full ]`. Run `python3 scripts/verify-rubens-test.py` and `python3 scripts/verify-rubens-nfc.py` in the repository to exercise the checks without a phone.

The camera section requires the full ISP graph with a CCD link. It checks the four sensor subdevices, CAMSV, cached module calibrations, lens, RAW outputs, CCD, private libraries and desktop service configuration. The VCP and CCD checks look up remote processors by name. Offline is normal when idle.

The NPU section checks the APUSYS character device, code and data IOMMUs, system DMA heap, and mailbox and watchdog interrupts. It leaves `/dev/apusys` unopened so an idle NPU stays asleep. For active command, memory reclamation and convolution tests, see the [MT6895 APUSYS selftests](../kernel/linux/tools/testing/selftests/mtk-apusys/README.rst).

## NFC tag discovery

The NXP SN110T is wired to I2C3 at address `0x28`. Linux registers it through `nxp_nci_i2c`. Run `sudo rubens-test wireless` to check registration without enabling the RF field. The diagnostic tool ships in `cust` and can be run directly.

```sh
/mnt/sysmod/glue/tools/rubens-nfc status
sudo /mnt/sysmod/glue/tools/rubens-nfc scan --timeout 15
```

Hold a tag against the top of the phone's back. The scan reports the protocol and restores the previous power state on completion, timeout or Ctrl+C. The timeout defaults to 15 seconds and accepts 1–300 seconds. A timeout with no tag returns status 1. The tool does not read application data, print identifiers or write to the tag.

## Camera capture

The [Rubens ISP pipeline](../docs/CAMERA.md) supplies NV12 video through PipeWire. Run `sudo rubens-test camera` for a read-only check that leaves the sensors off.

For a streaming test, close camera clients and use the `cam` executable from `build/libcamera/bin/` on the phone. These commands list the cameras and capture 32 frames from the main sensor without saving images.

```sh
export LD_LIBRARY_PATH=/mnt/sysmod/glue/libcamera/lib
./cam -l
./cam -c rubens:0 -s role=viewfinder,pixelformat=NV12 --strict-formats --capture=32
```

## HiFi3 audio decoding

GStreamer automatically selects `mt6895adspdec` for 44.1 or 48 kHz stereo MPEG-1 Layer III and MPEG-4 AAC-LC (ADTS or raw access units from a container such as M4A). Other formats use their existing decoders. Applications that decode audio themselves, including the FFmpeg CLI, need their own integration.

The [plugin](../src/gst-mt6895-adsp/gstmt6895adsp.c) submits 16 frames at a time to [the kernel driver](../kernel/linux/drivers/misc/mediatek/mt6895-adsp.c) via `/dev/mt6895-adsp`. The bootloader supplies the firmware. HiFi3 core A decodes into shared memory and returns stereo S16LE samples through the driver. PipeWire retains the normal PCM mixing, volume and device routing. No ALSA compressed playback sink is required. The plugin replays preceding frames to restore decoder state across batches. Buffering can add about 0.4 seconds to live input.

If the device is unavailable or a batch fails, the plugin uses libavcodec. To bypass the plugin for one process set `GST_PLUGIN_FEATURE_RANK=mt6895adspdec:NONE`.

Run `sudo rubens-test audio` for a read-only device check. To check actual decoding, compare the counters before and after playing a supported file as the desktop user. Each counter records successful DSP batches.

```sh
cat /sys/class/misc/mt6895-adsp/device/batches
gst-launch-1.0 -q playbin3 uri="file://$(realpath sample.mp3)"
cat /sys/class/misc/mt6895-adsp/device/batches
```

The [audio regression test](../scripts/test-rubens-audio.py) generates stereo sweeps and compares sample counts and relative RMS error against FFmpeg. It needs Python 3, FFmpeg and GStreamer on the phone and never opens a speaker. From the repository root on a USB-connected host, run `ssh rubens@172.16.42.1 python3 - < scripts/test-rubens-audio.py`.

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
