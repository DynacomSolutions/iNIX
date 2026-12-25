#!/bin/bash
# 4.INIX-617: the Mac side of the simdgroup_matrix and remaining-refusal gate; same shape as capture611.sh. Builds examples/vm-runtime-fixtures/src/metalcorpus611.swift against Apple's Metal and runs the plan
# docs/research/artifacts/inix-617/plan.txt on the Xcode-built corpus libraries next to it (docs/research/artifacts/inix-617/libs, copied from the 4.INIX-540 oracle).
# The plan runs in chunks of 5 cases, each in its own process with a time limit, so a GPU fault loses one chunk only. scripts/metal-linux/gate611.py compares the log with a
# Linux run. Run by xctest-oracle.yml (script=this file, runner=xcode26|xcode27). Always exits 0 so every step reports.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }   # to SECONDS CMD...
W="${RUNNER_TEMP:-/tmp}/inix617"; rm -rf "$W"; mkdir -p "$W"
mkdir -p docs/research/artifacts/inix-617/libs
A=docs/research/artifacts/inix-617
echo "=== 617 HOST"; sw_vers; xcodebuild -version; shasum -a 256 "$A/plan.txt"
echo "=== 617 BUILD"; to 600 xcrun -sdk macosx swiftc -swift-version 5 -O -o "$W/run617" examples/vm-runtime-fixtures/src/metalcorpus611.swift 2>&1 | tail -30; ls -l "$W/run617" 2>&1 | tail -1
echo "=== 617 FIXTURE"; xcrun metal --version >/dev/null 2>&1 || { to 600 xcodebuild -downloadComponent MetalToolchain 2>&1 | tail -5; }
to 300 xcrun -sdk macosx metal -std=metal3.1 -mmacosx-version-min=14.0 -o "$A/libs/fx617.metallib" examples/vm-runtime-fixtures/src/fx617.metal 2>&1 | tail -20
to 300 xcrun -sdk macosx metal -std=metal4.0 -mmacosx-version-min=26.0 -o "$A/libs/fx617b.metallib" examples/vm-runtime-fixtures/src/fx617.metal 2>&1 | tail -20
echo "FXLIBB $(xxd -p "$A/libs/fx617b.metallib" | tr -d '\n')"   # the same source through Metal 4's headers, whose matrix intrinsics take other arguments
echo "FXLIB $(xxd -p "$A/libs/fx617.metallib" | tr -d '\n')"    # Linux runs this exact library: taken from the log into the artefact directory
echo "=== 617 STITCH"   # a kernel around each of the corpus's stitchable functions, linked with the function's own AIR
mkdir -p "$A/libs/mac"
for src in "$A"/stitch/*.metal; do
  b="$(basename "$src" .metal)"
  to 120 xcrun -sdk macosx metal -std=metal4.0 -mmacosx-version-min=26.0 -c -o "$W/$b.wrap.air" "$src" 2>&1 | tail -5
  to 120 xcrun -sdk macosx metal -std=metal4.0 -mmacosx-version-min=26.0 -o "$A/libs/mac/$b.metallib" "$W/$b.wrap.air" "$A/stitch/$b.air" 2>&1 | tail -5
  ls -l "$A/libs/mac/$b.metallib" 2>&1 | tail -1
done
n=$(grep -c '^end' "$A/plan.txt")
echo "=== 617 BEGIN capture cases=$n"
for ((i = 0; i < n; i += 5)); do
  echo "=== 617 CHUNK $i"; to 300 "$W/run617" "$PWD/$A/plan.txt" "$PWD/$A/libs" "$i" 5 2>&1 | grep -v '^DEVICE' ; echo "chunk $i exit ${PIPESTATUS[0]}"
done
"$W/run617" "$PWD/$A/plan.txt" "$PWD/$A/libs" 0 0 2>&1 | grep '^DEVICE'
echo "=== 617 END capture"
