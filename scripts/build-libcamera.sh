#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
component=${1:-libcamera}
work=$SCRATCH/libcamera
out=$OUT_DIR/libcamera

# Both projects must use the same compiler and target sysroot.
cross=()
if [[ -n ${LIBCAMERA_CROSS_FILE:-} ]]; then
    cross=(--cross-file "$LIBCAMERA_CROSS_FILE")
elif [[ $(uname -m) != aarch64 ]]; then
    sdk=$work
    if [[ ! -f $sdk/clang-arm64.ini ]]; then
        sdk=$PWD/../sirius-distro/workspace/build/libcamera
    fi
    [[ -f $sdk/clang-arm64.ini ]] || { echo 'Set LIBCAMERA_CROSS_FILE to an arm64 Meson cross file.' >&2; exit 1; }
    cross=(--cross-file "$sdk/clang-arm64.ini")
    if [[ -x $sdk/venv/bin/meson ]]; then export PATH="$sdk/venv/bin:$PATH"; fi
fi

if [[ $component == libspa-libcamera && ( -n ${LIBCAMERA_SDK:-} || -f $work/sdk/lib/libcamera.so ) ]]; then
    exec bash src/libspa-libcamera/build.sh "${cross[@]}"
fi

build=$work/build
cam=enabled
target=cam
if [[ $component == sysmod ]]; then
    # Packaging only needs the runtime libraries and a temporary SDK for SPA.
    build=$work/sysmod
    cam=disabled
    target=libcamera
fi
mkdir -p "$work"
meson setup --reconfigure "${cross[@]}" "$build" src/libcamera \
    --prefix=/mnt/sysmod/glue/libcamera --libdir=lib --sysconfdir=/etc \
    --buildtype=release --wrap-mode=nofallback -Dstrip=true -Dwerror=false \
    -Dpipelines=rubens -Dipas=[] -Dudev=enabled -Dcam="$cam" \
    -Dcam-output-kms=disabled -Dcam-output-sdl2=disabled -Dcam-jpeg=disabled \
    -Dqcam=disabled -Dgstreamer=disabled -Dv4l2=disabled -Dpycamera=disabled \
    -Ddocumentation=disabled -Dlc-compliance=disabled -Dapps-output-dng=disabled \
    -Dlibdw=disabled -Dlibunwind=disabled -Dtracing=disabled
meson compile -C "$build" -j "${JOBS:-12}" "$target"
dest=$(mktemp -d "$work/install.XXXXXXXX")
trap 'rm -r -- "$dest"' EXIT
meson install --no-rebuild -C "$build" --destdir "$dest" --tags runtime,bin,devel
tree=$dest/mnt/sysmod/glue/libcamera
mkdir -p "$out/lib"
cp -a "$tree"/lib/libcamera{,-base}.so.0.7* "$out/lib/"
if [[ $component != sysmod ]]; then
    mkdir -p "$out/bin" "$work/sdk"
    install -m755 "$tree/bin/cam" "$out/bin/"
    cp -a "$tree"/{include,lib} "$work/sdk/"
fi
if [[ $component != libcamera ]]; then
    LIBCAMERA_SDK="$tree" bash src/libspa-libcamera/build.sh "${cross[@]}"
fi
