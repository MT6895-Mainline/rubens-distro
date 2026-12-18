check 'touch firmware' test -s /lib/firmware/st_fts_L11a.ftb
fingerprint_transport() {
    fp=/sys/bus/platform/devices/fingerprint
    grep -qx 1 "$fp/fpid_get" && grep -qix 0x1e22 "$fp/hwid" &&
        test -c /dev/teei_fp && test -c /dev/isee_tee0 &&
        systemctl is-active --quiet teed.service
}
check 'Fingerprint transport' fingerprint_transport
check 'SIM tray status' test -r /sys/devices/platform/simtray/status
check 'Haptics input' grep -qx awinic_haptic /sys/class/input/input*/name
ir_transmitter() {
    [ -c /dev/lirc0 ] && [ -d /sys/class/rc/rc0 ]
}
check 'IR TX lirc' ir_transmitter

step_counter() {
    # The PMIC ADCs and the sensor hub can probe in either order.
    for dev in /sys/bus/iio/devices/iio:device*; do
        [ -r "$dev/in_count_raw" ] || continue
        IFS= read -r name < "$dev/name" || continue
        case "$name" in
            xaga-steps|rubens-steps)
                IFS= read -r steps < "$dev/in_count_raw" && [ "$steps" -ge 0 ]
                return
                ;;
        esac
    done
    return 1
}
check 'Step counter IIO' step_counter
