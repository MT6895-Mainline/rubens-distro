# Redmi K50 boot image

`./build.sh boot` builds the `rubens_defconfig` out of tree and creates `build/boot.img`. The packer comes from the local k50-boot reference. Its `--gzip-dtb` mode packs one gzip stream followed by one DTB, matching the supplied base kernel segment. Option B preserves the original 4 KiB header and all bytes following the kernel segment, including the vendor ramdisk. See [base/README.md](base/README.md) for the base file.

U-Boot uses an embedded copy of its control DTB so that it can boot regardless of the FDT pointer provided by LK. The build also appends the standalone DTB after gzip to match the base image format. Position-independent startup allows a 4 KiB-aligned LK load address. The 13 MHz counter matches the reference MT6895 timer. U-Boot limits relocation, LMB and EFI allocations to the 496 MiB window at `0x51000000..0x70000000` (end exclusive). The DT records the reference board's full 8 GiB bank and LK reservations.

The Linux tree's marker writer identifies `log_store` at `0x7ffbf000` as non-secure reserved DRAM, inside the U-Boot MMU map. XAGR writes are deferred for this build. The adjacent firmware reservations and the separate `minirdump` at `0x48170000` are described in the control DT.

## A/B boot success

Rubens marks the current slot successful when U-Boot reaches its main loop, before the menu starts. It checks LK's `androidboot.slot_suffix` in the original initrd against the A/B record in `misc`. Invalid or conflicting records stay untouched. Once marked, the slot no longer loses retries on reboot, even if Linux later fails to start.

## Linux boot

The three-second U-Boot menu defaults to extlinux on cust. The extlinux configuration has a single entry, `rubens`, with a three-second timeout. In U-Boot, `sysboot scsi 2:53 ext2 ${scriptaddr} /boot/extlinux/extlinux.conf` uses the ext filesystem reader. `cmd/sysboot.c` passes the selector to `fs_set_blk_dev`. In `disk/part.c`, a colon introduces a hexadecimal partition number (0x53 = 83), and a hash introduces a GPT name. The EFI menu entry loads the EFI-stub Image, initrd and board DTB from the same partition. The build renders both the extlinux APPEND line and the EFI path’s `/boot/bootenv.txt` from [bootargs](bootargs).

The prepared kernel reads the loader's initrd range, then replaces the incoming DT with its embedded Rubens DT and rereads its kernel command line. Kernel-level options discarded by this override need a future kernel change. The initrd recovers its own effective options from the incoming command line logged as `RUBENS-LK-CMDLINE`. If the early log is unavailable it uses the packaged defaults and `/proc/cmdline`. On a normal boot, systemd starts the default target configured in userdata. The initrd resolves GPT partition names from sysfs before udev starts. The default root and store are `PARTLABEL=userdata` and `PARTLABEL=cust`. Supply an alternate root with `rootfs_part=` and an alternate store with `sysmod_part=`.

`initrd_hang=1` requests a diagnostic stop with a shell over telnet bound to the USB gadget IP 172.16.42.1. Normal boot stops its early DHCP daemon before switching to the userdata system, where systemd-networkd takes over the gadget address and DHCP service. Hardware acceptance of either boot path requires a separate device test.
