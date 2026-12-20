# Redmi K50 移动网络

将 SIM 卡插入卡槽 1，在手机终端运行下面的命令启动基带。

```sh
sudo systemctl start rubens-modem.service
```

稍等片刻，打开 GNOME **设置 → 移动网络**，开启**移动数据**。首次连接时按提示选择运营商的接入点（APN）。

要立即关闭基带，运行 `sudo systemctl stop rubens-modem.service`。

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
