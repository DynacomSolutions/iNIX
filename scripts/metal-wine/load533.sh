#!/bin/bash
# 4.INIX-533: load the Linux-written metallibs (docs/research/artifacts/inix-533/linux/xcode<N>) on the Mac VM and in simulators: makeLibrary(data:), every pipeline state, and the kernels and
# draws whose result is known (examples/vm-runtime-fixtures/src/metalload533.swift). Run by xctest-oracle.yml (script=this file, runner=xcode26|xcode27). Results go to the log between markers;
# the script always exits 0 so every step reports.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }   # to SECONDS CMD...
W="${RUNNER_TEMP:-/tmp}/inix533"; rm -rf "$W"; mkdir -p "$W"
XV=26; xcodebuild -version | grep -q "Xcode 27" && XV=27
L=docs/research/artifacts/inix-533/linux/xcode$XV
SRC=examples/vm-runtime-fixtures/src/metalload533.swift
echo "=== 533 HOST"; sw_vers; xcodebuild -version; xcode-select -p; xcrun simctl list runtimes | grep -v unavailable
echo "=== 533 LIBRARIES"; ls "$L" | wc -l
build() {  # build NAME SDK TARGET
  to 600 xcrun -sdk "$2" swiftc -swift-version 5 -O ${3:+-target "$3"} -o "$W/$1" "$SRC" 2>&1 | tail -30; ls -l "$W/$1" 2>&1 | tail -1
}
run_set() {  # run_set LABEL PROBE GLOB [spawn UDID]
  local label="$1" probe="$2" glob="$3" udid="$4"
  echo "=== 533 BEGIN $label"
  shopt -s nullglob; files=("$PWD"/$L/$glob); shopt -u nullglob
  echo "files: ${#files[@]}"
  for f in "${files[@]}"; do   # one process per library: a driver crash costs one file, not the set
    if [ -n "$udid" ]; then to 300 xcrun simctl spawn "$udid" "$probe" "$f" 2>&1; else to 300 "$probe" "$f" 2>&1; fi
    echo "exit $? $(basename "$f")"
  done
  echo "=== 533 END $label"
}
# macOS
echo "=== 533 BUILD mac"; build load-mac macosx ""
run_set "mac-macosx-libs" "$W/load-mac" "*-macosx.metallib"
# control: the same sources compiled by Xcode (the Linux route is byte-equal to these; the control proves the harness)
O=docs/research/artifacts/inix-532/oracle-xcode$XV
echo "=== 533 BEGIN mac-xcode-control"; to 900 "$W/load-mac" "$PWD/$O"/pipeline-macosx.metallib "$PWD/$O"/compute-macosx.metallib "$PWD/$O"/fconst-macosx.metallib 2>&1 | grep -E "DEVICE|FILE|LOAD|RUN|SUMMARY"; echo "=== 533 END mac-xcode-control"
# mesh draw on the VM's paravirtual GPU, Linux-written library and Xcode's own (each in its own process: a crash is a result)
for lib in "$PWD/$L/mesh-macosx.metallib" "$PWD/$O/mesh-macosx.metallib"; do
  echo "=== 533 BEGIN mesh-draw $(dirname "$lib" | xargs basename)"; INIX_533_MESHDRAW=1 to 300 "$W/load-mac" "$lib" 2>&1; echo "exit $?"; echo "=== 533 END mesh-draw"
done
# simulators
sim() {  # sim FAMILY SDK TARGET-OS GLOBS...
  local fam="$1" sdk="$2" tos="$3"; shift 3
  local V; V=$(xcrun --sdk "$sdk" --show-sdk-version)
  echo "=== 533 BUILD $fam sdk=$V"; build "load-$fam" "$sdk" "arm64-apple-$tos$V-simulator"
  local U; U=$(to 120 scripts/xctest/sim_create.sh "inix-533-$fam" "$([ "$fam" = ios ] && echo iOS || echo tvOS)"); echo "udid $U"
  to 180 xcrun simctl boot "$U"; to 300 xcrun simctl bootstatus "$U" -b >/dev/null 2>&1; echo "bootstatus exit $?"
  for g in "$@"; do run_set "$fam-sim $g" "$W/load-$fam" "$g" "$U"; done
  to 120 xcrun simctl shutdown "$U"; to 120 xcrun simctl delete "$U"
}
sim ios iphonesimulator ios "*-iphonesimulator.metallib" "*-iphoneos.metallib"
sim tvos appletvsimulator tvos "*-appletvsimulator.metallib"
echo "=== 533 END"
