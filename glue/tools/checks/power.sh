check 'SoC thermal zones' test -r /sys/class/thermal/thermal_zone1/temp
threshold_writable() {
    # Root can pass test -w even for a read-only sysfs attribute.
    [ -w "$1" ] || return 1
    mode=$(stat -Lc %a "$1") || return 1
    [ "$((0$mode & 0222))" -ne 0 ]
}
charge_thresholds() {
    battery=/sys/class/power_supply/bq28z610-0
    threshold_writable "$battery/charge_control_start_threshold" &&
        threshold_writable "$battery/charge_control_end_threshold" &&
        IFS= read -r start < "$battery/charge_control_start_threshold" &&
        IFS= read -r end < "$battery/charge_control_end_threshold" &&
        [ "$start" -ge 0 ] && [ "$start" -lt "$end" ] && [ "$end" -le 100 ]
}
check 'Battery charge control' charge_thresholds

check 'Battery present' grep -qx 1 /sys/class/power_supply/bq28z610-0/present
check 'Charger driver' test -d /sys/class/power_supply/mtk-master-charger

battery_value() {
    IFS= read -r value < "/sys/class/power_supply/bq28z610-0/$1" || return 1
    printf '      %s = %s %s\n' "$1" "$value" "$4"
    [ "$value" -ge "$2" ] && [ "$value" -le "$3" ]
}
check 'Battery capacity' battery_value capacity 0 100 %
check 'Battery voltage' battery_value voltage_now 3000000 4800000 uV
check 'Battery temperature' battery_value temp -132 570 'tenths of a degree C'
