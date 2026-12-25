#!/bin/bash
# 4.INIX-645: the Mac side of the tessellation cases; same shape as capture647.sh. Builds examples/vm-runtime-fixtures/src/metalcorpus611.swift against Apple's Metal and runs
# docs/research/artifacts/inix-645/plan.txt on the 4.INIX-617 corpus libraries (sample-metal's Tessellation sample).
# Run by xctest-oracle.yml (script=this file, runner=xcode26|xcode27). Always exits 0 so every step reports.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }   # to SECONDS CMD...
W="${RUNNER_TEMP:-/tmp}/inix645"; rm -rf "$W"; mkdir -p "$W"
A=docs/research/artifacts/inix-645
echo "=== 645 HOST"; sw_vers; xcodebuild -version; shasum -a 256 "$A/plan.txt"
echo "=== 645 BUILD"; to 600 xcrun -sdk macosx swiftc -swift-version 5 -O -o "$W/run645" examples/vm-runtime-fixtures/src/metalcorpus611.swift 2>&1 | tail -30; ls -l "$W/run645" 2>&1 | tail -1
n=$(grep -c '^end' "$A/plan.txt")
echo "=== 645 BEGIN capture cases=$n"
for ((i = 0; i < n; i += 4)); do
  echo "=== 645 CHUNK $i"; to 300 "$W/run645" "$PWD/$A/plan.txt" "$PWD/docs/research/artifacts/inix-617/libs" "$i" 4 2>&1 | grep -v '^DEVICE' ; echo "chunk $i exit ${PIPESTATUS[0]}"
done
"$W/run645" "$PWD/$A/plan.txt" "$PWD/docs/research/artifacts/inix-617/libs" 0 0 2>&1 | grep '^DEVICE'
echo "=== 645 END capture"
