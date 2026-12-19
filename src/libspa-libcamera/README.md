# PipeWire libcamera SPA plugin

This directory builds PipeWire's `libspa-libcamera.so` for the Rubens image. It links the PipeWire 1.4.2 plugin to libcamera 0.7. Only the integration files and patches live here. The camera hardware pipeline lives in the [libcamera submodule](../libcamera/src/libcamera/pipeline/rubens/), and the [Rubens service configuration](../rubens-camera/glue/) selects both libraries at runtime.

## Build

Run `./build.sh libspa-libcamera` from the distro root. The first run prepares the Rubens libcamera SDK when it is missing. To use an existing SDK, set `LIBCAMERA_SDK` to a directory containing `include/libcamera`, `lib/libcamera.so` and `lib/libcamera-base.so`. After changing the libcamera API, refresh the local SDK with `./build.sh libcamera`.

When packaging sysmod, the camera build always uses its own temporary libcamera SDK. The `LIBCAMERA_SDK` override only applies to standalone plugin builds.

The script downloads the Debian [PipeWire 1.4.2 source archive](https://deb.debian.org/debian/pool/main/p/pipewire/pipewire_1.4.2.orig.tar.bz2) from the configured mirror. It caches the SPA headers, plugin sources and license under `workspace/build/libspa-libcamera/`. For offline builds, point `PIPEWIRE_SRC` at an extracted PipeWire 1.4.2 tree. Each build patches a temporary copy and leaves the original sources intact.

| Artifact | Path |
| --- | --- |
| Plugin and upstream license | `build/libspa-libcamera/` |
| Installed plugin | `/mnt/sysmod/glue/spa-0.2/libcamera/libspa-libcamera.so` |
| Linked camera libraries | `/mnt/sysmod/glue/libcamera/lib/` |

## Patches

- [libcamera 0.7 API](patches/0001-libcamera-0.7.patch) handles the model string view and the span returned by `planes()`.
- [DMA-BUF lifetime](patches/0002-dmabuf-lifetime.patch) lets the frame allocator close borrowed descriptors once when cameras are switched.

When updating the plugin, match the PipeWire server in the root filesystem, review both patches, and run the [camera switching test](../../docs/CAMERA.md#test-on-the-phone).
