#!/bin/bash
# hashprobe/probe.sh WORK [N] : compile A.swift and B.swift for macOS arm64 N times (default 6) at ONE fixed path per mode, with SWIFT_DETERMINISTIC_HASHING unset and set,
# and print the output files whose sha256 differs between runs (none = the variable changes nothing here). Modes: wmo, batch (one frontend job per file), -O wmo with every side output.
# 2.INIX-412. Needs the downloads (Swift 6.4.1) and the global Darwin Swift SDK; SDKB can point at any darwin.artifactbundle. Run it in a systemd-run scope.
set -u
D=${D:-${INIX_DATA:-$HOME/.inix}}; TC=$D/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin
H=$(cd "$(dirname "$0")" && pwd); W=$1; N=${2:-6}; SDKB=${SDKB:-$HOME/.swiftpm/swift-sdks/darwin.artifactbundle}
SDK=$SDKB/Developer/Platforms/MacOSX.platform/Developer/SDKs/MacOSX27.0.sdk; RES=$SDKB/resources/swift
export PATH=$TC:/usr/bin:/bin SOURCE_DATE_EPOCH=1700000000
mkdir -p "$W"; rm -rf "$W/o"; X=$W/p   # X is the one fixed build path of every run
common=(-target arm64-apple-macos14 -sdk "$SDK" -resource-dir "$RES" -module-name Probe -parse-as-library -language-mode 5 -module-cache-path $W/mc -file-prefix-map "$X=/w")
side=(-emit-module -emit-module-path Probe.swiftmodule -emit-module-interface-path Probe.swiftinterface -emit-objc-header -emit-objc-header-path Probe-Swift.h -emit-tbd -emit-tbd-path Probe.tbd -emit-loaded-module-trace -emit-loaded-module-trace-path Probe.trace -emit-const-values -Xfrontend -const-gather-protocols-file -Xfrontend $H/protocols.json -enable-library-evolution)
run() {  # NAME hash|nohash ARGS...
  n=$1; h=$2; shift 2
  for i in $(seq 1 $N); do
    rm -rf "$X"; mkdir -p "$X"; cp "$H/A.swift" "$H/B.swift" "$H/protocols.json" "$X/"; touch -d @1700000000 "$X"/*; cd "$X" || exit 1
    if [ "$h" = hash ]; then export SWIFT_DETERMINISTIC_HASHING=1; else unset SWIFT_DETERMINISTIC_HASHING; fi
    swiftc "${common[@]}" "$@" A.swift B.swift > log 2>&1 || { echo "$n: build failed"; tail -5 log; return 1; }
    mkdir -p "$W/o/$n-$h"; find . -type f ! -name log ! -name '*.swift' ! -name protocols.json | sort | xargs sha256sum > "$W/o/$n-$h/$i"
  done
  echo "== $n $h: files $(wc -l < $W/o/$n-$h/1), differing between runs:"
  for i in $(seq 2 $N); do diff "$W/o/$n-$h/1" "$W/o/$n-$h/$i" | grep '^>' | awk '{print $3}'; done | sort -u
}
for h in nohash hash; do
  run wmo $h -wmo -O -c -o Probe.o "${side[@]}"
  run batch $h -enable-batch-mode -j4 -Onone -g -c -emit-module -emit-module-path Probe.swiftmodule
  run checkir $h -wmo -O -emit-ir -o Probe.ll -Xfrontend -enable-deterministic-check
  run sil $h -wmo -O -emit-sil -o Probe.sil
done
