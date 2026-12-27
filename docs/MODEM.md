# Redmi K50 移动网络

| 功能 | 状态 | 说明 |
| --- | :---: | --- |
| 4G / 5G 移动数据 | ✅ | GNOME 和 Server 均支持 |
| SIM 卡热插拔 | ✅ | 插回卡托后自动重新识卡 |
| 双卡识别 | ✅ | 副卡通话和短信未验证 |
| 主卡 IMS 注册 | ✅ | 无需开启移动数据 |
| 主卡短信收发及送达回执 | ✅ | GNOME 版使用 Chatty |
| 主卡来电响铃、接听和挂断 | ✅ | GNOME 电话 |
| 主卡主动拨号 | ✅ | 已验证到振铃 |
| 蜂窝通话双向语音 | 待复测 | [GNOME 版默认随基带启动](#开启或关闭蜂窝通话音频) |
| SIP 网络电话 | 仅本机回环通过 | 外部账户未验证 |

## 启动基带

将 SIM 卡插入卡槽 1，在手机终端运行下面的命令启动基带。

```sh
sudo systemctl start rubens-modem.service
```

GNOME 版在 **设置 → 移动网络** 中开启**移动数据**，首次连接时按提示选择接入点（APN）。Server 版使用 [nmcli](#server-版连接移动数据)。

要立即关闭基带，运行 `sudo systemctl stop rubens-modem.service`。

## 开启或关闭蜂窝通话音频

GNOME 版默认随基带开启通话音频。关闭后蜂窝电话接通时无声，短信和移动数据不受影响。

| 操作 | 命令 |
| --- | --- |
| 关闭并禁止随基带启动 | `sudo systemctl mask --now rubens-call-audio.service` |
| 恢复随基带启动 | `sudo systemctl unmask rubens-call-audio.service` |
| 基带已运行时立即开启 | `sudo systemctl start rubens-call-audio.service` |

## 开机自启

基带默认不开机自启。开启后，即使没插卡，系统也会在开机时启动基带。移动数据是否自动连接由 NetworkManager 单独控制。

| 操作 | 命令 |
| --- | --- |
| 开启自启 | `sudo systemctl add-wants multi-user.target rubens-modem.service` |
| 取消自启 | `sudo rm -f /etc/systemd/system/multi-user.target.wants/rubens-modem.service && sudo systemctl daemon-reload` |

## Server 版连接移动数据

以中国电信为例，其他运营商请替换 `ctnet`。第一条命令只需执行一次。

```sh
sudo nmcli connection add type gsm ifname ttyCCCI0 con-name rubens-cellular \
  gsm.apn ctnet gsm.home-only yes connection.autoconnect no \
  ipv4.method auto ipv4.may-fail no ipv6.method disabled
sudo nmcli connection up rubens-cellular
```
