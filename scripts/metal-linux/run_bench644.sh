#!/bin/bash
# 4.INIX-644: build the C runtime and bench644.c (no Swift needed) and compare the cooperative-matrix lowering of simdgroup_matrix with the scalar chain on the
# Vulkan device the environment gives (it must offer VK_KHR_cooperative_matrix with a 16x16x16 half tile, as RADV on RDNA 3 and 4 does).
#   scripts/metal-linux/run_bench644.sh WORKDIR
set -euo pipefail
cd "$(dirname "$0")/../.."
W="$(mkdir -p "$1" && cd "$1" && pwd)"; R=scripts/metal-linux/runtime; A=docs/research/artifacts
"${CC:-cc}" -std=c11 -O2 -fPIC -shared -w -DINIX_AIR2SPV="\"$PWD/scripts/metal-linux/air2spv.py\"" -o "$W/libinixmtl.so" $R/inixmtl.c -lvulkan -lz -lm
"${CC:-cc}" -std=c11 -O2 -Wall -I $R -o "$W/bench644" scripts/metal-linux/bench644.c -L "$W" -linixmtl -lm -Wl,-rpath,"$W"
mkdir -p "$W/out"
export INIX_MTL_TMPDIR="$W" INIX_MTL_COOPMAT=1 INIX_MTL_FENCE_TIMEOUT_MS="${INIX_MTL_FENCE_TIMEOUT_MS:-10000}" MESA_SHADER_CACHE_DISABLE=true
timeout 900 "$W/bench644" $A/inix-617/libs/fx617.metallib $A/inix-617/mac-xcode26.log $A/inix-644/fx644.metallib "$W/out"
