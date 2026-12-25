#!/bin/bash
# usage: build-cell.sh NAME BACKEND(native|swiftbuild) SDK CONFIG SDKS_PATH [extra swift build args...]
# Builds examples/apple-macros with NO plugin flag; the macro plugin comes from the copied bundle in SDKS_PATH.
# Env: S (scratch, default .data/.../scratch/inix-098), DEVELOPER_DIR for the swiftbuild backend,
#      SWIFT_BUILD_BIN (default `swift build`; the patched 3.INIX-077 swift-build for backend swiftbuild).
set -u
D=${D:-${INIX_DATA:-$HOME/.inix}}; S=${S:-$D/scratch/inix-098}
R=$(cd "$(dirname "$0")/../.." && pwd)
export PATH=$D/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin:$PATH
N=$1; BK=$2; SDK=$3; C=$4; SP=$5; shift 5
mkdir -p "$S/logs"; cd "$R/examples/apple-macros" || exit 2
CMD=(${SWIFT_BUILD_BIN:-swift build} --swift-sdks-path "$SP" --swift-sdk "$SDK" --build-system "$BK" --scratch-path "$S/b-$N" -c "$C" -j 4 -v "$@")
echo "${CMD[*]}" > "$S/logs/$N.cmd"
systemd-run --user --scope -q -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M timeout 1500 nice -n19 "${CMD[@]}" > "$S/logs/$N.log" 2>&1
echo "$N rc=$?"
