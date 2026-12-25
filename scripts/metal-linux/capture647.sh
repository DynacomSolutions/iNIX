#!/bin/bash
# 4.INIX-647: the Mac side of the texture filtering fixtures; same shape as capture617.sh. Builds examples/vm-runtime-fixtures/src/metalcorpus611.swift against Apple's Metal,
# compiles examples/vm-runtime-fixtures/src/fx647.metal and runs docs/research/artifacts/inix-647/plan.txt on it and the 4.INIX-617 corpus libraries (GPUImage3's vertex function).
# Run by xctest-oracle.yml (script=this file, runner=xcode26|xcode27). Always exits 0 so every step reports.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }   # to SECONDS CMD...
W="${RUNNER_TEMP:-/tmp}/inix647"; rm -rf "$W"; mkdir -p "$W/libs"
A=docs/research/artifacts/inix-647
echo "=== 647 HOST"; sw_vers; xcodebuild -version; shasum -a 256 "$A/plan.txt"
echo "=== 647 BUILD"; to 600 xcrun -sdk macosx swiftc -swift-version 5 -O -o "$W/run647" examples/vm-runtime-fixtures/src/metalcorpus611.swift 2>&1 | tail -30; ls -l "$W/run647" 2>&1 | tail -1
echo "=== 647 FIXTURE"; xcrun metal --version >/dev/null 2>&1 || { to 600 xcodebuild -downloadComponent MetalToolchain 2>&1 | tail -5; }
to 300 xcrun -sdk macosx metal -std=metal3.1 -mmacosx-version-min=14.0 -o "$W/libs/fx647.metallib" examples/vm-runtime-fixtures/src/fx647.metal 2>&1 | tail -20
echo "FXLIB $(xxd -p "$W/libs/fx647.metallib" | tr -d '\n')"    # Linux runs this exact library: taken from the log into the artefact directory
for f in docs/research/artifacts/inix-617/libs/*.metallib; do ln -s "$PWD/$f" "$W/libs/"; done
n=$(grep -c '^end' "$A/plan.txt")
echo "=== 647 BEGIN capture cases=$n"
for ((i = 0; i < n; i += 2)); do
  echo "=== 647 CHUNK $i"; to 300 "$W/run647" "$PWD/$A/plan.txt" "$W/libs" "$i" 2 2>&1 | grep -v '^DEVICE' ; echo "chunk $i exit ${PIPESTATUS[0]}"
done
"$W/run647" "$PWD/$A/plan.txt" "$W/libs" 0 0 2>&1 | grep '^DEVICE'
echo "=== 647 END capture"
