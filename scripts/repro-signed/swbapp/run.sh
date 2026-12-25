#!/bin/bash
# INIX-420: is a Swift Build `.app` byte-identical across builds with SWIFT_DETERMINISTIC_HASHING unset, and does it stay identical through the rcodesign pipeline?
# usage: run.sh WORK [DOWNLOADS [N]]  (N builds, default 3; exit 0 = verdict ok)
# Builds examples/swiftpm-resources N times (package_pif.py + patched swbuild + the 3.INIX-078 stand-in tools, scripts/swiftbuild/standins/e2e_package.sh), every time at the
# same scratch path with the variable unset, hashes the iOS and simulator `.app` trees, and signs the iOS `.app` with pack.py (.xcarchive, .ipa, .dmg; odd runs in
# WORK/pk, even runs one directory deeper, signing time pinned). Verdict ok = every run has the same app trees and compare.py finds 0 differing files between the packed runs.
set -u
H=$(cd "$(dirname "$0")" && pwd); R=$H/../../..; D=${D:-${INIX_DATA:-$HOME/.inix}}; W=$1; DL=${2:-$D/downloads}; N=${3:-3}
export D S=$W/pk-build BUNDLE=$HOME/.swiftpm/swift-sdks/darwin.artifactbundle SWBUILD=${SWBUILD:-$DL/../toolchains/swift-build-patched/swbuild} SOURCE_DATE_EPOCH=1700000000
export INIX_RCODESIGN=$(ls "$DL"/rcodesign-0.29.0/*/rcodesign) INIX_BITCODE_STRIP=$(ls "$DL"/llvm-23.1.3/*/bin/llvm-bitcode-strip) INIX_VIRAPTOR_ACTOOL=${INIX_VIRAPTOR_ACTOOL:-$DL/../toolchains/viraptor-actool/actool}
[ "$(df --output=avail -BG / | tail -1 | tr -dc 0-9)" -gt 100 ] || { echo "less than 100 GB free"; exit 3; }
unset SWIFT_DETERMINISTIC_HASHING
rm -rf "$W/sums" "$W/pk" "$W/res"; mkdir -p "$W/sums" "$W/res"
[ -f "$W/ident/dev.pem" ] || python3 -I "$R/scripts/repro-signed/ident.py" "$W/ident" > /dev/null || exit 4
for i in $(seq 1 "$N"); do
  rm -rf "$S"; mkdir -p "$S"
  systemd-run --user --scope -q -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M -p IOWeight=10 nice -n19 bash "$R/scripts/swiftbuild/standins/e2e_package.sh" > "$W/build-$i.log" 2>&1 || { echo "build $i: build or assertion failed"; tail -5 "$W/build-$i.log"; exit 5; }
  for t in ios sim; do (cd "$S"/dd-$t/Products/*/ResApp.app && find . -type f -print0 | sort -z | xargs -0 sha256sum | sed "s# \./# $t/#"); done > "$W/sums/unset-$i"
  if [ $((i % 2)) = 1 ]; then P=$W/pk/run-$i; else P=$W/pk/deeper/run-$i; fi
  SOURCE_DATE_EPOCH=1700000000 TZ=UTC LC_ALL=C python3 -I "$H/pack.py" --app "$(echo "$S"/dd-ios/Products/*/ResApp.app)" --ident "$W/ident" --rcodesign "$INIX_RCODESIGN" --out "$P" > "$W/pack-$i.log" 2>&1 || { echo "pack $i failed"; tail -5 "$W/pack-$i.log"; exit 6; }
done
python3 -I "$R/scripts/repro-signed/swbplist/verdict.py" "$W/sums" "$N" || exit 1
rc=0; first=$W/pk/run-1
for i in $(seq 2 "$N"); do
  if [ $((i % 2)) = 1 ]; then P=$W/pk/run-$i; else P=$W/pk/deeper/run-$i; fi
  python3 -I "$R/scripts/repro-signed/compare.py" "$first" "$P" --json "$W/res/pack-1-$i.json" > "$W/res/pack-1-$i.txt"; r=$?; echo "packed run 1 vs run $i: compare.py exit=$r: $(grep -c . "$W/res/pack-1-$i.txt") lines"; tail -3 "$W/res/pack-1-$i.txt"; [ $r = 0 ] || rc=1
done
ls "$first/out" "$first/out/export"; exit $rc
