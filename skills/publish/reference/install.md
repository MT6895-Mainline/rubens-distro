## 📦 下载与刷机方式

### 升级（仅更新 `cust`）

通过 `cat /mnt/sysmod/boot/rubens-version` 查看当前系统版本。支持无线升级或Fastboot升级，任选一种既可。

#### 无线升级

在手机上运行以下命令。脚本直连 GitHub API 查询最新正式版，`-p` 表示通过 `https://gh-proxy.com/` 代理加速：

```sh
sudo rubens-kernel-update.py -p
```

如需离线安装，先将归档传到手机，再指定 `-f`：

```sh
sudo rubens-kernel-update.py -f kernel-<版本>.tar.xz
```

指定 `-y` 可跳过确认，暂存成功后立即重启并完成更新。

#### Fastboot 升级

手机进入 Fastboot 后，在电脑上运行：

```sh
fastboot flash cust kernel-<版本>.img && fastboot reboot
```

无线升级与 Fastboot 升级等价。

### 全新安装

全新安装需要以下文件：
- [boot.img](https://github.com/MT6895-Mainline/rubens-distro/releases/download/v1.0/boot.img)
- `kernel-<版本>.img`
- 任选一个 rootfs：
  - GNOME：[debian-trixie-rubens-gnome-20261221.simg.7z](https://github.com/MT6895-Mainline/rubens-distro/releases/download/v1.0/debian-trixie-rubens-gnome-20261221.simg.7z)
  - Server：[debian-trixie-rubens-server-20261221.simg.7z](https://github.com/MT6895-Mainline/rubens-distro/releases/download/v1.0/debian-trixie-rubens-server-20261221.simg.7z)

> [!WARNING]
> 刷写 `userdata` 会**清空用户数据**，请提前备份。同时也建议备份原厂校准/基带分区（`persist`、`nvram`、`nvdata`、`modem`、`expdb`）。

手机进入 Fastboot（确认机型为 `rubens`）后，解压并刷入这三个镜像：

```sh
fastboot flash boot boot.img
fastboot flash cust kernel-<版本>.img
fastboot flash userdata debian-trixie-rubens-<flavor>-<YYYYMMDD>.simg
fastboot reboot
```

默认登录账号为 `rubens`，密码为 `1234`，请及时修改。首次开机会自动扩容userdata分区，请耐心等待。
