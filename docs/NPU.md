# Redmi K50 的 NPU（MT6895 APUSYS）

Redmi K50（`rubens`）的[天玑 8100](https://www.mediatek.com/zh-cn/products/smartphones/mediatek-dimensity-8100) 集成了第五代 NPU 580。当前 Linux 驱动已在真机上验证两个 MDLA 核心的卷积计算、原厂 Neuron 模型推理和空闲内存回收。固件还报告了一个 MVPU 核心，尚未验证它的计算功能。

| 想确认什么 | 在手机上运行 | 是否唤醒 NPU |
| --- | --- | --- |
| 驱动、设备节点和原厂库是否就绪 | `sudo rubens-test npu` | 否 |
| 180 MiB 工作内存是否已释放 | `sudo cat /sys/kernel/debug/mt6895-apu-vlm-bytes` | 否 |
| 调度、DMA-BUF 和空闲回收是否正常 | [编译自测程序](#linux-selftest)后运行 `sudo ~/apusys --idle` | 是 |
| MDLA 计算结果是否正确 | [运行原厂卷积测试](#mdla-test) | 是 |

## 在手机上做只读自检

```sh
rubens-test --list
sudo rubens-test npu
cat /sys/bus/platform/devices/1901[05]000.iommu/power/runtime_status
sudo cat /sys/kernel/debug/mt6895-apu-vlm-bytes
```

[`npu` 自检分区](../glue/tools/checks/npu.sh)核对 `/dev/apusys` 的设备号和驱动绑定、代码与数据两个 IOMMU、系统 DMA 堆、邮箱中断、看门狗中断，以及原厂 `libapu_mdw.so` 和 `libneuron_runtime.5.so`。完整自检也包含这一分区。它不会打开设备或提交任务，因此即使全部通过，仍需单独验证计算结果。

空闲稳定后，两个 IOMMU 应分别显示 `suspended`，工作内存应显示 `0`。正在计算时显示 `active` 属于正常状态。计数器需要挂载 debugfs，读取时需要 root 权限。若 `--list` 没有列出 `npu`，请检查当前 sysmod 是否包含新版自检脚本。

## 硬件与驱动如何协作

引导程序 LK 在进入 Linux 之前加载并保护 APU 固件。应用通过 `/dev/apusys` 提交命令。[Linux 驱动](../kernel/linux/drivers/misc/mediatek/apusys/)将缓冲区映射到设备地址空间，通过邮箱通知 APU 控制处理器。固件调度计算核心，任务完成后通过中断通知 Linux。

| 组件 | 在 Rubens 上的作用 |
| --- | --- |
| MDLA × 2 | 执行卷积等神经网络算子。两个独立客户端可以并发提交，固件决定任务在哪个核心运行。 |
| MVPU × 1 | 面向视觉算法的可编程 DSP。当前驱动没有实现受保护的 MVPU 会话。 |
| IOMMU 0 和 1 | `19010000.iommu` 服务于 32 位代码地址域，`19015000.iommu` 服务于 34 位数据地址域。 |
| Reviser | 管理 15 个本地内存窗口，每个窗口需要 12 MiB 的 DRAM 后备空间。 |

驱动实现了 [APUSYS v2 用户接口](../kernel/linux/include/uapi/linux/mtk_apusys.h)的一个子集，包括设备发现、主存 DMA-BUF 分配和映射、命令提交。当前命令调用同步等待，成功时返回已完成的 `sync_file`。系统 SRAM 分配和可选的 `UTIL` 操作尚未实现。打开设备和提交命令需要 `CAP_SYS_RAWIO`，只使用可信程序、模型和命令缓冲区。

### 自动休眠和 180 MiB 工作内存

**应用可以一直持有文件描述符。** 固件按任务是否空闲决定何时断电，驱动根据断电确认和待处理请求决定何时释放物理页。手机保持亮屏也能完成这个过程。

| 阶段 | Reviser 实际占用 | 驱动行为 |
| --- | --- | --- |
| 开机、驱动绑定 | 0 | 预留设备虚拟地址，供固件跨休眠复用。 |
| 首次打开、查询能力、映射用户缓冲区 | 0 | 首次打开会启动固件并查询设备。 |
| 首次提交计算或回收后再次提交 | 188743680 字节（180 MiB） | 分配清零的内存页，映射到预留地址。 |
| 固件确认断电且持续空闲约 1 秒 | 0 | 驱动解除映射并归还物理页。 |

这 1 秒从**固件确认断电**开始计算。真机首次启动 APU 后约 30 秒才进入深度休眠。后续任务可以自动唤醒设备，回收后的首个请求会多出重新分配内存的耗时。计数器只统计 Reviser 后备页，固件通信、日志和 MVPU 抢占缓冲区合计约 1.7 MiB，应用自身的 DMA-BUF 另计。

## 构建与安装

NPU 支持由 [Rubens 内核配置](../kernel/linux/arch/arm64/configs/rubens.config)和[专属设备树](../kernel/linux/arch/arm64/boot/dts/mediatek/mt6895-rubens-apusys.dtsi)启用。按[构建说明](BUILDING.md)准备环境，在仓库根目录构建。若需保留完整相机 ISP 功能，用 [`./build.sh kernel-isp`](CAMERA.md) 替换第二步。

```sh
./build.sh initrd
./build.sh kernel
grep -E '^CONFIG_MTK_(APUSYS_MT6895|IOMMU_MT6895)=' \
    "${KERNEL_OUT:-${SCRATCH:-workspace/build}/linux-mt6895}/.config"
```

预期配置为 `CONFIG_MTK_APUSYS_MT6895=m` 和 `CONFIG_MTK_IOMMU_MT6895=y`。构建脚本会沿用已有的 `.config`。如果旧配置缺少 NPU，可以在构建前设置 `export SCRATCH=$(mktemp -d /tmp/rubens-build.XXXXXXXX)` 并执行 `unset KERNEL_OUT INITRD`，让新构建目录使用最新配置。

将生成的普通镜像复制到手机，按[系统更新说明](../README.md#系统更新update)用 `sudo rubens-kernel-update.py -f <镜像路径>` 更新 `cust`。无需重刷根文件系统。系统将原厂 vendor 只读挂载到 `/run/rubens-vendor`，请保留匹配的原厂分区。

<a id="linux-selftest"></a>

## Linux 命令和内存回收测试

仓库的[内核自测程序](../kernel/linux/tools/testing/selftests/mtk-apusys/apusys.c)可以独立运行。下面在 Linux 电脑上使用 sysmod 构建准备好的 Debian arm64 交叉编译器。通过 Wi-Fi 传输时，把 USB 网络地址换成手机的实际地址。

```sh
work=$(mktemp -d /tmp/rubens-apusys.XXXXXXXX)
mkdir -p "$work/include/linux"
cp kernel/linux/include/uapi/linux/mtk_apusys.h "$work/include/linux/"
make -C kernel/linux/tools/testing/selftests/mtk-apusys \
    OUTPUT="$work" KHDR_INCLUDES="-I$work/include" \
    CC="${SCRATCH:-$PWD/workspace/build}/vaapi-cc"
scp "$work/apusys" rubens@172.16.42.1:
```

在手机上选择一种模式。扩展模式包含基础测试。执行前停止其他推理客户端，等待工作内存降到 0。

```sh
sudo ~/apusys          # 基础测试，7 项
sudo ~/apusys --idle   # 包含空闲回收测试，共 12 项
```

基础测试会提交固件调度器的样例任务，检查返回值和完成通知。扩展模式还会保持设备打开，等待工作内存回收，再通过同一描述符提交任务，最后关闭设备并再次检查回收。若看到 `SKIP`，请根据提示检查权限、debugfs 和其他客户端。

<a id="mdla-test"></a>

## MDLA 卷积验证

要验证真实计算结果，使用内核自带的 [MDLA 启动程序](../kernel/linux/tools/testing/selftests/mtk-apusys/mdla-test.c)调用 K50 原厂 `libmdla_ut.so`。在 Linux x86-64 电脑上将 `ANDROID_NDK_HOME` 指向 NDK 安装目录，从仓库根目录编译。

```sh
work=$(mktemp -d /tmp/rubens-mdla.XXXXXXXX)
"$ANDROID_NDK_HOME/toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android31-clang" -O2 \
    kernel/linux/tools/testing/selftests/mtk-apusys/mdla-test.c \
    -ldl -o "$work/mdla-test"
scp "$work/mdla-test" rubens@172.16.42.1:
```

在手机上使用 `/mnt/sysmod/bionic` 的临时副本作为 `$runtime`，将程序放入 `vendor/bin/`。按[原厂测试库清单](../kernel/linux/tools/testing/selftests/mtk-apusys/README.rst)放入匹配的 `libmdla_ut.so`、`libapu_mdw.so` 和 `libdmabufheap.so`。在独立挂载命名空间中为该环境提供 `proc`、`/dev/apusys` 和 DMA 堆，再执行以下命令。

```sh
sudo chroot "$runtime" /vendor/bin/mdla-test -f Test -l 60 -d 5
```

检查输出中是否出现 `conv2d_uint8`、`Verify pattern 60 times : success` 和零退出码。单进程可能一直使用 core0。要验证双核，请并发运行多个进程，检查各进程的输出比对结果和 `ran on core0`、`ran on core1` 记录。

## 开发自己的推理程序

天玑 8100 支持 [NeuroPilot 5](https://developer.mediatek.com/ai/6423c8b6c612745b3a4baa2c.html)。使用匹配版本的 Neuron SDK 在电脑上将 TFLite 模型编译为 `.dla`，再用手机端 Neuron Runtime 加载。仓库不附带 `ncc-tflite`。下列命令是 [Neuron SDK 工具链文档](https://developer.mediatek.com/ai/64254ccbf55b040d6989a99a.html)中的 MDLA 3.0 目标用法，使用前请确认 SDK 版本和算子支持。

```sh
ncc-tflite model.tflite -o model.dla --arch=mdla3.0
```

1. 在 ARM64 Android 进程中用 `NeuronRuntimeV2_create` 加载模型，查询输入和输出的数量、字节数。原厂 `libneuron_runtime.5.so` 依赖 Android bionic，Debian 的 glibc 应用可以通过 Unix socket 调用独立的推理进程。
2. 按模型约定的布局、数据类型、量化比例和零点准备原始张量。输入文件不带图片或数组文件头。字节数相同的张量也可能有不同的布局。
3. 调用 `NeuronRuntimeV2_run`，把结果和同一输入的参考输出比较。连续处理视频帧时复用运行时和缓冲区，分别记录首次调用和连续调用的耗时。结束时调用 `NeuronRuntimeV2_release`。

本地开发示例位于 `workspace/mt6895-neuron/`。Git 忽略了 `workspace/`，新克隆的仓库不包含这组脚本。已有示例时，按该目录的 `README.md` 配置 Android NDK、SSH 和 `lpdump`。前两次运行使用原厂相机模型，最后一次使用自己的模型和原始输入。

```sh
cd workspace/mt6895-neuron
./run.sh --info
./run.sh --zeros
./run.sh --model /path/to/model.dla /path/to/input0.bin
```

## 真机记录与排障

2026-12-19 在 Redmi K50、Debian 13 arm64 和内核 `7.3.6-g0232485b3123` 上完成验证。

| 检查 | 结果 |
| --- | --- |
| 只读自检 | 临时挂载新版脚本，NPU 8 项通过，邮箱中断次数不变，两个 IOMMU 保持休眠。 |
| Linux 自测 | `--idle` 12 项通过，工作内存从 0 增到 180 MiB 后回到 0。 |
| MDLA 卷积 | 4 个进程各跑 60 次，两个核心均执行过任务，240 次输出比对全部通过。 |
| 原厂相机模型 | 单输入 2097152 字节，单输出 1572864 字节。相同输入可重复得到相同输出，改变输入后结果随之变化。未验证模型的业务精度。 |

以下命令可在手机上查看内核版本、设备权限、中断次数和探测日志。

```sh
uname -r
ls -l /dev/apusys
grep -E 'apu-mbox|apu-wdt' /proc/interrupts
sudo dmesg | grep -Ei 'mt6895-apusys|19010000.iommu|19015000.iommu'
```

- **找不到设备时**，检查当前内核的 `mtk-apusys.ko`、Rubens DTB 和 sysmod 是否匹配。首次打开前没有固件版本日志是正常现象。
- **看门狗触发或应答超时后**，驱动会停止接受任务，并保留可能仍被 DMA 访问的内存。保存日志后重启手机恢复。固件原始日志位于 `/sys/kernel/debug/mt6895-apu-log`，包含二进制记录和文本。
- **冷启动时**，固件曾报告对 `0x1903d000` 的 NoC 写访问触发 DEVAPC 告警。后续唤醒未复现，原因仍待查明。
