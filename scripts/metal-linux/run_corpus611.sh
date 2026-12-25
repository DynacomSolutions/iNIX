#!/bin/bash
# 4.INIX-611: run the public-shader corpus plan on the Vulkan device the environment gives (VK_DRIVER_FILES selects lavapipe) and compare it with the committed Mac capture.
#   scripts/metal-linux/run_corpus611.sh WORKDIR     SWIFTC and VK_DRIVER_FILES are honoured.
# Prints the per-project counts (same, near, different, ...). Fails when Linux could not run a case the Mac ran (linux-error) or lost a case the Mac has (missing):
# those are translator or runtime faults. Rounding differences are counted, not failed, until the bounds in docs/research/inix-611-metal-public-corpus.md hold on every driver.
set -u
cd "$(dirname "$0")/../.." || exit 2
W="$(mkdir -p "$1" && cd "$1" && pwd)"
A=docs/research/artifacts/inix-611
scripts/metal-linux/runtime/build.sh "$W/build" examples/vm-runtime-fixtures/src/metalcorpus611.swift >"$W/build.log" 2>&1 || { tail -30 "$W/build.log"; exit 2; }
export INIX_MTL_TMPDIR="$W"
timeout 1500 "$W/build/metalcorpus611" "$PWD/$A/plan.txt" "$PWD/$A/libs" >"$W/linux.log" 2>&1; echo "metalcorpus611 exit $?"
grep -E "^(DEVICE|SUMMARY)" "$W/linux.log" | cut -c1-200
python3 -I scripts/metal-linux/gate611.py "$A/mac-xcode26.log" "$W/linux.log" --plan "$A/plan.txt" >"$W/gate.txt"
grep -E "^(DIFFERENT|LINUX-ERROR|MISSING|project|gate611)" "$W/gate.txt" | cut -c1-240
tail -1 "$W/gate.txt" | grep -qE "linux-error 0, mac-error [0-9]+, no-output [0-9]+, missing 0$" && { echo "run_corpus611: PASS"; exit 0; }
echo "run_corpus611: FAIL"; exit 1
