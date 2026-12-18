# Rubens cameras with ISP 7.1

The experimental `kernel-isp` target compiles the Rubens handler and CCD composer directly from `src/libcamera/src/libcamera/pipeline/rubens/`. Edit `rubens.cpp` and `rubens_composer.c` there. They started from the [MT6895 Xaga handler](https://github.com/MT6895-Mainline/libcamera/tree/master/src/libcamera/pipeline/xaga) and still share its command queue writer, scaler helpers and static tables. Meson applies no patches to libcamera. The [PipeWire SPA plugin](../src/libspa-libcamera/README.md) has its own build and compatibility patches.

The sensor feeds SENINF, CAM_RAW and YUVO. The in-process CCD composer supplies command queues and the ISP produces NV12. PipeWire and WirePlumber load libcamera from `/mnt/sysmod/glue/libcamera/lib` and the SPA plugin from `/mnt/sysmod/glue/spa-0.2/libcamera`. The standard kernel build keeps the direct CAMSV graph. Programs outside the two services still load the distribution libcamera by default.

## Build

Run from the root of this repository with the kernel and libcamera submodules present.

| Command | Result |
| --- | --- |
| `./build.sh libcamera` | Builds the ARM64 libraries and cam in `build/libcamera/` and stages headers and libraries in `workspace/build/libcamera/sdk/`. |
| `./build.sh libspa-libcamera` | Builds the PipeWire plugin in `build/libspa-libcamera/`, preparing the SDK if needed. |
| `./build.sh kernel-isp` | Builds both projects and packages `build/kernel-rubens-isp.img` and its tar archive. |

After copying the test image to the phone, use `sudo rubens-kernel-update.py -f kernel-rubens-isp.img`. Keep a working standard image for rollback. The updater replaces only the system image on `cust`. Reinstalling the standard image and rebooting restores [direct RAW capture](../glue/README.md#camera-capture).

For cross builds set `LIBCAMERA_CROSS_FILE` to a Meson ARM64 cross file with a Debian 13 sysroot. The builder can also reuse `workspace/build/libcamera/clang-arm64.ini` here or in a sibling `sirius-distro` tree. The target needs development files for libevent, libudev, libyaml and OpenSSL. The host needs Meson, Ninja, pkg-config, Python with Jinja2, PyYAML and PLY, patch, curl, tar and bzip2. Set `PIPEWIRE_SRC` to a PipeWire 1.4.2 source tree to avoid a download. The plugin is built for Debian 13's PipeWire 1.4.2 and libcamera 0.7.2 together. Mixing a 1.6 SPA binary with the older server crashed the isolated test session.

## Camera profiles

| PipeWire camera | Sensor | Scenario | Sensor output | NV12 preview |
| --- | --- | --- | --- | --- |
| Back Camera | IMX582 | 0 | 4000 × 3000 | 1604 × 1200 |
| Front Camera | IMX596 | 0 | 2592 × 1952 | 1600 × 1200 |
| Macro | GC02M1 | 0 | 1600 × 1200 | 1600 × 1200 |
| Ultra Wide | S5K4H7 | 0 | 3264 × 2448 | 1604 × 1200 |

Each ID (`rubens:0` through `rubens:3`) names a physical sensor. The ISP handles a single session. Close other camera clients before testing. In GNOME Camera, use the camera selector to change sensors.

All four cameras use the stock preview scenario. The ISP scales the complete binned Sony readouts to the existing NV12 sizes. No sensor-side zoom is applied. A client can request a smaller window with `ScalerCrop`. The slight aspect ratio difference between sensor and preview is handled by scaling each axis independently.

The handler validates Bayer phase, input size and the kernel RAW resource plan. IMX582 and IMX596 use one RAW bank with two pixels per tick. The Rubens composer derives the timing generator, statistics windows and YUV scaler geometry from those sizes. The flicker statistics grid needs an even horizontal block count. An odd count on IMX582 caused the first frame to time out during bring-up. GC02M1 and S5K4H7 retain the single-pixel programs.

CameraConfiguration reports the mounting orientation to PipeWire. GStreamer sees rotate-90 on the back cameras and rotate-270 on the front camera. Applications that ignore these tags receive landscape frames. All streams in one request share a monotonic timestamp taken at the RAW frame-start callback, with completion time as a fallback if an event is lost. The diagnostic below reports how often a sample of the luma plane changes.

## Exposure, colour and focus

The command queues and base colour processing come from Xaga. At sensor detection the Rubens driver reads the optical fields of each camera EEPROM. It exposes the valid fields as read-only `rubens_awb` and `rubens_focus` attributes under the sensor's sysfs device. This requires no application access to I²C or calibration partitions.

All four cameras use centre-weighted auto exposure with 10, 20 and 30 ms shutter steps for 50 Hz lighting and per-sensor gain limits. Manual `ExposureTime` is expressed in microseconds. `AnalogueGain` uses a factor of 1 for unity. Set `AeEnable` to true to resume metering.

With `AwbEnable` enabled the handler meters low-saturation regions of the preview, skipping clipped highlights and dark shadows. It uses the module calibration for initial red and blue gains and adjusts both in the same RAW command queue before the colour matrix. `ColourGains` metadata reports the quantised red and blue multipliers in this frame's command queue relative to green. Turning AWB off freezes the last setting. Allow a few seconds to settle after changing lighting. Ambient scene measurements do not establish absolute colour accuracy.

Only IMX582 has a focus actuator. The handler discovers its lens through the media graph, checks the calibrated limits against V4L2 and starts continuous hybrid AF by default. It uses phase to predict the lens position and verifies sharpness with the preview. With insufficient contrast it restores the previous position and reports failure. The other three modules have fixed optics. If the main camera lacks a valid calibration or lens device, the preview remains available without AF controls.

Native libcamera clients can use `AfMode` for manual, single or continuous focus, `AfTrigger` for a single scan, `AfPause` to pause or resume continuous focus and `LensPosition` for manual focus in dioptres. The first `AfWindows` rectangle takes effect in `AfMeteringWindows` mode. GNOME Snapshot uses automatic focus and has no tap-to-focus control in this build.

### Frame timing

The RAW subdevice issues a frame-start event per request. In all four preview modes, standard V4L2 exposure and gain writes made at the start of frame N take effect at N + 2. The handler uses this measured delay to program requests two frames ahead. Metadata follows accepted sensor writes, even when a request arrives too late to meet that deadline. The first two frames omit exposure and gain because the initial register contents are unknown. The sensor values are estimates based on write timing, without per-frame register readback.

The CCD worker gets a separate crop and pair of RAW colour gains for each media request. Focus mode and pause changes apply at the corresponding capture. A failed capture still consumes the requested mode changes, but its pixels never drive metering or lens motion. The lens position uses the last accepted actuator setting before the next step. A moving lens still needs time to settle.

The focus window is stored in sensor coordinates. Each request intersects it with the current crop and uses the centre half of the visible area if no usable window remains. Phase detection reads that area directly. Contrast detection subtracts the crop origin and scales the area into NV12 coordinates. Restoring the full field of view restores the original window.

On the K50, a manual exposure change requested for frame 20 originally changed metadata at frame 13 and the image at frame 14 or 15. With frame-start scheduling, all four modules changed metadata and measured luma at frames 20, 35, 50, 65, 80 and 95. The installed build also passed the single-frame crop test and both main-camera focus scans.

### Main-camera PDAF

IMX582 sends 992 × 1488 packed RAW10 on VC1 through SENINF pad 6. Each row interleaves the two aperture samples in adjacent columns. A native client requesting two additional raw streams receives two 496 × 1488 R16 planes with 10 significant bits. The desktop preview uses the phase channel internally.

The CAMSV output address is a shadow register. Setting it on every QBUF let later requests overwrite earlier ones before the next frame. The Rubens kernel now stages the address with the corresponding RAW command queue. The handler matches the phase planes by media-request slot, samples each payload to detect empty or stale buffers and reports a failed phase buffer instead of reusing old pixels. Deploy the paired kernel and handler together.

The autofocus loop correlates horizontal gradients inside the requested window. It uses the one-pixel offset of the IMX582 pairs and an approximate slope measured across the calibrated actuator range. Repeated estimates must agree before guiding the scan. Weak or ambiguous phase, or a local sharpness peak outside the search interval, triggers a wider contrast scan. The motor takes one bounded step per frame. The reported scan result and any deferred pause wait for the lens to settle.

### Adjust focus during preview

Open the main camera in Snapshot and leave the preview active. From a terminal in the same desktop session, run the [focus helper](../src/rubens-camera/glue/scripts/rubens-focus) as the ordinary user. It discovers the live PipeWire node, control IDs and calibrated limits. It sends commands through PipeWire without opening a second camera session.

| Command | Result |
| --- | --- |
| `/mnt/sysmod/glue/scripts/rubens-focus --once` | Scan once and hold the result. |
| `/mnt/sysmod/glue/scripts/rubens-focus --dioptres 2` | Set manual focus to approximately 50 cm. |
| `/mnt/sysmod/glue/scripts/rubens-focus --pause` | Pause continuous AF immediately. |
| `/mnt/sysmod/glue/scripts/rubens-focus --continuous` | Enable or resume continuous AF. |

The settings apply to the current stream. Each new stream starts in continuous mode.

## Test on the phone

Use `sudo rubens-test camera` for a read-only [hardware check](../glue/README.md#hardware-self-test). The three active tests below share an exclusive lock on the CCD state file. Run native tests first when testing both paths. PipeWire can retain an open CCD descriptor after its last stream stops.

With the GNOME session active, run the repository script as the ordinary desktop user on the phone. The test uses Python 3, pw-dump, gst-launch-1.0 and the GStreamer PipeWire plugin. It discards the pixels after measuring each frame.

```sh
wpctl status
python3 scripts/test-rubens-camera.py -n 60
python3 scripts/test-rubens-camera.py -n 120 0
python3 scripts/test-rubens-camera.py --media -n 120
python3 scripts/test-rubens-camera.py --reopen 10 -n 12 0 1 2 3
journalctl --user -b -u pipewire -u wireplumber
```

For a white balance check, fill the central half of the preview with an evenly lit neutral grey card. Run `python3 scripts/test-rubens-camera.py --neutral -n 180 0` for the main camera or replace the last argument with `1` for the front. The reported U and V deviations are relative to 128. Both should approach zero on a neutral target. Negative U indicates a yellow bias. Coloured objects and mixed lighting can skew the result.

The `--media` option also checks portrait JPEG and live WebM/VP8 encoding with GStreamer and decodes the results with ffprobe. It keeps the encoded data in memory. Run the control test with the ARM64 `build/libcamera/bin/cam` binary and its libevent dependencies available on the phone. Close other camera clients first. The test uses the private libcamera libraries from the ISP image and writes only temporary control scripts.

```sh
LD_LIBRARY_PATH=/mnt/sysmod/glue/libcamera/lib \
  python3 scripts/test-rubens-controls.py --cam ./build/libcamera/bin/cam --timing
LD_LIBRARY_PATH=/mnt/sysmod/glue/libcamera/lib \
  python3 scripts/test-rubens-pdaf.py --cam ./build/libcamera/bin/cam -n 120
```

Both native tests use `fuser` from psmisc to check for an existing CCD owner. For the control test, aim the main camera at a well-lit, textured subject. A failed focus scan fails the test. The optional `--timing` run needs steady illumination on both sides of the phone. It captures 112 additional frames per sensor and compares six requested exposure and gain transitions to the corresponding metadata and NV12 luma. It retains only the measurements.

The PDAF test checks the sequence, payload length, sample range and uniqueness of both phase planes in memory. Run it after boot before any desktop camera client has started the CCD service, as only one process can own the composer. On stream shutdown, `journalctl --user -b -u pipewire` shows `Rubens PDAF` counters. An image with little horizontal detail may produce few confident estimates even if every buffer is fresh.

### Session resources

The camera rule grants the video group access to the CCD transport and MediaTek multimedia DMA heap. The file `/lib/firmware/remoteproc_scp` is a marker required by the remoteproc loader. The CCD driver's load callback consumes no firmware bytes. The actual composer runs inside libcamera. After all clients stop, `remoteproc_ccd` should be offline.

The Rubens CCD transport accepts a single listener. The kernel queues references to the command and message DMA-BUFs, installs both descriptors when the listener receives CREATE and drops undelivered references during teardown. The composer closes both descriptors after mapping. Frame input and statistics buffers are borrowed from the media request. Direct statistics capture needs no extra copy pool. The master listener joins its worker before accepting another session.

The `--reopen` test waits for each stream to stop, then checks the same PipeWire process for remaining CCD DMA-BUFs and accumulating 8 MiB mappings. The mapping count is a proxy for default thread stacks on this image. Each camera retains a fixed buffer pool after its first configuration, so compare descriptor counts after every selected lens has been opened once.

On the K50 with kernel build 24, 10 rounds across all four cameras completed in one PipeWire process. Every close left zero CCD DMA-BUF descriptors. After the initial round the total descriptor count stayed at 343, and the count of 8 MiB mappings stayed at five. The previous build retained 18 extra descriptors and one additional mapping per open.

In a separate diagnostic build, two capture errors were injected at the requests that disabled and re-enabled automatic controls. The next good frames reported the correct AE, AWB and AF modes. The installed build contains no fault injection.

The SENINF fix shared with the standard kernel keeps V4L2 control storage owned by the control framework. It copies the volatile frame descriptor and CSI parameters under the handler lock. This prevents later readers of the 88-byte frame descriptor from writing through the address of a returned stack frame.

## Phase detection verification

Before the queue change, 120 IMX582 callbacks contained seven empty buffers and 21 repeats. With the same in-memory sampling test after the change, all 120 payloads were distinct. A 600-frame continuous run at 30.00 fps reported no empty or repeated payloads. An underexposure test rejected low-confidence phase estimates and regained focus when automatic exposure resumed.

On the installed build the independent R16 test matched 240 preview sequences to 480 nonempty, distinct aperture planes. Seven PipeWire streams alternated between the main camera and the other three modules. All four main-camera sessions used phase guidance, each reporting 100 fresh phase frames. The slope is a measured approximation on this handset. Accuracy across modules, moving targets and different light sources has not been characterized.

## Full-field verification

On a stationary Redmi K50, the old preview matched the central 57.6% of the new main view and the central 61.7% of the front view by width. The comparison used averaged luma samples from the two streams in memory. The correlations at the predicted crop were 0.992 and 0.968, compared with 0.717 and 0.669 when comparing both entire frames. All four edges contained image data.

In the same test, midtone samples with luma 110–164 and chroma distance below 32 changed as follows. These are scene statistics across different fields of view. They cannot replace a controlled grey-card measurement.

| Camera | Previous U, V offset | Full view with RAW white balance |
| --- | --- | --- |
| IMX582 | −13.3, +6.5 | −9.2, +7.1 |
| IMX596 | −7.2, +4.8 | +0.6, −1.0 |

The installed full-field build delivered 120 preview frames per camera at 30.00–30.05 fps through the desktop PipeWire service. All 476 adjacent sample comparisons changed. All four JPEG images and all four 120-frame WebM/VP8 streams decoded in memory. The control test also checked full sensor coordinates, autofocus, manual and automatic exposure and the behaviour of the colour gains with AWB disabled. The ISP and lens suspended after closing the streams. The earlier first-frame timeout did not recur and the kernel taint flag stayed at zero.

## Earlier checks on the cropped preview

The integrated image was tested on a Redmi K50 running Debian 13, kernel 7.3.6 build 23, GNOME Snapshot 48.0.1 and PipeWire 1.4.2. These results predate the full-field programs and RAW white balance.

- Eight control queries on each sensor completed without the previous SENINF fault. After a standalone client stopped on Ultra Wide, PipeWire switched to the main sensor. The handler now clears conflicting links even when a client's cached graph still marks them disabled.
- On the test module the two calibrated endpoints were DAC 361 at 10 m and DAC 653 at 10 cm. Manual focus, region selection, single AF, continuous AF and deferred pause/resume were exercised. The two scans converged at 4.64 and 4.24 dioptres on the same scene. The three fixed lenses reported no AF state. All four accepted manual exposure and returned to automatic operation.
- The PipeWire media test delivered 120 preview buffers per camera at 29.98–30.04 fps after warm-up. All 476 adjacent luma samples changed. Each JPEG and each 120-frame portrait WebM decoded successfully. A separate run decoded 300 frames per camera with automatic video rotation. A slower VP8 test configuration had yielded 297 of 300 frames once on Macro. The current test uses a queue and faster encoder settings.
- Thirteen consecutive opens across all four cameras delivered 975 frames at 29.87–30.04 fps. The sampled luma changed between every adjacent pair within each stream. The CCD returned to offline and the kernel taint flag remained zero. During a separate live PipeWire stream, manual commands of 1 and 8 dioptres changed the V4L2 focus readback to 388 and 594. Returning to automatic focus moved the lens back to 495.
- Snapshot showed the main camera upright. A later check identified a yellow cast on both Sony cameras. Physical orientation and colour of the other lenses still need visual checks. Codec tests used memory only. Snapshot file saving, audio synchronisation and long recordings remain unverified.

For a separate rollback artifact with the SENINF fix, run `OUT="$PWD/build/kernel-rubens-camsv.img" ./build.sh kernel`. The ISP and direct builds each select both the embedded and standalone DTB. Using the standalone DTB alone does not change the graph used by this kernel.
