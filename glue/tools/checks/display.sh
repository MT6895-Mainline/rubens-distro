mali_fw=/lib/firmware/arm/mali/arch10.8/mali_csffw.bin
check 'Mali CSF firmware' test -s "$mali_fw"
check 'Mali CSF firmware bundled with sysmod' test ! -L "$mali_fw"
check 'L11A panel backlight' test -r /sys/class/backlight/l11a/brightness

check 'GPU render node' test -c /dev/dri/renderD128
