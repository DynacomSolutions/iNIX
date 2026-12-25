#!/bin/bash
# 4.INIX-611: the Mac side of the public-shader gate. Builds examples/vm-runtime-fixtures/src/metalcorpus611.swift against Apple's Metal and runs the plan
# docs/research/artifacts/inix-611/plan.txt on the Xcode-built corpus libraries next to it (docs/research/artifacts/inix-611/libs, copied from the 4.INIX-540 oracle).
# The plan runs in chunks of 5 cases, each in its own process with a time limit, so a GPU fault loses one chunk only. scripts/metal-linux/gate611.py compares the log with a
# Linux run. Run by xctest-oracle.yml (script=this file, runner=xcode26|xcode27). Always exits 0 so every step reports.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }   # to SECONDS CMD...
W="${RUNNER_TEMP:-/tmp}/inix611"; rm -rf "$W"; mkdir -p "$W"
A=docs/research/artifacts/inix-611
echo "=== 611 HOST"; sw_vers; xcodebuild -version; shasum -a 256 "$A/plan.txt"
echo "=== 611 BUILD"; to 600 xcrun -sdk macosx swiftc -swift-version 5 -O -o "$W/run611" examples/vm-runtime-fixtures/src/metalcorpus611.swift 2>&1 | tail -30; ls -l "$W/run611" 2>&1 | tail -1
echo "=== 611 FIXTURE"; xcrun metal --version >/dev/null 2>&1 || { to 600 xcodebuild -downloadComponent MetalToolchain 2>&1 | tail -5; }
to 300 xcrun -sdk macosx metal -std=metal3.1 -mmacosx-version-min=14.0 -o "$A/libs/fx611.metallib" examples/vm-runtime-fixtures/src/fx611.metal 2>&1 | tail -20
echo "FXLIB $(xxd -p "$A/libs/fx611.metallib" | tr -d '\n')"    # Linux runs this exact library: taken from the log into the artefact directory
n=$(grep -c '^end' "$A/plan.txt")
echo "=== 611 BEGIN capture cases=$n"
for ((i = 0; i < n; i += 5)); do
  echo "=== 611 CHUNK $i"; to 300 "$W/run611" "$PWD/$A/plan.txt" "$PWD/$A/libs" "$i" 5 2>&1 | grep -v '^DEVICE' ; echo "chunk $i exit ${PIPESTATUS[0]}"
done
"$W/run611" "$PWD/$A/plan.txt" "$PWD/$A/libs" 0 0 2>&1 | grep '^DEVICE'
echo "=== 611 END capture"
