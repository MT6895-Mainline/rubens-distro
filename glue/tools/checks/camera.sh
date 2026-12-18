# Use the running device tree to select the graph. A missing library on
# an ISP image must fail the test instead of silently selecting RAW mode.
camisp=/proc/device-tree/soc@0/camisp@1a000000
glue=/mnt/sysmod/glue
check 'Camera ISP device tree' test -d "$camisp"
check 'Flash LED' test -d /sys/class/leds/white:flash

has_node() {
    video_node "$@" >/dev/null
}

awb_calibration() {
    sensor=$(video_node v4l-subdev "$1") || return 1
    awk 'NF == 8 { for (i = 1; i <= 8; i++) if ($i !~ /^[0-9]+$/ || $i < 1) exit 1; ok = 1 }
         END { if (NR != 1 || !ok) exit 1 }' "/sys/class/video4linux/$sensor/device/rubens_awb"
}

focus_calibration() {
    sensor=$(video_node v4l-subdev sensor0) || return 1
    # Keep the distance and actuator limits in sync with RubensControls::describe.
    awk 'NF == 4 {
             for (i = 1; i <= 4; i++) if ($i !~ /^[0-9]+$/) exit 1
             ok = ($1 >= 3 && $3 > $1 && $4 > 0 && $2 <= 1023 && $2 - $4 >= 32)
         }
         END { if (NR != 1 || !ok) exit 1 }' "/sys/class/video4linux/$sensor/device/rubens_focus"
}

for sensor_id in 0 1 2 3; do
    check "Camera sensor$sensor_id" has_node v4l-subdev "sensor$sensor_id"
done
check 'CAMSV capture' has_node video 'mtk-cam camsv-?* main-stream'

if [ -e "$camisp/mediatek,camsv-only" ]; then
    check 'Direct RAW graph' test ! -e "$camisp/mediatek,ccd"
else
    for sensor_id in 0 1 2 3; do
        check "White balance calibration sensor$sensor_id" awb_calibration "sensor$sensor_id"
    done
    check 'Main lens' has_node v4l-subdev 'dw9768 8-000c'
    check 'Main focus calibration' focus_calibration
    for output in yuvo-1 sv-imgo-1 meta-input partial-meta-0 partial-meta-1 partial-meta-2; do
        check "ISP raw-0 $output" has_node video "mtk-cam raw-0 $output"
    done
    check 'CCD remoteproc' remoteproc remoteproc_ccd
    check 'CCD transport' test -c /dev/mtk_ccd
    check 'CCD firmware marker' test -s /lib/firmware/remoteproc_scp
    check 'Camera DMA heap' test -c /dev/dma_heap/mtk_mm
    for lib in libcamera libcamera-base; do
        check "$lib runtime" test -s "$glue/libcamera/lib/$lib.so.0.7"
    done
    check 'PipeWire SPA plugin' test -s "$glue/spa-0.2/libcamera/libspa-libcamera.so"
    for service in pipewire wireplumber; do
        check "$service camera environment" grep -Fq "$glue/libcamera/lib" \
            "/run/systemd/user/$service.service.d/70-rubens-camera.conf"
    done
    check 'WirePlumber camera policy' test -s \
        /run/rubens-camera/xdg/wireplumber/wireplumber.conf.d/70-rubens-camera.conf
fi
