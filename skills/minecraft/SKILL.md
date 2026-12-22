---
name: minecraft
description: >-
  Install, configure, and troubleshoot HMCL and Minecraft Java Edition on Rubens
  (Debian 13 arm64, Mali-G610 / Panfrost & PanVK), including Vulkan preference,
  Java 25 / OpenJFX GPU acceleration, LWJGL arm64 natives, and GNOME desktop shortcuts.
---

# Rubens 上安装与运行 Minecraft (HMCL)

在 Rubens（Debian 13 arm64，Mali-G610）上部署 HMCL 与 Minecraft Java 版的操作清单与避坑指南。

## 图形后端：优先使用 Vulkan

**当前驱动对 OpenGL 支持不好，请优先使用 Vulkan 进行游戏渲染（新版 Minecraft 原生支持 Vulkan，无需额外模组/插件）。**

在 `panvk`（Mesa `26.1.6`）+ **Iris 光影** 下，需同时设置下面两个环境变量（**仅在需要跑 Vulkan + Iris 时关键**）：

```bash
export pan_force_enable_shader_atomics=true
export VK_DRIVER_FILES=/usr/share/vulkan/icd.d/panfrost_icd.json
```

- **坑：`vertexPipelineStoresAndAtomics = false`**：Iris 的 `MixinVulkanFeatureSets` 强制要求该特性；Mesa `26.1.6` 里 `pan_force_enable_shader_atomics=true` 会把它打开（不是 `PANVK_DEBUG` 环境变量）。
- **坑：`VK_DRIVER_FILES`**：仅让 Vulkan Loader 枚举 PanVK，避免与其他 ICD 冲突。
- **固件前提**：需使用 **CSF 1.5** 版本的 `mali_csffw.bin`（仓库当前内核/固件已包含），原厂 CSF 1.1 固件会触发 `CS_INSTR_INVALID`。
- 实测参考（`26.4.1`，全屏 16 区块视距、VSync 60 Hz）：Vulkan 无光影 **55–57 FPS**，Vulkan + Complementary Reimagined **3–4 FPS**。
- 仅在必须回退 OpenGL 时，才在启动脚本中取消注释 Panfrost 版本覆写：
  ```bash
  export LIBGL_ALWAYS_SOFTWARE=0
  export MESA_GL_VERSION_OVERRIDE=3.3
  export MESA_GLSL_VERSION_OVERRIDE=330
  export GDK_BACKEND=x11
  ```
  （原生 Panfrost 默认只报告 OpenGL 3.1 Core / GLSL 1.40，不足以直接启动 MC 1.17+；Zink 在 PanVK 上可能只报告 OpenGL 2.1 compat。）

## 基础依赖

```bash
sudo apt-get update
sudo apt-get install -y \
  openjdk-25-jre \
  libglfw3 libxxf86vm1 libxcursor1 libxrandr2 libxi6 mesa-utils
```

- 确保默认 `java` 指向 OpenJDK 25（`/usr/lib/jvm/java-25-openjdk-arm64/bin/java`）。
- HMCL 首次启动会自动下载并缓存配套的 `OpenJFX 25 (linux-aarch64)`。

## 安装 HMCL 与启动脚本

### 坑 1：jar 文件名不要带版本号，也不要用软链

HMCL 的 `UpdateHandler.isFirstLaunchAfterUpgrade()` 会检查当前 jar 绝对路径是否等于 `HMCL-<VERSION>.jar`。如果命名为 `HMCL-3.17.3.jar`（即使建了 `HMCL.jar -> HMCL-3.17.3.jar` 软链，Java 仍会解析回真实路径），会误触发“升级后请重启”弹窗导致无法正常打开。

- 正确做法：直接保存为实体文件 `~/.local/share/hmcl/HMCL.jar`。

### 坑 2：JavaFX GPU 白名单会回退到 CPU 软件渲染

JavaFX 的 `ES2Pipeline` 在 Linux 上按桌面 GPU 白名单（NVIDIA / AMD / Intel）做检查，不认识 Mali / Panfrost，默认会回退到 `sw` 软件渲染。

- 必须加上 **`-Dprism.forceGPU=true`**。

推荐启动脚本 `~/.local/bin/hmcl`（记得 `chmod +x`）：

```bash
#!/usr/bin/env bash
set -euo pipefail

export LIBGL_ALWAYS_SOFTWARE=0
export GDK_BACKEND=x11
export pan_force_enable_shader_atomics=true
export VK_DRIVER_FILES=/usr/share/vulkan/icd.d/panfrost_icd.json
# 仅当必须回退 OpenGL 时取消下面两行注释：
# export MESA_GL_VERSION_OVERRIDE=3.3
# export MESA_GLSL_VERSION_OVERRIDE=330

exec /usr/lib/jvm/java-25-openjdk-arm64/bin/java \
  -Dprism.order=es2,sw \
  -Dprism.forceGPU=true \
  -Djavafx.autoproxy.disable=true \
  -jar "$HOME/.local/share/hmcl/HMCL.jar" "$@"
```

验证 HMCL 界面确实走了硬件渲染：

```bash
grep -E 'renderD128|libprism_|llvmpipe' /proc/$(pgrep -f HMCL.jar | head -n1)/maps
```

应看到 `/dev/dri/renderD128` 和 `libprism_es2.so`，且**不应**出现 `libprism_sw.so` 或 `llvmpipe`。

## 补齐 LWJGL `linux/arm64` 原生库

### 坑 3：启动即崩 `Failed to locate library: liblwjgl.so`

高版本 Minecraft（如 `26.4.1`，使用 `3.4.3-mojang`）官方包只带 `linux/x64` 的 `natives-linux.jar`；HMCL 的 ARM64 补丁机制有时只能拉到 `lwjgl-freetype`，其余核心模块全部缺失。

解决步骤（以版本 `<ver>`、LWJGL 版本 `<lwjgl_ver>` 为例，如 `26.4.1-Fabric` / `3.4.3`）：

1. 从 Maven 中央仓库下载全套 `natives-linux-arm64.jar`：
   - `lwjgl`
   - `lwjgl-freetype`
   - `lwjgl-jemalloc`
   - `lwjgl-openal`
   - `lwjgl-opengl`
   - `lwjgl-sdl`
   - `lwjgl-shaderc`
   - `lwjgl-spvc`
   - `lwjgl-stb`
   - `lwjgl-vma`
2. 将其中的 `.so` 全部解压到 `~/.minecraft/versions/<ver>/natives-linux-arm64/`。
3. 校验架构与动态依赖：
   ```bash
   file ~/.minecraft/versions/<ver>/natives-linux-arm64/*.so
   ldd ~/.minecraft/versions/<ver>/natives-linux-arm64/*.so | grep 'not found' || echo OK
   ```
4. 备份版本 JSON（`.bak`）后，在 `arguments.jvm` 和 `patches[game].arguments.jvm`（位于 `-cp` 之前）加入：
   ```text
   -Dorg.lwjgl.librarypath=/home/rubens/.minecraft/versions/<ver>/natives-linux-arm64
   ```

## 推荐 Bundle（Fabric + Iris + Complementary + FPS Display）

在最新版本 Minecraft 上按下列组合一键配齐，并注意同时解决依赖（示例以 `26.4.1` 为基准）：

| 类别 | 组件（Modrinth slug） | 已验证版本 | 放置位置 | 依赖/说明 |
| --- | --- | --- | --- | --- |
| 游戏本体 | Minecraft Java Edition | `26.4.1` | `~/.minecraft/versions/26.4.1-Fabric/` | 需 OpenJDK 25 + LWJGL `3.4.3` arm64 natives |
| 加载器 | Fabric Loader | `0.20.1` | 合并进 `26.4.1-Fabric.json` | 满足 `fpsdisplay` 的 `>=0.20.1` 要求 |
| 模组 | Fabric API（`fabric-api`） | `0.170.0+26.4.1` | `~/.minecraft/mods/` | 提供 `fabric-key-mapping-api-v1`、`fabric-lifecycle-events-v1` 等 |
| 模组 | Sodium（`sodium`） | `mc26.4-0.9.4-fabric` | `~/.minecraft/mods/` | Iris 必装依赖 |
| 模组 | Iris Shaders（`iris`） | `1.12.5+26.4.1-fabric` | `~/.minecraft/mods/` | 光影加载器 |
| 模组 | FPS Display（`fpsdisplay`） | `5.3.0+26.4` | `~/.minecraft/mods/` | `minecraft ~26.4`（兼容 `26.4.1`） |
| 模组 | RenderScale（`renderscale`） | `2.0.0-beta.2-fabric+26.4` | `~/.minecraft/mods/` | 降低 3D 渲染分辨率、保留 UI 清晰（依赖 `fabric-api` + `cloth-config`） |
| 模组 | Cloth Config（`cloth-config`） | `26.4.173+fabric` | `~/.minecraft/mods/` | FPS Display / RenderScale 配置依赖 |
| 模组 | Mod Menu（`modmenu`） | `22.0.0-rc.3` | `~/.minecraft/mods/` | FPS Display 可选配置入口 |
| 光影 | Complementary Reimagined（`complementary-reimagined`） | `r5.10.1` | `~/.minecraft/shaderpacks/` | 进入游戏后在 **视频设置 → 光影包** 中启用 |

- 下载 `.so` 时注意过滤 `.so.git` 和 `.so.sha1` 校验文件，只保留真正的 `.so` 动态库。
- 手机无网络或时钟不准（导致 APT/HTTPS 证书报错）时，先同步主机时间，再通过 Wi-Fi 或临时 SSH 反向隧道下载。

## GNOME 桌面快捷方式

### 坑 4：桌面创建了 `.desktop` 但不显示图标

系统可能未预装桌面图标扩展：

```bash
sudo apt-get install -y gnome-shell-extension-desktop-icons-ng
gsettings set org.gnome.shell enabled-extensions "['ding@rastersoft.com']"
```

- GNOME Wayland 会话下需**注销重新登录或重启一次**扩展才会加载。
- 图标从 `HMCL.jar` 提取到 `~/.local/share/icons/hicolor/256x256/apps/hmcl.png`，同时放置 `~/Desktop/HMCL.desktop`（设为可执行）和 `~/.local/share/applications/hmcl.desktop`；若提示未信任，右键「允许启动」。

