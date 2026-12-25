#!/bin/bash
# 2.INIX-412, 2.INIX-420: does SWIFT_DETERMINISTIC_HASHING change a Swift Build product? usage: run.sh WORK [DOWNLOADS [N]]  (N runs per mode, default 3; exit 0 = verdict ok)
# Builds examples/swiftpm-resources as an .app (package_pif.py + patched swbuild + the 3.INIX-078 stand-in tools, ad hoc signed, scripts/swiftbuild/standins/e2e_package.sh)
# N times with the variable unset and N times with it set, every time at the same scratch path, and compares the .app files. Swift Build writes the Info.plist, the
# strings and stringsdict files as binary property lists, and Dictionary order reaches them. Verdict ok = the N runs without the variable are identical and so are the N runs with it (2.INIX-412 found the unset runs differing; patch 0013 fixed the writer).
set -u
H=$(cd "$(dirname "$0")" && pwd); R=$H/../../..; D=${D:-${INIX_DATA:-$HOME/.inix}}; W=$1; DL=${2:-$D/downloads}; N=${3:-3}
export D S=$W/pk BUNDLE=$HOME/.swiftpm/swift-sdks/darwin.artifactbundle SWBUILD=$DL/../toolchains/swift-build-patched/swbuild SOURCE_DATE_EPOCH=1700000000
export INIX_RCODESIGN=$(ls "$DL"/rcodesign-0.29.0/*/rcodesign) INIX_BITCODE_STRIP=$(ls "$DL"/llvm-23.1.3/*/bin/llvm-bitcode-strip) INIX_VIRAPTOR_ACTOOL=${INIX_VIRAPTOR_ACTOOL:-$DL/../toolchains/viraptor-actool/actool}
[ "$(df --output=avail -BG / | tail -1 | tr -dc 0-9)" -gt 100 ] || { echo "less than 100 GB free"; exit 3; }
rm -rf "$W/sums"; mkdir -p "$W/sums"
for m in unset set; do for i in $(seq 1 "$N"); do
  [ $m = set ] && export SWIFT_DETERMINISTIC_HASHING=1 || unset SWIFT_DETERMINISTIC_HASHING
  rm -rf "$S"; mkdir -p "$S"
  systemd-run --user --scope -q -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M -p IOWeight=10 nice -n19 bash "$R/scripts/swiftbuild/standins/e2e_package.sh" > "$W/$m-$i.log" 2>&1 || { echo "$m-$i: build or assertion failed"; tail -5 "$W/$m-$i.log"; exit 5; }
  for t in ios sim; do (cd "$S"/dd-$t/Products/*/ResApp.app && find . -type f -print0 | sort -z | xargs -0 sha256sum | sed "s# \./# $t/#"); done > "$W/sums/$m-$i"
done; done
python3 -I "$H/verdict.py" "$W/sums" "$N"
