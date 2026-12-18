check 'vendor GPU firmware' test -s /lib/firmware/arm/mali/arch10.8/mali_csffw.bin
check 'L11A panel backlight' test -r /sys/class/backlight/l11a/brightness

check 'GPU render node' test -c /dev/dri/renderD128
