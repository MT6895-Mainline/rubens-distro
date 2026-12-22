# Rubens Project Guidelines

## Commits and Verification

- 只有用户明确要求时才执行 `git commit` 或 `git push`，子模块也遵守此约定。保留 U-Boot 和其他目录中用户已有的改动，供用户自行验收。
- 本地验证使用普通镜像文件。无需生成 SHA 校验码，也无需做文件校验。
- 连接手机、在真机上启动系统或刷机，无需授权。

## Build Conventions

- 在仓库根目录通过 `./build.sh` 构建。发布镜像放在 `build/`，`workspace/build/` 只保留标准构建流程生成的中间产物、缓存和日志。根文件系统默认使用临时目录。
- `kernel/linux/` 是内核源码目录，打包逻辑和板级集成放在主仓库。
- Rubens 的板级配置、设备树覆写与内核片段必须放在 Rubens 专属文件中，严禁直接修改 Xaga 专属文件。
- 引导参数统一维护在 `boot/bootargs`。固件、内核模块和设备服务由 sysmod 提供。systemd 生成器和 ALSA UCM 的符号链接由 `rootfs/install-glue.sh` 维护。

### 临时构建与调试

- 临时构建、对照实验、一次性脚本和调试日志默认放在 `/tmp/` 下用 `mktemp -d` 创建的独立目录。
- 用 `SCRATCH` 隔离中间产物，用 `OUT_DIR` 隔离输出。默认的 `KERNEL_OUT` 和 `INITRD` 会跟随 `SCRATCH`。


## Partitions and Flashing

- 严禁写入保存出厂标识、校准数据、基带固件或崩溃记录的不可恢复分区，包括 `persist`、`nvram`、`nvdata`、`modem` 和 `expdb`。这些分区只允许只读挂载。一般 ext4 分区允许自动恢复；挂载 `nvdata` 时必须禁用日志回放（`ro,noload`）。
- 重刷根文件系统后，手机的 SSH 主机密钥会变化。重新连接该手机时绕过主机密钥检查。推荐将本机公钥添加到手机上去，便于免密登录。
- 可以在手机上运行 `sudo rubens-kernel-update.py -y -f kernel-<version>.tar.xz`。指定 `-y` 会跳过确认，暂存成功后立即重启并安装更新。

## Workspace

当前工作区的说明见 `workspace/README.md`。
