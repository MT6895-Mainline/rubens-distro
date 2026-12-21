# Rubens Mesa 配置与已知问题

[系统镜像](../rootfs/rubens-device.sh) 默认从 Debian `trixie-backports` 安装 Mesa（`RUBENS_MESA_BACKPORTS=1`）。以下结果适用于 Mesa `26.1.6-1~bpo13+1`。

## GNOME 通知面板

GNOME Shell 使用 Cogl 默认的像素缓冲区（PBO）策略。升级到支持 [ACE-Lite](GPU-COHERENCY.md) 的内核后，旧系统可删除 `/etc/systemd/user/org.gnome.Shell@wayland.service.d/50-rubens-pbo.conf`，重新登录后生效。

原先 CPU 从写合并映射读取 BGRA 像素并交换红蓝通道，导致面板展开卡顿。启用写回缓存后，2262 × 1743 纹理的上传中位数从 1.12 秒降至 25 毫秒。在内核 #57 上，禁用 PBO 和使用默认策略时，通知面板重复展开的中位数均约 200 毫秒。

## Snapshot 快门横纹

Snapshot 48.0.1 和 GTK 4.18.6 下，按压快门时圆环周围可能出现彩色横纹。此问题尚未修复。

[Panthor](../kernel/linux/drivers/gpu/drm/panthor/panthor_gem.c) 按接口约定拒绝导出独占 GPU 地址空间的缓冲区，返回 `EINVAL`。[Mesa EGL](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-26.1.6/src/egl/drivers/dri2/egl_dri2.c#L2595) 仍报告成功，导致 GTK 使用无效的文件描述符。修复时应让 EGL 返回 `EGL_FALSE`，使 [GSK](https://github.com/GNOME/gtk/blob/4.18.6/gsk/gpu/gskgpudownloadop.c#L321) 回退到 GL 纹理。

按压快门后可检查导出错误。临时使用 `GSK_RENDERER=cairo snapshot` 可绕过横纹，预览性能尚未评估。

```sh
journalctl --user -b _COMM=snapshot -g 'drmPrimeHandleToFD|Failed to download 64x64 dmabuf|EBADF'
```
