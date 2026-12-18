#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Called by ./build.sh libspa-libcamera with the target Meson toolchain.
set -euo pipefail

project=$PWD/src/libspa-libcamera
work=$SCRATCH/libspa-libcamera
out=$OUT_DIR/libspa-libcamera
sdk=${LIBCAMERA_SDK:-$SCRATCH/libcamera/sdk}
version=1.4.2
pw=${PIPEWIRE_SRC:-$work/pipewire-$version}
mkdir -p "$work" "$out"
if [[ ! -f $sdk/include/libcamera/libcamera/camera.h || ! -f $sdk/lib/libcamera.so ]]; then
    echo "Missing libcamera SDK in $sdk. Run ./build.sh libcamera or set LIBCAMERA_SDK." >&2
    exit 1
fi

tmp=$(mktemp -d "$work/compile.XXXXXXXX")
trap 'rm -r -- "$tmp"' EXIT
if [[ -z ${PIPEWIRE_SRC:-} && ! -d $pw ]]; then
    mirror=${RUBENS_MIRROR%/}
    [[ $mirror == */debian ]] || mirror=$mirror/debian
    url="$mirror/pool/main/p/pipewire/pipewire_${version}.orig.tar.bz2"
    curl -fsSL --retry 2 "$url" -o "$tmp/pipewire.tar.bz2"
    tar -xjf "$tmp/pipewire.tar.bz2" -C "$tmp" \
        "pipewire-$version/spa/include" "pipewire-$version/spa/plugins/libcamera" \
        "pipewire-$version/COPYING" "pipewire-$version/meson.build"
    mv -T "$tmp/pipewire-$version" "$pw"
fi
if [[ ! -f $pw/spa/include/spa/support/plugin.h || ! -f $pw/spa/plugins/libcamera/libcamera.c ||
      ! -f $pw/COPYING ]] || ! grep -Fq "version : '$version'" "$pw/meson.build"; then
    echo "Expected PipeWire $version headers, plugin source and COPYING in $pw" >&2
    exit 1
fi

# Apply the patch series to a fresh copy, including for an offline PIPEWIRE_SRC.
mkdir -p "$tmp/spa/plugins"
cp -R "$pw/spa/plugins/libcamera" "$tmp/spa/plugins/"
for change in "$project"/patches/*.patch; do
    patch --batch --forward --fuzz=0 -d "$tmp" -p1 < "$change"
done
meson setup "$@" "$tmp/build" "$project" \
    --prefix=/mnt/sysmod --libdir=glue --buildtype=release -Dstrip=true \
    -Dplugin_src="$tmp/spa/plugins/libcamera" \
    -Dspa_include="$(realpath "$pw/spa/include")" -Dcamera_sdk="$(realpath "$sdk")"
meson compile -C "$tmp/build" -j "${JOBS:-12}"
# Meson removes the build-time SDK RUNPATH during installation.
meson install --no-rebuild -C "$tmp/build" --destdir "$tmp/install"
install -m755 "$tmp/install/mnt/sysmod/glue/spa-0.2/libcamera/libspa-libcamera.so" "$out/"
install -m644 "$pw/COPYING" "$out/"
