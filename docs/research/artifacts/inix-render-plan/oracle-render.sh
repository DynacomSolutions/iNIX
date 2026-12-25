#!/bin/bash
# docs/research/inix-render-plan.md: Mac oracle for the CPU render probes (cpurender.m, wkprobe.m beside this file).
# Builds both with Xcode's clang, runs the iOS-simulator build in a booted iPhone 17 Pro (iOS 27.0) with simctl spawn and the macOS
# build directly, and prints each probe's lines and its PNG as base64. Also records the device's screenshot size (simctl io).
# Workflow xctest-oracle.yml (runner xcode27), script docs/research/artifacts/inix-render-plan/oracle-render.sh.
# Output is between "=== RENDER-PLAN" markers. Only Apple's command-line tools run; nothing is disassembled.
set +e
cd "$(dirname "$0")" || exit 1
W=$(mktemp -d)
step() { local n=$1; shift; perl -e 'alarm shift; exec @ARGV' 600 "$@" >"$W/o" 2>"$W/e"; local rc=$?
  echo "--- $n"; cat "$W/o"; echo "--- $n stderr"; tail -20 "$W/e"; echo "--- $n exit $rc"; }
echo "=== RENDER-PLAN HOST"; sw_vers; xcodebuild -version | head -1
SIM=$(xcrun --sdk iphonesimulator --show-sdk-path); MAC=$(xcrun --sdk macosx --show-sdk-path)
step build-sim xcrun clang --target=arm64-apple-ios17.0-simulator -isysroot "$SIM" -fobjc-arc -Wno-int-conversion -framework UIKit -framework Foundation \
  -framework CoreGraphics -framework QuartzCore -framework ImageIO -framework UniformTypeIdentifiers -o "$W/cpurender-sim" cpurender.m
step build-mac xcrun clang --target=arm64-apple-macos13.0 -isysroot "$MAC" -fobjc-arc -Wno-int-conversion -framework AppKit -framework QuartzCore \
  -framework ImageIO -framework UniformTypeIdentifiers -o "$W/cpurender-mac" cpurender.m
step build-wk xcrun clang --target=arm64-apple-macos13.0 -isysroot "$MAC" -fobjc-arc -framework WebKit -framework Foundation -o "$W/wk-mac" wkprobe.m
step build-wkpage xcrun clang --target=arm64-apple-macos13.0 -isysroot "$MAC" -fobjc-arc -Wno-int-conversion -framework WebKit -framework AppKit -framework Foundation -o "$W/wkpage-mac" wkpage.m
mkdir -p "$W/site"
cat > "$W/site/page.html" <<'HTML'
<!doctype html><html><head><meta charset="utf-8"><title>iNIX page</title></head>
<body style="margin:0;background:#f00"><div id="o">-</div>
<script>document.getElementById('o').textContent = String(6 * 7);</script></body></html>
HTML
RT=$(xcrun simctl list runtimes | grep -o 'com.apple.CoreSimulator.SimRuntime.iOS-27-0' | head -1); echo "runtime $RT"
U=$(xcrun simctl create inix-render com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro "$RT"); echo "udid $U"
xcrun simctl bootstatus "$U" -b >/dev/null 2>&1
echo "=== RENDER-PLAN RUN"
step cpurender-sim xcrun simctl spawn "$U" "$W/cpurender-sim" "$W/sim.png"
echo "--- sim.png base64"; base64 < "$W/sim.png" | tr -d '\n'; echo
step cpurender-mac "$W/cpurender-mac" "$W/mac.png"
echo "--- mac.png base64"; base64 < "$W/mac.png" | tr -d '\n'; echo
echo "--- mac.png.cache.png base64"; base64 < "$W/mac.png.cache.png" | tr -d '\n'; echo
step wk-mac "$W/wk-mac"
step wkpage-mac "$W/wkpage-mac" "$W/site/page.html" "$W/wkpage.png"
if [ -s "$W/wkpage.png" ]; then echo "--- wkpage.png base64"; base64 < "$W/wkpage.png" | tr -d '\n'; echo; fi
step screenshot xcrun simctl io "$U" screenshot --type=png "$W/home.png"
step screenshot-size sips -g pixelWidth -g pixelHeight "$W/home.png"
echo "=== RENDER-PLAN CLEANUP"
xcrun simctl shutdown "$U" >/dev/null 2>&1; xcrun simctl delete "$U"; rm -rf "$W"
echo "=== RENDER-PLAN END"
exit 0
