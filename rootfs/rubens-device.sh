#!/usr/bin/env bash
# Build either offline rootfs flavor, or source the staging functions.
if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    set -euo pipefail
    if [[ $# != 1 || ( $1 != gnome && $1 != server ) ]]; then
        echo 'Usage: rubens-device.sh {gnome|server}' >&2
        exit 2
    fi
fi
DISTRO=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
RUBENS_USER=${RUBENS_USER:-rubens}
RUBENS_PASS=${RUBENS_PASS:-1234}
RUBENS_GROUPS=${RUBENS_GROUPS:-video,audio,render,input}
RUBENS_AUDIO_PKGS=${RUBENS_AUDIO_PKGS:-"alsa-utils alsa-ucm-conf libasound2t64 libglib2.0-0t64 rtkit gstreamer1.0-tools gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-pulseaudio"}
RUBENS_VULKAN_PKGS=${RUBENS_VULKAN_PKGS:-"mesa-vulkan-drivers vulkan-tools"}
RUBENS_MESA_BACKPORTS=${RUBENS_MESA_BACKPORTS:-1}
RUBENS_MESA_PKGS=${RUBENS_MESA_PKGS:-"libgbm1 mesa-libgallium libgl1-mesa-dri libegl-mesa0 libglx-mesa0 mesa-vulkan-drivers"}
RUBENS_MESA_SEL=
case $RUBENS_MESA_BACKPORTS in
    1) RUBENS_MESA_SEL=$RUBENS_MESA_PKGS ;;
    0) ;;
    *) echo "RUBENS_MESA_BACKPORTS must be 0 or 1" >&2; return 1 2>/dev/null || exit 1 ;;
esac
RUBENS_BASE_PKGS=${RUBENS_BASE_PKGS:-"sudo openssh-server network-manager libgudev-1.0-0 libpolkit-gobject-1-0 polkitd dnsmasq-base nano wpasupplicant bluez wireless-tools iw pipewire wireplumber pipewire-alsa pipewire-pulse vainfo ffmpeg $RUBENS_AUDIO_PKGS $RUBENS_VULKAN_PKGS $RUBENS_MESA_SEL systemd-timesyncd systemd-resolved util-linux-extra e2fsprogs f2fs-tools cpio python3 dmsetup udev kmod libpam-systemd dbus-user-session iproute2 ca-certificates gpsd gpsd-tools"}
RUBENS_BASE_UNITS=${RUBENS_BASE_UNITS:-"ssh systemd-networkd systemd-resolved bluetooth systemd-timesyncd NetworkManager"}
RUBENS_GNOME_PKGS="gnome-core gdm3 libglib2.0-bin fprintd libpam-fprintd fonts-noto-cjk gnome-calls chatty callaudiod feedbackd"
RUBENS_SERVER_PKGS="evtest rfkill kbd libdrm2 qt6-qpa-plugins qt6-svg-plugins qml6-module-qtqml qml6-module-qtqml-workerscript qml6-module-qtquick qml6-module-qtquick-templates qml6-module-qtquick-controls qml6-module-qtquick-layouts qml6-module-qtquick-shapes qml6-module-qtquick-window fonts-dejavu-core libegl1 libgles2 libgl1 libgl1-mesa-dri libegl-mesa0"
export RUBENS_GNOME_PKGS RUBENS_SERVER_PKGS
export RUBENS_USER RUBENS_PASS RUBENS_GROUPS RUBENS_AUDIO_PKGS RUBENS_VULKAN_PKGS
export RUBENS_MESA_BACKPORTS RUBENS_MESA_PKGS RUBENS_MESA_SEL RUBENS_BASE_PKGS RUBENS_BASE_UNITS

rubens_overlay() {
    tar -C "$DISTRO/rootfs/overlay" -cf - . | tar -C "$R" --no-same-owner --no-overwrite-dir -xf -
    "$DISTRO/rootfs/install-glue.sh" "$R"
}

rubens_netconf() {
    echo rubens > "$R/etc/hostname"
    cat > "$R/etc/hosts" <<'HOSTS'
127.0.0.1 localhost
127.0.1.1 rubens
::1 localhost ip6-localhost ip6-loopback
ff02::1 ip6-allnodes
ff02::2 ip6-allrouters
HOSTS
    # The pristine linuxcontainers base has an eth0-only container profile.
    rm -f -- "$R/etc/systemd/network/eth0.network"
}

rubens_apt_mirror() {
    local mirror=${RUBENS_MIRROR:-https://mirrors.tuna.tsinghua.edu.cn}
    local security=${RUBENS_SECURITY_MIRROR:-${mirror%/}/debian-security}
    local apt=$R/etc/apt
    mkdir -p "$apt"/{sources.list.d,preferences.d}
    rm -f -- "$apt"/sources.list.d/*.{sources,list}
    cat > "$apt/sources.list" <<SOURCES
deb ${mirror%/}/debian trixie main contrib non-free non-free-firmware
deb ${mirror%/}/debian trixie-updates main contrib non-free non-free-firmware
deb ${security%/} trixie-security main contrib non-free non-free-firmware
SOURCES
    local pref=$apt/preferences.d/rubens-mesa-backports
    rm -f -- "$pref"
    if [[ $RUBENS_MESA_BACKPORTS == 1 ]]; then
        echo "deb ${mirror%/}/debian trixie-backports main contrib non-free non-free-firmware" >> "$apt/sources.list"
        printf 'Package: %s\nPin: release n=trixie-backports\nPin-Priority: 990\n' "$RUBENS_MESA_PKGS" > "$pref"
    fi
}

rubens_prepare_tree() {
    local flavor=$1
    local base work mounts
    base=$(realpath -e "${RUBENS_BASE:-${SCRATCH:-$DISTRO/workspace/build}/base}")
    work=$(realpath -m "${RUBENS_WORK:-${SCRATCH:-$DISTRO/workspace/build}/rootfs}")
    R=$work/debian-trixie-$flavor
    [[ $base != / && $work != / && $R != "$base" && $base != "$R/"* && $work != "$base" && $work != "$base/"* && ! -L $R ]] ||
        { echo "Base and staging paths must be separate: $base, $R" >&2; return 1; }
    [[ -x $base/usr/bin/dpkg && -x $base/usr/lib/systemd/systemd && $(stat -c %u "$base") == 0 ]] &&
        grep -qx 'VERSION_CODENAME=trixie' "$base/etc/os-release" &&
        LC_ALL=C readelf -h "$base/usr/bin/dpkg" | grep -q 'Machine:.*AArch64' ||
        { echo "Expected a root-owned Debian trixie arm64 systemd base at $base" >&2; return 1; }
    [[ $RUBENS_USER =~ ^[a-z_][a-z0-9_-]*$ && $RUBENS_PASS != *$'\n'* ]] ||
        { echo 'Invalid username or multiline password' >&2; return 1; }
    mounts=$(findmnt -ln -o TARGET)
    if awk -v r="$R" '$0==r || index($0,r"/")==1 {found=1} END {exit !found}' <<< "$mounts"; then
        echo "Existing staging mount under $R" >&2; return 1
    fi
    mkdir -p "$work"
    rm -rf --one-file-system -- "$R"
    cp -a --reflink=auto -- "$base" "$R"
    rubens_netconf
    rubens_apt_mirror
}

rubens_chroot_end() {
    local failed=0 i
    for ((i=${#chroot_mounts[@]}-1; i>=0; i--)); do
        if mountpoint -q "${chroot_mounts[i]}"; then
            umount "${chroot_mounts[i]}" || failed=1
        fi
    done
    (( failed == 0 )) || return 1
    chroot_mounts=()
}

rubens_chroot_begin() {
    local node
    chroot_mounts=()
    trap rubens_chroot_end EXIT
    for node in proc sys dev run; do mkdir -p "$R/$node"; done
    mount -t proc -o nosuid,nodev,noexec proc "$R/proc"
    chroot_mounts+=("$R/proc")
    mount -t sysfs -o ro,nosuid,nodev,noexec sysfs "$R/sys"
    chroot_mounts+=("$R/sys")
    mount -t tmpfs -o mode=755,nosuid tmpfs "$R/dev"
    chroot_mounts+=("$R/dev")
    for node in null zero full random urandom tty; do
        touch "$R/dev/$node"
        mount --bind "/dev/$node" "$R/dev/$node"
        chroot_mounts+=("$R/dev/$node")
    done
    mkdir -p "$R/dev/pts" "$R/dev/shm"
    mount -t devpts -o newinstance,mode=0620,ptmxmode=0666,gid=5 devpts "$R/dev/pts"
    chroot_mounts+=("$R/dev/pts")
    ln -s pts/ptmx "$R/dev/ptmx"
    ln -s /proc/self/fd "$R/dev/fd"
    ln -s fd/0 "$R/dev/stdin"
    ln -s fd/1 "$R/dev/stdout"
    ln -s fd/2 "$R/dev/stderr"
    mount -t tmpfs -o mode=1777,nosuid,nodev tmpfs "$R/dev/shm"
    chroot_mounts+=("$R/dev/shm")
    mount -t tmpfs -o mode=755,nosuid,nodev tmpfs "$R/run"
    chroot_mounts+=("$R/run")
    if [[ $(uname -m) != aarch64 && $(uname -m) != arm64 && -x /usr/bin/qemu-aarch64-static ]]; then
        install -m755 /usr/bin/qemu-aarch64-static "$R/usr/bin/"
    fi
    rm -f -- "$R/etc/resolv.conf"
    cp -L /etc/resolv.conf "$R/etc/resolv.conf"
    # Keep apt postinsts from starting services on the builder.
    if [[ -e $R/usr/sbin/policy-rc.d || -L $R/usr/sbin/policy-rc.d ]]; then
        mv "$R/usr/sbin/policy-rc.d" "$R/run/original-policy-rc.d"
    fi
    printf '#!/bin/sh\nexit 101\n' > "$R/usr/sbin/policy-rc.d"
    chmod 755 "$R/usr/sbin/policy-rc.d"
}

rubens_install_ui() {
    local flavor=$1 pkg=$DISTRO/rootfs/orbital-pkg default
    case $flavor in
        server) default=rubens-server.target ;;
        gnome) default=graphical.target ;;
        *) return 2 ;;
    esac
    install -d "$R/opt/orbital" "$R/etc/systemd/system"
    install -m755 "$pkg"/{Orbital,run.sh} "$R/opt/orbital/"
    install -m644 "$pkg/LICENSE" "$R/opt/orbital/"
    install -m644 "$pkg"/{orbital.service,rubens-server.target} "$R/etc/systemd/system/"
    if [[ $flavor == gnome ]]; then
        install -Dm644 "$DISTRO/rootfs/powerkey-pkg/60-rubens-gnome.conf" "$R/etc/systemd/logind.conf.d/60-rubens-gnome.conf"
        install -Dm644 "$DISTRO/rootfs/powerkey-pkg/rubens-powerkey.service" "$R/etc/systemd/user/rubens-powerkey.service"
    fi
    systemctl --root="$R" enable orbital.service
    systemctl --root="$R" set-default "$default"
}

rubens_build() {
    umask 022
    local flavor=$1
    rubens_prepare_tree "$flavor"
    rubens_chroot_begin
    # Building in a private mount namespace also covers interruption between
    # a successful mount and its registration in the cleanup array.
    [[ $(chroot "$R" /usr/bin/dpkg --print-architecture) == arm64 ]] ||
        { echo 'Unable to execute arm64 dpkg; check host binfmt support' >&2; return 1; }
    # Both flavors use the ModemManager and mmcli shipped in sysmod.
    bash "$DISTRO/rootfs/build-modemmanager-deb.sh" "$R/run/rubens-modemmanager.deb"
    chroot "$R" /usr/bin/env -u TMPDIR HOME=/root LC_ALL=C PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
        DEBIAN_FRONTEND=noninteractive /bin/bash -s -- "$flavor" < "$DISTRO/rootfs/configure-system.sh"
    rm -f -- "$R/usr/sbin/policy-rc.d"
    if [[ -e $R/run/original-policy-rc.d || -L $R/run/original-policy-rc.d ]]; then
        mv "$R/run/original-policy-rc.d" "$R/usr/sbin/policy-rc.d"
    fi
    rubens_chroot_end
    trap - EXIT
    rubens_overlay
    rubens_install_ui "$flavor"
    rm -f -- "$R/usr/bin/qemu-aarch64-static" "$R/etc/resolv.conf" "$R/etc/.resolv.conf.systemd-resolved.bak"
    ln -s ../run/systemd/resolve/stub-resolv.conf "$R/etc/resolv.conf"
    rm -f -- "$R/etc/machine-id" "$R/var/lib/dbus/machine-id" "$R/etc/ssh"/ssh_host_* "$R/var/lib/systemd/random-seed"
    : > "$R/etc/machine-id"
    mkdir -p "$R/var/lib/dbus"
    ln -s /etc/machine-id "$R/var/lib/dbus/machine-id"
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    rubens_build "$@"
fi
