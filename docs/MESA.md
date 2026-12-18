# Redmi K50 的 Mesa 问题排查与修复计划

2026-12-19 整理，依据 2026-12-18 的真机测试。**建议先修复快门花屏，再优化通知面板。** 快门绘制失败涉及缓冲区的共享限制，通知面板延迟取决于 CPU 如何读取像素。更换缓存策略无法让独占缓冲区变得可导出。

| 现象 | 真机结论 | 当前处理 |
| --- | --- | --- |
| GNOME 相机快门外圈有彩色横纹 | 内核拒绝导出独占缓冲区，Mesa EGL 仍报告成功，GTK 随后使用了无效的文件描述符 | 离屏测试保留 GL、跳过导出后绘制正常。应用尚未修复 |
| GNOME 通知面板展开慢 | 上传 BGRA 到 RGBA8 时，CPU 从写合并映射的像素缓冲区逐像素读取并换序，单次约 1.12 秒 | GNOME Shell 已单独禁用 PBO，其他应用仍可能遇到相同开销 |

## 测试环境与包来源

Redmi K50（Rubens，MT6895，Mali-G610 MC6），Debian 13 arm64，内核 `7.3.6-g5bd8cb31a6a1-dirty`，Panthor 内核驱动，Panfrost OpenGL ES 3.1。桌面为 GNOME Shell 48.7 / Wayland，相机为 Snapshot 48.0.1，GTK 4.18.6。

[rootfs 构建脚本](../rootfs/rubens-device.sh#L16) 默认启用 `RUBENS_MESA_BACKPORTS=1`，将指定的 Mesa 包在 `trixie-backports` 的 APT 优先级设为 990。真机安装版本为 `26.1.6-1~bpo13+1`。测试时 `trixie/main` 提供 `25.0.7-2+deb13u1`，尚未做同机版本对照，无法判断问题从哪个版本引入。

在手机的 GNOME 用户会话中运行以下只读命令，可核对包来源、Shell 运行环境和相机日志。

```sh
apt-cache policy mesa-libgallium libegl-mesa0 libgl1-mesa-dri libgbm1
pid=$(systemctl --user show org.gnome.Shell@wayland.service -p MainPID --value)
tr '\0' '\n' < "/proc/$pid/environ" | grep '^COGL_DEBUG='
journalctl --user -b _COMM=snapshot --no-pager -o cat \
  -g 'drmPrimeHandleToFD|Failed to download 64x64 dmabuf|EBADF'
```

## 快门横纹与 DMA-BUF 导出

打开相机进入拍照模式，按下和松开快门，白色圆环外的方形区域会出现变化的彩色横纹。该次启动中，Snapshot 的两条错误各出现 25 次。

```text
MESA: error: drmPrimeHandleToFD() failed (err=22)
Failed to download 64x64 dmabuf texture (format AB24:0x800000000000051)
```

### 为什么导出失败后 GTK 仍然使用了这张纹理

1. [Snapshot 的 draw_border()](https://gitlab.gnome.org/GNOME/snapshot/-/blob/48.0.1/src/widgets/shutter_button.rs#L291) 使用圆形边框、透明度遮罩和锥形渐变绘制倒计时。为绕过 [GTK 缩放问题 #5755](https://gitlab.gnome.org/GNOME/gtk/-/issues/5755)，应用先用 `render_texture()` 生成独立纹理，再贴回按钮。复现时纹理为 64 × 64。
2. [Panfrost 分配缓冲区](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-26.1.6/src/gallium/drivers/panfrost/pan_bo.c#L58)时，会把未标记为可共享的对象绑定到独占 GPU 虚拟地址空间。离屏测试中，创建和导出记录指向同一 DRM 文件与句柄，`exclusive_vm_id=1`。根据 [Panthor UAPI](../kernel/linux/include/uapi/drm/panthor_drm.h#L795)，[内核拒绝导出](../kernel/linux/drivers/gpu/drm/panthor/panthor_gem.c#L576)并返回 `EINVAL`，符合接口约定。
3. [Mesa 26.1.6 的 EGL 导出函数](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-26.1.6/src/egl/drivers/dri2/egl_dri2.c#L2595)没有检查查询文件描述符的返回值。对同一张单平面 AB24 纹理调用两次 `eglExportDMABUFImageMESA()`，分别将 `fds[0]` 预填为 `-1` 和 `-87654`。两次都返回 `EGL_TRUE`，预填值均未改变。
4. [GDK 4.18.6](https://github.com/GNOME/gtk/blob/4.18.6/gdk/gdkglcontext.c#L2222) 未预填描述符数组，导出报告成功后只检查 `fd == -1`。其他无效值可能继续传入 DMA-BUF 纹理。离屏测试记录了回读失败和关闭描述符时的 `EBADF`。如果导出明确失败，[GSK 已有使用 GL 纹理的回退路径](https://github.com/GNOME/gtk/blob/4.18.6/gsk/gpu/gskgpudownloadop.c#L321)。

### 缓存标志与纹理导出的对照测试

直接通过 Panthor 创建 16 KiB 缓冲区，分别改变独占 VM 和 CPU 缓存标志，再用 `DRM_IOCTL_PRIME_HANDLE_TO_FD` 导出。该测试只检查导出结果，不测读写性能。

| 创建参数 | 默认映射 | 请求写回缓存（WB） |
| --- | --- | --- |
| 允许共享，`exclusive_vm_id=0` | 成功 | 成功 |
| 独占，`exclusive_vm_id=1` | `EINVAL` | `EINVAL` |

随后用 GTK 的 GL 渲染器离屏重建快门圆环，回读前把目标内存填成 `0xab`。整个过程无需摄像头、ISP 或 PipeWire 视频流。

| 同一个 64 × 64 圆环 | 纹理类型 | 回读结果 |
| --- | --- | --- |
| 默认 GL 路径 | `GdkDmabufTexture` | 回读失败，644 个像素仍保留预填值，输出不可用 |
| 仅向测试进程隐藏 `EGL_MESA_image_dma_buf_export` | `GdkGLTexture` | 560 个纯白像素，3144 个透明黑像素，其余为抗锯齿边缘，无预填值残留 |

隐藏扩展仅用于验证故障位置。单独使用 `GDK_DISABLE=dmabuf` 时圆环可正常显示，但仍出现导出和关闭描述符错误。`GSK_RENDERER=cairo` 也能绕过横纹，尚未测量它对相机预览帧率和 CPU 占用的影响。仅禁用 Vulkan 或 AFBC 未消除横纹。

## 通知面板与 PBO 上传

此前测得通知面板展开约 2.46 秒，其中两次纹理上传合计约 2.25 秒，分析见 [GPU 一致性与 GNOME 弹窗延迟](GPU-COHERENCY.md)。本次独立测试固定目标纹理为 2262 × 1743 的 RGBA8，预热后每组执行三次，取 `glTexSubImage2D` 调用耗时的中位数。计时不含随后执行的 `glFinish()`。

| 源像素格式 | 数据来源 | 单次上传中位数 |
| --- | --- | ---: |
| BGRA | 像素缓冲区对象（PBO） | 1122.9 ms |
| BGRA | 普通可缓存内存 | 20.6 ms |
| RGBA | 同一 PBO | 31.7 ms |

在当前非一致模式下，Panthor [默认使用写合并映射（WC）](../kernel/linux/drivers/gpu/drm/panthor/panthor_gem.c#L110)。BGRA 转 RGBA8 需要交换红蓝通道，CPU 逐像素读取 WC 内存时开销很大。保持 BGRA、改用普通内存后，耗时降至约 1/55。保持 PBO、改用与目标一致的 RGBA 后，耗时也大幅下降。

真机确认 GNOME Shell 已加载 [50-rubens-pbo.conf](../rootfs/overlay/etc/systemd/user/org.gnome.Shell@wayland.service.d/50-rubens-pbo.conf)，进程环境含 `COGL_DEBUG=disable-pbos`。本次没有重新计时通知面板，也没有把该设置应用到 Snapshot。此前启用 `dma-coherent` 的测试出现固件超时和 GPU 复位，设备树继续保持 `COHERENCY_NONE`。

## 修复顺序与验收

以下为建议，尚未在 rootfs 中部署自编译 Mesa。若维护下游补丁，可从上述 Debian Backports 源码包起步，将正确性修复和性能优化分开打包测试，保留同版本官方包供回退。

1. **让 EGL 如实报告失败。** 检查必要的文件描述符查询结果，失败时清理本次已取得的描述符并返回 `EGL_FALSE`。同时验证单平面、多个平面共享一个描述符、多个描述符中途失败三种情况。[EGL 扩展约定](https://registry.khronos.org/EGL/extensions/MESA/EGL_MESA_image_dma_buf_export.txt)允许共享描述符的后续槽位为 `-1`。验收时确认 GSK 能回退到 GL，回读有效，无 `EBADF` 和描述符泄漏。
2. **避免反复尝试导出独占对象。** 仅修正 EGL 返回值仍可能留下 PRIME 错误日志。优先评估在 Panfrost 导出前识别独占对象。确实需要跨进程共享时，再验证可共享分配或复制路径及其同步。保持 Panthor 的独占限制。用默认配置实测拍照、倒计时、连续按压、切换录像和[四摄切换](CAMERA.md#camera-profiles)，检查外圈、日志、预览帧率和 CPU 占用。
3. **单独优化 PBO。** 先评估避免 CPU 换序的上传路径。若仍需 CPU 频繁读取，再评估按需使用 `DRM_PANTHOR_BO_WB_MMAP` 和 `DRM_IOCTL_PANTHOR_BO_SYNC`。复跑三组计时，使用红蓝通道不同的图案验证颜色和连续更新。最后在启用 PBO 的 Shell 中重测面板展开时间，再决定是否移除现有配置。

## 复测注意事项

在同一 GNOME Wayland 会话中，按上文参数分别测试 PRIME 导出、EGL 返回值、GTK 圆环回读和 PBO 上传。记录缓冲区的 DRM 文件与句柄、导出前后的 `fds[0]` 以及回读缓冲区的残留预填值。核对耗时时将 `glTexSubImage2D` 调用时间与包含 `glFinish()` 的总时间分开记录。临时脚本和日志按[项目约定](../AGENTS.md#临时构建与调试)存放和清理。
