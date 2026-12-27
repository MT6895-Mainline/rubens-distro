# Changelog

## Unreleased

- GNOME 和 Server 版均预装 `rubens-modemmanager`，旧系统可直接从 sysmod 补装。兼容包 1.2 将 `mmcli` 和授权规则链接到 sysmod。主账户在本机活跃桌面会话中可免密接打电话和收发短信。位置权限和 SSH 会话沿用原策略。
- GNOME 版加入 Chatty 和 GNOME 电话。修复短信服务启动时序及存储响应解析，主卡在归属网自动请求 IMS 连接。真机已验证主卡 IMS 注册、短信收发及送达回执、主动拨号至振铃和接听来电。SIP 已通过本机回环测试。
- GNOME 版的主卡通话音频服务 `rubens-call-audio` 改用 C 和 ALSA，默认随基带启停。可[单独关闭通话音频](docs/MODEM.md#开启或关闭蜂窝通话音频)，短信和移动数据不受影响。
- 修复 Redmi K50 热插拔 SIM 卡后仍显示无卡的问题。基带运行时，卡托状态变化会触发基带重新上电并识别两个卡槽。
- Linux 内核从 7.3.6 经 7.3.11 升至 7.4，包含 Mali-G610 图形驱动、USB 网络、UFS 存储和内存管理修复。
- 适配 Linux 7.4 的显示、相机、Wi-Fi 和蜂窝网络接口，修复直连 DSI 面板初始化时的启动崩溃。真机已验证 MDLA 推理与 MVPU 任务并发执行，四颗摄像头均可采集画面。
- Android Binder 改用内核自带的 Rust 驱动。构建时检查 Binder 配置，打包时核对 MT6895 APUSYS 的内建或模块配置与实际构建清单。
- 修复 Mali-G610 在桌面退出时重复请求扩展 Tiler Heap 的问题，恢复应用指定的堆上限。GPU 固件重启时不再重复申请 GPUEB 电源。重新启用图形内存回收，将 GPU 映射缓冲区的回收交给后台线程。
- 修正 Xaga 和 Rubens 共用的 MT6895 设备树，补齐 8 个节点的地址和长度声明，将 27 个 DMA 窗口的长度修正为完整的 4 GiB，恢复内核通用 DMA 范围扫描。修复 GPUEB 和 SCP 缺少可选邮箱寄存器时的启动误报。
- 修复显示同步对象的并发释放问题，检查多路 RAW 相机配置中的设备索引，减少相机、显示和 IOMMU 的调试日志。
- 蓝牙初始化仅在 MT6895 BTIF 拒绝读取同步训练参数并返回 `-EBADRQC` 时忽略该错误。清理废弃的无线和蜂窝网络代码，恢复 Regmap 寄存器调试文件的只读权限，移除运行时关闭未使用时钟的调试入口。
- MT6895 I²C 驱动改用上游 v3 寄存器表，传输和超时诊断统一使用从地址寄存器 `0x94`。所有长度的传输均使用 DMA，移除 16 字节及以下的 FIFO 分支。
- `sudo rubens-test` 默认只读检查，新增 I²C 设备绑定、电池读数、USB-C 角色、USB 网卡错误计数和内核异常检查。使用 `sudo rubens-test --full` 可额外执行 21,500 次 I²C 组合读、800 次独立读和 3 次 NFC 上下电测试。
- `rubens-test kernel` 新增 Panthor 扩堆失败、任务超时和 GPU 故障检查，允许正常的增量渲染回退。
- CPU 高负载时自动提高 DRAM 最低频率，解决纯 CPU 负载下内存停留在最低档位导致性能偏低的问题。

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
