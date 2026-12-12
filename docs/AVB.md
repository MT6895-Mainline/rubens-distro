# 重刷原厂系统后进不了 U-Boot

Redmi K50（rubens）刷回原厂整包后，`vbmeta` 会恢复原厂的 Android 启动验证（AVB）设置。本项目的 `boot.img` 缺少原厂验证链要求的 AVB 元数据，可能导致手机在显示 U-Boot 菜单前反复重启。

在已解锁的 Rubens 上，先用 `fastboot getvar current-slot` 确认当前槽位，再从与手机固件版本匹配的原厂线刷包中取出 `vbmeta.img`。以下命令在 A 槽实测恢复了 U-Boot 菜单，会降低该槽的启动完整性保护。

```sh
fastboot --disable-verity --disable-verification flash vbmeta_a vbmeta.img
fastboot reboot
```

只更新 U-Boot、未重刷 `vbmeta` 时，通常无需重复操作。
