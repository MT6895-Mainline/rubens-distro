# Rubens 架构

Rubens 将系统拆为三层，按启动顺序依次为 **Boot → System → Rootfs**，使引导、硬件适配与 Debian 用户空间可以独立构建和更新：

| 层 | 分区 | 构建产物 | 职责 |
| --- | --- | --- | --- |
| **Boot** | `boot_a` / `boot_b` | `boot.img` | 运行 U-Boot，从 `cust` 加载内核和 initrd |
| **System**（`sysmod`） | `cust`（ext4） | `kernel-<version>.img` | 提供 **1. 挂载与切换根**、**2. `glue/` 设备用户态层** |
| **Rootfs** | `userdata`（F2FS） | `debian-trixie-rubens-<flavor>-<YYYYMMDD>.simg` | Debian 用户空间（软件包、`/etc`、`/var`、`/home`） |

```mermaid
flowchart LR
    Boot["1. Boot (U-Boot)<br/>boot_a / boot_b"] -->|"从 cust 加载内核与 initrd"| Initrd["2. System · initrd<br/>挂载分区并 bind mount"]
    Initrd -->|"switch_root"| Rootfs["3. Rootfs (Debian)<br/>userdata"]
    Glue["2. System · glue/<br/>设备服务与配置"] -.->|"开机动态注入 /run"| Rootfs
```

---

## 1. Boot（U-Boot）

原厂 LK 从当前活动槽位（`boot_a` 或 `boot_b`）加载 U-Boot。U-Boot 负责开机第一阶段引导：读取 `cust` 分区上的引导配置，加载内核镜像、设备树与 `initrd`，并将控制权移交给 Linux 内核。

---

## 2. System（`cust` / `sysmod`）

`cust` 保存了启动 Debian 所需的内核产物、模块、固件以及设备耦合的用户态适配层。它提供两个主要功能：

### 2.1 挂载与切换根（initrd）

内核启动后先运行 `initrd`，完成分区挂载与环境准备：

1. **挂载分区**：按 GPT 分区名找到并读写挂载 `userdata` 到 `/newroot`，以只读方式挂载 `cust` 到 `/newroot/mnt/sysmod`（同时只读挂载原厂 `nvdata` 获取校准数据）。
2. **绑定模块与固件**：将 `cust` 中的固件目录和对应内核版本的模块目录 bind mount 到 `/newroot/lib/firmware` 与 `/newroot/lib/modules/$(uname -r)`。
3. **切换根目录**：执行 `switch_root`，将控制权移交给 `userdata` 上的 Debian `/sbin/init`。

### 2.2 `glue/` 设备用户态层

`glue/` 存放与内核或驱动接口强耦合的用户态组件，随 `cust` 同步更新，供 GNOME 和 Server 两种 Rootfs 共用。

#### `glue/` 里有什么

| 目录 / 文件 | 职责 |
| --- | --- |
| `units/`、`units.enable` | 设备相关的 systemd 服务、drop-in 覆盖及启用关系 |
| `scripts/` | 接入脚本（generator、setup）及 systemd 服务脚本 |
| `tools/` | 硬件控制、升级、诊断等独立命令工具（含 `rubens-test` 及其 `checks/`） |
| `libexec/`、`share/` 等构建产物 | 构建 `sysmod` 时编译打包的自研/定制用户态组件（如 `teed` 守护进程、定制 `libfprint`、VCP VA-API 驱动等） |
| `udev/`、`modprobe.d/`、`tmpfiles.d/`、`network/`、`run/` | 运行时注入系统的设备规则、模块参数、命令链接规则与网络配置 |
| `alsa/ucm2/` | 板级 ALSA 音频路由配置 |
| `manifest` | `./build.sh sysmod` 构建时生成的清单，声明需要暴露给 Debian 的服务与配置 |

#### 如何接入 Debian

[install-glue.sh](../rootfs/install-glue.sh) 在构建 Rootfs 时创建 systemd 生成器入口和两条 ALSA UCM2 声卡链接。链接目标都在 `cust`，因此更新声卡配置只需更新 `cust`。其余服务和规则由系统在启动时接入。

1. **注入服务**：systemd 启动早期运行 generator（`rubens-kernel-glue`），读取 `/mnt/sysmod/glue/manifest`，在 `/run/systemd/generator/` 中生成服务与依赖链接。
2. **注入配置**：早期服务（`rubens-glue-setup`）读取 `manifest`，将 `udev`、`modprobe`、`tmpfiles`、`network` 等配置链接到内存中的 `/run/` 下（保留本地已有覆盖）。
3. **暴露命令与库**：`systemd-tmpfiles` 根据 `/run/tmpfiles.d/` 中的规则，将 `tools/`（及兼作服务入口的 `scripts/`）中的常用命令链接到 `/usr/local/bin/`，并将 VA-API 驱动链接到系统的 DRI 目录。

---

## 3. Rootfs 与更新范围

`userdata` 保存完整的 Debian 用户空间、APT 软件包、系统配置（`/etc`）、持久状态（`/var`）以及用户数据（`/home`）。原厂分区（`nvdata`、`super` 中的 `vendor` 与 `vcp`）仅在需要校准数据或固件时只读访问。

一般原则：**跟内核/驱动接口一起变的放 System（`cust`），通用软件包和用户配置放 Rootfs（`userdata`）**。

| 改动内容 | 构建命令 | 更新目标 |
| --- | --- | --- |
| U-Boot 菜单或引导逻辑 | `./build.sh boot` | 当前槽位的 `boot` |
| 内核、设备树、模块、`glue/` 服务或规则 | `./build.sh sysmod` | `cust` |
| `bootargs` 或 initrd | `./build.sh initrd` 后再 `./build.sh sysmod` | `cust` |
| Debian 软件包、应用与用户配置 | 手机内直接使用 `apt` 或修改配置 | `userdata`（无需刷机） |
| 默认预装包或桌面环境 | `./build.sh rootfs-gnome` / `rootfs-server` | 重刷 `userdata` |

> [!NOTE]
> 两个 `boot` 槽位共用同一个 `cust` 分区。由于运行时 `cust` 正被模块和固件占用，系统内升级通过 `rubens-kernel-update.py` 在关机解除挂载后写入。

更多细节见 [构建指南](BUILDING.md)、[U-Boot 启动流程](../boot/README.md)、[设备服务说明](../glue/README.md) 和 [Rootfs 说明](ROOTFS.md)。
