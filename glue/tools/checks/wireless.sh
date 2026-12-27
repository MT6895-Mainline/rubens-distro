wifi_calibration() {
    test -s /lib/firmware/mediatek/mt6895/WIFI ||
        test -s /lib/firmware/updates/mediatek/mt6895/WIFI
}
check 'Wi-Fi calibration' wifi_calibration
check 'factory BT address' test -s /lib/firmware/mediatek/mt6895/BT_Addr

check 'Wi-Fi interface' test -d /sys/class/net/wlan0
check 'Bluetooth controller' test -d /sys/class/bluetooth/hci0

# Check the on-board NCI transport without powering up the RF field.
nfc_controller() {
    for dev in /sys/bus/i2c/devices/3-0028/nfc/nfc[0-9]*; do
        [ -d "$dev" ] && [ "$dev" -ef "/sys/class/nfc/${dev##*/}" ] && return 0
    done
    return 1
}
check 'SN110T NFC controller' nfc_controller
if [ "$check_mode" = full ]; then
    check 'SN110T NFC power cycles (3)' "$checks_dir/../rubens-nfc" cycle
fi
