#!/bin/bash
# 10.INIX-721: the Mac side of the call-arity and mixed address-space fixtures; same shape as capture714.sh. Builds metalcorpus611.swift against Apple's Metal,
# compiles fx721a.metal and fx721b.metal with -c and links them into fx721.metallib (the call-arity clash needs two files), compiles fx721c.metal, prints each library
# as hex (Linux runs these exact libraries) and runs docs/research/artifacts/inix-721/plan.txt on them.
# Run by xctest-oracle.yml (script=this file, runner=xcode26|xcode27). Always exits 0 so every step reports.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }   # to SECONDS CMD...
W="${RUNNER_TEMP:-/tmp}/inix721"; rm -rf "$W"; mkdir -p "$W/libs"
A=docs/research/artifacts/inix-721; S=examples/vm-runtime-fixtures/src
echo "=== 721 HOST"; sw_vers; xcodebuild -version; shasum -a 256 "$A/plan.txt"
echo "=== 721 BUILD"; to 600 xcrun -sdk macosx swiftc -swift-version 5 -O -o "$W/run721" "$S/metalcorpus611.swift" 2>&1 | tail -30; ls -l "$W/run721" 2>&1 | tail -1
xcrun metal --version >/dev/null 2>&1 || { to 600 xcodebuild -downloadComponent MetalToolchain 2>&1 | tail -5; }
xcrun -sdk macosx metal --version 2>&1 | head -2
M="xcrun -sdk macosx metal -std=metal3.1 -mmacosx-version-min=14.0"
echo "=== 721 FIXTURE fx721"
to 300 $M -c -o "$W/fx721a.air" "$S/fx721a.metal" 2>&1 | tail -20
to 300 $M -c -o "$W/fx721b.air" "$S/fx721b.metal" 2>&1 | tail -20
to 300 xcrun -sdk macosx metal -mmacosx-version-min=14.0 -o "$W/libs/fx721.metallib" "$W/fx721a.air" "$W/fx721b.air" 2>&1 | tail -20
echo "=== 721 FIXTURE fx721c"
to 300 $M -o "$W/libs/fx721c.metallib" "$S/fx721c.metal" 2>&1 | tail -20
for f in fx721 fx721c; do [ -f "$W/libs/$f.metallib" ] && echo "FXLIB $f $(xxd -p "$W/libs/$f.metallib" | tr -d '\n')"; done
n=$(grep -c '^end' "$A/plan.txt")
echo "=== 721 BEGIN capture cases=$n"
for ((i = 0; i < n; i += 4)); do
  echo "=== 721 CHUNK $i"; to 300 "$W/run721" "$PWD/$A/plan.txt" "$W/libs" "$i" 4 2>&1 | grep -v '^DEVICE' ; echo "chunk $i exit ${PIPESTATUS[0]}"
done
"$W/run721" "$PWD/$A/plan.txt" "$W/libs" 0 0 2>&1 | grep '^DEVICE'
echo "=== 721 END capture"
[ -f "$W/run721" ] && { echo "=== 721 BEGIN b64 run721"; base64 -i "$W/run721" | fold -w 76; echo "=== 721 END b64 run721"; }
exit 0
