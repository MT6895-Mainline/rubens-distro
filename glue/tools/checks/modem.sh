# Read-only. Never take the AT port from ModemManager or start a radio.
check 'LK loaded MD1' grep -q 'LK load MD success!' /sys/kernel/ccci/lk_md
for dev in 10209000.ccifdriver 10014000.dpmaif soc@0:ccci_scp; do
    check "$dev" test -L "/sys/bus/platform/devices/$dev/driver"
done
for node in ccci_monitor ccci_fs ccci_rpc ccci_ccb_ctrl ttyCCCI0 ttyCMIPC1; do
    check "$node" test -c "/dev/$node"
done
check 'CCMNI data interface' test -d /sys/class/net/ccmni0
if systemctl is-active --quiet rubens-modem-owner.service; then
    check 'MD1 ready' grep -q '^md1:4 ' /sys/kernel/ccci/boot
    check 'MediaTek ModemManager' systemctl is-active --quiet rubens-modem.service
    check 'SIM tray watch' systemctl is-active --quiet rubens-simtray.path
    if [ -x /usr/bin/gnome-calls ]; then
        audio=rubens-call-audio.service
        if [ "$(systemctl show -p LoadState --value "$audio")" = masked ]; then
            echo '      Cellular call audio is masked'
        else
            check 'Cellular call audio' systemctl is-active --quiet "$audio"
        fi
        check 'MD1 speech PCM' grep -q 'Hostless_Speech' /proc/asound/pcm
    fi
else
    check 'MD1 idle' grep -q '^md1:[01] ' /sys/kernel/ccci/boot
fi
