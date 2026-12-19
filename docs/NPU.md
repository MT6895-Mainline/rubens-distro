# Redmi K50 NPU（MT6895 APUSYS）

Redmi K50（`rubens` / 天玑 8100）集成第五代 NPU 580：MDLA×2、MVPU×1。Linux 驱动（`mtk-apusys.ko`）和统一系统级运行时（`npu-mt6895`）已打通双核 MDLA 卷积、`.dla` 推理、相机降噪流、MVPU 常规 OpenCL 1.2 计算以及空闲内存回收。

## 快速自检

```sh
sudo rubens-test npu                                                # 只读检查（不唤醒 NPU）
cat /sys/bus/platform/devices/1901[05]000.iommu/power/runtime_status # 空闲应为 suspended
sudo cat /sys/kernel/debug/mt6895-apu-vlm-bytes                     # 空闲应为 0
```

## 架构

```text
Debian 应用（glibc，video 组，免 sudo）
  └─ libnpu-mt6895 / npu-cli / libcamera
       │  SOCK_SEQPACKET + SCM_RIGHTS (DMA-BUF fd)
       ▼  /run/npu-mt6895/npu.sock  (root:video 0660, systemd socket 激活)
npud（bionic，root / CAP_SYS_RAWIO，独占 /dev/apusys，空闲 30s 自退出）
  ├─ .dla 后端：libneuron_runtime.5.so（buffer=NULL, fd>=0 零拷贝直传）
  ├─ .tflite 后端：libtflite_mtk.so（ANeuroPilotTFLite 直跑 Neuron/MDLA，免 ncc-tflite）
  ├─ 相机流后端：libneuron_adapter_mgvi.so（内置 rubens-preview-nr，持久缓冲 + boost=100）
  └─ MVPU 后端：libmvpu_runtime.so（懒加载 OpenCL 1.2，非安全路径）
       │  由 glue/scripts/rubens-bionic-run 按需拉起
       ▼  私有名空间 + 只读 mount --bind（零拷贝引用 stock system/vendor）
/dev/apusys（mtk-apusys.ko）→ APU 固件 → MDLA×2 / MVPU×1
```

- **权限**：`mdw_open()` / `mdw_ioctl()` 强制要求 `CAP_SYS_RAWIO` 且接收原始命令缓冲区，因此 `/dev/apusys` 保持 `0600 root:root`；普通应用通过 `video` 组 socket 访问，无需 `sudo`，也不加载 Android `.so`。
- **零拷贝 bionic 环境**：[`rubens-bionic-run`](../glue/scripts/rubens-bionic-run)（见 [BIONIC.md](BIONIC.md)）与 NPU 解耦，可供任意安卓库复用。所有系统/原厂库均通过 `mount --bind -o ro` 挂载（仅在私有名空间内 `remount,bind,ro,exec` 以绕开宿主 `/run/rubens-vendor` 的 `noexec`），不往 tmpfs 拷贝 `.so`，进程退出即自动销毁命名空间。
- **按需常驻**：无客户端时只有 `systemd` 监听 socket，内存占用为 0；连接建立时拉起 `npud`，所有客户端断开满 `--idle-timeout`（默认 30 s）后自动退出释放模型和挂载。

### 硬件与 180 MiB 工作内存

| 组件 | 说明 |
| --- | --- |
| MDLA × 2 | 神经网络卷积算子，固件调度双核并发 |
| MVPU × 1 | 可编程视觉 DSP；常规 OpenCL 1.2 走非安全路径（未实现受保护会话） |
| IOMMU 0 / 1 | `19010000.iommu`（32 位代码域）/ `19015000.iommu`（34 位数据域） |
| Reviser | 15 × 12 MiB = 180 MiB DRAM 后备页（`mt6895-apu-vlm-bytes`） |

- 开机/打开/查询/映射时 VLM 为 `0`；首次提交计算后分配 180 MiB。
- 固件确认断电（冷启动首次约 30 s）且空闲满 1 s 后自动回收至 `0`。固件通信、日志和 MVPU 抢占缓冲另占约 1.7 MiB。
- 驱动仅实现 [APUSYS v2 接口](../kernel/linux/include/uapi/linux/mtk_apusys.h) 子集（同步命令等待、主存 DMA-BUF），不含系统 SRAM 分配和 `UTIL` ioctl。

## 系统级运行时 `npu-mt6895`

源码位于子模块 [`src/npu-mt6895/`](../src/npu-mt6895/)（`MT6895-Mainline/npu-mt6895`），提供统一 daemon、C 客户端库 `libnpu-mt6895`、`npu-cli`、`test-npu` 和 `systemd` 单元。

### 构建与 sysmod 路径

```sh
./build.sh npu-mt6895    # 产物 → build/npu-mt6895/（需 Android NDK + vaapi-cc）
./build.sh kernel-isp    # 或 ./build.sh kernel，自动将 NPU 运行时与 socket 单元打入 cust
```

打包后位于 sysmod：

| 路径 | 用途 |
| --- | --- |
| `/mnt/sysmod/glue/scripts/rubens-bionic-run` | 通用零拷贝 bionic 启动器（供内部服务调用，不暴露到 `/usr/local/bin/`） |
| `/mnt/sysmod/glue/libexec/npu-mt6895/` | `npud`、`libapuwareutils_v2.mtk.so`（垫片）、`run-npud`、`npu-cli`、`test-npu` |
| `/mnt/sysmod/glue/lib/libnpu-mt6895.so{,.1}` | Debian ARM64 C 客户端库（头文件在 `glue/include/`） |
| `/mnt/sysmod/glue/npu-mt6895/models.conf` | 可信模型清单（若存在 `/etc/npu-mt6895/models.conf` 则优先使用） |
| `/mnt/sysmod/glue/units/npu-mt6895.{socket,service}` | 由生成器自动启用到 `sockets.target` |

### 使用示例

客户端无需 `sudo`（需在 `video` 组）：

```sh
npu-cli list
npu-cli info camera-sample
npu-cli run camera-sample --zeros            # 或传入原始无头二进制 input0.bin ...
test-npu /run/npu-mt6895/npu.sock camera-sample
```

模型清单格式：`<model_id> <chroot内绝对路径>`。客户端只能按 ID 打开已登记模型，拒绝任意路径。

`npu-mt6895` C API 见 [`npu_mt6895.h`](../src/npu-mt6895/include/npu_mt6895.h)：
- `.dla` / `.tflite` 推理：`npu_connect` → `npu_open` → `npu_get_info` → `npu_alloc_dmabuf` → `npu_run` → `npu_close`（`.tflite` 自动按后缀路由，需在非 Android 环境挂载 `libapuwareutils_v2.mtk.so` 垫片且 `npud` 提供 `ro.build.version.sdk=31` 回退）
- 低延迟持久流（如 `rubens-preview-nr`）：`npu_stream_open` → `npu_stream_run`（无每帧 `SCM_RIGHTS` / `mmap`）
- MVPU OpenCL 1.2：`npu_cl_build` → `npu_cl_run`（`memfd` 传源码，DMA-BUF 传缓冲区参数，`npu_req` ABI 保持 104 字节不变）

路径与后端开关：`npud` 支持 `--dma-heap`、`--runtime-lib`、`--tflite-lib`、`--adapter-lib`、`--mvpu-lib`、`--disable-mvpu`；`run-npud` 支持 `RUBENS_BIONIC_RUN`、`NPU_MODELS_CONF`、`NPU_VENDOR_LIBS`、`NPU_ENABLE_MVPU=0`，并自动挂载 `models.conf` 引用的 `/vendor/<dir>` 与宿主模型目录。

### 编译自己的 `.dla`

天玑 8100 使用 NeuroPilot 5（仓库不附带 `ncc-tflite`）：

```sh
ncc-tflite model.tflite -o model.dla --arch=mdla3.0
```

按模型约定的布局、dtype、scale 和 zero_point 准备原始输入张量；输出按相同参数反量化后与参考结果比对。

## 内核构建与更新

要求 `CONFIG_MTK_APUSYS_MT6895=m`、`CONFIG_MTK_IOMMU_MT6895=y`（见 [rubens.config](../kernel/linux/arch/arm64/configs/rubens.config) 与 [mt6895-rubens-apusys.dtsi](../kernel/linux/arch/arm64/boot/dts/mediatek/mt6895-rubens-apusys.dtsi)）。

```sh
./build.sh initrd
./build.sh kernel-isp    # 含完整相机 ISP 与 npu-mt6895；纯 NPU 可用 ./build.sh kernel
sudo rubens-kernel-update.py -f <镜像路径>
```

构建脚本会沿用旧 `.config`；如缺少 NPU 配置，用 `export SCRATCH=$(mktemp -d /tmp/rubens-build.XXXXXXXX) && unset KERNEL_OUT INITRD` 重建。

## 专项测试

### Linux 内核自测

```sh
work=$(mktemp -d /tmp/rubens-apusys.XXXXXXXX)
mkdir -p "$work/include/linux"
cp kernel/linux/include/uapi/linux/mtk_apusys.h "$work/include/linux/"
make -C kernel/linux/tools/testing/selftests/mtk-apusys \
    OUTPUT="$work" KHDR_INCLUDES="-I$work/include" \
    CC="${SCRATCH:-$PWD/workspace/build}/vaapi-cc"
scp "$work/apusys" rubens@<手机IP>:
# 手机上运行（--idle 前停止其他客户端并等 vlm=0）：
sudo ~/apusys          # 7 项基础测试
sudo ~/apusys --idle   # 12 项含空闲回收测试
```

### MDLA 卷积验证

用 NDK 编译 [`mdla-test.c`](../kernel/linux/tools/testing/selftests/mtk-apusys/mdla-test.c)，配合原厂 `libmdla_ut.so`、`libapu_mdw.so`、`libdmabufheap.so` 在独立 bionic chroot 运行：

```sh
sudo chroot "$runtime" /vendor/bin/mdla-test -f Test -l 60 -d 5
```

多进程并发可验证 `ran on core0` 与 `ran on core1` 均通过比对。

### MVPU OpenCL 1.2 验证

MT6895 的 MVPU 保护区间需要用 32 位表示结束地址（不含该地址）。当 4 KiB 缓冲区落在 `0xfffff000` 时，结束地址为 `0x100000000`，实测原厂运行时提交的保护区间表没有覆盖这一页。[APUSYS 驱动](../kernel/linux/drivers/misc/mediatek/apusys/apu.c)已在分配前限制代码域的 DMA 地址上界，避开最后一页。34 位数据域保持原有范围。

原厂 `vendor/lib64/` 自带 `libmvpu_runtime.so` 和 `libmvpu_clc_cl_compiler.so`（运行时输出 `Security Flow is disable on this platform`），常规 OpenCL 任务直接走 `/dev/apusys` 非安全路径（安全批处理未测）。

- 从匹配的 `system_a`、`vendor_a` 递归收集依赖库；`libunwindstack.so` 需 `system_a` 同版本 `libbase.so` 等基础库（仅在临时目录覆盖，不改 `/mnt/sysmod`）。
- 拦截 `ioctl(APU_MDW_IOCTL_CMD)` 可核对子命令 `type=6`（`APU_MVPU`）及 `ip_time`、`driver_time`、`ret`。
- 注意：MVPU OpenCL 报告 `MaxWG=64`；一维 `global_work_size=65536` 返回 `-63`（`CL_INVALID_GLOBAL_WORK_SIZE`），`16384` 正常。

## 真机验证记录

Redmi K50 · Debian 13 arm64 · 内核 `7.3.6-g0232485b3123` · 固件 `181a72740919`（Reviser `0x200`，15 contexts，MDLA×2，MVPU×1），2026-12-19：

| 项目 | 结果 |
| --- | --- |
| 只读自检 | `rubens-test npu` 8 项通过，IOMMU 保持 `suspended` |
| Linux 自测 | `--idle` 12 项通过，VLM `0 → 180 MiB → 0` |
| MDLA 卷积 | 4 进程各 60 次，双核均调度，240 次比对通过 |
| MVPU OpenCL | `ioctl` 确认为 `type=6`。`vec_mix`（16384×int32）10+3 轮、`matmul_f32`（64×64、32×32）均 0 误差（`max_abs_err=0`）。稳态 `vec_mix` `ip_time` 896–904 µs、`total_us` 1204–1491 µs；`64×64` 矩阵乘 `ip_time` 12957 µs、`total_us` 13661 µs；回收后首轮约 46.5–46.8 ms，空闲 ~2.9 s 回收至 `vlm=0` |
| `npu-mt6895` | 非 root `rubens` 免 `sudo` 通过 `systemd` socket 按需激活与空闲退出（四后端同开峰值 74.4 MiB → 0；旧版三后端测试峰值 125.7 MiB → 0，仅 MDLA 47.5 MiB → 0）。`.dla` 直传 `buffer=NULL, fd>=0` 生效，`npud` 自身开销从 3.24 ms 降至 0.24 ms（端到端中位数 41.97 → 38.84 ms），`camera-sample` 与原厂 `infer.c` SHA-256 完全一致（`e1db6069…`）。原厂 `AIHDR.dla`（`types=[2]`，稳态 1.824 ms，输入变化输出变化）、`scene_detection.dla`（混合 `EDMA→MDLA→EDMA` `types=[4,2,4]`，2.46–3.84 ms）均通过；`run-npud` 已挂齐 `libmvpu*_pub.so` 与 `libmvpuop_mtk_{cv,nn}.so`。标准 `.tflite`（`conv-u8`，`1×64×64×4` UINT8 `CONV_2D`）免 `ncc-tflite` 直跑 MDLA 3.0：`ioctl` 确认为 `types=[2]`，元数据 `dtype=1 rank=4 dims=[1,64,64,4]`，`16384/16384` 与 CPU half-up 参考逐字节一致（`max_diff=0`），稳态 `476–780 µs`（冷启动唤醒 `53.6 ms`）。内置 `rubens-preview-nr` 流 `DC=100`、`last=1123–1678 µs`；MVPU OpenCL `vec_mix`（16384×int32）0 误差 |
| 中断 / 看门狗 | `apu-wdt` 始终为 `0`，无 timeout / fault |

未测项：整机 `s2idle` 休眠唤醒、受保护/安全 MVPU 批处理、四摄预览与第二 `.dla` 客户端并发、含真实 `type=6` 算子的混合 `.dla`（手机现有 `AIHDR.dla` 实测仅 `types=[2]`；`SR144*256.dla` 多 I/O `run` 返回 `4`、`neuron_detection.mdla3_0` `create` 返回 `4`）。

## 排障

```sh
uname -r && ls -l /dev/apusys
grep -E 'apu-mbox|apu-wdt' /proc/interrupts
sudo dmesg | grep -Ei 'mt6895-apusys|19010000.iommu|19015000.iommu'
sudo journalctl -u npu-mt6895.service --no-pager -n 40
```

- **找不到 `/dev/apusys`**：核对 `mtk-apusys.ko`、Rubens DTB 与 sysmod 是否匹配；首次打开前无固件版本日志属正常。
- **看门狗或超时后停止响应**：驱动会锁死并保留 DMA 内存以防踩踏，保存 `/sys/kernel/debug/mt6895-apu-log` 后重启恢复。
- **冷启动 DEVAPC 告警**：固件曾报告一次对 `0x1903d000` 的 NoC 写告警，后续唤醒未复现，原因待查。
