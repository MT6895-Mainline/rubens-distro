wifi_calibration() {
    test -s /lib/firmware/mediatek/mt6895/WIFI ||
        test -s /lib/firmware/updates/mediatek/mt6895/WIFI
}
check 'Wi-Fi calibration' wifi_calibration
check 'factory BT address' test -s /lib/firmware/mediatek/mt6895/BT_Addr

check 'Wi-Fi interface' test -d /sys/class/net/wlan0
check 'Bluetooth controller' test -d /sys/class/bluetooth/hci0
