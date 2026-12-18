check 'ALSA card' test -r /proc/asound/card0/id
check 'ALSA capture PCM' test -c /dev/snd/pcmC0D1c
check 'Audio clock (MT6685)' test -e /sys/bus/platform/devices/mt6685-audclk/driver

check 'ALSA playback PCM' test -c /dev/snd/pcmC0D0p
