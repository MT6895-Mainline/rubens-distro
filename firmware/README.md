# Redmi K50 固件

[stage.py](stage.py) 按 [inventory.tsv](inventory.tsv) 为 initrd 和 sysmod（`cust`）打包固件。更新文件后同步修改清单中的 SHA-256，依次运行 `./build.sh initrd` 和 `./build.sh kernel`，无需原厂镜像。

## 随镜像打包

| 文件 | 用途 | 来源 |
| --- | --- | --- |
| `linux-firmware/arm/mali/arch10.8/mali_csffw.bin` | Mali-G610 CSF 接口 1.5.0 | `linux-firmware` 20261124（[Arm 许可](linux-firmware/LICENCE.mali_csffw)） |
| `mediatek/*.bin.tar.xz` | Wi-Fi、WMMCU、蓝牙和连接 MCU 固件（2025-12-08） | [小米 13T `OS3.0.1.0.WMFIDXM`](https://github.com/ENGRahsepar/android_vendor_xiaomi_mt6895-common/commit/2acd587274afb897d725af82074b1d4e873d48d3) |
| `st-touch/st_fts_L11a.ftb` | ST 触摸控制器固件（早期启动比对） | HyperOS `OS2.0.10.0.ULNCNXM` `vendor_a` |
| `st-touch/stm_fts_production_limits.csv` | ST 触摸屏产测阈值 | 同上 |
| `wireless-regdb/regulatory.db` 和 `.p7s` | 无线监管数据库和签名，成对更新 | Debian 13 `wireless-regdb` 2026.09.03-1~deb13u1 的 `-upstream` 文件 |

联发科四份固件成套更新，每个压缩包只含一个同名 `.bin`，清单记录解包后的 SHA-256。来源仓库未附明确的再分发许可。

## 运行时从原厂分区获取

- [启动脚本](../glue/scripts/rubens-vendor-firmware) 将当前槽位的 `vendor` 只读挂载到 `/run/rubens-vendor`，提供 `wifi.cfg`、`BT_FW.cfg`、`conninfra.cfg`、AW8697 振动波形和 TFA9874 功放参数。
- **`vcp_a`/`vcp_b`（只读读取）**：`vcp.img` 位于独立的裸分区（非文件系统，无法直接挂载），`rubens-vendor-firmware` 在开机时从当前槽位的 `vcp_a`/`vcp_b` 只读提取到 `/run/rubens-vcp.img` 供符号链接使用。
- 检测到待处理 Android OTA 快照或挂载失败时直接报错并保留原槽位。

```sh
findmnt --mountpoint /run/rubens-vendor
sudo journalctl -b -u rubens-vendor-firmware.service
```

<a id="factory-calibration-across-switch_root"></a>

## 手机校准数据（`nvdata`）

- initrd 将 `nvdata_part`（默认 GPT 卷标 `nvdata`）以 `ro,noload,nodev,nosuid,noexec` 挂载到 `/mnt/rubens-nvdata`，并在 `switch_root` 后保留（[init_functions.sh](../boot/initrd/initramfs/init_functions.sh)）。
- Wi-Fi 通过符号链接读取 `APCFG/APRDEB/WIFI`（及可选 `WIFI_CUSTOM`）；蓝牙将 `BT_Addr` 前 6 字节倒序写入 `/run/rubens-nvdata/BT_Addr`（目录 `0700`，文件 `0600`）。
- 出厂文件缺失时，可将**同机**备份放至 userdata 的 `/etc/rubens/nvdata/`（沿用同名）。出厂文件有效时优先使用。
