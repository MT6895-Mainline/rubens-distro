#!/usr/bin/env bash
set -euo pipefail
usage() {
    echo 'Usage: ./build.sh [--tmp|--no-tmp] {bionic|initrd|boot|linux|libcamera|libspa-libcamera|npu-mt6895|kernel|sysmod|rootfs-gnome|rootfs-server|all|clean}'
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
        bionic|initrd|boot|linux|libcamera|libspa-libcamera|npu-mt6895|kernel|sysmod|rootfs-gnome|rootfs-server|all|clean)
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
    RUBENS_BASE=$SCRATCH/base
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
    local out=$SCRATCH/uboot img=$OUT_DIR/boot.img stamp=$SCRATCH/uboot/.build-stamp
    local head dirty key cross dtb default_cross
    case "$(uname -m)" in
        aarch64|arm64) default_cross= ;;
        *) default_cross=aarch64-linux-gnu- ;;
    esac
    cross=${CROSS_COMPILE-$default_cross}
    head=$(git -C uboot rev-parse HEAD 2>/dev/null || echo unknown)
    if [[ -n $(git -C uboot status --porcelain 2>/dev/null) ]]; then dirty=dirty; else dirty=clean; fi
    key="${head}:${dirty}:${cross}:standalone-v4"
    if [[ $dirty == clean && -s $img && -s $out/u-boot-nodtb.bin && -f $stamp && $(cat "$stamp") == "$key" ]]; then
        echo "[cache hit] uboot (${head:0:12})"
        return 0
    fi
    mkdir -p -- "$out" "$OUT_DIR"
    rm -f -- "$out/u-boot-nodtb.bin.gz" "$out/uboot-payload" "$out/rubens-md.dtb" "$stamp"
    make -C uboot O="$out" CROSS_COMPILE="$cross" rubens_defconfig
    make -C uboot O="$out" CROSS_COMPILE="$cross" -j"$(nproc)" \
        ENV_FILE="$DISTRO/uboot/board/xiaomi/rubens/rubens.env" u-boot-nodtb.bin
    dtb=$out/rubens-md.dtb
    cp -f "$out/arch/arm/dts/mt6895-xiaomi-rubens.dtb" "$dtb"
    # LK populates its MD1 handoff only when it sees a mediatek,mddriver node in the trailing DTB.
    if ! fdtget -p "$dtb" /soc/mddriver >/dev/null 2>&1 &&
       ! fdtget -p "$dtb" /mddriver >/dev/null 2>&1; then
        fdtput -c "$dtb" /mddriver
        fdtput -t s "$dtb" /mddriver compatible mediatek,mddriver
        fdtput -t i "$dtb" /mddriver mediatek,md_id 0
        fdtput -t i "$dtb" /mddriver mediatek,md_generation 6298
    fi
    gzip -n -c "$out/u-boot-nodtb.bin" > "$out/u-boot-nodtb.bin.gz"
    cat "$out/u-boot-nodtb.bin.gz" "$dtb" > "$out/uboot-payload"
    mkbootimg --header_version 4 --kernel "$out/uboot-payload" --output "$img"
    printf '%s\n' "$key" > "$stamp"
    fix_owner "$img" "$stamp"
}
cmd_linux() (
    local ksrc=${KERNEL_SRC:-$DISTRO/kernel/linux}
    local kmake=(make -C "$ksrc" O="$KERNEL_OUT" ARCH=arm64 LLVM=1)
    local lockfd config
    mkdir -p "$KERNEL_OUT"
    # Keep the same Image, device tree and modules throughout packaging.
    exec {lockfd}< "$KERNEL_OUT"
    flock -x "$lockfd"

    # Expand defconfig separately so only the Rubens configuration can
    # populate include/config/auto.conf, even after a partial clean.
    config=$(mktemp "$KERNEL_OUT/.config.rubens.XXXXXXXX")
    trap 'rm -f -- "$config" "$config.old"' EXIT
    export KCONFIG_CONFIG=.config
    "${kmake[@]}" KCONFIG_CONFIG="$config" KCONFIG_AUTOCONFIG=/dev/null defconfig
    KCONFIG_CONFIG=$config "$ksrc/scripts/kconfig/merge_config.sh" -m -Q -O "$KERNEL_OUT" \
        "$config" "$ksrc/arch/arm64/configs/rubens.config"
    # Kconfig preserves the timestamp of an unchanged .config.
    "${kmake[@]}" KCONFIG_ALLCONFIG="$config" alldefconfig
    # Kconfig silently drops Rust Binder if the host toolchain is incomplete.
    if grep -qx 'CONFIG_ANDROID_BINDER_IPC_RUST=y' "$config" &&
       ! grep -qx 'CONFIG_ANDROID_BINDER_IPC_RUST=y' "$KERNEL_OUT/.config"; then
        "${kmake[@]}" rustavailable
        echo 'Rubens requires CONFIG_ANDROID_BINDER_IPC_RUST=y. Check the Rust Kconfig dependencies.' >&2
        exit 1
    fi
    "${kmake[@]}" -j"$(nproc)" Image dtbs modules
    if [[ ${1:-} == sysmod ]]; then
        package_sysmod
    fi
)
package_sysmod() {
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
    libcamera|libspa-libcamera) bash scripts/build-libcamera.sh "$target" ;;
    npu-mt6895)
        RUBENS_REQUIRE_NPU=1 bash scripts/build-npu-mt6895.sh ;;
    kernel|sysmod) cmd_linux sysmod ;;
    rootfs-gnome|rootfs-server) cmd_rootfs "${target#rootfs-}" ;;
    all) cmd_initrd; cmd_boot; cmd_linux sysmod; cmd_rootfs gnome; cmd_rootfs server ;;
    clean) cmd_clean ;;
esac
