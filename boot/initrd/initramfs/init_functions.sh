#!/bin/sh
start_rootfs_init() {
    # setup_arch() replaces /chosen; systemd cannot see the original extlinux
    # argument in /proc/cmdline. Forward the one-shot choice to PID 1.
    set -f
    unit=
    for arg in $cmdline; do
        case "$arg" in systemd.unit=*) unit=${arg#systemd.unit=} ;; esac
    done
    set -- "$1" /sbin/init
    case "$unit" in
        rubens-server.target)
            if [ -f "$1/etc/systemd/system/rubens-server.target" ]; then
                set -- "$@" --unit=rubens-server.target
            else
                echo 'rubens: userdata lacks rubens-server.target; using its default' >&2
            fi ;;
    esac
    exec switch_root "$@"
}

# Resolve labels from kernel uevents: devtmpfs is up but udev is not.
# Old U-Boot environments used the normal-boot sdc numbers for these four roles.
partition_spec() (
    set -f
    value=PARTLABEL=$2
    for arg in $cmdline; do
        case "$arg" in
            "$1="*) value=${arg#*=} ;;
            root=/dev/*|root=PARTLABEL=*) [ "$1" != rootfs_part ] || value=${arg#root=} ;;
        esac
    done
    value=${value#/dev/}
    case "$value" in
        "$3") value=PARTLABEL=$2 ;;
        disk/by-partlabel/*) value=PARTLABEL=${value#disk/by-partlabel/} ;;
    esac
    name=${value#PARTLABEL=}
    case "$name" in ''|.|..|*[!a-zA-Z0-9_-]*) echo "rubens: invalid $1" >&2; return 1 ;; esac
    echo "$value"
)

partition_node() (
    set +f
    spec=$1
    sys=${SYS_CLASS_BLOCK:-/sys/class/block}
    case "$spec" in
        PARTLABEL=*)
            name=${spec#PARTLABEL=}
            found=
            for entry in "$sys"/*/partition; do
                [ -f "$entry" ] || continue
                disk=${entry%/partition}
                while IFS= read -r field; do
                    [ "$field" = "PARTNAME=$name" ] || continue
                    [ -z "$found" ] || { echo "rubens: ambiguous GPT label $name" >&2; return 2; }
                    found=${disk##*/}
                    break
                done < "$disk/uevent"
            done
            [ -n "$found" ] || return 1 ;;
        *)
            [ -f "$sys/$spec/partition" ] || return 1
            found=$spec ;;
    esac
    echo "/dev/$found"
)

wait_for_partition() (
    tries=0
    while :; do
        rc=0
        node=$(partition_node "$1") || rc=$?
        [ "$rc" -ne 2 ] || return 1
        if [ "$rc" -eq 0 ] && [ -b "$node" ]; then echo "$node"; return; fi
        [ "$tries" -lt 30 ] || { echo "rubens: missing $1" >&2; return 1; }
        sleep 1
        tries=$((tries + 1))
    done
)

root_partition_writable() (
    label=$(sed -n 's/^PARTNAME=//p' "${SYS_CLASS_BLOCK:-/sys/class/block}/${1##*/}/uevent") || return 1
    case "$label" in
        ''|cust|persist|nvram|nvdata|modem|modem_*|md1img*|expdb|proinfo|nvcfg|protect1|protect2|otp)
            echo "rubens: refusing writable root on $1 ($label)" >&2; return 1 ;;
    esac
)

write_bt_addr() (
    # Use ash printf: this BusyBox's awk %c drops NUL bytes.
    src=$1 dest=$2
    [ -f "$src" ] && [ -r "$src" ] || return 1
    bytes=$(od -An -N6 -tx1 "$src") || return 1
    set -- $bytes
    [ "$#" = 6 ] || return 1
    umask 077
    printf '%b' "\x$6\x$5\x$4\x$3\x$2\x$1" > "$dest.tmp" &&
        mv -f "$dest.tmp" "$dest"
)

seed_nvdata() {
    nvdata_mounted=0
    mkdir -p /mnt/rubens-nvdata /run/rubens-nvdata
    chmod 700 /run/rubens-nvdata
    [ -n "$nvdata" ] || return 0
    if mount -t ext4 -o ro,noload,nodev,nosuid,noexec "$nvdata" /mnt/rubens-nvdata; then
        nvdata_mounted=1
        write_bt_addr /mnt/rubens-nvdata/APCFG/APRDEB/BT_Addr /run/rubens-nvdata/BT_Addr ||
            echo 'rubens: factory BT address unavailable' >&2
    else
        echo 'rubens: nvdata unavailable, continuing without factory calibration' >&2
    fi
}

nvdata_fallback() (
    root=$1 runtime=$2
    factory=$root/mnt/rubens-nvdata/APCFG/APRDEB
    # Only an explicitly provisioned backup for this handset may fill a gap.
    for name in WIFI WIFI_CUSTOM; do
        if [ "$nvdata_mounted" = 1 ] && [ -s "$factory/$name" ]; then continue; fi
        backup=/etc/rubens/nvdata/$name
        if [ -f "$root$backup" ] && [ -s "$root$backup" ]; then
            mkdir -p "$runtime/fallback"
            ln -s "$backup" "$runtime/fallback/$name"
        fi
    done
    if [ ! -s "$runtime/BT_Addr" ] && [ -f "$root/etc/rubens/nvdata/BT_Addr" ]; then
        write_bt_addr "$root/etc/rubens/nvdata/BT_Addr" "$runtime/BT_Addr" ||
            echo 'rubens: invalid BT address backup' >&2
    fi
)

handoff_nvdata() {
    if [ "$nvdata_mounted" = 1 ]; then
        mkdir -p /newroot/mnt/rubens-nvdata
        mount -o move /mnt/rubens-nvdata /newroot/mnt/rubens-nvdata
    fi
    nvdata_fallback /newroot /run/rubens-nvdata
}

bind_sysmod() {
    dest=/newroot/mnt/sysmod
    mkdir -p "$dest"
    mount -t ext4 -o ro,noload "$store" "$dest"
    mkdir -p /newroot/lib/firmware
    mount -o bind "$dest/lib/firmware" /newroot/lib/firmware
    rel=lib/modules/$(uname -r)
    if [ -d "$dest/$rel" ]; then
        mkdir -p "/newroot/$rel"
        mount -o bind "$dest/$rel" "/newroot/$rel"
    fi
}

bind_usb_udc() {
    # g_serial is built in. Disabling it unregisters the legacy composite driver.
    if [ -e "$1" ]; then
        serial_enabled=$(cat "$1") || return 1
        case "$serial_enabled" in
            N|0) ;;
            *) echo 0 > "$1" || { echo 'rubens: failed to unregister g_serial' >&2; return 1; } ;;
        esac
    fi
    echo "$2" > UDC || { echo "rubens: NCM could not bind $2" >&2; return 1; }
}

configure_ncm() {
    echo 0x1d6b > idVendor && echo 0x0104 > idProduct &&
        echo 0 > bDeviceClass && echo 0 > bDeviceSubClass && echo 0 > bDeviceProtocol || return 1
    mkdir -p strings/0x409 configs/c.1/strings/0x409 functions/ncm.usb0 || return 1
    echo Xiaomi > strings/0x409/manufacturer && echo 'Redmi K50' > strings/0x409/product &&
        echo rubens > strings/0x409/serialnumber && echo 'CDC NCM' > configs/c.1/strings/0x409/configuration || return 1
    ln -s "$PWD/functions/ncm.usb0" configs/c.1/
}

setup_usb_network() (
    mount -t configfs configfs /sys/kernel/config || return 1
    gadget=/sys/kernel/config/usb_gadget/rubens
    mkdir "$gadget" && cd "$gadget" || return 1
    configure_ncm || return 1
    tries=0
    while :; do
        set -- /sys/class/udc/*
        [ -d "$1" ] && break
        [ "$tries" -lt 5 ] || return 1
        sleep 1
        tries=$((tries + 1))
    done
    udc=${1##*/}
    bind_usb_udc /sys/module/g_serial/parameters/enable "$udc" || return 1
    iface=$(cat functions/ncm.usb0/ifname) || return 1
    ifconfig "$iface" 172.16.42.1 netmask 255.255.0.0 up || return 1
    echo "$iface" > /run/rubens-usb-iface || return 1
    echo "rubens: CDC NCM bound to $udc, $iface at 172.16.42.1/16"
)

start_udhcpd() {
    cat > /etc/udhcpd.conf <<EOF
interface $(cat /run/rubens-usb-iface)
start 172.16.42.2
end 172.16.42.2
option subnet 255.255.0.0
lease_file /run/udhcpd.leases
pidfile /run/udhcpd.pid
EOF
    : > /run/udhcpd.leases
    udhcpd /etc/udhcpd.conf
}
