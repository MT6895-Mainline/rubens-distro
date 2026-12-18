check 'cust mounted' mountpoint -q /mnt/sysmod
check 'stock vendor mounted' mountpoint -q /run/rubens-vendor
check 'firmware mounted' mountpoint -q /lib/firmware
check 'kernel glue' systemctl is-active --quiet rubens-glue-setup.service

check 'Rubens device tree' grep -aq 'xiaomi,rubens' /proc/device-tree/compatible
check 'Running kernel modules' test -d "/lib/modules/$(uname -r)"
check 'System manifest' test -s /mnt/sysmod/glue/manifest
