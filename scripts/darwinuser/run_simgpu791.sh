#!/bin/bash
# Run after sourcing the iNIX consumer environment with dxrun, simulator and Swift components.
# Usage: bash scripts/darwinuser/run_simgpu791.sh WORKDIR EVIDENCE_DIR
# The Linux host needs Vulkan headers, Lavapipe, zlib, and SPIR-V tools. VK_DRIVER_FILES selects the ICD.
set -euo pipefail
cd "$(dirname "$0")/../.."
repo=$PWD
work=$(mkdir -p "$1" && realpath "$1")
evidence=$(mkdir -p "$2" && realpath "$2")
work=$(mktemp -d "$work/simgpu791.XXXXXX")
host= broker=
cleanup() {
    for pid in "$host" "$broker"; do
        if [ -n "$pid" ]; then
            kill "$pid" 2>/dev/null || true
            wait "$pid" 2>/dev/null || true
        fi
    done
    rm -rf "$work"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
mkdir -p "$work/tmp" "$work/dx-tmp"
export TMPDIR="$work/tmp" DXRUN_TMP="$work/dx-tmp" SIMHOME="$work/device"
export DXRUN_CACHE_DIR=${DXRUN_CACHE_DIR:-"$work/dxcache"} DXRUN_NO_SCOPE=1
export INIX_MTL_TMPDIR="$work/tmp" INIX_MTL_DEVICE=llvmpipe
export INIX_LLVM_DIS="$INIX_LLVM_BIN/llvm-dis" INIX_LLVM_LINK="$INIX_LLVM_BIN/llvm-link"
bundle="$INIX_SWIFT_SDKS_PATH/darwin.artifactbundle/Developer"
sdk="$bundle/Platforms/iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk"
resources="$bundle/Toolchains/XcodeDefault.xctoolchain/usr/lib/swift"
target=${INIX_SIM_TARGET:-arm64-apple-ios18.0-simulator}
oracle=docs/research/artifacts/inix-710/mac-metalrun598-xcode27.txt
src=examples/vm-runtime-fixtures/src/metalrun598.swift
softmtl=${INIX_SIM_SOFTMTL:-"$work/libinix_softmtl.dylib"}
iosurface=${INIX_IOSURFACE:-"$work/libinix_iosurface.dylib"}
{
    if [ -z "${INIX_SIM_SOFTMTL:-}" ]; then
        INIX_SIM_TARGET="$target" sh scripts/darwinuser/softmtl/build.sh --sim "$softmtl"
    fi
    if [ -z "${INIX_IOSURFACE:-}" ]; then
        INIX_SIM_TARGET="$target" sh scripts/darwinuser/iosurf/build.sh "$iosurface"
    fi
    "$INIX_CLANG" --target="$target" -isysroot "$INIX_SDK_IPHONESIMULATOR" -fuse-ld=lld \
        -fobjc-arc -Wall -Wextra -Werror -framework Foundation -framework Metal -framework IOSurface -framework PHASE \
        scripts/darwinuser/fixtures/simgpu791.m -o "$work/simgpu791"
    "$INIX_SWIFT_BIN/swiftc" -swift-version 5 -O -target "$target" -sdk "$sdk" -resource-dir "$resources" \
        -module-cache-path "$work/modules" -tools-directory "$INIX_LLVM_BIN" -use-ld=lld \
        -Xlinker -no_adhoc_codesign "$src" -o "$work/metalrun598"
    sh scripts/darwinuser/softmtl/hostbuild.sh "$work/mtlhost"
} >"$evidence/build.log" 2>&1 || { tail -30 "$evidence/build.log" >&2; exit 1; }

{
    uname -sm
    git rev-parse HEAD
    "$INIX_CLANG" --version
    "$INIX_SWIFT_BIN/swiftc" --version
    "$QEMU" --version
    sha256sum "$oracle" "$src" "$DXRUN" "$INIX_LSHOST" "$work/metalrun598" "$work/simgpu791" "$softmtl" "$iosurface"
    sha256sum "$INIX_SDK_IPHONESIMULATOR/SDKSettings.json"
    if [ -n "${SIMROOT_HOME:-}" ]; then cat "$SIMROOT_HOME/.inix-simroot"; fi
    "$INIX_LLVM_BIN/llvm-objdump" --macho --private-headers "$work/metalrun598"
} >"$evidence/provenance.log"
grep -Eq '^[[:space:]]*platform iossimulator$' "$evidence/provenance.log"

timeout -k 5 360 "$work/mtlhost" "$work/gpu" >"$evidence/mtlhost.log" 2>&1 &
host=$!
for ((i = 0; i < 100; i++)); do
    [ ! -p "$work/gpu/resp" ] || break
    kill -0 "$host"
    sleep .1
done
test -p "$work/gpu/resp"
inserts="DYLD_INSERT_LIBRARIES=$iosurface:$softmtl"
metal_rc=0
SIM_EXTRA_ENV="$inserts INIX_SOFTMTL_GPU=$work/gpu" sh scripts/darwinuser/simrun.sh 300 \
    "$work/metalrun598" "$repo/docs/research/artifacts/inix-532/oracle-xcode27" \
    "$repo/docs/research/artifacts/inix-127/oracle/wide/metal" >"$evidence/simulator-metalrun598.log" 2>&1 || metal_rc=$?
cmp_rc=0
python3 -I scripts/metal-linux/gate598.py "$oracle" "$evidence/simulator-metalrun598.log" >"$evidence/gate598.txt" || cmp_rc=$?
tail -1 "$evidence/gate598.txt"
grep -Eq '^DEVICE .*softmtl.*llvmpipe' "$evidence/simulator-metalrun598.log" || metal_rc=1
grep -Fxq 'gate598: 53 same, 0 within the documented ULP bound, 0 different or missing, 53 Mac cases' \
    "$evidence/gate598.txt" || cmp_rc=1

# mo-4zvmmv: a separate stencil texture and face culling, from the simulator's encoder to the shader executor
python3 -I scripts/metal-linux/runtime717.py "$work/passes.metallib"
SIM_EXTRA_ENV="$inserts INIX_SOFTMTL_GPU=$work/gpu" sh scripts/darwinuser/simrun.sh 60 \
    "$work/simgpu791" --passes "$work/passes.metallib" >"$evidence/passes.log" 2>&1 || { cat "$evidence/passes.log"; exit 1; }
cat "$evidence/passes.log"
grep -Fxq 'PASS stencil8 and depth32Float textures in one render pass, and face culling' "$evidence/passes.log"
grep -Fxq 'PASS visibility results of a render pass' "$evidence/passes.log"
grep -Fxq 'PASS memory of the runs that wait in one queue' "$evidence/passes.log"
grep -Fxq 'PASS argument buffer from descriptors' "$evidence/passes.log"
grep -Fxq 'PASS mipmaps' "$evidence/passes.log"
grep -Fxq 'PASS views of a BGRA10_XR texture in its other format' "$evidence/passes.log"
grep -Fxq 'PASS a PHASE engine that could not start is not tried again' "$evidence/passes.log"

# XPC file descriptors need task tokens in dxrun. sim-launch also enables them.
export DXRUN_BROKER="$work/broker.sock"
timeout -k 5 75 "$INIX_MACHBROKER" -socket "$DXRUN_BROKER" >"$evidence/machbroker.log" 2>&1 &
broker=$!
for ((i = 0; i < 100; i++)); do
    [ ! -S "$DXRUN_BROKER" ] || break
    kill -0 "$broker"
    sleep .1
done
test -S "$DXRUN_BROKER"
: >"$evidence/iosurface-apis.log"
SIM_EXTRA_ENV="DXRUN_TASKTOKENS=1 LSHOST_QUIET=1 LSHOST_SINK=com.apple.metal.simulator,com.apple.diagnosticd" \
    sh scripts/darwinuser/simrun.sh 60 "$INIX_LSHOST" "$inserts" \
    "INIX_IOSURFACE_DIR=$work/surfaces" "INIX_IOSURFACE_LOG=$evidence/iosurface-apis.log" \
    "$work/simgpu791" >"$evidence/iosurface.log" 2>&1 || { cat "$evidence/iosurface.log"; exit 1; }
cat "$evidence/iosurface.log"
for result in 'com.apple.metal.simulator bootstrap lookup' \
    'IOSurface functions with no surface' \
    'IOSurface Mach port across simulator processes and Metal plane read/write' \
    'IOSurface XPC object across simulator processes' \
    'IOSurface Mach port of a surface its sender has released' \
    'shared Metal texture across simulator processes' \
    'shared Metal event across simulator processes'; do
    grep -Fxq "PASS $result" "$evidence/iosurface.log"
done
test "$metal_rc" -eq 0 && test "$cmp_rc" -eq 0
