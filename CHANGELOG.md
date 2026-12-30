# Changelog

注意：本页的更新日志应当存放一些通俗显著的更新内容，而非技术更新或者内部优化，请勿搬运git log记录。


本文档格式基于 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.0.0/)，
本项目遵循[语义化版本规范](https://semver.org/spec/v2.0.0.html)。

## 1.1 - 2026-12-30

### 新增

- **蜂窝电话与短信开箱可用**：GNOME 和 Server 版均已预装 `rubens-modemmanager`（旧系统也可直接从 sysmod 补装）。在手机本机桌面下，主账户可以直接接打电话、收发短信，无需输入密码；位置权限和 SSH 会话沿用原策略。
- **GNOME 预装电话与短信应用**：新增 Chatty 和 GNOME 电话，主卡在归属网会自动连接 IMS。已在真机验证主卡 IMS 注册、短信收发与送达回执、拨号至振铃以及接听来电（SIP 已通过本机回环测试）。
- **蜂窝通话音频服务**：GNOME 版新增主卡通话音频服务，默认随基带启停；也可[单独关闭通话音频](docs/MODEM.md#开启或关闭蜂窝通话音频)，不影响短信和移动数据。
- **增强自检工具 `rubens-test`**：`sudo rubens-test` 默认改为只读检查，新增 I²C 设备绑定、电池读数、USB-C 角色、USB 网卡错误计数以及 GPU/内核异常检查；加上 `--full` 参数可额外跑 I²C 压力读测试和 NFC 上下电测试。

### 修复

- **SIM 卡热插拔**：修复 Redmi K50 在系统运行时插拔 SIM 卡后仍显示无卡的问题。现在卡托状态变化会自动触发基带重上电并识别双卡槽。
- **短信与启动崩溃**：修复短信服务启动时序及存储解析问题；修复内核升级至 Linux 7.4 后，直连屏幕面板初始化时的开机崩溃。
- **图形与显示稳定性**：修复 Mali-G610 GPU 在退出桌面和固件重启时的若干异常，恢复应用指定的显存堆上限；修复显示同步对象的并发释放问题和多路 RAW 相机配置中的索引检查。
- **蓝牙与启动误报**：忽略 MT6895 蓝牙初始化时不支持同步训练参数查询导致的误报，同时修复 GPUEB 和 SCP 缺少可选邮箱寄存器时的启动报错。

### 改进

- **CPU 高负载性能**：高负载时自动提高内存（DRAM）最低频率，避免纯 CPU 负载下内存卡在低频档位拖慢性能。
- **内核升至 Linux 7.4**：从 7.3.6 经 7.3.11 升级至 7.4，带来图形、USB 网络、UFS 存储和内存管理修复，并完成适配。
- **图形内存回收**：重新启用图形内存回收，并将 GPU 映射缓冲区的回收移到后台线程处理。

### 旧版本 RootFS 迁移指南

若仍在使用 `1.0` 的 `userdata` 根文件系统，先通过 `sudo rubens-kernel-update.py` 将 `cust` 升级至 `1.1` 并重启，随后按对应版本执行补装命令即可（无需重刷 `userdata`）：

- **GNOME 版**（安装 `rubens-modemmanager` 兼容包及电话、短信应用）：

  ```sh
  sudo apt update
  sudo apt install --no-install-recommends /mnt/sysmod/glue/modem/rubens-modemmanager.deb gnome-calls chatty callaudiod feedbackd
  ```

- **Server 版**（仅安装 `rubens-modemmanager` 兼容包，提供 `mmcli` 与本地策略）：

  ```sh
  sudo apt update
  sudo apt install --no-install-recommends /mnt/sysmod/glue/modem/rubens-modemmanager.deb
  ```


## 1.0 - 2026-12-21

- Redmi K50 启用 Mali-G610 的 ACE-Lite 缓存一致性，解决 GNOME 通知面板展开时的长时间卡顿。GNOME Shell 恢复默认 PBO 策略。
- ACP 时钟随 VCORE 档位调整，GPU 高负载时自动提高 DRAM 最低频率。
- 修复窗口移动和屏幕渐暗时出现的错色、碎块，保留 AFBC 显示压缩。
- 修复 GPU 时间戳停止计数的问题，Vulkan 时间戳查询现可正常计时。
- 随镜像提供 Mali-G610 固件，CSF 接口从 1.1.0 升至 1.5.0，修复 Vulkan 渲染时触发 `CS_INSTR_INVALID` 的问题。
- Wi-Fi、蓝牙及配套 MCU 固件更新至 2025-12-08 版，沿用 K50 原厂配置和校准数据。
- 更新无线监管数据库及签名至 `wireless-regdb` 2026.09.03。
- GStreamer 播放 44.1/48 kHz 双声道 MP3 和 AAC-LC 时优先使用 MT6895 HiFi3 解码。PCM 仍由 PipeWire 混音和输出，硬件不可用时回退到软件解码。
- 接入 Redmi K50 的 NXP SN110T NFC 控制器，真机已验证 ISO 14443-A 卡片识别。
- Redmi K50 支持通过 `sudo systemctl suspend` 手动挂起到 `s2idle`。修复 USB 网卡阻止挂起、看门狗在挂起期间继续计时、唤醒后温度读数停止更新和 Type-C 中断告警。GNOME 默认仍只自动熄屏。
- 修复 `sudo reboot bootloader` 只能普通重启的问题。Rubens 设备树现按原厂约定设置重启标志，已在 Redmi K50 真机上确认可进入原厂 LK fastboot。
- U-Boot 更新了稀疏镜像写入流程。MTU3 在断开 USB 前等待发送队列排空，UFS 在读取查询结果后对整个描述符数据段执行缓存失效操作。
- 将 zram 和 LZ4 压缩编入内核。`rubens-zram.service` 在启动时按内存容量的 50% 配置交换空间，真机已启用约 3.6 GiB。
- 修复 bootlog 延迟任务调用已释放的内核初始化代码导致的崩溃，并修正 earlylog 保留内存的映射与释放时机。
- 关机时延迟卸载只读的内核模块目录，解决 udev 仍映射模块索引时出现的 `target is busy` 错误。
- 合并 Cortex-A78 核心的性能监控中断分组，修正 Wi-Fi 接口更新 MAC 地址的方式，并显式设置传感器就绪工作队列的 CPU 策略。Rubens 的传感器时间同步报文按原厂协议发送 16 字节。
- 两种根文件系统均提供 Orbital 服务器模式。GNOME 用户可以将它设为默认启动目标，也可以在运行时切换；Orbital 默认使用 3 倍缩放。
- USB 以太网改用 CDC NCM。切换到 userdata 根文件系统后，手机仍可通过原 SSH 地址访问。sysmod 中的 networkd 规则为 USB 主机分配 `172.16.42.2`。
- 放大 K50 上的 Orbital 服务器面板。启动时释放 USB 串口设备，使 USB 网络可以绑定控制器。
- Debian 13 GNOME 版和 Orbital 服务器版的 userdata 均构建为稀疏 F2FS 镜像，共用同一份 sysmod 和 USB SSH 地址。
- 默认从 cust 启动 Linux，从带版本号的 sysmod 镜像加载 initrd、固件和设备服务。
- 从只读挂载的 nvdata 读取每台手机的 Wi-Fi 校准数据，从 vendor 读取 K50 振动波形。镜像包含 ST 触摸屏测试阈值。启动时自动扩展 userdata 文件系统。
- 新增 K50 的扬声器、耳机和麦克风音频路由。内置 L11A 面板驱动提供亮度控制。

## 0.1

- 新增 Redmi K50 MT6895 的 U-Boot 构建目标，支持 LK 帧缓冲控制台、UFS/SCSI 命令、EFI 和 USB fastboot。
- MediaTek UFS 支持使用固件已初始化的时钟，M-PHY 为可选项。fastboot 请求大小遵循 MTU3 的描述符上限。
- 新增源码树外构建入口、extlinux 配置模板和联发科 Option B 启动镜像打包支持。
