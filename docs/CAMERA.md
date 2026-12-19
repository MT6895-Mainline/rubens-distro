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
| White balance (AWB / manual) | Working | Per-sensor `ISP_param.db` `ct2` baseline + EEPROM `rubens_awb` prior + residual metering |
| Multi-CT CCM & LSCI | Working | 5-slot CCM interpolation + 4-slot LSCI from Rubens `ISP_param.db` (`wb_lsci` cached) |
| Black level (OBC) | Working | Per-sensor `obcofst` from Rubens `ISP_param.db` (`0x31040` words 46–49) |
| Demosaic (DM) | Working | Per-sensor `dm` from Rubens `ISP_param.db` (`0x50400` / `0x18b90`) |
| BPC, GGM & G2C | Working | `bpcbpc` 3-tier gain-adaptive (ISO `<12x`/`≥12x`/`≥20x`); `bpcct`/`bpcpdc`/`g2c`/`ggm` byte-identical to Rubens DB |
| Autofocus (IMX582) | Working | Hybrid PDAF + CDAF; `PD01` 4×20 optical GainMap + `PD02` 8×8 DCC via `rubens_pdaf` |
| Flash LED (torch / strobe) | Working | `/sys/class/leds/white:flash` (`video` group writable) + `rubens-flash` |
| EEPROM sysfs exports | Working | Read-only `rubens_awb`, `rubens_focus`, `rubens_lsc` (1868 B), `rubens_pdaf` (1501 B) |
| Second-source IMX582 (`_2`) | Working | Verified byte-identical CCM/OBC/LSCI to `rubensimx582_mipi_raw` |
| Unit OTP LSC fitting | Working | 15×15×4 Q13 `rubens_lsc / lscotptbl` applied to 32 KB `LSCI` s20 poly tables |
| Remaining P2/TNC blocks | Missing | LTM, CNR, SNR, EE, color live in P2/IMGSYS/TNC (not in `CAM_RAW` preview CQ) |
| Full-res still / 4K / 60 fps | Missing | Preview scenarios only |
| Multi-camera concurrent / SAT | Missing | Single exclusive `/dev/mtk_ccd` session |
| Hardware AAO/AAHO 3A | Missing | Software centre-weighted metering on NV12 |
| HDR / MFNR / Night / EIS / OIS | Missing | Proprietary P2 / IMGSYS / APU path |
| Flash-AE/AWB auto linkage | Missing | Manual helper only |
| Snapshot tap-to-focus UI | Missing | Supported in libcamera (`AfWindows`), no UI in Snapshot 48 |

## Camera Profiles

| PipeWire camera | ID | Sensor | Readout | Preview (NV12) | Focus |
| --- | --- | --- | --- | --- | --- |
| Back Camera | `rubens:0` | IMX582 | 4000×3000 | 1604×1200 | Hybrid PDAF + CDAF |
| Front Camera | `rubens:1` | IMX596 | 2592×1952 | 1600×1200 | Fixed |
| Macro | `rubens:2` | GC02M1 | 1600×1200 | 1600×1200 | Fixed |
| Ultra Wide | `rubens:3` | S5K4H7 | 3264×2448 | 1604×1200 | Fixed |

Only one ISP session can run at a time. Close other camera clients before switching or running native `cam` tests.

## Build & Deploy

| Command | Result |
| --- | --- |
| `./build.sh libcamera` | ARM64 `libcamera.so.0.7.2`, `libcamera-base.so.0.7.2`, `cam` → `build/libcamera/` |
| `./build.sh libspa-libcamera` | PipeWire 1.4.2 SPA plugin → `build/libspa-libcamera/` |
| `./build.sh kernel-isp` | Full ISP image → `build/kernel-rubens-isp.img` (`.tar.xz`) |
| `OUT="$PWD/build/kernel-rubens-camsv.img" ./build.sh kernel` | Direct-RAW10 rollback image (CAMSV graph) |

Install on the phone (updates only `cust`):

```sh
sudo rubens-kernel-update.py -f kernel-rubens-isp.img
```

Set `LIBCAMERA_CROSS_FILE` for cross builds (auto-reuses `workspace/build/libcamera/clang-arm64.ini` if present) and `PIPEWIRE_SRC` to avoid downloading PipeWire 1.4.2. Build dependencies: Meson, Ninja, pkg-config, Python (`jinja2`, `pyyaml`, `ply`), `curl`, `tar`, `bzip2`, and target dev headers for `libevent`, `libudev`, `libyaml`, `openssl`.

## Tools

### Preview denoising

The build compiles the Rubens compute shaders with a host GLSL compiler such as the Android NDK's `glslc`. Set `GLSLC` to its executable path if needed. The process hosting libcamera reads `RUBENS_VULKAN_NR` on first use. Mode `1` adapts to analogue gain by default, `0` disables filtering, and `2` forces maximum strength.

One Vulkan dispatch processes both planes. Each workgroup handles a 32×32 luma tile and the corresponding 16×16 chroma samples. Stable tiles use five taps. Other tiles use 3×3 luma and 5×5 chroma bilateral filters. Every fourth row and column contributes to the tile's noise estimate and motion vote. Two motion votes can switch a fully stable tile back to bilateral filtering. Individual pixels still adjust how much history they use on every frame.

The CPU reuses the metering map to sample 96 luma means over 4×4 patches. When changes are widespread it searches for a global translation in four-pixel steps, then refines to whole pixels within a maximum displacement of 14 pixels per axis. A weak match uses zero displacement. The shader discards history on newly exposed borders. Crop changes and large exposure, gain or white-balance changes reset the entire frame.

The `rubens-denoise` test in libcamera test builds runs synthetic NV12 frames on the phone without opening a sensor. It exercises the filter switch, motion, history reset, recovery of fine texture after noise and padded buffers.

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
- **Tuning overrides**: `rubens_tuning.h` embeds per-sensor 5-slot CCM (`entry[0]` `ct0–ct4`, matched directly against per-sensor `(Rgain, Bgain)`), 4-slot 32 KB `LSCI`, golden `lscotptbl` (15×15×4 Q13), and `dm` extracted from `/vendor/bin/crossbuild/DataSet/SQLiteModule/db/tuning_DB/rubens_<sensor>/mt6895/ISP_param.db`. `rubens_composer.c` scales each 16×16×4 `LSCI` cell's 20-bit sign-magnitude polynomial coefficients once at init by the normalized `rubens_lsc / lscotptbl` ratio (`LSCI[ch] = OTP[3 - ch]`) and caches the active slot for `wb_lsci`. `controls.cpp` initializes `factory_` from each sensor's `ct2` `(Rgain, Bgain)`. `geometry.c` writes per-sensor `obcofst` (`-64.0` / GC02M1 `-64.25`) and 3-tier gain-adaptive `bpcbpc` into `0x31040`, and `dm` into `0x50400`. `bpcct`, `bpcpdc`, `g2c`, and `ggm` match Rubens DBs byte-for-byte.
- **Frame timing & PDAF**: Standard V4L2 exposure/gain writes at frame-start take effect at `N + 2`. IMX582 sends 992×1488 packed RAW10 PD on VC1 (SENINF pad 6); kernel queues CAMSV output address with the matching RAW CQ slot. `controls.cpp` loads `rubens_pdaf` `PD01` (4×20 L/R optical GainMap) to flatten corner vignetting in `phase.cpp` and bilinearly samples `PD02` (8×8 DCC, `÷ 64.0`) at the active `AfWindows` center, falling back to `(near - far) / 2` if absent.
- **EEPROM sysfs**: `rubens-calibration.h` reads sensor EEPROM once during `search_sensor()` while powered (read-only, 128 B chunks). `rubens_awb` and `rubens_lsc` (1868 B at `0x078C`) are exposed on all four sensors; `rubens_focus` and `rubens_pdaf` (1501 B at `0x16C1`) on IMX582 only.
- **Permissions**: `70-rubens-camera.rules` grants `video` group `0660` access to `mtk_mm` DMA heap, `mtk_ccd`, and `white:flash` LED controls. `/lib/firmware/remoteproc_scp` is a dummy marker required by remoteproc; `remoteproc_ccd` should return to `offline` after all clients stop.
- **Verification baseline**: Verified on Redmi K50, Debian 13, kernel 7.3.6 build #25 (`kernel-rubens-isp.img`): all 4 cameras 29.97–30.03 fps, 89/89 frame changes, `rubens_lsc`/`rubens_pdaf` exposed, `pdaf_center_slope=165.914 (8x8 DCC)` loaded, `white:flash` `root:video 0660`, `rubens-flash` tested. Bright grey-card colour checks, Snapshot file saving, audio sync, and long recordings remain unverified.
