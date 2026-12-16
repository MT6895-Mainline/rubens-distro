# MT6368 耳机左声道持续底噪排查与根治说明

## 1. 现象与根因

在 Xiaomi K50（`rubens`，MT6895 + MT6368 + TFA9874）上，插入 USB-C 模拟耳机时，**仅左声道（`HPL`）存在持续不断的低噪/底噪**，右声道（`HPR`）正常；同时 `amixer` 显示 `RCV Mux` 为 `Open`，DAPM 中 `Receiver` 与 `RCV Mux` 也均为 `Off`。

通过真机寄存器转储与驱动源码对照，确认根因由以下两个条件叠加导致：

1. **硬件电路不对称**：在 MT6368 编解码器中，左耳机 `HPL` 由左声道 `DACL` 驱动，右耳机 `HPR` 由右声道 `DACR` 驱动；而手机听筒放大器（Receiver，`RCV`）**只有挂在 `DACL`（`Voice Playback`）上的单侧分支**，`DACR` 没有对应电路（见 `kernel/linux/sound/soc/codecs/mt6368.c` 中 `RCV Mux` 路由）。当听筒核心与偏置电路异常上电时，额外偏置电流与放大器底噪仅耦合进 `DACL → HPL` 一侧。
2. **`PMIC_REG_CLEAR` 控件与 `alsactl restore` 冲突**：`mt6368.c` 中存在一个遗留调试控件 `PMIC_REG_CLEAR`：
   - 读取回调 `mt6368_pmic_reg_clear_get()` 始终返回 `0`（`Off`）；
   - 写入回调 `mt6368_rcv_dcc_set()` **完全忽略写入值**，直接绕过 DAPM 将 `MT6368_AUDDEC_ANA_CON11`（`0x2593`）写为 `0x9b`（开启听筒核心、听筒偏置并切至 `Voice Playback`），同时打开上行 MIC 偏置与 ADC/PGA 电路。
   - 系统的 `/var/lib/alsa/asound.state` 保存了 `PMIC_REG_CLEAR = Off`，每次开机 `alsa-restore` 恢复混音器状态时都会触发写入，导致听筒放大器在 DAPM 不知情的情况下持续通电。

---

## 2. 真机实测数据

### 2.1 异常状态快照

在耳机插入且未开启通话（`RCV Mux = Open`，DAPM `Receiver = Off`）时，真机读取到的关键状态：

| 观察项 | 实测值 | 说明 |
| --- | --- | --- |
| `MT6368_AUDDEC_ANA_CON11` (`0x2593`) | `0x9b` | 听筒核心、偏置及 `Voice Playback` 通路异常常开 |
| `MT6368_AUDDEC_ANA_CON1` (`0x2589`) | `0x3a` | `HPL` / `HPR` 均正常处于 `Audio Playback` |
| `MT6368_AUDDEC_ANA_CON6` / `CON7` | `0x95` / `0x15` | 正常的左右声道 DC 失调校准码（与开机日志 `after trim_code R:(0x5/0x2), L:(0x5/0x12)` 一致） |
| `MT6368_ZCD_CON3` / `CON4` (`Headset Volume`) | `0x7` / `0x7` | 左右声道模拟增益对称（`+1 dB`） |
| `ADDA_DL_CH1/2 ADDA_UL_CH*` / `Sidetone Filter Switch` | `off` | 无数字回环或侧音泄漏 |

### 2.2 真机验证

通过 debugfs 手动关闭听筒寄存器后，左耳底噪立即消失：

```sh
echo "write_reg 0x2593 0x00" | sudo tee /sys/kernel/debug/mtksocanaaudio
grep -a "MT6368_AUDDEC_ANA_CON11 =" /sys/class/sound/card0/mtk_codec_attrs/mtk_audio_codec
# 输出：[0x2593] MT6368_AUDDEC_ANA_CON11 = 0x0
```

---

## 3. 根治方案

1. **内核驱动修复（[mt6368.c](../kernel/linux/sound/soc/codecs/mt6368.c)）**：
   - 构建 Rubens 内核时排除 `PMIC_REG_CLEAR` 控件及其读写回调，其他机型保留原有控件和注册顺序。
   - 移除后，正常听筒路由仍完全由 DAPM 控件 `RCV Mux`（`mt_rcv_event()`）管理，`alsactl restore` 不会再在开机时绕过 DAPM 打开听筒放大器。
2. **清理已保存的混音器状态（可选）**：
   - 新内核启动后，`alsactl restore` 会自动忽略 `asound.state` 中已不存在的 `PMIC_REG_CLEAR` 项；也可在真机执行 `sudo alsactl store` 刷新 `/var/lib/alsa/asound.state`。
3. **重新打包与部署**：
   - 在 `workspace/build/linux-mt6895/` 重新编译内核 `Image`，并通过 `./build.sh kernel` 更新 `sysmod` 镜像后刷入或重启验证。
