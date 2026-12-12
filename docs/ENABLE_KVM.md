# Enable KVM

On Rubens, when MediaTek's GenieZone hypervisor controls non-secure EL2, the Linux kernel cannot use that exception level to run KVM guests.

However, there is a solution allowing you to disable GenieZone and grant EL2 privilege: https://github.com/rubens-mt6895-mainline/mtk-mod-tee-nogz

By patching the partition, you can get EL2 privilege, as well as KVM.
```
fastboot flash tee_ab tee_nogz_new.img
```

## Note

Before flashing, we recommend installing an engineering preloader that supports bootrom recovery.

On Rubens, `tee.img` contains both Arm Trusted Firmware (ATF) and the Microtrust ISEE payload. The NoGZ patch changes how ATF hands control to LK and Linux while preserving ISEE. Linux can therefore use non-secure EL2 for KVM while fingerprint requests still reach ISEE in the secure world. On the tested Redmi K50, KVM ran an ARM64 guest and the fingerprint HAL returned two distinct enrollment challenges during the same boot.
