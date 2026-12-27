# Redmi K50 NPU（MT6895 APUSYS）

| 精度 | 双核 MDLA 3.0（卷积） | 单核 MVPU（OpenCL 乘加） |
|---|---:|---:|
| INT8 | 5.03 TOPS | 18.97 GOPS |
| UINT8 | 5.36 TOPS | — |
| INT16 激活 × INT8 权重 | 2.91 TOPS | — |
| INT16 | 1.52 TOPS | 24.39 GOPS |
| INT32 | — | 9.33 GOPS |
| FP16 | 1.51 TFLOPS | 22.54 GFLOPS |
| FP32 | 原生卷积编译失败 | 8.99 GFLOPS |
| FP32 输入输出，内部 FP16 | 1.21 TFLOPS | — |
| INT4 / BF16 | 模型导入失败 | — |

2026-12-27 真机实测。各精度取不同配置中最高的中位吞吐量，— 表示未测。两列负载和单位不同，不能直接相加。

[概览与测试](../src/npu-mt6895/docs/OVERVIEW.md) · [C API](../src/npu-mt6895/docs/API.md) · [MVPU OpenCL](../src/npu-mt6895/docs/MVPU.md) · [子模块 README](../src/npu-mt6895/README.md)
