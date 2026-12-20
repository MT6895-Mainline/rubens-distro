check 'ALSA card' test -r /proc/asound/card0/id
check 'ALSA capture PCM' test -c /dev/snd/pcmC0D1c
check 'Audio clock (MT6685)' test -e /sys/bus/platform/devices/mt6685-audclk/driver

check 'ALSA playback PCM' test -c /dev/snd/pcmC0D0p
check 'HiFi3 decoder' test -c /dev/mt6895-adsp
check 'HiFi3 decode counters' test -r /sys/class/misc/mt6895-adsp/device/batches
check 'GStreamer HiFi3 plugin' test -s /usr/lib/aarch64-linux-gnu/gstreamer-1.0/libgstmt6895adsp.so
