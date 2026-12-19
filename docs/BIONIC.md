# Rubens Bionic 运行环境

Debian glibc 进程无法直接加载 Android bionic `.so`。sysmod 在 `/mnt/sysmod/bionic` 提供了精简的 Android 14 bionic 骨架，并配套两个工具：

| 工具 | 源码 | 用途 |
| --- | --- | --- |
| `rubens-bionic-run` | [`glue/scripts/rubens-bionic-run`](../glue/scripts/rubens-bionic-run) | 通用零拷贝启动器，按需在私有名空间中运行自定义 bionic 程序/服务 |
| `rubens-bionic` | [`glue/tools/rubens-bionic`](../glue/tools/rubens-bionic) | 只读探测原厂 `vendor/bin/` 可执行文件（`teei_daemon`、`ccci_*`） |

两个工具本身均为**非常驻进程**，不运行时占用 0 内存；其中 `rubens-bionic` 链接到 `/usr/local/bin/`，`rubens-bionic-run` 仅作为内部脚本保留在 `/mnt/sysmod/glue/scripts/`。

## `rubens-bionic-run`

```sh
/mnt/sysmod/glue/scripts/rubens-bionic-run [选项...] -- <bionic二进制> [参数...]
```

| 选项 | 说明 |
| --- | --- |
| `--vendor-lib NAME` | 将 `/run/rubens-vendor/lib64/<NAME>` 只读 bind mount 到 `/vendor/lib64/<basename>`（支持 `mt6895/foo.so` 等相对路径，可重复） |
| `--vendor-dir DIR` | 将 `/run/rubens-vendor/<DIR>` 只读 bind mount 到 `/vendor/<DIR>`（可重复） |
| `--dev NAME` | bind mount `/dev/<NAME>`（`urandom`/`random`/`zero`/`null` 默认挂载，可重复） |
| `--bind SRC:DST[:ro]` | 将宿主 `SRC` bind mount 到 chroot 内绝对路径 `DST`（默认 `rw`，可重复） |
| `--env KEY=VAL` | 向 bionic 进程透传环境变量（可重复） |

### 工作方式

1. 复用 `/mnt/sysmod/glue/scripts/rubens-vendor-firmware` 的 `liblp` 解析逻辑，定位 `super` 中当前槽位的 `system` EROFS 分区并只读 loop 挂载。
2. 全部采用**零拷贝 `mount --bind`**（不把 `.so` 拷贝到 tmpfs）：
   - `/mnt/sysmod/bionic/{apex,linkerconfig,system/bin}` 与 `system/lib64`（来自 stock `system`）只读挂载；
   - 按白名单只读挂载指定的 `--vendor-lib` / `--vendor-dir` 和目标二进制；
   - 在私有名空间内对库/可执行文件执行 `mount -o remount,bind,ro,nosuid,nodev,exec`，绕开宿主 `/run/rubens-vendor` 的 `noexec`（宿主挂载本身保持不变）。
3. 进程退出后清理临时挂载点与目录；若由 `systemd` socket 激活（保留 `LISTEN_FDS` / `LISTEN_PID`），则直接 `exec chroot`，退出时由 `PrivateMounts=yes` / `PrivateTmp=yes` 自动回收。

### 示例

启动一个只加载 Neuron 库的 bionic 服务（参考 [`src/npu-mt6895/daemon/run-npud`](../src/npu-mt6895/daemon/run-npud)）：

```sh
sudo /mnt/sysmod/glue/scripts/rubens-bionic-run \
    --vendor-lib libapu_mdw.so \
    --vendor-lib mt6895/libneuron_runtime.5.so \
    --vendor-dir etc/camera \
    --dev apusys --dev dma_heap \
    -- /path/to/bionic-prog --arg
```

配合 `systemd` 实现 **0 常驻按需加载**：

- `.socket` 负责监听并配置用户组权限（如 `SocketGroup=video`, `SocketMode=0660`）；
- `.service` 设置 `PrivateMounts=yes`、`PrivateTmp=yes`、`NoNewPrivileges=yes`、`LimitCORE=0`；
- 服务端实现空闲超时自退出，退出后命名空间、挂载点与页缓存引用一并释放。

> **安全边界**：共用的是启动器而非一个大而全的常驻 daemon。每个需要特权设备（如 `/dev/apusys`）的服务应独立进程、独立声明 `--dev` 和 `--vendor-lib` 白名单；不要把不同权限的安卓库合并到同一个 root 进程。

## `rubens-bionic`

仅用于以 `nobody`（`65534:65534`）只读检查原厂可执行文件的依赖和帮助输出：

```sh
sudo rubens-bionic list ccci_fsd
sudo rubens-bionic run teei_daemon -h
```

## 注意事项

- 重建 bionic 骨架：设置 `RUBENS_STOCK_SUPER=<factory super.img>` 后执行 `./build.sh bionic`（产物 `workspace/build/rubens-bionic.tar.xz` 优先于仓库预置包）。
- `systemd` 启用 `PrivateTmp=yes` 时，服务进程看不到宿主 `/tmp/` 下的测试文件；临时部署测试应放在 `/run/` 或 `/mnt/sysmod/`。
- `rubens-bionic-run` 拒绝含 `..` 或绝对路径的 `--vendor-lib` / `--vendor-dir`，并校验 `realpath` 位于 `/run/rubens-vendor/` 下。
