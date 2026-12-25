#!/bin/bash
# 14.INIX-807: Mac oracle for the simulator display stand-in and the UIKit text-pixel gap.
# Prints the iOS runtimes (with builds); launches ScreenProbe (scripts/darwinuser/fixtures/screenprobe.m) on an iPhone 17 Pro and on the first iPad
# device type of the iOS 27.0 runtime, with its console for 40 s; spawns fontprobe (docs/research/artifacts/inix-render-plan/fontprobe.m) and the
# render probe cpurender.m in the iPhone. Workflow xctest-oracle.yml (runner xcode27), script scripts/darwinuser/oracle807.sh.
# Output between "=== INIX-807" markers. Only Apple's command-line tools are run; nothing is disassembled.
set +e
cd "$(dirname "$0")/../.." || exit 1
W=$(mktemp -d)
step() { local n=$1; shift; perl -e 'alarm shift; exec @ARGV' 600 "$@" >"$W/o" 2>"$W/e"; local rc=$?
  echo "--- $n"; cat "$W/o"; echo "--- $n stderr"; tail -20 "$W/e"; echo "--- $n exit $rc"; }
echo "=== INIX-807 HOST"; sw_vers; xcodebuild -version | head -1
xcrun simctl list runtimes | grep -i ios
SIM=$(xcrun --sdk iphonesimulator --show-sdk-path); A=docs/research/artifacts/inix-render-plan
mkdir -p "$W/ScreenProbe.app"; cp scripts/darwinuser/fixtures/screenprobe-Info.plist "$W/ScreenProbe.app/Info.plist"
step build-screenprobe xcrun clang --target=arm64-apple-ios16.0-simulator -isysroot "$SIM" -fobjc-arc -framework UIKit -framework Foundation -framework CoreGraphics \
  -o "$W/ScreenProbe.app/ScreenProbe" scripts/darwinuser/fixtures/screenprobe.m
step sign-screenprobe codesign -s - -f "$W/ScreenProbe.app"
step build-fontprobe xcrun clang --target=arm64-apple-ios17.0-simulator -isysroot "$SIM" -fobjc-arc -framework UIKit -framework Foundation -framework CoreGraphics \
  -framework CoreText -o "$W/fontprobe" $A/fontprobe.m
step build-cpurender xcrun clang --target=arm64-apple-ios17.0-simulator -isysroot "$SIM" -fobjc-arc -Wno-int-conversion -framework UIKit -framework Foundation \
  -framework CoreGraphics -framework QuartzCore -framework ImageIO -framework UniformTypeIdentifiers -o "$W/cpurender" $A/cpurender.m
RT=$(xcrun simctl list runtimes | grep -o 'com.apple.CoreSimulator.SimRuntime.iOS-27-0' | head -1); echo "runtime $RT"
step build-sfbprobe xcrun clang --target=arm64-apple-ios17.0-simulator -isysroot "$SIM" -fobjc-arc -framework Foundation -o "$W/sfbprobe" scripts/darwinuser/simfb/sfbprobe.m
# the newest iPad device type this runtime accepts (iPad mini 4 is refused by iOS 27.0)
IPAD=; for t in $(xcrun simctl list devicetypes | grep -o 'com.apple.CoreSimulator.SimDeviceType.iPad[^)]*' | tail -r); do
  u=$(xcrun simctl create probe "$t" "$RT" 2>/dev/null) && { xcrun simctl delete "$u"; IPAD=$t; break; }; done; echo "ipad type $IPAD"
for dt in com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro "$IPAD"; do
  U=$(xcrun simctl create inix-807 "$dt" "$RT"); echo "=== INIX-807 DEVICE $dt $U"
  xcrun simctl bootstatus "$U" -b >/dev/null 2>&1
  step getenv-framebuffer xcrun simctl getenv "$U" SIMULATOR_FRAMEBUFFER_FRAMEWORK
  step install xcrun simctl install "$U" "$W/ScreenProbe.app"
  step sfbprobe xcrun simctl spawn "$U" "$W/sfbprobe"
  SIMCTL_CHILD_SCREENPROBE_DIRECT=1 perl -e 'alarm 40; exec @ARGV' xcrun simctl launch --console-pty "$U" uk.co.dynacom.inix.screenprobe > "$W/sp.txt" 2>&1
  echo "--- screenprobe"; grep screenprobe: "$W/sp.txt"
  if [ "$dt" = com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro ]; then
    step fontprobe xcrun simctl spawn "$U" "$W/fontprobe"
    step cpurender xcrun simctl spawn "$U" "$W/cpurender" "$W/sim.png"
    echo "--- sim.png base64"; base64 < "$W/sim.png" | tr -d '\n'; echo
    step font-file shasum -a 256 "$(xcrun simctl getenv "$U" SIMULATOR_ROOT 2>/dev/null)/System/Library/Fonts/Core/SFUI.ttf"
  fi
  step screenshot xcrun simctl io "$U" screenshot --type=png "$W/s.png"
  step screenshot-size sips -g pixelWidth -g pixelHeight "$W/s.png"
  xcrun simctl shutdown "$U" >/dev/null 2>&1; xcrun simctl delete "$U"
done
rm -rf "$W"; echo "=== INIX-807 END"; exit 0
