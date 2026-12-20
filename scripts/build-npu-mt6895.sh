#!/bin/bash
# SPDX-License-Identifier: MIT
# Build npu-mt6895: Debian ARM64 glibc client lib/CLI/tests and native npud (NeuroPilot 6).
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
mkdir -p "$work" "$out"
make -C src/npu-mt6895 BUILD_DIR="$(realpath -m "$work")" HOST_CC="$host_cc" all
install -m755 "$work/npud" src/npu-mt6895/daemon/run-npud \
    "$work/npu-cli" "$work/test-npu" src/npu-mt6895/tools/npu-neuropilot "$out/"
install -m644 "$work/libnpu-mt6895.so" "$work/libnpu-mt6895.a" \
    src/npu-mt6895/include/npu_mt6895.h src/npu-mt6895/include/npu_types.h "$out/"
rm -f -- "$out/npu_proto.h" "$out/libapuwareutils_v2.mtk.so"
echo "npu-mt6895 built in $out"
