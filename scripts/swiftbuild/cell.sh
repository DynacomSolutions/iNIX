#!/bin/bash
# usage: cell.sh NAME PKGDIR SDK CONFIG [ENV=VALUE...]
# Builds PKGDIR with `swift build --build-system swiftbuild --swift-sdk SDK` under a memory-limited scope.
# Env: S (scratch, default .data/.../scratch/inix-077), SWIFT_SDKS_PATH (optional, modified bundle copy).
set -u
D=${D:-${INIX_DATA:-$HOME/.inix}}; S=${S:-$D/scratch/inix-077}
export PATH=$D/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin:$PATH
N=$1; P=$2; SDK=$3; C=$4; shift 4
mkdir -p "$S/logs"; cd "$P" || exit 2
EXTRA=(); [ -n "${SWIFT_SDKS_PATH:-}" ] && EXTRA=(--swift-sdks-path "$SWIFT_SDKS_PATH")
CMD=(${SWIFT_BUILD_BIN:-swift build} --swift-sdk "$SDK" "${EXTRA[@]}" --scratch-path "$S/b-$N" --build-system swiftbuild -c "$C" -j 4 -v)
echo "${CMD[*]}" > "$S/logs/$N.cmd"
systemd-run --user --scope -q -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M nice -n 10 ionice -c3 env "$@" "${CMD[@]}" > "$S/logs/$N.log" 2>&1
echo "$N rc=$?"
