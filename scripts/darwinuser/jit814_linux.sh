#!/bin/bash
# 14.INIX-814 G10: JSC's fast JIT write-protect under dxrun (fixtures/jit814.c). The commpage says SPRR, the msr of the toggle is a nop and
# the mrs reads the value JSC compares with, so MAP_JIT memory is written in place and qemu sees the rewrite.
#   bash scripts/darwinuser/jit814_linux.sh OUT_DIR [MODE...]
# The root decides: with the marker mode jit (write, call, rewrite in place, call), without it mode off (supported is 0).
# Needs INIX_CLANG, INIX_SDK_MACOSX, INIX_DARWIN_RUN (run.sh), DXRUN and DXROOT. Exit 0 when it printed "jit814: ... ok".
set -uo pipefail
OUT=${1:?out dir}; mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd)
HERE=$(cd "$(dirname "$0")" && pwd)
: "${INIX_CLANG:?}" "${INIX_SDK_MACOSX:?}" "${DXRUN:?}" "${DXROOT:?}"
RUN=${INIX_DARWIN_RUN:-$HERE/run.sh}
"$INIX_CLANG" --target=arm64-apple-macos14.0 -isysroot "$INIX_SDK_MACOSX" -fuse-ld=lld -O1 -o "$OUT/jit814" "$HERE/fixtures/jit814.c" || exit 1
# no argument: the root decides. MODE... runs those modes (jit, off, pac) instead.
# pac (G12): `autiza x0; ret` written at run time must return an unsigned pointer unchanged: dxrun turns the PAC keys off for unpac'd code.
MODES=("${@:2}")
if [ ${#MODES[@]} -eq 0 ]; then MODES=(jit); [ -e "$DXROOT/System/Library/dyld/.inix-jitperm" ] || MODES=(off); fi
rc=0
for m in "${MODES[@]}"; do
  sh "$RUN" 60 "$OUT/jit814" $m > "$OUT/$m.txt" 2>&1; echo "== rc $?" >> "$OUT/$m.txt"
  grep -E '^jit814:' "$OUT/$m.txt"
  pat="^jit814: $m.* ok\$"; [ "$m" = jit ] && pat='^jit814: supported.* ok$'
  grep -q "$pat" "$OUT/$m.txt" || { echo "jit814: $m FAILED (rc/log in $OUT/$m.txt)"; tail -n 5 "$OUT/$m.txt"; rc=1; }
done
exit $rc
