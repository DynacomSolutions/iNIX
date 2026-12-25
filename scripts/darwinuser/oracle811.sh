#!/bin/bash
# 14.INIX-811: Mac oracle, read only: is idb on the Mac runner? Looks on PATH and in the usual places. It downloads and installs nothing.
# If idb is there, it runs the AX build of ScreenProbe (fixtures/screenprobe.m, -DSCREENPROBE_AX) on an iPhone 17 Pro and records
# `idb ui describe-all --json` for it. Workflow xctest-oracle.yml (runner xcode27), script scripts/darwinuser/oracle811.sh.
# Output between "=== INIX-811" markers.
set +e
cd "$(dirname "$0")/../.." || exit 1
W=$(mktemp -d)
step() { local n=$1; shift; perl -e 'alarm shift; exec @ARGV' 600 "$@" >"$W/o" 2>"$W/e"; local rc=$?
  echo "--- $n"; cat "$W/o"; echo "--- $n stderr"; tail -20 "$W/e"; echo "--- $n exit $rc"; }
echo "=== INIX-811 HOST"; sw_vers; xcodebuild -version | head -1
echo "--- which"; for t in idb idb_companion fb-idb; do printf '%s: ' "$t"; command -v "$t" || echo none; done
echo "--- places"; ls -d /opt/homebrew/bin/idb* /usr/local/bin/idb* "$HOME"/Library/Python/*/bin/idb* "$HOME"/.local/bin/idb* /opt/homebrew/Cellar/idb* 2>/dev/null || echo none
echo "--- brew"; command -v brew >/dev/null && brew list --versions 2>/dev/null | grep -i idb || echo none
echo "--- pip"; python3 -m pip list 2>/dev/null | grep -i idb || echo none
IDB=$(command -v idb); COMP=$(command -v idb_companion)
if [ -z "$IDB" ] || [ -z "$COMP" ]; then echo "=== INIX-811 NO IDB"; rm -rf "$W"; echo "=== INIX-811 END"; exit 0; fi
step idb-version "$IDB" --help
SIM=$(xcrun --sdk iphonesimulator --show-sdk-path)
mkdir -p "$W/ScreenProbe.app"; cp scripts/darwinuser/fixtures/screenprobe-Info.plist "$W/ScreenProbe.app/Info.plist"
step build-screenprobe xcrun clang --target=arm64-apple-ios16.0-simulator -isysroot "$SIM" -fobjc-arc -DSCREENPROBE_AX -framework UIKit -framework Foundation \
  -framework CoreGraphics -o "$W/ScreenProbe.app/ScreenProbe" scripts/darwinuser/fixtures/screenprobe.m
step sign-screenprobe codesign -s - -f "$W/ScreenProbe.app"
RT=$(xcrun simctl list runtimes | grep -o 'com.apple.CoreSimulator.SimRuntime.iOS-27-0' | head -1)
U=$(xcrun simctl create inix-811 com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro "$RT"); echo "device $U"
xcrun simctl bootstatus "$U" -b >/dev/null 2>&1
step install xcrun simctl install "$U" "$W/ScreenProbe.app"
xcrun simctl launch "$U" uk.co.dynacom.inix.screenprobe >/dev/null 2>&1
sleep 20
step describe-all-json "$IDB" ui describe-all --udid "$U" --json
step describe-all "$IDB" ui describe-all --udid "$U"
step describe-point "$IDB" ui describe-point --udid "$U" 60 180 --json
xcrun simctl shutdown "$U" >/dev/null 2>&1; xcrun simctl delete "$U"
rm -rf "$W"; echo "=== INIX-811 END"; exit 0
