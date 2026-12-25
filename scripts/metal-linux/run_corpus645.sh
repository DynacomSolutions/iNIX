#!/bin/bash
# 4.INIX-645: the tessellation cases (sample-metal's Tessellation sample drawn with drawPatches, docs/research/artifacts/inix-645/plan.txt) on the Vulkan device the environment
# gives (VK_DRIVER_FILES selects lavapipe), compared with the committed Mac capture.
#   scripts/metal-linux/run_corpus645.sh WORKDIR     SWIFTC and VK_DRIVER_FILES are honoured.
# Fails when Linux could not run a case the Mac ran (linux-error) or lost a case (missing).
set -u
cd "$(dirname "$0")/../.." || exit 2
W="$(mkdir -p "$1" && cd "$1" && pwd)"
A=docs/research/artifacts/inix-645
if [ "${INIX_CORPUS617_LIBS+set}" = set ]; then
  LIBS="$INIX_CORPUS617_LIBS"
  if [ -z "$LIBS" ] || [ ! -d "$LIBS" ] || [ -z "$(find "$LIBS" -maxdepth 1 -name '*.metallib' -print -quit 2>/dev/null)" ]; then
    echo "ERROR: INIX_CORPUS617_LIBS is set to '$LIBS', which is missing or contains no *.metallib files" >&2
    echo "run_corpus645: FAIL" >&2
    exit 1
  fi
else
  LIBS="$PWD/docs/research/artifacts/inix-617/libs"
fi
scripts/metal-linux/runtime/build.sh "$W/build" examples/vm-runtime-fixtures/src/metalcorpus611.swift >"$W/build.log" 2>&1 || { tail -30 "$W/build.log"; exit 2; }
if [ ! -d "$LIBS" ] || [ -z "$(find "$LIBS" -maxdepth 1 -name '*.metallib' -print -quit 2>/dev/null)" ]; then
  n_cases=$(grep -c '^case ' "$A/plan.txt" || true)
  echo "SKIP: precompiled Apple metallib corpus absent at $LIBS ($n_cases planned tessellation cases skipped; clean OSS tree contains no committed Apple metallibs)"
  echo "run_corpus645: SKIP ($n_cases precompiled Apple oracle cases absent; runtime build OK)"
  exit 0
fi
export INIX_MTL_TMPDIR="$W" INIX_MTL_FENCE_TIMEOUT_MS="${INIX_MTL_FENCE_TIMEOUT_MS:-60000}"
timeout 900 stdbuf -oL -eL "$W/build/metalcorpus611" "$PWD/$A/plan.txt" "$LIBS" >"$W/linux.log" 2>&1; rc=$?; echo "metalcorpus611 exit $rc"
if [ "$rc" != 0 ]; then
    echo "--- why metalcorpus611 stopped (linux.log)"
    grep -nE "LLVM ERROR|Assertion|assert|Fatal|fatal|abort|Unreachable|unreachable|error:|Crashed|crashed" "$W/linux.log" | head -30 | cut -c1-300
    n=$(grep -nm1 -E "crashed|Crashed" "$W/linux.log" | cut -d: -f1); [ -n "$n" ] && sed -n "$((n > 20 ? n - 20 : 1)),$((n + 80))p" "$W/linux.log" | cut -c1-300
fi
grep -E "^(DEVICE|SUMMARY|ERROR)" "$W/linux.log" | cut -c1-240
python3 -I scripts/metal-linux/gate611.py "$A/mac-xcode26.log" "$W/linux.log" --plan "$A/plan.txt" >"$W/gate.txt"
grep -vE "^SAME" "$W/gate.txt" | cut -c1-240
tail -1 "$W/gate.txt" | grep -qE "linux-error 0, mac-error 0, no-output 0, missing 0$" && { echo "run_corpus645: PASS"; exit 0; }
echo "run_corpus645: FAIL"; exit 1
