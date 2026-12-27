untainted() {
    # procfs sysctls can return EOF after the shell's first single-byte read.
    flags=$(cat /proc/sys/kernel/tainted) || return 1
    printf '      tainted = %s\n' "$flags"
    [ "$flags" = 0 ]
}

boot_messages() {
    # Scan this boot only. Limit the output, but consume the whole journal.
    # Panthor can recover from a tiler heap limit (-ENOMEM) by rendering
    # incrementally. Only the explicit extension failure kills the queue.
    journalctl -k -b 0 -q --no-pager -o cat | awk '
        /(^|[[:space:]])(BUG:|Oops:|WARNING: CPU:|Call trace:|Kernel panic|Internal error:|Unable to handle kernel|SError Interrupt)/ ||
        /soft lockup|blocked for more than [0-9]+ seconds|I\/O error, dev/ ||
        (/(^|[[:space:]])panthor[[:space:]]/ &&
            (/Failed to extend the tiler heap|job timeout:|FW ping timeout/ ||
             /CSG slot [0-9]+ progress timeout|CSG [0-9]+ update request timedout/ ||
             /CS_FATAL:|CS_FAULT:|GPU Fault |Unhandled Page fault in AS/ ||
             /Failed to boot MCU|Failed to request GPUEB GPU power-on|Soft reset timeout/)) ||
        tolower($0) ~ /(dma|i2c).*(timeout|timed out|ack error)/ {
            if (++errors <= 5) print "      " $0
        }
        END {
            if (!NR) print "      No kernel messages available"
            exit (!NR || errors > 0)
        }'
}

check 'Kernel untainted' untainted
check 'Boot log free of kernel faults, Panthor errors and DMA/I2C timeouts' boot_messages
