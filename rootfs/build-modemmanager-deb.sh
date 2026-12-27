#!/usr/bin/env bash
# The sysmod build also runs on non-Debian hosts without dpkg-deb.
# This data-only package installs two symlinks into the Debian rootfs.
set -euo pipefail
umask 022
pkg=$(realpath "$(dirname "$0")/modemmanager-pkg")
out=$(realpath -m "${1:?expected output .deb path}")
work=$(mktemp -d "$(dirname "$out")/.rubens-deb.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
cd "$work"

# Debian binary package format 2.0. Keep links intact even on build hosts
# without a mounted sysmod and normalize owners and timestamps.
printf '2.0\n' > debian-binary
flags=(--format=gnu --sort=name --mtime=@0 --numeric-owner --owner=0 --group=0)
tar "${flags[@]}" -czf control.tar.gz -C "$pkg/DEBIAN" .
tar "${flags[@]}" -czf data.tar.gz -C "$pkg" ./usr
ar crD package.deb debian-binary control.tar.gz data.tar.gz
mv -fT package.deb "$out"
