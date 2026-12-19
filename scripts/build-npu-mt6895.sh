#!/bin/bash
# SPDX-License-Identifier: MIT
# Build npu-mt6895: Debian ARM64 client lib/CLI/tests and Android bionic npud.
set -euo pipefail
tool=toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android31-clang
ndk=${ANDROID_NDK_HOME:-}
if [[ -z $ndk ]]; then
    for dir in "${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Android/Sdk}}"/ndk/* /opt/android-ndk*; do
        if [[ -x $dir/$tool ]]; then ndk=$dir; fi
    done
fi
work=${SCRATCH:-workspace/build}/npu-mt6895
out=${OUT_DIR:-build}/npu-mt6895
if [[ -z $ndk ]]; then
    if [[ ${RUBENS_REQUIRE_NPU:-0} == 1 ]]; then
        echo 'Set ANDROID_NDK_HOME to an Android NDK for Linux.' >&2
        exit 1
    fi
    rm -rf -- "$out"
    echo 'npu-mt6895 skipped. Set ANDROID_NDK_HOME to build it.' >&2
    exit 0
fi
[[ -x $ndk/$tool ]] || { echo "Missing NDK compiler $ndk/$tool" >&2; exit 1; }
host_cc=${HOST_CC:-}
if [[ -z $host_cc ]]; then
    if [[ -x ${SCRATCH:-workspace/build}/vaapi-cc ]]; then
        host_cc=$(realpath "${SCRATCH:-workspace/build}/vaapi-cc")
    else
        host_cc=aarch64-linux-gnu-gcc
    fi
fi
mkdir -p "$work" "$out"
make -C src/npu-mt6895 BUILD_DIR="$(realpath -m "$work")" HOST_CC="$host_cc" ANDROID_NDK_HOME="$ndk" all
install -m755 "$work/npud" "$work/libapuwareutils_v2.mtk.so" src/npu-mt6895/daemon/run-npud "$work/npu-cli" "$work/test-npu" "$out/"
install -m644 "$work/libnpu-mt6895.so" "$work/libnpu-mt6895.a" \
    src/npu-mt6895/include/npu_mt6895.h src/npu-mt6895/include/npu_proto.h \
    src/npu-mt6895/systemd/models.conf.example "$out/"
echo "npu-mt6895 built in $out"
