---
name: publish
description: >-
  Release a new version of rubens-distro compatible with rubens-kernel-update.py:
  CHANGELOG.md versioning, image builds, validation, tagging, and GitHub Release.
---

# rubens-distro 发版流程

仅在用户明确要求时才执行 `git commit`、`git tag`、`git push`；创建 GitHub Release 前必须先询问用户（用户可能选择手动创建），否则停留在本地修改、构建、校验并生成 Release Notes 草稿。

## 硬约束（自动更新器 `rubens-kernel-update.py`）

- Release 必须是 **正式 Latest**（禁 `--draft` / `--prerelease`，更新器只查 `releases/latest`）。
- Tag（`v<版本>`）须与镜像内 `/boot/rubens-version` 匹配；`CHANGELOG.md` 的 `## Unreleased` 非空时版本号会带 `+`，正式构建前必须清空。
- 更新器筛选文件名含 `kernel` 的资产（优先级 `.tar.xz` > `.tar.gz` > `.tgz` > `.tar.bz2` > `.tar.zst` > `.tar` > `.img`，不支持 `.7z`），且依赖 GitHub API 的 SHA-256 `digest`。**其他附件文件名不要含 `kernel`。**
- 压缩包须仅含一个 `kernel*.img`，解压后不超过 `cust` 分区与手机 `/run` 可用空间（`./build.sh sysmod` 默认 `resize2fs -M`）。
- 若变更了 `glue/ABI`（见 [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md)），Release 说明须提醒用 Fastboot 同批重刷 `userdata + cust`。

## 步骤

1. **检查状态**
   ```bash
   git status && git submodule status
   ```

2. **更新 `CHANGELOG.md`**
   - 将 `## Unreleased` 下的条目归入 `## <版本>` 并清空 `Unreleased`。
   - 确认推导出的版本号无 `+`：
     ```bash
     python3 -c 'import importlib.util; from pathlib import Path; s=importlib.util.spec_from_file_location("b","kernel/build-kernel-img.py"); m=importlib.util.module_from_spec(s); s.loader.exec_module(m); print(m.image_version(Path("CHANGELOG.md")))'
     ```

3. **构建产物**
   - 常规 OTA：`./build.sh initrd && ./build.sh sysmod` → `build/kernel-<版本>.{img,tar.xz}`
   - 全量发版按需加：`./build.sh boot`、`./build.sh rootfs-gnome`、`./build.sh rootfs-server`

4. **校验**
   ```bash
   debugfs -R "cat /boot/rubens-version" build/kernel-<版本>.img
   tar -tf build/kernel-<版本>.tar.xz
   ```
   按变更范围跑：`bash kernel/verify-phase1.sh`、`bash scripts/verify-rootfs.sh`、`python3 -B scripts/verify-rubens-test.py`。
   真机验证：`scp build/kernel-<版本>.tar.xz rubens@172.16.42.1:~/`，手机上跑 `sudo rubens-kernel-update.py -f ~/kernel-<版本>.tar.xz`，重启后跑 `sudo rubens-test`。

5. **发布与确认**
   - 提交并打 tag：
     ```bash
     git add CHANGELOG.md && git commit -m "chore: release v<版本>"
     git tag -a v<版本> -m "Release v<版本>"
     git push origin HEAD v<版本>
     ```
   - 生成中英文 Release Notes 到 `workspace/build/release-v<版本>-notes.md`，下载与刷机节套用 [reference/install.md](./reference/install.md)（中文在线升级用 `-p`，英文不用）。
   - **创建 Release（先询问用户是否由助手创建，用户可能手动创建）**：
     ```bash
     gh release create v<版本> --repo MT6895-Mainline/rubens-distro \
       --title "v<版本>" --notes-file workspace/build/release-v<版本>-notes.md \
       build/kernel-<版本>.tar.xz
     ```
     全量发版一并附上 `build/boot.img`、`build/kernel-<版本>.img` 与 rootfs 镜像（可压缩为 `.simg.7z`）。
   - 验证：`curl -fsSL https://api.github.com/repos/MT6895-Mainline/rubens-distro/releases/latest | head -n 40`，并在旧版本设备跑 `sudo rubens-kernel-update.py` 确认可拉取。
