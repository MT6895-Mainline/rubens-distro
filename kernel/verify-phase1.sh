#!/usr/bin/env bash
# Read-only artifact checks. Resize tools are exercised on disposable host files.
set -euo pipefail
cd "$(dirname "$0")/.."
image=$(realpath "${1:?usage: verify-phase1.sh build/kernel-VERSION.img}")
archive=${image%.img}.tar.xz
scratch=${SCRATCH:-$PWD/workspace/build}
out=${KERNEL_OUT:-$scratch/linux-mt6895}
initrd=${INITRD:-$scratch/initrd.cpio.gz}
work=$(mktemp -d "$scratch/verify.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
extcat() { debugfs -R "cat /$1" "$image" 2>/dev/null; }
version=$(basename "$image" .img)
[[ $(extcat boot/rubens-version) = "v${version#kernel-}" ]]
[[ $(blkid -p -s LABEL -o value "$image") = "${IMG_LABEL:-rubens_sysmod}" ]]
e2fsck -n -f "$image"
usb_network=network/01-rubens-usb.network
extcat "glue/$usb_network" | cmp - "glue/$usb_network"
attrs=$(debugfs -R "ea_list /boot/Image" "$image" 2>/dev/null)
[[ $attrs != *security.selinux* ]]
[[ $(tar -tf "$archive") = "${image##*/}" ]]
tar -xOf "$archive" | cmp - "$image"
for path in boot/Image boot/efi/BOOTAA64.EFI; do
    extcat "$path" | cmp - "$out/arch/arm64/boot/Image"
done
dtb=mt6895-xiaomi-rubens.dtb
extcat "boot/dtb/$dtb" | cmp - "$out/arch/arm64/boot/dts/mediatek/$dtb"
extcat boot/initrd.cpio.gz | cmp - "$initrd"
args=$(cat boot/bootargs)
[[ " $args " == *' g_serial.enable=0 '* ]]
[[ $(extcat boot/bootenv.txt) = "bootargs=$args" ]]
extcat boot/extlinux/extlinux.conf > "$work/extlinux.conf"
base=${BASE_BOOT_IMG:-boot/base/boot.img}
[[ -f $base ]] || { echo "Missing base boot image. Put it at boot/base/boot.img or set BASE_BOOT_IMG." >&2; exit 1; }
python3 - "$base" "$args" "$work/extlinux.conf" <<'PY'
from pathlib import Path
import re, struct, sys, zlib
base = Path(sys.argv[1]).read_bytes()
boot = Path('build/boot.img').read_bytes()
size, = struct.unpack_from('<I', base, 8)
assert boot[:4096] == base[:4096] and boot[4096+size:] == base[4096+size:]
stream = zlib.decompressobj(31)
uboot = stream.decompress(boot[4096:4096+size])
assert stream.eof and stream.unused_data.startswith(bytes.fromhex('d00dfeed'))
entries = uboot.split(b'\0')
assert b'bootdev=2:53' in entries
assert any(e.startswith(b'boot_efi=') and b'/boot/bootenv.txt' in e and b'env import -t' in e for e in entries)
assert sorted(e for e in entries if re.match(rb'bootmenu_[0-9]+=', e)) == [
    b'bootmenu_0=Boot Linux from cust=run boot_linux',
    b'bootmenu_1=Enter USB fastboot=run fastboot',
    b'bootmenu_2=Boot EFI from cust=run boot_efi',
    b'bootmenu_3=U-Boot console=true',
    b'bootmenu_4=Reset device=reset',
]
assert not any(e.startswith(b'boot_server=') for e in entries)

labels = {}
global_options = {}
section = global_options
for line in Path(sys.argv[3]).read_text().splitlines():
    if not line.strip() or line.lstrip().startswith('#'):
        continue
    key, value = line.split(None, 1)
    if key == 'label':
        assert value not in labels
        section = labels[value] = {}
    else:
        section[key] = value
assert global_options['default'] == 'rubens' and global_options['prompt'] == '1'
assert set(labels) == {'rubens'}
rubens = labels['rubens']
assert rubens['linux'] == '/boot/Image'
assert rubens['initrd'] == '/boot/initrd.cpio.gz'
assert rubens['fdt'] == '/boot/dtb/mt6895-xiaomi-rubens.dtb'
assert rubens['append'] == sys.argv[2]
PY

mkdir "$work/initrd" "$work/generator" "$work/run"
gzip -t "$initrd"
(cd "$work/initrd" && gzip -dc "$initrd" | cpio -id --quiet --no-absolute-filenames)
for path in init expand-part bin/busybox sbin/resize2fs sbin/resize.f2fs lib/ld-linux-aarch64.so.1; do
    test -x "$work/initrd/$path"
done
cmp "$work/initrd/etc/rubens-bootargs" boot/bootargs
check_firmware_link() {
    local name=$1 target=$2
    test "$(readlink "$work/initrd/lib/firmware/$name")" = "$target"
    if (( ${#target} > 59 )); then
        [[ $(extcat "lib/firmware/$name") == "$target" ]]
        return
    fi
    debugfs -R "stat /lib/firmware/$name" "$image" 2>/dev/null |
        grep -F "Fast link dest: \"$target\""
}
while read -r hash source name origin; do
    if [[ $source == vcp ]]; then
        check_firmware_link "$name" "/run/rubens-vcp.img"
        continue
    fi
    if [[ $source == vendor ]]; then
        check_firmware_link "$name" "/run/rubens-vendor/firmware/$origin"
        continue
    fi
    printf '%s  %s\n' "$hash" "$work/initrd/lib/firmware/$name" | sha256sum -c --status
    extcat "lib/firmware/$name" | sha256sum | grep -q "^$hash "
done < firmware/inventory.tsv
for name in WIFI WIFI_CUSTOM; do
    check_firmware_link "mediatek/mt6895/$name" "/mnt/rubens-nvdata/APCFG/APRDEB/$name"
done
check_firmware_link mediatek/mt6895/BT_Addr /run/rubens-nvdata/BT_Addr
check_firmware_link updates/mediatek/mt6895 /run/rubens-nvdata/fallback
grep -qx 'CONFIG_USB_CONFIGFS_NCM=y' "$out/.config"
grep -qx 'CONFIG_DRM_PANEL_L11A_38_0A_0A_DSC_CMD=y' "$out/.config"

# Exercise the generator and its /run links with the actual packaged manifest.
debugfs -R "rdump /glue $work" "$image" > /dev/null 2>"$work/debugfs.log"
RUBENS_GLUE_ROOT="$work/glue" "$work/glue/scripts/rubens-kernel-glue" "$work/generator"
test "$work/generator/multi-user.target.wants/teed.service" -ef "$work/glue/units/teed.service"
test "$work/generator/fprintd.service.d/60-rubens-fpc.conf" -ef "$work/glue/units/fprintd.service.d/60-rubens-fpc.conf"
test -s "$work/glue/libexec/fprint/libfprint-2.so.2"
grep -qx 'CONFIG_FPC1022_TEE=y' "$out/.config"
grep -Fxq 'kernel/drivers/input/fingerprint/fpc/fpc1022_tee.ko' "$out/modules.builtin"
test -x "$work/glue/libexec/teed"
for ta in src/teed-mt6895/ta/*.ta; do
    test -s "$work/glue/share/thh/ta/${ta##*/}"
done
RUBENS_GLUE_ROOT="$work/glue" RUBENS_GLUE_RUN_ROOT="$work/run" "$work/glue/scripts/rubens-glue-setup"
test "$work/run/systemd/$usb_network" -ef "$work/glue/$usb_network"
test ! -e "$work/glue/run/NetworkManager/system-connections/rubens-usb.nmconnection"
while read -r kind a b; do
    case $kind in
        unit) test "$work/generator/${a##*/}" -ef "$work/glue/$a" ;;
        wants) test "$work/generator/$a.wants/$b" -ef "$work/glue/units/$b" ;;
        run) test "$work/run/$a/${b##*/}" -ef "$work/glue/$b" ;;
    esac
done < "$work/glue/manifest"
mkdir -p "$work/rootfs/usr"
rootfs/install-glue.sh "$work/rootfs"
rootfs/install-glue.sh "$work/rootfs"
while IFS= read -r -d '' link; do
    target=$(readlink "$link")
    test -e "$work/glue/${target#/mnt/sysmod/glue/}"
done < <(find "$work/rootfs" -type l -print0)

# Execute the shipped arm64 programs; kernel/device behavior needs hardware.
runner=()
if [[ $(uname -m) != aarch64 ]]; then runner=(qemu-aarch64-static -L "$work/initrd"); fi
"${runner[@]}" "$work/glue/libexec/teed" --help 2>&1 | grep -F '/mnt/sysmod/glue/share/thh/ta'
mkdir -p "$work/stub" "$work/rootfs/etc/systemd/system"
printf '#!/bin/sh\nprintf "%%s\\n" "$@"\n' > "$work/stub/switch_root"
chmod 755 "$work/stub/switch_root"
init_args() {
    PATH="$work/stub:$PATH" "${runner[@]}" "$work/initrd/bin/busybox" sh -ec '
        . "$1"; cmdline=$2; start_rootfs_init "$3"
    ' sh "$work/initrd/init_functions.sh" "$1" "$work/rootfs"
}
normal=$(printf '%s\n' "$work/rootfs" /sbin/init)
test "$(init_args 'systemd.unit=rubens-server.target')" = "$normal"
touch "$work/rootfs/etc/systemd/system/rubens-server.target"
test "$(init_args "$args")" = "$normal"
test "$(init_args "$args systemd.unit=server.target")" = "$normal"
test "$(init_args "$args systemd.unit=rubens-server.target")" = "$normal"$'\n--unit=rubens-server.target'
mkdir "$work/udc"
"${runner[@]}" "$work/initrd/bin/busybox" sh -ec '
    . "$1"
    cd "$2"
    configure_ncm
    test "$(cat idVendor):$(cat idProduct)" = 0x1d6b:0x0104
    for attr in bDeviceClass bDeviceSubClass bDeviceProtocol; do
        test "$(cat "$attr")" = 0
    done
    test configs/c.1/ncm.usb0 -ef functions/ncm.usb0
    bind_usb_udc enable test-udc
    test ! -e enable
    test "$(cat UDC)" = test-udc
    for state in N 0 Y 1; do
        echo "$state" > enable
        : > UDC
        bind_usb_udc enable test-udc
        case "$state" in Y|1) state=0 ;; esac
        test "$(cat enable)" = "$state"
        test "$(cat UDC)" = test-udc
    done
    mkdir unreadable
    : > UDC
    if bind_usb_udc unreadable test-udc 2>/dev/null; then exit 1; fi
    test ! -s UDC
' sh "$work/initrd/init_functions.sh" "$work/udc"
"${runner[@]}" "$work/initrd/bin/busybox" sh -ec '
    . "$1"
    cmdline="sysmod_part=sdc83 rootfs_part=sdc86 sysmod_part=/dev/sdc80 root=/dev/sdc87"
    test "$(partition_spec sysmod_part cust sdc83)" = sdc80
    test "$(partition_spec rootfs_part userdata sdc86)" = sdc87
    test "$(partition_spec nvdata_part nvdata sdc13)" = PARTLABEL=nvdata
    cmdline="root=/dev/sdc86 rootfs_part=sdc86 sysmod_part=sdc83"
    root=$(partition_spec rootfs_part userdata sdc86)
    store=$(partition_spec sysmod_part cust sdc83)
    SYS_CLASS_BLOCK=$2/sys
    for disk in sdc sdb; do
        for part in 86:userdata 83:cust 13:nvdata; do
            node=$SYS_CLASS_BLOCK/$disk${part%:*}
            mkdir -p "$node"
            echo "${part%:*}" > "$node/partition"
            echo "PARTNAME=${part#*:}" > "$node/uevent"
        done
        test "$(partition_node "$root")" = /dev/${disk}86
        test "$(partition_node "$store")" = /dev/${disk}83
        root_partition_writable /dev/${disk}86
        if root_partition_writable /dev/${disk}13; then exit 1; fi
        mv "$SYS_CLASS_BLOCK" "$2/previous-$disk"
    done
    mv "$2/previous-sdb" "$SYS_CLASS_BLOCK"
    mv "$2/previous-sdc/sdc86" "$SYS_CLASS_BLOCK/"
    rc=0
    partition_node "$root" || rc=$?
    test "$rc" = 2
    if partition_node PARTLABEL=missing; then exit 1; fi
    cmdline="rootfs_part=/dev/disk/by-partlabel/userdata"
    test "$(partition_spec rootfs_part userdata sdc86)" = "$root"
    cmdline="rootfs_part=../nvdata"
    if partition_spec rootfs_part userdata sdc86; then exit 1; fi
' sh "$work/initrd/init_functions.sh" "$work/partitions"
# Exercise factory precedence, missing optional files, and binary-safe byte order
# with synthetic handset data and the actual arm64 initrd shell.
"${runner[@]}" "$work/initrd/bin/busybox" sh -ec '
    . "$1"
    root=$2/root runtime=$2/runtime
    stock=$root/mnt/rubens-nvdata/APCFG/APRDEB
    backup=$root/etc/rubens/nvdata
    mkdir -p "$stock" "$backup" "$runtime"
    printf stock > "$stock/WIFI"
    printf backup > "$backup/WIFI"
    printf custom > "$backup/WIFI_CUSTOM"
    printf "\000\001\177\200\376\377trailing" > "$stock/BT_Addr"
    printf "\377\376\200\177\001\000" > "$2/expected"
    write_bt_addr "$stock/BT_Addr" "$runtime/BT_Addr"
    cmp "$runtime/BT_Addr" "$2/expected"
    test "$(stat -c %a "$runtime/BT_Addr")" = 600
    printf short > "$2/short"
    if write_bt_addr "$2/short" "$runtime/invalid"; then exit 1; fi
    test ! -e "$runtime/invalid"
    nvdata_mounted=1
    nvdata_fallback "$root" "$runtime"
    test ! -L "$runtime/fallback/WIFI"
    test "$(readlink "$runtime/fallback/WIFI_CUSTOM")" = /etc/rubens/nvdata/WIFI_CUSTOM
    nvdata_mounted=0
    mkdir -p "$2/offline"
    nvdata_fallback "$root" "$2/offline"
    test "$(readlink "$2/offline/fallback/WIFI")" = /etc/rubens/nvdata/WIFI
    mkdir -p "$2/empty" "$2/no-backup"
    nvdata_fallback "$2/empty" "$2/no-backup"
    test ! -e "$2/no-backup/fallback"
' sh "$work/initrd/init_functions.sh" "$work/calibration"
for fs in ext4 f2fs; do
    file="$work/$fs.img"
    truncate -s 128M "$file"
    if [[ $fs = ext4 ]]; then
        mkfs.ext4 -q -F "$file"
        tool=resize2fs
    else
        mkfs.f2fs -q -f "$file"
        tool=resize.f2fs
    fi
    truncate -s 256M "$file"
    "${runner[@]}" "$work/initrd/sbin/$tool" "$file"
    if [[ $fs = ext4 ]]; then
        e2fsck -fn "$file"
    else
        fsck.f2fs --dry-run "$file"
    fi
done
echo 'Phase 1 artifact checks passed.'
