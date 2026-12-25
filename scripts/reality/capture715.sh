#!/bin/bash
# 10.INIX-715: the Mac oracle for what the Mac's Metal device answers RealityKit, CoreRE and MPS while render710 runs.
# Run by xctest-oracle.yml (script=this file, runner=xcode27|xcode26). Always exits 0 so every step reports. Sections, between markers:
#   715 HOST                      macOS, Xcode, GPU
#   715 BEGIN snapshot            scripts/reality/probe715.m: the device's answers to the public MTLDevice getters and the observed ones
#   715 BEGIN formats F           an 8x8 read|write texture of pixel format F (one process per format)
#   715 BEGIN srgb715             scripts/reality/srgb715.swift: shader writes and read_write reads of sRGB textures, bytes and values
#   715 BEGIN render710           render710 alone, as 10.INIX-710 ran it (pixels: the fnv the Linux side must match)
#   715 BEGIN render710seq        render710 with probe715 (PROBE715_ALLENC=1): every encoder and command buffer call in order, the render pipelines
#                                 asked for (PIPE) and their functions' constants and vertex attributes (FN, FNC, FNA)
#   715 BEGIN render710probe      render710 with probe715: the same pixels, and every distinct device or texture call and its answer
#   715 BEGIN b64 NAME            render710, probe715.dylib, srgb715 and srgb715.metallib as built here, base64
# Black-box: probe715 only calls public methods and the selectors softmtl saw sent to its own device, and prints the answers.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }   # to SECONDS CMD...
# SIP drops DYLD_* when it starts /usr/bin/perl, so the probe goes in through env, which perl starts with it set: tp SECONDS CMD...
tp() { t=$1; shift; perl -e 'alarm shift; exec @ARGV' "$t" env DYLD_INSERT_LIBRARIES="$W/probe715.dylib" "$@"; }
W="${RUNNER_TEMP:-/tmp}/inix715"; rm -rf "$W"; mkdir -p "$W"
XV=26; xcodebuild -version | grep -q "Xcode 27" && XV=27
echo "=== 715 HOST"; sw_vers; xcodebuild -version; uname -m; system_profiler SPDisplaysDataType 2>/dev/null | grep -E "Chipset|Metal" | head -4
echo "=== 715 BUILD"
to 600 xcrun -sdk macosx swiftc -swift-version 5 -O -target arm64-apple-macos15.0 -o "$W/render710" scripts/reality/render710.swift 2>&1 | tail -30
to 300 xcrun -sdk macosx clang -target arm64-apple-macos14.0 -fobjc-arc -O1 -Wall -Wno-deprecated-declarations -Wno-unguarded-availability-new \
  -dynamiclib -framework Foundation -framework Metal -o "$W/probe715.dylib" scripts/reality/probe715.m 2>&1 | tail -30
to 300 xcrun -sdk macosx swiftc -swift-version 5 -O -target arm64-apple-macos14.0 -o "$W/srgb715" scripts/reality/srgb715.swift 2>&1 | tail -30
to 300 xcrun -sdk macosx metal -o "$W/srgb715.metallib" scripts/reality/srgb715.metal 2>&1 | tail -30
python3 scripts/reality/usdz.py pack "$W/Scene.usdz" examples/visionos-lab/Assets.rkassets/Scene.usda 2>&1 | tail -3
ls -l "$W" 2>&1; shasum -a 256 "$W/render710" "$W/probe715.dylib" "$W/srgb715" "$W/srgb715.metallib" "$W/Scene.usdz" 2>&1
echo "=== 715 BEGIN snapshot xcode$XV"; PROBE715_FORMATS=81 tp 120 "$W/render710" 2>&1; echo "exit $?"; echo "=== 715 END snapshot"
for f in 55 70 71 80 81 115 125 500 501 502 503 504 505 520 550 552; do
  echo "=== 715 BEGIN formats $f"; PROBE715_QUIET=1 PROBE715_FORMATS=$f tp 60 "$W/render710" 2>&1 | grep -E "^P715 FMT|ssert|rror"; echo "exit ${PIPESTATUS[0]}"; echo "=== 715 END formats"
done
echo "=== 715 BEGIN srgb715 xcode$XV"; to 120 "$W/srgb715" "$W/srgb715.metallib" 2>&1; echo "exit $?"; echo "=== 715 END srgb715"
echo "=== 715 BEGIN render710 xcode$XV"; R710_FRAMES=12 to 600 "$W/render710" "$W/Scene.usdz" 2>&1; echo "exit $?"; echo "=== 715 END render710"
echo "=== 715 BEGIN render710seq xcode$XV"; R710_FRAMES=12 PROBE715_ALLENC=1 tp 600 "$W/render710" "$W/Scene.usdz" >"$W/seq.txt" 2>&1; echo "exit $?"; grep -E "^P715 (SEQ|hooks|REFL|PIPE|FN)|R710 CASE|uncaught|reason:" "$W/seq.txt" | head -40000; echo "=== 715 END render710seq"
echo "=== 715 BEGIN render710probe xcode$XV"; R710_FRAMES=12 tp 600 "$W/render710" "$W/Scene.usdz" 2>&1; echo "exit $?"; echo "=== 715 END render710probe"
for b in render710 probe715.dylib srgb715 srgb715.metallib; do
  [ -f "$W/$b" ] || continue
  echo "=== 715 BEGIN b64 $b"; base64 -i "$W/$b" | fold -w 76; echo "=== 715 END b64 $b"
done
echo "=== 715 END"
exit 0
