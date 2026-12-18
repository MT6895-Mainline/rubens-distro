# MT6895 / Mali-G610 GPU 一致性与 GNOME 弹窗延迟说明

## 1. 现象与根因

在 Debian 13（GNOME Shell / Mutter 48.7，Mesa `26.1.6-1~bpo13+1`，Linux 7.3.6，Mali-G610 MC6）上，通知面板展开耗时约 2.46 秒，其中两次 `2262 × 1743` 纹理上传合计约 2.25 秒。后续的 [Mesa 真机对照测试](MESA.md)复现了上传延迟，也确认了 Snapshot 快门横纹与 DMA-BUF 导出失败有关。

根因在于以下两个条件叠加：

1. **Panthor 默认使用 WC 映射**：当前设备树未声明 `dma-coherent`，`panthor_gpu_coherency_init()` 选择 `selected_coherency = NONE (31)`。在此模式下，`panthor_gem.c` 对未显式请求 `DRM_PANTHOR_BO_WB_MMAP` 的 GEM BO 默认使用 Write-Combining（WC / `MT_NORMAL_NC`）映射。
2. **CPU 从 WC 映射的 PBO 逐像素换序**：GNOME Shell（Cairo + Cogl）默认通过 OpenGL PBO 上传 `BGRA` 位图到 `RGBA8` 纹理，Mesa Panfrost 回退到软件路径 `convert_ubyte()`，由 Shell 主线程的 CPU 从 WC 映射的 PBO 逐像素读取并交换红蓝通道。

实机基准测试对比（`2262 × 1743`、`BGRA → RGBA8`）：

| 缓冲类型 | 单次上传 / 换序耗时 |
| --- | ---: |
| WC 映射 PBO（BGRA） | 1117–1127 ms |
| 普通可缓存内存（BGRA） | 21 ms |
| WB 映射 BO（绕过 OpenGL 换序） | 20 ms |
| PBO（目标一致格式 RGBA） | 32 ms |

---

## 2. 硬件支持与实机测试结果

### 2.1 真机寄存器与 ioctl 核查

在非一致模式（`NONE`）下，通过 `DRM_IOCTL_PANTHOR_DEV_QUERY` 与 `/dev/mem` 对已上电的 GPU 读取结果：

* `/dev/dri/renderD128`（Panthor `1.9`）：`coherency_features = 0x00000001`（`ACE_LITE_bit0 = 1`），`selected_coherency = 31 (NONE)`
* `GPU_COHERENCY_FEATURES` (`0x13000300`) = `0x00000001`
* `GPU_COHERENCY_PROTOCOL` (`0x13000304`) = `0x0000001f`
* `MFG_AXCOHERENCE` (`0x13fbf168`) = `0x0000000f`（M0–M3 四个端口使能位全开）
* `MFG_1TO2AXI_0..3` (`0x13fbf8e0 / e8 / 910 / 918`) = `0x00ffc855`
* `MFG_OUT_1TO2AXI_0..3` (`0x13fbf900 / 08 / 20 / 28`) = `0x00ffc055`

### 2.2 厂商 Android 配置核查

核查本地参考树（`android_kernel_xiaomi_mt6895-lineage-23.0` 与 `device_xiaomi_rubens` 合并后的 `dtb + dtbo`）：

* 厂商 DTB 中 `/mali@13000000` **未配置 `dma-coherent` 或 `system-coherency`**。
* 厂商 `kbase` 驱动在 `kbase_device_coherency_init()` 中将 `config_system_coherency` 强制设为 `31`（`COHERENCY_NONE`），出厂系统本身未启用 GPU ACE-Lite。

### 2.3 实机启用 `dma-coherent` 试验结果

在 `kernel/linux/arch/arm64/boot/dts/mediatek/mt6895.dtsi` 的 `gpu@13000000` 节点加入 `dma-coherent;` 并重编内核镜像实机验证后：

* `selected_coherency` 切换为 `0 (ACE_LITE)`，`0x13000304 = 0x00000000`。
* 但驱动随即持续报错并复位：
  * `panthor 13000000.gpu: [drm] *ERROR* FW ping timeout, scheduling a reset`
  * `panthor 13000000.gpu: [drm] *ERROR* CSG 0 update request timedout`
  * `panthor 13000000.gpu: [drm] *ERROR* Unhandled Page fault in AS0 at VA 0x0000800000001000`（`SLAVE FAULT` / `TRANSLATION_FAULT_0`）

**机制原因**：`mali_csffw.bin` 中 `[0x04000000, 0x04094000)` 的 `shared` 控制段（`flags = 0xc000001b`）要求 `CACHED_COHERENT`。厂商 `kbase` 的 ACE-Lite 分支会为该段设置 `AS_MEMATTR_INDEX_SHARED` 与 CPU `PAGE_KERNEL`；而当前主线 `panthor_fw.c` 存在 TODO，尚未将固件 `*_COHERENT` 段接入 `AS_MEMATTR_AARCH64_SHARED`。开启 `dma-coherent` 后，CPU 侧变为 WB 可缓存映射，GPU 侧却落到普通 NC 映射，双方对共享控制页的缓存属性不一致，导致 ping 与 CSG 请求/应答超时。

因此，**目前设备树应保持非一致（`NONE`），不添加 `dma-coherent`**。

---

## 3. 当前修复与性能影响

### 3.1 当前修复方案

在 GNOME rootfs 中新增 systemd 用户服务 drop-in：[50-rubens-pbo.conf](../rootfs/overlay/etc/systemd/user/org.gnome.Shell@wayland.service.d/50-rubens-pbo.conf)：

```ini
[Service]
Environment=COGL_DEBUG=disable-pbos
```

反汇编确认 Debian 13 的 `libmutter-cogl-16.so.0.0.0` 会解析 `COGL_DEBUG=disable-pbos`，清除 Cogl 上下文的 PBO 能力位，使像素缓冲回退到 `g_malloc()` 普通可缓存内存分配，从而避免 `convert_ubyte()` 从 WC 映射 PBO 逐像素读取。该方式只影响 GNOME Shell Wayland 进程，不改动内核与驱动缓存一致性约定。

### 3.2 性能影响与后续方向

* **纯 GPU 渲染与写多读少路径**：`NONE` + WC 写入本身吞吐正常，且直接送显（DRM/KMS scanout）不依赖 CPU 缓存一致，日常 UI 与常规 3D 渲染影响较小。
* **CPU 读取 GPU 缓冲路径**：一旦发生 CPU 逐像素读取或回读 WC 映射 BO（如软件格式转换、`glReadPixels`、软件截图/录屏回读），性能会比 WB 映射慢一个数量级以上（本次实测差约 55 倍）。
* **后续根治方向**：Panthor 内核 UAPI 1.7+ 已支持 `DRM_PANTHOR_BO_WB_MMAP` 与 `DRM_PANTHOR_BO_SYNC`。后续在 Mesa Panfrost/PanVK 中对需要 CPU 读取的 staging/PBO 按需请求 `WB_MMAP` 并做显式缓存同步（或让 GPU 直接消费 BGRA PBO），即可在不启用硬件 ACE-Lite 的情况下消除此类性能退化。
