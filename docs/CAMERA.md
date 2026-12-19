# Rubens Cameras (MT6895 ISP 7.1)

In-process CCD composer and libcamera pipeline (`src/libcamera/src/libcamera/pipeline/rubens/`) feeding MT6895 ISP 7.1 to output NV12 directly to PipeWire / WirePlumber (`/mnt/sysmod/glue/libcamera/lib` + `/mnt/sysmod/glue/spa-0.2/libcamera`).

## Status

| Feature | Status | Note |
| --- | --- | --- |
| Back (IMX582) preview | Working | 4000×3000 → 1604×1200 NV12, ~30 fps, rotate-90 |
| Front (IMX596) preview | Working | 2592×1952 → 1600×1200 NV12, ~30 fps, rotate-270 |
| Macro (GC02M1) preview | Working | 1600×1200 → 1600×1200 NV12, ~30 fps, rotate-90 |
| Ultra Wide (S5K4H7) preview | Working | 3264×2448 → 1604×1200 NV12, ~30 fps, rotate-90 |
| Vulkan preview denoising | GPU tested | Adaptive spatial and temporal filtering of NV12 after metering |
| Per-frame `ScalerCrop` | Working | Sensor-coordinate crop |
| Exposure (AE / manual) | Working | AE capped at 10/20/30 ms (30 fps); manual `ExposureTime` up to 100 ms (auto-stretches `VBLANK`) |
| White balance (AWB / lock) | Working | Per-sensor `ct2` baseline, EEPROM correction and per-frame NV12 feedback |
| Multi-CT CCM & LSCI | Working | 5-slot CCM interpolation + 4-slot LSCI from Rubens `ISP_param.db` (1% slot hysteresis) |
| Black level (OBC) | Working | Per-sensor `obcofst` from Rubens `ISP_param.db` (`0x31040` words 46–49) |
| Demosaic (DM) | Working | Per-sensor `dm` from Rubens `ISP_param.db` (`0x50400` / `0x18b90`) |
| BPC, GGM & G2C | Working | `bpcbpc` 3-tier gain-adaptive (ISO `<12x`/`≥12x`/`≥20x`); `bpcct`/`bpcpdc`/`g2c`/`ggm` byte-identical to Rubens DB |
| Autofocus (IMX582) | Working | Hybrid PDAF + CDAF; `PD01` 4×20 optical GainMap + `PD02` 8×8 DCC via `rubens_pdaf` |
| Flash LED (torch / strobe) | Working | `/sys/class/leds/white:flash` (`video` group writable) + `rubens-flash` |
| EEPROM sysfs exports | Working | Read-only `rubens_awb`, `rubens_focus`, `rubens_lsc` (1868 B), `rubens_pdaf` (1501 B) |
| Second-source IMX582 (`_2`) | Working | Verified byte-identical CCM/OBC/LSCI to `rubensimx582_mipi_raw` |
| Unit OTP LSC fitting | Working | 15×15×4 Q13 `rubens_lsc / lscotptbl` applied to 32 KB `LSCI` s20 poly tables |
| Remaining P2/TNC blocks | Missing | LTM, CNR, SNR, EE, color live in P2/IMGSYS/TNC (not in `CAM_RAW` preview CQ) |
| Full readout stills | IMX582 tested | 4000×3000 NV12 from the binned readout, with Vulkan or CPU burst fusion |
| 4K video / 60 fps | Missing | Preview sensor modes only |
| Multi-camera concurrent / SAT | Missing | Single exclusive `/dev/mtk_ccd` session |
| ISP metering | Opt-in, device tested | AAO for AE/AWB and IMX582 AFO for contrast AF. AAHO histograms are unused. |
| Vendor HDR / MFNR / Night / EIS / OIS | Missing | Proprietary P2 / IMGSYS / APU path |
| Flash-AE/AWB auto linkage | Missing | Manual helper only |
| Snapshot tap-to-focus UI | Missing | Supported in libcamera (`AfWindows`), no UI in Snapshot 48 |

## Camera Profiles

| PipeWire camera | ID | Sensor | Readout | Preview (NV12) | Focus |
| --- | --- | --- | --- | --- | --- |
| Back Camera | `rubens:0` | IMX582 | 4000×3000 | 1604×1200 | Hybrid PDAF + CDAF |
| Front Camera | `rubens:1` | IMX596 | 2592×1952 | 1600×1200 | Fixed |
| Macro | `rubens:2` | GC02M1 | 1600×1200 | 1600×1200 | Fixed |
| Ultra Wide | `rubens:3` | S5K4H7 | 3264×2448 | 1604×1200 | Fixed |
| Back Photo | `rubens:0/photo` | IMX582 (shared) | 4000×3000 | 4000×3000 | Hybrid PDAF + CDAF |

Only one ISP session can run at a time. Close other camera clients before switching or running native `cam` tests.

## Build & Deploy

| Command | Result |
| --- | --- |
| `./build.sh libcamera` | ARM64 `libcamera.so.0.7.2`, `libcamera-base.so.0.7.2`, `cam` → `build/libcamera/` |
| `./build.sh libspa-libcamera` | PipeWire 1.4.2 SPA plugin → `build/libspa-libcamera/` |
| `./build.sh linux` | Kernel, device trees and modules with the full ISP graph |
| `./build.sh kernel` or `./build.sh sysmod` | Flashable sysmod image with the camera runtime → `build/kernel-<version>.img` and `.tar.xz` |

Rubens uses the full ISP graph for both the device tree embedded in the kernel and the DTB installed in sysmod. The ARM64 `defconfig` is merged with `arch/arm64/configs/rubens.config`, which enables CAMSYS, CCD remoteproc and CCD RPMSG as modules.
The sysmod packager builds the libcamera runtime and links the SPA plugin against a temporary SDK from that build. It installs the libraries, plugin, CCD firmware marker and desktop service configuration. Meson keeps its incremental build under `$SCRATCH/libcamera/sysmod`. The standalone `cam` tool and persistent SDK are built separately by `./build.sh libcamera`.

Install the generated image on the phone with the sysmod updater. Replace the example filename with the version printed by the build.

```sh
sudo rubens-kernel-update.py -f kernel-0.1+.img
```

For cross builds, set `LIBCAMERA_CROSS_FILE` or provide `libcamera/clang-arm64.ini` under `SCRATCH` or the sibling Sirius workspace. Set `PIPEWIRE_SRC` to use a local PipeWire 1.4.2 source tree. The build uses Meson, Ninja, pkg-config, Python (`jinja2`, `pyyaml`, `ply`), `curl`, `tar` and `bzip2`. The target sysroot needs development headers for libudev, libyaml, OpenSSL and Vulkan (`libvulkan-dev` on Debian). Building `cam` also requires libevent. The Vulkan loader is opened at runtime.

## Tools

### Preview denoising

Preview uses Vulkan by default. The camera host reads `RUBENS_NR_BACKEND` when a stream starts. Set it to `off` to skip preview filtering or `vulkan` to request the default. Metering, autofocus and still capture remain active with filtering disabled. If Vulkan or DMA-BUF import is unavailable, the ISP preview passes through unfiltered.

For Snapshot and other PipeWire clients, close camera apps and run these commands as the desktop user. Restarting the services briefly interrupts audio and video.

```sh
systemctl --user set-environment RUBENS_NR_BACKEND=off
systemctl --user restart pipewire.service wireplumber.service
```

To restore the default, run `systemctl --user unset-environment RUBENS_NR_BACKEND` and restart both services. Check the startup log with `journalctl --user -u pipewire.service -b -g 'denoising|3DNR'`.

The build compiles the Rubens compute shaders with a host GLSL compiler such as the Android NDK's `glslc`. Set `GLSLC` to its executable path if needed. `RUBENS_VULKAN_NR=1` adapts filtering to analogue gain by default, `0` disables filtering, and `2` forces maximum strength.

One Vulkan dispatch processes both planes. Each workgroup handles a 32×32 luma tile and the corresponding 16×16 chroma samples. Stable tiles use five taps. Other tiles use 3×3 luma and 5×5 chroma bilateral filters. Every fourth row and column contributes to the tile's noise estimate and motion vote. Two consecutive frames with enough motion votes can switch a fully stable tile back to bilateral filtering. Individual pixels still adjust how much history they use on every frame.

The CPU reuses the metering map to sample 96 luma means over 4×4 patches. When changes are widespread it searches for a global translation in four-pixel steps, then refines to whole pixels within a maximum displacement of 14 pixels per axis. A weak match uses zero displacement. The shader discards history on newly exposed borders. Crop changes and large exposure, gain or white-balance changes reset the entire frame.

The `rubens-denoise` test in libcamera test builds runs synthetic NV12 frames on the phone without opening a sensor. It exercises the filter switch, motion, history reset, recovery of fine texture after noise and padded buffers.

#### K50 measurements on 2026-12-19

Vulkan preview filtering was measured in milliseconds at 30 fps using 1604×1200 synthetic NV12 input and 8× gain. Each row uses 120 samples after 24 warm-up frames.

| Input | Median / p95 (ms) |
| --- | --- |
| Static noisy field | 8.48 / 9.11 |
| Moving stripes over a quarter of the frame | 9.77 / 10.38 |
| Moving stripes across the frame | 9.52 / 10.34 |
| Panning texture | 9.51 / 10.21 |

### Burst photos

For native clients, pair a viewfinder with a still stream in either order. Request the still buffer only for a shutter press. The ISP produces one full readout, the CPU scales the preview and a worker fuses the latest NV12 frames. Requests complete in order, so continuous still requests can slow preview delivery. A single `StillCapture` role on a physical camera selects full readout size and uses the normal preview backend. Single-stream clients that need burst fusion can select `rubens:0/photo` directly.

Back Photo (`rubens:0/photo`) is visible by default. The regular Back Camera retains higher priority for preview. To hide Back Photo, set `LIBCAMERA_RUBENS_PHOTO_SOURCES=0` in the camera host before enumeration. For PipeWire, apply the setting to both PipeWire and WirePlumber and restart them. Back Photo uses the same worker, with four output buffers and no separate full-size capture pool. It shares the main sensor and exclusive ISP with the other cameras. Its frame rate depends on fusion time.

Each photo request holds references to the frames available at its own capture time. Overlapping bursts share storage. History defaults to four frames. Set `RUBENS_PHOTO_FRAMES` to a value from 2 to 12 to change it. The worker can use fewer frames during warm-up, after an exposure or crop change, or when it rejects motion blur. It applies local tone mapping and the balanced preview's saturation curve. The `rubens-photo` Meson test checks history reuse, reset, padding and fusion without a sensor.

By default, bursts at least 2400 pixels wide use Vulkan when two or more frames survive selection. Set `RUBENS_PHOTO_BACKEND=cpu` to force CPU fusion or `RUBENS_PHOTO_BACKEND=vulkan` to request GPU fusion at smaller sizes too. Preview backend selection is independent. The CPU selects the reference, rejects blurred frames and finds tile displacements. Vulkan merges overlapping tiles with luma-dependent weights shared with the corresponding chroma. The CPU reads the cached result for local tone mapping. A single frame or unavailable Vulkan uses the CPU. The photo ring holds CPU snapshots, so the GPU timing includes copying the input burst.

Run `RUBENS_TEST_VULKAN=8 ./test/rubens-photo` from a test build on the phone with its matching libcamera libraries. The test compares CPU and GPU output, checks row padding and fails if the requested GPU path fell back. With a synthetic four-frame 4000×3000 burst on Mali-G610 MC6 and kernel `7.3.6-gd26ec71dfd56-dirty` build #29, the maximum difference was one 8-bit code value. Times cover processing in the still worker and exclude sensor capture, queuing and image encoding.

| Backend | First full-size burst | Median of next 7 | Merge stage median of next 7 |
| --- | ---: | ---: | ---: |
| CPU | 754 ms | 736 ms | 391 ms |
| Vulkan | 533 ms | 392 ms | 102 ms |

With other camera clients stopped, these commands exercise the main photo source and both stream orders without saving images.

```sh
cam -c rubens:0/photo -s role=video --capture=10
cam -c rubens:0 -s role=viewfinder -s role=still --capture=6
cam -c rubens:0 -s role=still -s role=viewfinder --capture=6
```

### ISP metering

NV12 metering remains the default. Set `RUBENS_3A_STATS=isp` on the process hosting libcamera to try ISP statistics. The handler matches partial metadata buffers to the media request and applies the same crop, focus window and colour gains as that frame. It waits up to 5 ms for missing statistics after video completion, releasing the frame earlier if another video buffer arrives. Late statistics are discarded.

- AAO supplies a 128×96 grid for centre-weighted AE and near-neutral RGB sampling. Unusable AAO falls back to unfiltered NV12. Valid AAO with too little neutral coverage holds the current white balance.
- On IMX582, AFO supplies contrast within the focus window. PDAF still guides the lens. A scan that loses AFO restarts with image gradients to avoid comparing incompatible scores.

On Rubens kernel #30, metadata buffers can retain an earlier timestamp when the same slot is reused. The handler checks the media request slot, completion status and zero-based V4L2 sequence. The `rubens-stats` test covers the observed 12-slot timestamp pattern, stale sequences and AE shutter rounding to the two-line sensor step.

With the updated library, a 120-frame capture per camera delivered valid AAO on all 476 frames after the first frame of each stream, with zero statistics timeouts. The ultra-wide camera sometimes started with an invalid first frame of AAO. The IMX582 delivered 104 valid AFO measurements in 120 frames. The pre-white-balance RGB assumption and linear 18% exposure target still need a controlled grey-card test.

For a live test with `/dev/mtk_ccd`, close other camera clients. Check for `pending=0 AAO=1` and, on the main camera, `AFO=1` with a textured target. Check `neutral=1` with a lit grey card and compare against the default path at the same crop and light level.

```sh
RUBENS_3A_STATS=isp LIBCAMERA_LOG_LEVELS=Rubens:DEBUG \
    cam -c rubens:0 -s role=viewfinder,pixelformat=NV12 --strict-formats --capture=120
```

### White balance

Each frame reports the red and blue gains applied by the ISP in `ColourGains`. Set `AwbEnable` to false to hold the last queued pair. Re-enabling AWB resumes from the held gains even when the lock is shorter than the capture queue.

AWB measures near-neutral patches before denoising and estimates a target relative to that frame's gains. A large AE step or too little neutral coverage clears pending corrections. Each channel needs four consistent measurements to start moving. The update is limited to about 1% per frame, with a smaller threshold for stopping than for starting.

The colour matrix interpolates continuously with the red-to-blue gain ratio. The four discrete lens-shading tables use 1% hysteresis around each transition to avoid toggling when the ratio hovers near a boundary.

The `rubens-awb` Meson test (`-Dtest=true`) simulates scene changes, exposure ramps, low-confidence frames and queue depths of one, four and eight without a camera. On the phone, `scripts/test-rubens-controls.py` checks gain steps and a two-frame lock. Use `scripts/test-rubens-camera.py --neutral` with a lit grey card to check colour accuracy separately.

### Focus during live preview (`rubens-focus`)

Run as the desktop user while Back Camera is active in Snapshot:

```sh
/mnt/sysmod/glue/tools/rubens-focus --once         # Single scan and hold
/mnt/sysmod/glue/tools/rubens-focus --dioptres 2   # Manual focus (~50 cm)
/mnt/sysmod/glue/tools/rubens-focus --pause        # Pause continuous AF
/mnt/sysmod/glue/tools/rubens-focus --continuous   # Resume continuous AF
```

### Flash LED (`rubens-flash`)

Requires `video` group (granted by `70-rubens-camera.rules`):

```sh
/mnt/sysmod/glue/tools/rubens-flash --status
/mnt/sysmod/glue/tools/rubens-flash --torch on|off|<0..377>
/mnt/sysmod/glue/tools/rubens-flash --strobe [uA] [us]
```

### Verification

```sh
sudo rubens-test camera
python3 scripts/test-rubens-camera.py -n 60
python3 scripts/test-rubens-camera.py --neutral -n 180 0    # Grey-card WB check (U/V vs 128)
python3 scripts/test-rubens-camera.py --media -n 120        # Portrait JPEG + WebM/VP8
python3 scripts/test-rubens-camera.py --reopen 10 -n 12 0 1 2 3

LD_LIBRARY_PATH=/mnt/sysmod/glue/libcamera/lib \
  python3 scripts/test-rubens-controls.py --cam ./build/libcamera/bin/cam --timing
LD_LIBRARY_PATH=/mnt/sysmod/glue/libcamera/lib \
  python3 scripts/test-rubens-pdaf.py --cam ./build/libcamera/bin/cam -n 120
```

Native `cam` tests and PipeWire share an exclusive lock on `/dev/mtk_ccd`; run native tests before starting a desktop camera client (or after stopping PipeWire).

## Implementation Notes

- **Pipeline**: `rubens.cpp`, `rubens_composer.c`, `geometry.c`, `controls.cpp`, `phase.cpp`, `profiles.h`, `rubens_tuning.h`. Reuses `xaga/composer` CQ writer, descriptor tables, and `kXagaMetaBlob` baseline without modifying Xaga files.
- **Tuning overrides**: `rubens_tuning.h` embeds per-sensor 5-slot CCM (`entry[0]` `ct0–ct4`, matched directly against per-sensor `(Rgain, Bgain)`), 4-slot 32 KB `LSCI`, golden `lscotptbl` (15×15×4 Q13), and `dm` extracted from `/vendor/bin/crossbuild/DataSet/SQLiteModule/db/tuning_DB/rubens_<sensor>/mt6895/ISP_param.db`. `rubens_composer.c` scales each 16×16×4 `LSCI` cell's 20-bit sign-magnitude polynomial coefficients once at init by the normalized `rubens_lsc / lscotptbl` ratio (`LSCI[ch] = OTP[3 - ch]`) and places the selected table directly in the metadata buffer for each capture. `controls.cpp` initializes `factory_` from each sensor's `ct2` `(Rgain, Bgain)`. `geometry.c` writes per-sensor `obcofst` (`-64.0` / GC02M1 `-64.25`) and 3-tier gain-adaptive `bpcbpc` into `0x31040`, and `dm` into `0x50400`. `bpcct`, `bpcpdc`, `g2c`, and `ggm` match Rubens DBs byte-for-byte.
- **Frame timing & PDAF**: Standard V4L2 exposure/gain writes at frame-start take effect at `N + 2`. IMX582 sends 992×1488 packed RAW10 PD on VC1 (SENINF pad 6); kernel queues CAMSV output address with the matching RAW CQ slot. `controls.cpp` loads `rubens_pdaf` `PD01` (4×20 L/R optical GainMap) to flatten corner vignetting in `phase.cpp` and bilinearly samples `PD02` (8×8 DCC, `÷ 64.0`) at the active `AfWindows` center, falling back to `(near - far) / 2` if absent.
- **EEPROM sysfs**: `rubens-calibration.h` reads sensor EEPROM once during `search_sensor()` while powered (read-only, 128 B chunks). `rubens_awb` and `rubens_lsc` (1868 B at `0x078C`) are exposed on all four sensors; `rubens_focus` and `rubens_pdaf` (1501 B at `0x16C1`) on IMX582 only.
- **Permissions**: `70-rubens-camera.rules` grants `video` group `0660` access to `mtk_mm` DMA heap, `mtk_ccd`, and `white:flash` LED controls. `/lib/firmware/remoteproc_scp` is a dummy marker required by remoteproc; `remoteproc_ccd` should return to `offline` after all clients stop.
- **Verification baseline**: Verified on Redmi K50, Debian 13, kernel 7.3.6 build #25 with all 4 cameras at 29.97–30.03 fps, 89/89 frame changes, `rubens_lsc`/`rubens_pdaf` exposed, `pdaf_center_slope=165.914 (8x8 DCC)` loaded, `white:flash` `root:video 0660`, `rubens-flash` tested. Bright grey-card colour checks, Snapshot file saving, audio sync, and long recordings remain unverified.
