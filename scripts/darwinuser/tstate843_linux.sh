#!/bin/bash
# 10.INIX-843: fixtures/tstate843.c (thread_suspend, thread_get_state, thread_resume) under dxrun, as a macOS program (darwin-run) and as
# an iOS simulator program (sim-run), each compared with the Mac record (tstate843_eq.py; docs/research/artifacts/inix-843/).
#   bash scripts/darwinuser/tstate843_linux.sh OUT_DIR    (the consumer entry's environment: env.sh of the setup action)
# Exit 0 when both are without DIFF.
set -uo pipefail
OUT=${1:?out dir}; mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd)
HERE=$(cd "$(dirname "$0")" && pwd)
: "${INIX_CLANG:?}" "${INIX_SDK_MACOSX:?}" "${INIX_SDK_IPHONESIMULATOR:?}" "${INIX_DARWIN_RUN:?}" "${INIX_SIM_RUN:?}"
MAC=${TS843_MAC:-$HERE/../../docs/research/artifacts/inix-843/mac-oracle-ts-43690277165.txt}
"$INIX_CLANG" --target=arm64-apple-macos14.0 -isysroot "$INIX_SDK_MACOSX" -fuse-ld=lld -O1 -fblocks -o "$OUT/tstate843" "$HERE/fixtures/tstate843.c" || exit 1
"$INIX_CLANG" --target=arm64-apple-ios17.0-simulator -isysroot "$INIX_SDK_IPHONESIMULATOR" -fuse-ld=lld -O1 -fblocks -o "$OUT/tstate843-sim" "$HERE/fixtures/tstate843.c" || exit 1
mkdir -p "$OUT/simhome"
timeout 300 "$INIX_DARWIN_RUN" 240 "$OUT/tstate843" > "$OUT/host.txt" 2>&1; echo "== rc $?" >> "$OUT/host.txt"
SIMHOME=$OUT/simhome timeout 300 "$INIX_SIM_RUN" 240 "$OUT/tstate843-sim" > "$OUT/sim.txt" 2>&1; echo "== rc $?" >> "$OUT/sim.txt"
rc=0
python3 -I "$HERE/tstate843_eq.py" "$MAC" host "$OUT/host.txt" || rc=1
python3 -I "$HERE/tstate843_eq.py" "$MAC" sim "$OUT/sim.txt" || rc=1
grep -h "dxrun: thread_suspend" "$OUT/host.txt" "$OUT/sim.txt" | head -5
exit $rc
