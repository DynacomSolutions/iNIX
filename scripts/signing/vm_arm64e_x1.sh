#!/bin/bash
# 7.INIX-235: Apple's lipo, otool, vtool and codesign on the iOS lab app linked on Linux with the patched ld64.lld as arm64e and as arm64e.x1 (cpusubtype 12 with the
# versioned ptrauth ABI flag), ad hoc signed by the stand-in. Xcode 26.0 on the runner may not know the x1 name: the raw header words are printed too, and every rc is kept.
set -u
D=${1:-docs/research/artifacts/inix-235}; W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
run() { echo "--- $*"; "$@" 2>&1; echo "rc=$?"; }
xcodebuild -version; sw_vers -productVersion
for t in arm64e arm64e-x1; do
  echo "=== $t"
  mkdir "$W/$t" && ditto -x -k "$D/IOSLab-$t.app.zip" "$W/$t" || exit 1
  A=$W/$t/IOSLab.app; X=$A/IOSLab
  echo "header words (magic cputype cpusubtype): $(xxd -s 0 -l 12 -e -g 4 "$X" | cut -c11-37)"
  run lipo -info "$X"
  run lipo -archs "$X"
  run lipo -detailed_info "$X"
  run otool -hv "$X"
  run vtool -show "$X"
  run vtool -show-build "$X"
  run codesign --verify --deep --strict --verbose=4 "$A"
  run codesign -dv "$A"
  run codesign -dvv "$X"
done
