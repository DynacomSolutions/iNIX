#!/bin/bash
# 10.INIX-714: the Mac side of the translator fixtures for CoreRE's and MPSImage's constructs; same shape as capture647.sh. Builds
# examples/vm-runtime-fixtures/src/metalcorpus611.swift against Apple's Metal, compiles each examples/vm-runtime-fixtures/src/fx714?.metal on its own (a refused construct
# costs only its own file) and runs docs/research/artifacts/inix-714/plan.txt on them.
# Run by xctest-oracle.yml (script=this file, runner=xcode26|xcode27). Always exits 0 so every step reports.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }   # to SECONDS CMD...
W="${RUNNER_TEMP:-/tmp}/inix714"; rm -rf "$W"; mkdir -p "$W/libs"
A=docs/research/artifacts/inix-714
echo "=== 714 HOST"; sw_vers; xcodebuild -version; shasum -a 256 "$A/plan.txt"
echo "=== 714 BUILD"; to 600 xcrun -sdk macosx swiftc -swift-version 5 -O -o "$W/run714" examples/vm-runtime-fixtures/src/metalcorpus611.swift 2>&1 | tail -30; ls -l "$W/run714" 2>&1 | tail -1
xcrun metal --version >/dev/null 2>&1 || { to 600 xcodebuild -downloadComponent MetalToolchain 2>&1 | tail -5; }
for f in a b c d e f; do
  echo "=== 714 FIXTURE fx714$f"
  to 300 xcrun -sdk macosx metal -std=metal3.1 -mmacosx-version-min=14.0 -o "$W/libs/fx714$f.metallib" "examples/vm-runtime-fixtures/src/fx714$f.metal" 2>&1 | tail -20
  [ -f "$W/libs/fx714$f.metallib" ] && echo "FXLIB fx714$f $(xxd -p "$W/libs/fx714$f.metallib" | tr -d '\n')"    # Linux runs this exact library (reality710.py-style extraction)
done
n=$(grep -c '^end' "$A/plan.txt")
echo "=== 714 BEGIN capture cases=$n"
for ((i = 0; i < n; i += 4)); do
  echo "=== 714 CHUNK $i"; to 300 "$W/run714" "$PWD/$A/plan.txt" "$W/libs" "$i" 4 2>&1 | grep -v '^DEVICE' ; echo "chunk $i exit ${PIPESTATUS[0]}"
done
"$W/run714" "$PWD/$A/plan.txt" "$W/libs" 0 0 2>&1 | grep '^DEVICE'
echo "=== 714 END capture"
# the Mac-built harness, so Linux can run the very same program under dxrun with softmtl and its bridge (10.INIX-710)
[ -f "$W/run714" ] && { echo "=== 714 BEGIN b64 run714"; base64 -i "$W/run714" | fold -w 76; echo "=== 714 END b64 run714"; }
