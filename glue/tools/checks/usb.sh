port=/sys/class/typec/port0
net=/sys/class/net/usb0

role() {
    IFS= read -r roles < "$port/$1" || return 1
    printf '      %s = %s\n' "$1" "$roles"
    case "$roles" in
        *"[$2]"*) return 0 ;;
        *"[$3]"*) [ "$configured" = no ] ;;
        *) return 1 ;;
    esac
}

errors() {
    IFS= read -r value < "$net/statistics/$1" || return 1
    printf '      %s = %s\n' "$1" "$value"
    [ "$value" = 0 ]
}

# Only require device/sink when the host has actually configured the gadget.
configured=no
if grep -qsx configured /sys/class/udc/*/state; then
    configured=yes
    check 'USB network interface' test -d "$net"
fi
check 'Type-C port' test -d "$port"
if [ "$configured" = yes ] || [ -d "$port-partner" ]; then
    check 'Type-C data role' role data_role device host
    check 'Type-C power role' role power_role sink source
else
    echo 'SKIP  Type-C roles (no partner)'
fi
if [ -d "$net" ]; then
    check 'USB network RX errors' errors rx_errors
    check 'USB network TX errors' errors tx_errors
elif [ "$configured" = no ]; then
    echo 'SKIP  USB network counters (no gadget interface)'
fi
