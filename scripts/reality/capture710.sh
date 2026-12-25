#!/bin/bash
# 10.INIX-710: the Mac oracle for running Metal compute and draw work through softmtl and the 4.INIX-598 Vulkan path under dxrun.
# Run by xctest-oracle.yml (script=this file, runner=xcode26|xcode27). Always exits 0 so every step reports. Sections, between markers:
#   710 HOST                    macOS, Xcode, GPU
#   710 BEGIN metalrun598       examples/vm-runtime-fixtures/src/metalrun598.swift on Apple's Metal (the 4.INIX-598 capture, again)
#   710 BEGIN render710         scripts/reality/render710.swift: RealityRenderer into a 64x64 texture, pixels read back (box, and Scene.usdz)
#   710 BEGIN b64 NAME          the Mac-built arm64 executables, base64, so the Linux side runs the very same program under dxrun
# scripts/reality/reality710.py extract pulls the sections out of the log.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }   # to SECONDS CMD...
W="${RUNNER_TEMP:-/tmp}/inix710"; rm -rf "$W"; mkdir -p "$W"
XV=26; xcodebuild -version | grep -q "Xcode 27" && XV=27
O=docs/research/artifacts/inix-532/oracle-xcode$XV
echo "=== 710 HOST"; sw_vers; xcodebuild -version; uname -m; system_profiler SPDisplaysDataType 2>/dev/null | grep -E "Chipset|Metal" | head -4
echo "=== 710 BUILD"
to 600 xcrun -sdk macosx swiftc -swift-version 5 -O -o "$W/metalrun598" examples/vm-runtime-fixtures/src/metalrun598.swift 2>&1 | tail -30
to 600 xcrun -sdk macosx swiftc -swift-version 5 -O -target arm64-apple-macos15.0 -o "$W/render710" scripts/reality/render710.swift 2>&1 | tail -30
python3 scripts/reality/usdz.py pack "$W/Scene.usdz" examples/visionos-lab/Assets.rkassets/Scene.usda 2>&1 | tail -3
ls -l "$W" 2>&1; shasum "$W/metalrun598" "$W/render710" "$W/Scene.usdz" 2>&1
echo "=== 710 BEGIN metalrun598 xcode$XV"; to 600 "$W/metalrun598" "$PWD/$O" "$PWD/docs/research/artifacts/inix-127/oracle/wide/metal" 2>&1; echo "exit $?"; echo "=== 710 END metalrun598"
echo "=== 710 BEGIN render710 xcode$XV"; R710_FRAMES=12 to 600 "$W/render710" "$W/Scene.usdz" 2>&1; echo "exit $?"; echo "=== 710 END render710"
for b in metalrun598 render710; do
  [ -f "$W/$b" ] || continue
  echo "=== 710 BEGIN b64 $b"; base64 -i "$W/$b" | fold -w 76; echo "=== 710 END b64 $b"
done
echo "=== 710 END"
exit 0
