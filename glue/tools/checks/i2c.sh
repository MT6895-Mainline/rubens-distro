# Include MT6375's secondary bank addresses, which the MFD claims as dummy clients.
bound() {
    client=/sys/bus/i2c/devices/$1
    [ "$client/driver" -ef "/sys/bus/i2c/drivers/$3" ] &&
        grep -Fxq "$2" "$client/name"
}

client_check() {
    check "I2C $1 $2 ($3)" bound "$1" "$2" "$3"
}

client_check 1-0042 fsa4480 fsa4480
client_check 1-005a aw8697 aw8697-haptics
client_check 2-0010 imgsensor1 imgsensor
client_check 2-002d imgsensor3 imgsensor
client_check 3-0028 sn110t nxp-nci_i2c
client_check 4-0037 imgsensor2 imgsensor
client_check 5-0034 mt6375 mt6375
for bank in 001a 003f 004a 004e 0064; do
    client_check "5-$bank" dummy dummy
done
client_check 6-0034 tfa9874 speaker_amp
client_check 6-0035 tfa9874 speaker_amp
client_check 6-0063 ktd2687 ktd2687
client_check 7-0055 bq28z610 bq27xxx-battery
client_check 8-000c dw9800v dw9768
client_check 8-0010 imgsensor0 imgsensor
client_check 9-0035 fan53870 fan53870-regulator

if [ "$check_mode" = full ]; then
    if [ "$failed" -ne 0 ]; then
        echo 'SKIP  Raw I2C reads require the expected bus layout'
    else
        check 'I2C combined reads' /usr/bin/python3 -I "$checks_dir/i2c.py" combined
        check 'I2C separate writes and reads' /usr/bin/python3 -I "$checks_dir/i2c.py" split
    fi
fi
