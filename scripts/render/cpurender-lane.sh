#!/bin/bash
# 14.INIX-806 (render plan R0): the CPU render lane. Two probes draw a small view tree on the CPU under dxrun, and scripts/darwinuser/imgcmp.py compares
# each PNG with the Mac's (scripts/render/testdata, from Mac oracle runs 43565053599 and 43577443166):
#   macOS:  probes/cpurender.m, AppKit -[NSView cacheDisplayInRect:toBitmapImageRep:]   byte-equal to mac-43565053599-mac-cache.png
#   iOS simulator: probes/btnprobe.m at screen scale 3 (its second argument; the iPhone 17 Pro's), -[CALayer renderInContext:]
#                                                                                      byte-equal to mac-43565053599-sim.png
# Needs the consumer environment (env.sh of .github/actions/setup): INIX_CLANG, INIX_SDK_MACOSX, INIX_SDK_IPHONESIMULATOR,
# INIX_DARWIN_RUN, INIX_SIM_RUN. Usage: cpurender-lane.sh WORKDIR. Exit 0 when both match; the first failure's status otherwise.
set -u
here=$(cd "$(dirname "$0")" && pwd); W=${1:?usage: cpurender-lane.sh WORKDIR}; mkdir -p "$W"
for v in INIX_CLANG INIX_SDK_MACOSX INIX_SDK_IPHONESIMULATOR INIX_DARWIN_RUN INIX_SIM_RUN; do
  [ -n "${!v:-}" ] || { echo "cpurender-lane: $v is not set (source the consumer env.sh)" >&2; exit 2; }; done
rc=0
step() { local name=$1; shift; echo "--- $name"; "$@"; local r=$?; echo "--- $name exit $r"; [ $r -eq 0 ] || { [ $rc -ne 0 ] || rc=$r; }; return $r; }
step build-mac "$INIX_CLANG" --target=arm64-apple-macos13.0 -isysroot "$INIX_SDK_MACOSX" -fuse-ld=lld -fobjc-arc -Wno-int-conversion \
  -framework AppKit -framework QuartzCore -framework ImageIO -framework UniformTypeIdentifiers -o "$W/cpurender-mac" "$here/probes/cpurender.m" &&
step run-mac timeout 900 "$INIX_DARWIN_RUN" 800 "$W/cpurender-mac" "$W/mac.png" &&
step compare-mac python3 -I "$here/../darwinuser/imgcmp.py" --exact "$W/mac.png.cache.png" "$here/testdata/mac-43565053599-mac-cache.png" --diff "$W/mac-diff.png"
step build-sim "$INIX_CLANG" --target=arm64-apple-ios17.0-simulator -isysroot "$INIX_SDK_IPHONESIMULATOR" -fuse-ld=lld -fobjc-arc -Wno-int-conversion \
  -framework UIKit -framework Foundation -framework CoreGraphics -framework QuartzCore -framework ImageIO -framework UniformTypeIdentifiers \
  -o "$W/btnprobe-sim" "$here/probes/btnprobe.m" &&
step run-sim env SIMHOME="$W/simhome" timeout 900 "$INIX_SIM_RUN" 800 "$W/btnprobe-sim" "$W/sim.png" 3 &&
step compare-sim python3 -I "$here/../darwinuser/imgcmp.py" --exact "$W/sim.png" "$here/testdata/mac-43565053599-sim.png" --diff "$W/sim-diff.png"
echo "cpurender-lane: $([ $rc -eq 0 ] && echo ok || echo "FAILED ($rc)")"; exit $rc
