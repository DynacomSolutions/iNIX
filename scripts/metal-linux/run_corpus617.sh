#!/bin/bash
# 4.INIX-617: the corpus plan of 4.INIX-611 plus the cases 4.INIX-617 opened (simdgroup_matrix fixtures in both AIR forms, the Inferno stitchable functions, render-target
# reads, vertex descriptors, point sprites, short-vector function constants, the blend states and the maths fixtures), on the Vulkan device the environment gives
# (VK_DRIVER_FILES selects lavapipe), compared with the committed Mac capture.
#   scripts/metal-linux/run_corpus617.sh WORKDIR     SWIFTC and VK_DRIVER_FILES are honoured.
# Fails when Linux could not run a case the Mac ran (linux-error) or lost a case the Mac has (missing); rounding differences are counted, as in run_corpus611.sh.
set -u
cd "$(dirname "$0")/../.." || exit 2
W="$(mkdir -p "$1" && cd "$1" && pwd)"
A=docs/research/artifacts/inix-617
if [ "${INIX_CORPUS617_LIBS+set}" = set ]; then
  LIBS="$INIX_CORPUS617_LIBS"
  if [ -z "$LIBS" ] || [ ! -d "$LIBS" ] || [ -z "$(find "$LIBS" -maxdepth 1 -name '*.metallib' -print -quit 2>/dev/null)" ]; then
    echo "ERROR: INIX_CORPUS617_LIBS is set to '$LIBS', which is missing or contains no *.metallib files" >&2
    echo "run_corpus617: FAIL" >&2
    exit 1
  fi
else
  LIBS="$PWD/$A/libs"
fi
scripts/metal-linux/runtime/build.sh "$W/build" examples/vm-runtime-fixtures/src/metalcorpus611.swift >"$W/build.log" 2>&1 || { tail -30 "$W/build.log"; exit 2; }
if [ ! -d "$LIBS" ] || [ -z "$(find "$LIBS" -maxdepth 1 -name '*.metallib' -print -quit 2>/dev/null)" ]; then
  n_cases=$(grep -c '^case ' "$A/plan.txt" || true)
  echo "SKIP: precompiled Apple metallib corpus absent at $LIBS ($n_cases planned cases skipped; clean OSS tree contains no committed Apple metallibs)"
  echo "run_corpus617: SKIP ($n_cases precompiled Apple oracle cases absent; runtime build OK)"
  exit 0
fi
export INIX_MTL_TMPDIR="$W" INIX_MTL_FENCE_TIMEOUT_MS="${INIX_MTL_FENCE_TIMEOUT_MS:-60000}"
timeout 2400 "$W/build/metalcorpus611" "$PWD/$A/plan.txt" "$LIBS" >"$W/linux.log" 2>&1; echo "metalcorpus611 exit $?"
grep -E "^(DEVICE|SUMMARY)" "$W/linux.log" | cut -c1-200
python3 -I scripts/metal-linux/gate611.py "$A/mac-xcode26.log" "$W/linux.log" --plan "$A/plan.txt" >"$W/gate.txt"
grep -E "^(DIFFERENT|LINUX-ERROR|MISSING|project|gate611)" "$W/gate.txt" | cut -c1-240
tail -1 "$W/gate.txt" | grep -qE "linux-error 0, mac-error [0-9]+, no-output [0-9]+, missing 0$" && { echo "run_corpus617: PASS"; exit 0; }
echo "run_corpus617: FAIL"; exit 1
