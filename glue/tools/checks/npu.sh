# Opening /dev/apusys boots the firmware. Inspect the registration only.
apu=/sys/bus/platform/drivers/mt6895-apusys
misc=/sys/class/misc/apusys
m4u=/sys/bus/platform/drivers/mtk-iommu-mt6895

apusys_device() {
    [ -c /dev/apusys ] && [ "$misc/device" -ef "$apu/190e1000.apu" ] &&
        IFS= read -r number < "$misc/dev" &&
        [ "$number" = "$(stat -Lc '%Hr:%Lr' /dev/apusys)" ]
}

apu_iommu() {
    # Group numbers vary by boot. Follow each client's actual IOMMU link.
    [ -d "$apu/$1/iommu_group" ] && [ "$apu/$1/iommu/device" -ef "$m4u/$2" ] &&
        grep -Eq '^(active|suspended|suspending|resuming)$' "$m4u/$2/power/runtime_status"
}

apu_watchdog() {
    # A watchdog interrupt leaves this driver faulted until the next boot.
    awk '$NF == "apu-wdt" {
             for (i = 2; i <= NF && $i ~ /^[0-9]+$/; i++)
                 if ($i != 0) exit 1
             found = (i > 2)
         }
         END { if (!found) exit 1 }' /proc/interrupts
}

check 'APUSYS control device' apusys_device
check 'APU code IOMMU' apu_iommu 190e1000.apu 19010000.iommu
check 'APU data IOMMU' apu_iommu apu-data 19015000.iommu
check 'APU system DMA heap' test -c /dev/dma_heap/system
check 'APU mailbox IRQ' grep -Eq '[[:space:]]apu-mbox$' /proc/interrupts
check 'APU watchdog clear' apu_watchdog
check 'Vendor APU middleware' test -s /run/rubens-vendor/lib64/libapu_mdw.so
check 'Vendor Neuron runtime' test -s /run/rubens-vendor/lib64/libneuron_runtime.5.so
