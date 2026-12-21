# Rubens GPU 缓存一致性

[Rubens 设备树](../kernel/linux/arch/arm64/boot/dts/mediatek/mt6895-xiaomi-rubens.dts) 只为 Mali-G610 声明 `dma-coherent`。Panthor 通过 ACE-Lite 访问 CPU 缓存。显示控制器 OVL 仍需驱动在送显前写回缓存。

## 共享内存

- **CPU 与 GPU**　[Panthor MMU](../kernel/linux/drivers/gpu/drm/panthor/panthor_mmu.c) 在一致模式下将 Normal NC 映射为 Mali `SHARED`（`0x08`），保留 `SH_OS`。固件共享页、命令队列和同步对象依赖此映射。仅修改设备树可能导致固件超时和 GPU 复位。
- **GPU 与显示控制器**　[显示驱动](../kernel/linux/drivers/gpu/drm/mediatek/mediatek_v2/mtk_drm_plane.c) 等待渲染栅栏后，对经 PRIME 共享的本地非安全缓冲区执行 `dcache_clean_poc()`。写回范围覆盖整个分配区，包括 AFBC 头部和数据。外部导入的缓冲区不走这条路径。实测单独设置 `IOMMU_CACHE` 仍会读到旧像素。

## 调频

[DVFSRC](../kernel/linux/drivers/regulator/mtk-dvfsrc-multimedia.h) 根据 VCORE 请求调整一致性端口 ACP 的时钟。升频前先升压，降压前先降频。

| VCORE（mV） | 575 | 600 | 650 | 725 | 750 |
| --- | ---: | ---: | ---: | ---: | ---: |
| ACP（MHz） | 156 | 273 | 416 | 499.2 | 546 |

[Panthor](../kernel/linux/drivers/gpu/drm/panthor/panthor_devfreq.c) 在 GPU 频率达到 400 和 600 MHz 时分别请求 DRAM 最低档位 6 和 8。低于 400 MHz 或挂起时释放请求。[DVFSRC](../kernel/linux/drivers/soc/mediatek/mtk-dvfsrc.c) 取 GPU 和视频编码器请求的较高值。

## 真机检查

1. 用 [Panthor DEV_QUERY](../kernel/linux/include/uapi/drm/panthor_drm.h) 查询 GPU 信息。ACE-Lite 启用时，`coherency_features` 的第 0 位为 1，`selected_coherency` 为 0。
2. 将 [调频检查脚本](../scripts/test-rubens-gpu-dvfs.py) 复制到手机，运行 `sudo python3 test-rubens-gpu-dvfs.py --watch 30`，观察负载变化时的时钟和 DRAM 请求。
3. 运行 `python3 test-rubens-gpu-dvfs.py --timestamp`。GPU 时间戳应按 13 MHz 递增，不随 GPU 调频变化。
4. 移动窗口并观察自动熄屏前的渐暗动画，检查有无错色或碎块。GPU 回读正常仍可能出现送显异常。

桌面纹理上传和应用兼容性见 [Mesa](MESA.md)。
