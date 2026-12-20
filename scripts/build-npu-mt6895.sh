#!/bin/bash
# SPDX-License-Identifier: MIT
# Build npu-mt6895: Debian ARM64 glibc client lib/CLI/tests, native npud
# (NeuroPilot 6), and optional Android bionic mvpud (stock MVPU 1.0).
set -euo pipefail
work=${SCRATCH:-workspace/build}/npu-mt6895
out=${OUT_DIR:-build}/npu-mt6895
host_cc=${HOST_CC:-}
if [[ -z $host_cc ]]; then
    if [[ -x ${SCRATCH:-workspace/build}/vaapi-cc ]]; then
        host_cc=$(realpath "${SCRATCH:-workspace/build}/vaapi-cc")
    elif [[ -x workspace/build/vaapi-cc ]]; then
        host_cc=$(realpath workspace/build/vaapi-cc)
    else
        host_cc=aarch64-linux-gnu-gcc
    fi
fi
tool=toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android31-clang
ndk=${ANDROID_NDK_HOME:-}
if [[ -z $ndk ]]; then
    for dir in "${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Android/Sdk}}"/ndk/* /opt/android-ndk*; do
        if [[ -x $dir/$tool ]]; then ndk=$dir; fi
    done
fi
mkdir -p "$work" "$out"
make -C src/npu-mt6895 BUILD_DIR="$(realpath -m "$work")" HOST_CC="$host_cc" all
install -m755 "$work/npud" src/npu-mt6895/daemon/run-npud \
    "$work/npu-cli" "$work/test-npu" src/npu-mt6895/tools/npu-neuropilot "$out/"
install -m644 "$work/libnpu-mt6895.so.2" "$work/libnpu-mt6895.a" \
    src/npu-mt6895/include/npu_mt6895.h src/npu-mt6895/include/npu_types.h "$out/"
ln -sfn libnpu-mt6895.so.2 "$out/libnpu-mt6895.so"
if [[ -n $ndk && -x $ndk/$tool ]]; then
    make -C src/npu-mt6895 BUILD_DIR="$(realpath -m "$work")" ANDROID_NDK_HOME="$ndk" mvpud
    install -m755 "$work/mvpud" src/npu-mt6895/daemon/run-mvpud "$out/"
    install -m644 src/npu-mt6895/systemd/mvpu-mt6895.socket src/npu-mt6895/systemd/mvpu-mt6895.service "$out/"
elif [[ ${RUBENS_REQUIRE_MVPU:-0} == 1 ]]; then
    echo 'Set ANDROID_NDK_HOME to an Android NDK for Linux to build mvpud.' >&2
    exit 1
else
    rm -f -- "$out/mvpud" "$out/run-mvpud" "$out/mvpu-mt6895.socket" "$out/mvpu-mt6895.service"
    echo 'mvpud skipped (set ANDROID_NDK_HOME to build optional stock MVPU daemon).' >&2
fi
rm -f -- "$out/npu_proto.h" "$out/libapuwareutils_v2.mtk.so"
echo "npu-mt6895 built in $out"
