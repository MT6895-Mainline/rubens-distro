#!/usr/bin/env bash
set -euo pipefail
usage() {
    echo 'Usage: ./build.sh [--tmp|--no-tmp] {bionic|initrd|boot|linux|libcamera|libcamera-npu|libspa-libcamera|npu-mt6895|kernel|sysmod|kernel-isp|rootfs-gnome|rootfs-server|all|clean}'
    echo 'The bionic target reads the Android 14 factory super.img from RUBENS_STOCK_SUPER.'
    echo 'Set KERNEL_SRC to build a Linux worktree. Use a separate SCRATCH for each worktree.'
    echo 'Rootfs builds use /tmp by default. --no-tmp retains the trees under SCRATCH/rootfs.'
}
target=
use_tmp=1
for arg in "$@"; do
    case $arg in
        --tmp) use_tmp=1 ;;
        --no-tmp) use_tmp=0 ;;
        --help|-h|help) usage; exit 0 ;;
        bionic|initrd|boot|linux|libcamera|libcamera-npu|libspa-libcamera|npu-mt6895|kernel|sysmod|kernel-isp|rootfs-gnome|rootfs-server|all|clean)
            [[ -z $target ]] || { usage >&2; exit 2; }
            target=$arg ;;
        *) usage >&2; exit 2 ;;
    esac
done
[[ -n $target ]] || { usage >&2; exit 2; }
cd -- "$(dirname -- "$0")"
DISTRO=$PWD
OUT_DIR=$(realpath -m "${OUT_DIR:-$DISTRO/build}")
SCRATCH=$(realpath -m "${SCRATCH:-$DISTRO/workspace/build}")
if [[ -z ${RUBENS_BASE:-} ]]; then
    if [[ -d $SCRATCH/base ]]; then RUBENS_BASE=$SCRATCH/base
    elif [[ -d $DISTRO/../sirius-distro/workspace/build/base ]]; then RUBENS_BASE=$DISTRO/../sirius-distro/workspace/build/base
    else RUBENS_BASE=$SCRATCH/base; fi
fi
RUBENS_BASE=$(realpath -m "$RUBENS_BASE")
RUBENS_MIRROR=${RUBENS_MIRROR:-https://mirrors.tuna.tsinghua.edu.cn}
KERNEL_OUT=$(realpath -m "${KERNEL_OUT:-$SCRATCH/linux-mt6895}")
TAG=$(date +%Y%m%d)
export OUT_DIR SCRATCH RUBENS_BASE RUBENS_MIRROR KERNEL_OUT
export TMPDIR=${TMPDIR:-$SCRATCH/tmp}
mkdir -p "$OUT_DIR" "$SCRATCH" "$TMPDIR"
as_root() {
    local key
    local settings=()
    for key in OUT_DIR SCRATCH RUBENS_BASE RUBENS_WORK RUBENS_USER RUBENS_GROUPS RUBENS_AUDIO_PKGS \
        RUBENS_VULKAN_PKGS RUBENS_MESA_BACKPORTS RUBENS_MESA_PKGS RUBENS_BASE_PKGS RUBENS_BASE_UNITS \
        RUBENS_MIRROR RUBENS_SECURITY_MIRROR INITRD KERNEL_OUT; do
        if [[ -v $key ]]; then settings+=("$key=${!key}"); fi
    done
    if (( EUID == 0 )); then env -u TMPDIR "$@"; else
        # Preserve a password override in the environment, outside argv and logs.
        sudo --preserve-env=RUBENS_PASS env -u TMPDIR "${settings[@]}" "$@"
    fi
}
fix_owner() {
    if (( EUID == 0 )) && [[ -n ${SUDO_UID:-} ]]; then
        local f
        for f in "$@"; do
            if [[ -e $f ]]; then chown "$SUDO_UID:${SUDO_GID:-$SUDO_UID}" "$f"; fi
        done
    fi
}
cmd_initrd() (
    local work stage cmd output=$SCRATCH/initrd.cpio.gz
    work=$(mktemp -d "$SCRATCH/initrd.XXXXXX")
    trap 'rm -rf -- "$work"' EXIT
    stage=$work/tree
    cp -a "$DISTRO/boot/initrd/initramfs" "$stage"
    mkdir -p "$stage"/{dev,proc,sys,run,newroot,etc}
    cp "$DISTRO/boot/bootargs" "$stage/etc/rubens-bootargs"
    python3 "$DISTRO/firmware/stage.py" --stage "$stage/lib/firmware"
    for cmd in sh awk cat chmod cp cut dmesg grep ifconfig ip killall ln ls mkdir mount mv od sed sleep switch_root telnetd tr udhcpd umount uname; do
        ln -s busybox "$stage/bin/$cmd"
    done

    cd "$stage"
    find . -exec touch -h -d @0 -- {} +
    find . -print0 | LC_ALL=C sort -z |
        cpio --null -o -H newc --owner=0:0 --renumber-inodes --ignore-devno --quiet |
        gzip -n -9 > "$work/initrd.cpio.gz"
    chmod 644 "$work/initrd.cpio.gz"
    mv -f "$work/initrd.cpio.gz" "$output"
    fix_owner "$output"
    echo "$output"
)
cmd_boot() {
    OUT="$SCRATCH/uboot" IMG="$OUT_DIR/boot.img" uboot/rubens-build.sh
    fix_owner "$OUT_DIR/boot.img"
}
cmd_linux() {
    local ksrc=${KERNEL_SRC:-$DISTRO/kernel/linux}
    if [[ ! -f $KERNEL_OUT/.config ]]; then
        mkdir -p "$KERNEL_OUT"
        make -C "$ksrc" O="$KERNEL_OUT" ARCH=arm64 LLVM=1 defconfig
        "$ksrc/scripts/kconfig/merge_config.sh" -m -O "$KERNEL_OUT" \
            "$KERNEL_OUT/.config" "$ksrc/arch/arm64/configs/rubens.config"
        make -C "$ksrc" O="$KERNEL_OUT" ARCH=arm64 LLVM=1 olddefconfig
    fi
    make -C "$ksrc" O="$KERNEL_OUT" ARCH=arm64 LLVM=1 -j"$(nproc)" Image dtbs modules
}
# Both camera projects target the same ARM64 ABI.
cmd_camera_component() (
    local component=$1 sdk=$SCRATCH/libcamera
    local cross=()
    if [[ -n ${LIBCAMERA_CROSS_FILE:-} ]]; then
        cross=(--cross-file "$LIBCAMERA_CROSS_FILE")
    elif [[ $(uname -m) != aarch64 ]]; then
        if [[ ! -f $sdk/clang-arm64.ini ]]; then
            sdk=$DISTRO/../sirius-distro/workspace/build/libcamera
        fi
        [[ -f $sdk/clang-arm64.ini ]] || { echo 'Set LIBCAMERA_CROSS_FILE to an arm64 Meson cross file.' >&2; exit 1; }
        cross=(--cross-file "$sdk/clang-arm64.ini")
        if [[ -x $sdk/venv/bin/meson ]]; then export PATH="$sdk/venv/bin:$PATH"; fi
    fi
    case $component in
        libcamera) bash scripts/build-libcamera.sh "${cross[@]}" ;;
        libspa-libcamera)
            if [[ -z ${LIBCAMERA_SDK:-} && ! -f $SCRATCH/libcamera/sdk/lib/libcamera.so ]]; then
                bash scripts/build-libcamera.sh "${cross[@]}"
            fi
            bash src/libspa-libcamera/build.sh "${cross[@]}" ;;
    esac
)
cmd_kernel() {
    cmd_linux
    python3 "$DISTRO/scripts/ensure-vaapi-cc.py"
    python3 kernel/build-kernel-img.py
    if [[ -n ${OUT:-} ]]; then fix_owner "$OUT" "${OUT%.img}.tar.xz"
    else fix_owner "$OUT_DIR"/kernel-*.{img,tar.xz}; fi
}
cmd_rootfs() (
    local flavor=$1 name=debian-trixie-rubens-$1-$TAG
    [[ -d $RUBENS_BASE ]] || { echo "Missing Debian trixie arm64 tree: $RUBENS_BASE" >&2; exit 1; }
    [[ -s ${INITRD:-$SCRATCH/initrd.cpio.gz} ]] || { echo 'Run ./build.sh initrd first' >&2; exit 1; }
    if (( use_tmp )); then RUBENS_WORK=$(mktemp -d /tmp/rubens-rootfs.XXXXXX)
    else RUBENS_WORK=$(realpath -m "${RUBENS_WORK:-$SCRATCH/rootfs}"); fi
    export RUBENS_WORK
    mkdir -p "$RUBENS_WORK" "$SCRATCH/logs"
    fix_owner "$RUBENS_WORK" "$SCRATCH/logs"
    # Keep a retained tree stable through packing, including simultaneous invocations.
    exec {lockfd}< "$RUBENS_WORK"
    flock -x "$lockfd"
    local log=$SCRATCH/logs/rootfs-$flavor-$TAG.log
    echo "Rootfs staging: $RUBENS_WORK"
    echo "Build log: $log"
    trap 'rc=$?; fix_owner "$log"; if ((rc)); then echo "Retained $RUBENS_WORK after failure. See $log" >&2; fi' EXIT
    as_root unshare --mount --propagation private -- "$DISTRO/rootfs/rubens-device.sh" "$flavor" 2>&1 | tee "$log"
    as_root env TMPDIR="$RUBENS_WORK/tmp" unshare --mount --propagation private -- \
        "$DISTRO/rootfs/pack-image.sh" "$RUBENS_WORK/debian-trixie-$flavor" "$OUT_DIR" "$name" 2>&1 | tee -a "$log"
    fix_owner "$OUT_DIR/$name.simg"
    if (( use_tmp )); then as_root rm -rf --one-file-system -- "$RUBENS_WORK"; fi
)
cmd_clean() {
    # Keep the base, external references, prepared kernel and other boot experiments.
    local path input mountlist
    local clean=("$SCRATCH/uboot" "$SCRATCH/rootfs/debian-trixie-gnome" "$SCRATCH/rootfs/debian-trixie-server")
    if [[ -d $SCRATCH/rootfs ]]; then
        exec {lockfd}< "$SCRATCH/rootfs"
        flock -x "$lockfd"
    fi
    mountlist=$(findmnt -ln -o TARGET)
    for path in "${clean[@]}"; do
        [[ -e $path ]] || continue
        for input in "$RUBENS_BASE" "${KERNEL_OUT:-$SCRATCH/linux-mt6895}"; do
            input=$(realpath -m "$input")
            [[ $input != "$path" && $input != "$path/"* && $path != "$input/"* ]] ||
                { echo "Clean path overlaps input: $path" >&2; return 1; }
        done
        if awk -v r="$path" '$0==r || index($0,r"/")==1 {seen=1} END{exit !seen}' <<< "$mountlist"; then
            echo "Mounted build tree: $path" >&2; return 1
        fi
        if [[ $path == "$SCRATCH/rootfs/"* ]]; then as_root rm -rf --one-file-system -- "$path"
        elif ! rm -rf --one-file-system -- "$path"; then as_root rm -rf --one-file-system -- "$path"; fi
    done
    rm -f -- "$SCRATCH/initrd.cpio.gz" "$OUT_DIR/boot.img" "$OUT_DIR"/kernel-*.{img,tar.xz} "$OUT_DIR"/debian-trixie-rubens-{gnome,server}-*.simg
}
fix_owner "$OUT_DIR" "$SCRATCH" "$TMPDIR"
case $target in
    bionic)
        as_root unshare --mount --propagation private -- "$DISTRO/bionic/prepare-runtime" \
            "${RUBENS_STOCK_SUPER:?set to the Rubens OS2 Android 14 stock super.img}" "$SCRATCH" ;;
    initrd) cmd_initrd ;;
    boot) cmd_boot ;;
    linux) cmd_linux ;;
    libcamera|libspa-libcamera) cmd_camera_component "$target" ;;
    libcamera-npu)
        # Keep the alias building both libcamera and the unified NPU runtime.
        cmd_camera_component libcamera
        RUBENS_REQUIRE_NPU=1 bash scripts/build-npu-mt6895.sh ;;
    npu-mt6895)
        RUBENS_REQUIRE_NPU=1 bash scripts/build-npu-mt6895.sh ;;
    kernel-isp)
        export RUBENS_FULL_ISP=1 OUT=${OUT:-$OUT_DIR/kernel-rubens-isp.img}
        cmd_camera_component libcamera
        LIBCAMERA_SDK="$SCRATCH/libcamera/sdk" cmd_camera_component libspa-libcamera
        cmd_kernel ;;
    kernel|sysmod) cmd_kernel ;;
    rootfs-gnome|rootfs-server) cmd_rootfs "${target#rootfs-}" ;;
    all) cmd_initrd; cmd_boot; cmd_kernel; cmd_rootfs gnome; cmd_rootfs server ;;
    clean) cmd_clean ;;
esac
