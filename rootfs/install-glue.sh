#!/usr/bin/env bash
# Phase 2 hook. Install the stable rootfs entry points into an offline root.
set -euo pipefail
target=$(realpath -e "${1:?expected rootfs staging directory}")
[[ $target != / && -d $target/usr ]] || { echo 'Expected an offline rootfs with /usr' >&2; exit 1; }
link() {
    local src=$1 dest=$target/$2
    mkdir -p "$(dirname "$dest")"
    if [[ -L $dest && $(readlink "$dest") == "$src" ]]; then return; fi
    ln -sT "$src" "$dest"
}
store=/mnt/sysmod/glue
link "$store/scripts/rubens-kernel-glue" usr/lib/systemd/system-generators/rubens-kernel-glue
for path in MediaTek/mt6895_mt6368 conf.d/mt6895-mt6368; do
    link "$store/alsa/ucm2/$path" "usr/share/alsa/ucm2/$path"
done
# The daemon, client and authorization policy are updated together on cust.
# Leave distro-owned files in place when a desktop already provides them.
for path in usr/share/dbus-1/system.d/org.freedesktop.ModemManager1.conf \
            usr/share/polkit-1/actions/org.freedesktop.ModemManager1.policy; do
    if [[ ! -e $target/$path && ! -L $target/$path ]]; then
        link "$store/modem/${path##*/}" "$path"
    fi
done
