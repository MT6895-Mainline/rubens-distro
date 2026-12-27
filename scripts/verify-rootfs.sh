#!/usr/bin/env bash
# Exercise both flavors' shared staging and packing contracts without a chroot or block device.
set -euo pipefail
umask 022
cd "$(dirname "$0")/.."
source rootfs/rubens-device.sh
scratch=${SCRATCH:-$DISTRO/workspace/build}
mkdir -p "$scratch"
work=$(mktemp -d "$scratch/rootfs-check.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
analyze=0
if command -v systemd-analyze >/dev/null; then
    # The offline manager still needs Unix credential sockets. Some build
    # sandboxes block this syscall even for a graph with no services.
    if python3 - <<'PY_SOCKET'
import socket
with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
    except PermissionError:
        raise SystemExit(77)
PY_SOCKET
    then
        analyze=1
    elif [[ $? == 77 ]]; then
        echo 'Skipping local systemd-analyze verify: sandbox blocks SO_PASSCRED' >&2
    else
        exit 1
    fi
fi
# Capture the first real APT install request from the chroot script. The stub
# exits before the script can provision users or services on the build host.
mkdir "$work/apt-stub"
cat > "$work/apt-stub/apt-get" <<'APT'
#!/bin/sh
case "$1" in
    update) exit 0 ;;
    install) printf '%s\n' "$@" > "$PACKAGE_LIST"; exit 42 ;;
esac
exit 1
APT
chmod +x "$work/apt-stub/apt-get"
# Both images use this same package before sysmod is mounted.
deb=$work/rubens-modemmanager.deb
bash rootfs/build-modemmanager-deb.sh "$deb"
test "$(ar t "$deb")" = $'debian-binary\ncontrol.tar.gz\ndata.tar.gz'
test "$(ar p "$deb" debian-binary)" = 2.0
mkdir "$work/pkg"
ar p "$deb" control.tar.gz | tar -xzf - -C "$work/pkg"
ar p "$deb" data.tar.gz | tar -xzf - -C "$work/pkg"
grep -Fxq 'Provides: modemmanager' "$work/pkg/control"
grep -Fxq 'Conflicts: modemmanager' "$work/pkg/control"
rule=49-rubens-telephony.rules
test "$(readlink "$work/pkg/usr/share/polkit-1/rules.d/$rule")" = "/mnt/sysmod/glue/modem/$rule"
test -s "glue/modem/$rule"
test "$(stat -c %a "glue/modem/$rule")" = 644
test "$(readlink "$work/pkg/usr/bin/mmcli")" = /mnt/sysmod/glue/tools/mmcli
test -x glue/tools/mmcli
for flavor in server gnome; do
    if PATH="$work/apt-stub" PACKAGE_LIST="$work/packages-$flavor" /bin/bash rootfs/configure-system.sh "$flavor"; then
        exit 1
    else
        test $? -eq 42
    fi
    for package in $RUBENS_BASE_PKGS $RUBENS_SERVER_PKGS /run/rubens-modemmanager.deb; do
        grep -Fxq "$package" "$work/packages-$flavor"
    done
    if grep -Fxq modemmanager "$work/packages-$flavor"; then
        echo "Unexpected second ModemManager in $flavor" >&2
        exit 1
    fi
    R=$work/$flavor
    mkdir -p "$R"/{etc,usr/lib/systemd,usr/sbin}
    ln -s usr/sbin "$R/sbin"
    install -m755 /bin/true "$R/usr/lib/systemd/systemd"
    ln -s ../lib/systemd/systemd "$R/usr/sbin/init"
    rubens_overlay
    rubens_overlay
    rubens_netconf
    test ! -e "$R/etc/systemd/network/05-rubens-usb.network"
    (RUBENS_MESA_BACKPORTS=1; rubens_apt_mirror)
    test "$(cat "$R/etc/hostname")" = rubens
    grep -Fx "Pin: release n=trixie-backports" "$R/etc/apt/preferences.d/rubens-mesa-backports" >/dev/null
    (RUBENS_MESA_BACKPORTS=0; rubens_apt_mirror)
    test ! -e "$R/etc/apt/preferences.d/rubens-mesa-backports"
    while IFS= read -r -d '' link; do
        dest=$(readlink "$link")
        [[ $dest == /mnt/sysmod/glue/* ]] || continue
        rel=${dest#/mnt/sysmod/glue/}
        # stage_modem installs the generated policy files from the MM build.
        case $rel in
            modem/org.freedesktop.ModemManager1.conf)
                test -s "$DISTRO/src/modemmanager-mtk-soc/data/${rel#modem/}.polkit" ;;
            modem/org.freedesktop.ModemManager1.policy)
                test -s "$DISTRO/src/modemmanager-mtk-soc/data/${rel#modem/}.in.in" ;;
            *) test -e "$DISTRO/glue/$rel" ;;
        esac
    done < <(find "$R" -type l -print0)
    test "$(stat -c %a "$R/etc/fstab")" = 644
    test "$(stat -c %a "$R/etc/ssh/sshd_config.d/50-rubens.conf")" = 644
    vendor=$R/usr/lib/systemd/system
    units=$R/etc/systemd/system
    mkdir -p "$vendor"
    cp /usr/lib/systemd/system/{multi-user,graphical}.target "$vendor/"
    # Leaves of the offline unit graph; verify the actual staged Orbital units.
    for leaf in basic sysinit shutdown; do
        printf '[Unit]\nDescription=%s\nDefaultDependencies=no\n' "$leaf" > "$vendor/$leaf.target"
    done
    printf '[Service]\nExecStart=/usr/lib/systemd/systemd\n' > "$vendor/systemd-logind.service"
    if [[ $flavor == gnome ]]; then
        cp "$vendor/systemd-logind.service" "$vendor/gdm.service"
        ln -s /usr/lib/systemd/system/gdm.service "$units/display-manager.service"
    fi
    rubens_install_ui "$flavor"
    test -x "$R/opt/orbital/Orbital"
    cmp "$R/opt/orbital/Orbital" rootfs/orbital-pkg/Orbital
    cmp "$R/opt/orbital/run.sh" rootfs/orbital-pkg/run.sh
    test ! -L "$units/server.target"
    test ! -e "$units/server.target"
    test -L "$units/rubens-server.target.wants/orbital.service"
    test ! -L "$units/multi-user.target.wants/orbital.service"
    test ! -L "$units/graphical.target.wants/orbital.service"
    systemctl --root="$R" is-enabled --quiet orbital.service
    default=rubens-server.target
    if [[ $flavor == gnome ]]; then
        default=graphical.target
        for package in $RUBENS_GNOME_PKGS; do grep -Fxq "$package" "$work/packages-gnome"; done
        test -f "$R/etc/systemd/user/rubens-powerkey.service"
        test -f "$R/etc/systemd/logind.conf.d/60-rubens-gnome.conf"
    else
        if grep -Exq 'gnome-calls|chatty|callaudiod|feedbackd' "$work/packages-server"; then
            echo 'Unexpected desktop telephony package in server image' >&2
            exit 1
        fi
        test ! -e "$R/etc/systemd/user/rubens-powerkey.service"
        test ! -e "$R/etc/systemd/logind.conf.d/60-rubens-gnome.conf"
    fi
    test "$(systemctl --root="$R" get-default)" = "$default"
    grep -Fxq 'AllowIsolate=yes' "$units/rubens-server.target"
    for file in rubens-server.target orbital.service; do
        grep -Fxq 'Conflicts=graphical.target gdm.service display-manager.service' "$units/$file"
    done
    if (( analyze )); then
        systemd-analyze --root="$R" --man=no --generators=no verify rubens-server.target orbital.service graphical.target
    fi
    rootfs/pack-image.sh --check "$R"
done
grep -Fqx 'Type=gadget' glue/network/10-rubens-usb-gadget.link
grep -Fqx 'NamePolicy=keep' glue/network/10-rubens-usb-gadget.link
grep -Fqx 'MACAddressPolicy=none' glue/network/10-rubens-usb-gadget.link
python3 - <<'PY_NETWORK'
from configparser import ConfigParser
from ipaddress import IPv4Address, IPv4Interface
from pathlib import Path

rule = ConfigParser()
rule.read("glue/network/01-rubens-usb.network")
assert dict(rule["Match"]) == {"type": "gadget"}
net, dhcp = rule["Network"], rule["DHCPServer"]
addr = IPv4Interface(net["Address"])
assert not net.getboolean("DHCP") and net.getboolean("DHCPServer")
assert not net.getboolean("LinkLocalAddressing") and net.getboolean("ConfigureWithoutCarrier")
assert not dhcp.getboolean("EmitRouter") and not dhcp.getboolean("EmitDNS")
assert not dhcp.getboolean("PersistLeases")
start = addr.network.network_address + dhcp.getint("PoolOffset")
end = start + dhcp.getint("PoolSize") - 1
assert start == end == IPv4Address("172.16.42.2")
assert str(addr) == "172.16.42.1/16" and start in addr.network
initrd = Path("boot/initrd/initramfs/init_functions.sh").read_text().splitlines()
assert f"start {start}" in initrd and f"end {end}" in initrd
assert any(f"{addr.ip} netmask {addr.netmask} up" in line for line in initrd)
PY_NETWORK
grep -Fq 'rootfs_part=PARTLABEL=userdata' boot/bootargs
test -x rootfs/orbital-pkg/Orbital
LC_ALL=C readelf -h rootfs/orbital-pkg/Orbital | grep 'Machine:.*AArch64'
for node in rubens-power rubens-keypad rubens-touch; do
    grep -Fq "/dev/input/$node" rootfs/orbital-pkg/run.sh
    grep -Fq "input/$node" glue/udev/rules.d/70-rubens-input.rules
done
while read -r unit target; do
    [[ -n $unit && $unit != \#* ]] || continue
    [[ -f glue/units/$unit ]]
    covered=0
    while read -r action pattern; do
        if [[ $action == disable && $unit == $pattern ]]; then covered=1; break; fi
    done < "$R/etc/systemd/system-preset/50-rubens-glue.preset"
    [[ $covered == 1 ]] || { echo "Missing preset for $unit" >&2; exit 1; }
done < glue/units.enable
test -x rootfs/orbital-pkg/run.sh
mkdir "$work/launcher"
cp rootfs/orbital-pkg/run.sh "$work/launcher/"
printf '#!/bin/sh\necho "$QT_SCALE_FACTOR"\n' > "$work/launcher/Orbital"
chmod +x "$work/launcher/Orbital"
# Capture the lock requested by the launcher without using the build host's logind.
cat > "$work/launcher/systemd-inhibit" <<'INHIBIT'
#!/bin/sh
set -eu
test "$1" = --what=handle-power-key
test "$2" = --who=Orbital
test "$3" = '--why=Orbital manages screen power'
test "$4" = --mode=block
shift 4
exec "$@"
INHIBIT
chmod +x "$work/launcher/systemd-inhibit"
launcher_env=(XDG_RUNTIME_DIR="$work" QT_QPA_EGLFS_KMS_CONFIG="$work/kms.json"
    PATH="$work/launcher:$PATH"
    ORBITAL_TOUCH_INPUT_PATH=/dev/null ORBITAL_POWER_KEY_PATH=/dev/null ORBITAL_VOLUME_KEY_PATH=/dev/null)
test "$(env -u QT_SCALE_FACTOR "${launcher_env[@]}" "$work/launcher/run.sh")" = 3
test "$(env QT_SCALE_FACTOR=2.8 "${launcher_env[@]}" "$work/launcher/run.sh")" = 2.8
cc -O2 -Wall -Wextra -Werror src/rubens-powerkey/rubens-powerkey.c -o "$work/powerkey"

# Exercise libsparse and the host F2FS tools with a small fixture. Production
# uses a mounted copy to preserve file ownership, hardlinks, ACLs and capabilities.
raw=$work/check.f2fs
truncate -s 128M "$raw"
mkfs.f2fs -q -f -l rootfs "$raw"
sload.f2fs -P -f "$R" "$raw" > "$work/sload.log"
fsck.f2fs -f "$raw" > "$work/fsck.log"
img2simg "$raw" "$work/check.simg"
simg2img "$work/check.simg" "$work/roundtrip.f2fs"
cmp "$raw" "$work/roundtrip.f2fs"
test "$(blkid -p -s LABEL -o value "$raw")" = rootfs
test "$(blkid -p -s TYPE -o value "$raw")" = f2fs
echo 'Both flavor package selections, target defaults, launcher, input mappings and sparse F2FS round-trip passed.'
