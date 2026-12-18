#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
work=$SCRATCH/libcamera
out=$OUT_DIR/libcamera
mkdir -p "$work"
meson setup --reconfigure "$@" "$work/build" src/libcamera \
    --prefix=/mnt/sysmod/glue/libcamera --libdir=lib --sysconfdir=/etc \
    --buildtype=release --wrap-mode=nofallback -Dstrip=true -Dwerror=false \
    -Dpipelines=rubens -Dipas=[] -Dudev=enabled -Dcam=enabled \
    -Dcam-output-kms=disabled -Dcam-output-sdl2=disabled -Dcam-jpeg=disabled \
    -Dqcam=disabled -Dgstreamer=disabled -Dv4l2=disabled -Dpycamera=disabled \
    -Ddocumentation=disabled -Dlc-compliance=disabled -Dapps-output-dng=disabled \
    -Dlibdw=disabled -Dlibunwind=disabled -Dtracing=disabled
meson compile -C "$work/build" -j "${JOBS:-12}" cam
dest=$(mktemp -d "$work/install.XXXXXXXX")
trap 'rm -r -- "$dest"' EXIT
meson install --no-rebuild -C "$work/build" --destdir "$dest" --tags runtime,bin,devel
tree=$dest/mnt/sysmod/glue/libcamera
mkdir -p "$out/lib" "$out/bin"
install -m755 "$tree/bin/cam" "$out/bin/"
cp -a "$tree"/lib/libcamera{,-base}.so.0.7* "$out/lib/"
# Keep the development files available to independent consumers of this ABI.
mkdir -p "$work/sdk"
cp -a "$tree"/{include,lib} "$work/sdk/"
