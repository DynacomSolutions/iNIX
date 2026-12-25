#!/bin/bash
# 10.INIX-719: the Mac side of the fx719 fixtures (unpack and pack, cube reads, coord::pixel gathers, indirect work, multisampling); same shape as capture714.sh. Builds
# examples/vm-runtime-fixtures/src/metalcorpus611.swift against Apple's Metal, compiles each examples/vm-runtime-fixtures/src/fx719?.metal on its own (a refused construct
# costs only its own file) and runs docs/research/artifacts/inix-719/plan.txt on them.
# Run by xctest-oracle.yml (script=this file, runner=xcode26|xcode27). Always exits 0 so every step reports.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }   # to SECONDS CMD...
W="${RUNNER_TEMP:-/tmp}/inix719"; rm -rf "$W"; mkdir -p "$W/libs"
A=docs/research/artifacts/inix-719
echo "=== 719 HOST"; sw_vers; xcodebuild -version; shasum -a 256 "$A/plan.txt"
echo "=== 719 BUILD"; to 600 xcrun -sdk macosx swiftc -swift-version 5 -O -o "$W/run719" examples/vm-runtime-fixtures/src/metalcorpus611.swift 2>&1 | tail -30; ls -l "$W/run719" 2>&1 | tail -1
xcrun metal --version >/dev/null 2>&1 || { to 600 xcodebuild -downloadComponent MetalToolchain 2>&1 | tail -5; }
for f in a b; do
  echo "=== 719 FIXTURE fx719$f"
  to 300 xcrun -sdk macosx metal -std=metal3.1 -mmacosx-version-min=14.0 -o "$W/libs/fx719$f.metallib" "examples/vm-runtime-fixtures/src/fx719$f.metal" 2>&1 | tail -20
  [ -f "$W/libs/fx719$f.metallib" ] && echo "FXLIB fx719$f $(xxd -p "$W/libs/fx719$f.metallib" | tr -d '\n')"    # Linux runs this exact library (reality710.py-style extraction)
done
n=$(grep -c '^end' "$A/plan.txt")
echo "=== 719 BEGIN capture cases=$n"
for ((i = 0; i < n; i += 4)); do
  echo "=== 719 CHUNK $i"; to 300 "$W/run719" "$PWD/$A/plan.txt" "$W/libs" "$i" 4 2>&1 | grep -v '^DEVICE' ; echo "chunk $i exit ${PIPESTATUS[0]}"
done
"$W/run719" "$PWD/$A/plan.txt" "$W/libs" 0 0 2>&1 | grep '^DEVICE'
echo "=== 719 END capture"
# the Mac-built harness, so Linux can run the very same program under dxrun with softmtl and its bridge (10.INIX-710)
[ -f "$W/run719" ] && { echo "=== 719 BEGIN b64 run719"; base64 -i "$W/run719" | fold -w 76; echo "=== 719 END b64 run719"; }
