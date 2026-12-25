#!/bin/bash
# 14.INIX-807: Mac oracle for fixtures/btnprobe.m (the system button's title in the CPU render at scale 3). Builds it with Xcode's clang, runs it in a
# booted iPhone 17 Pro (iOS 27.0) with simctl spawn, once as it is (screen scale 3) and once with BTNPROBE_SCALE=3, and prints its lines and PNGs (base64).
# Workflow xctest-oracle.yml (runner xcode27), script scripts/darwinuser/oraclebtn.sh. Only Apple's command-line tools run; nothing is disassembled.
set +e
cd "$(dirname "$0")/../.." || exit 1
W=$(mktemp -d)
step() { local n=$1; shift; perl -e 'alarm shift; exec @ARGV' 600 "$@" >"$W/o" 2>"$W/e"; local rc=$?
  echo "--- $n"; cat "$W/o"; echo "--- $n stderr"; tail -20 "$W/e"; echo "--- $n exit $rc"; }
SIM=$(xcrun --sdk iphonesimulator --show-sdk-path)
step build xcrun clang --target=arm64-apple-ios17.0-simulator -isysroot "$SIM" -fobjc-arc -framework UIKit -framework Foundation -framework CoreGraphics \
  -framework QuartzCore -framework ImageIO -framework UniformTypeIdentifiers -o "$W/btnprobe" scripts/darwinuser/fixtures/btnprobe.m
RT=$(xcrun simctl list runtimes | grep -o 'com.apple.CoreSimulator.SimRuntime.iOS-27-0' | head -1)
U=$(xcrun simctl create inix-btn com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro "$RT"); echo "udid $U"
xcrun simctl bootstatus "$U" -b >/dev/null 2>&1
echo "=== BTN RUN"
step btn-screen xcrun simctl spawn "$U" "$W/btnprobe" "$W/screen.png"
echo "--- screen.png base64"; base64 < "$W/screen.png" | tr -d '\n'; echo
SIMCTL_CHILD_BTNPROBE_SCALE=3 step btn-forced3 xcrun simctl spawn "$U" "$W/btnprobe" "$W/forced3.png"
echo "--- forced3.png base64"; base64 < "$W/forced3.png" | tr -d '\n'; echo
SIMCTL_CHILD_BTNPROBE_SCALE=1 step btn-forced1 xcrun simctl spawn "$U" "$W/btnprobe" "$W/forced1.png"
echo "--- forced1.png base64"; base64 < "$W/forced1.png" | tr -d '\n'; echo
echo "=== BTN CLEANUP"
xcrun simctl shutdown "$U" >/dev/null 2>&1; xcrun simctl delete "$U"; rm -rf "$W"
echo "=== BTN END"
exit 0
