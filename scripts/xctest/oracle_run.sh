#!/bin/bash
# 2.INIX-195: run the Linux-built XCTest, Swift Testing and XCUITest bundles (examples/xctest-oracle/bundles.tar.gz, from scripts/xctest/run.py)
# on macOS and on an iOS simulator. Runs only on the macOS VM (workflow xctest-oracle.yml). Results print between markers; always exits 0 so every step reports.
set +e
cd "$(dirname "$0")/../.." || exit 1
W="${RUNNER_TEMP:-/tmp}/inix195"; rm -rf "$W"; mkdir -p "$W"; tar -C "$W" -xzf examples/xctest-oracle/bundles.tar.gz
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }   # to SECONDS CMD...
DEV="$(xcode-select -p)"
echo "=== INIX-195 HOST"; sw_vers; uname -m; xcodebuild -version; xcrun simctl list runtimes

echo "=== INIX-195 MACOS"
M="$W/macos/UIProbe.app/Contents/PlugIns"
for b in UnitTests SwiftTests UITests; do
  echo "--- $b: otool -L"; otool -L "$M/$b.xctest/Contents/MacOS/$b" | sed 1d
  codesign --force -s - "$M/$b.xctest" 2>&1 | tail -2
done
codesign --force -s - "$W/macos/UIProbe.app" 2>&1 | tail -2
for b in UnitTests SwiftTests UITests; do
  echo "--- $b: xcrun xctest"; to 120 xcrun xctest "$M/$b.xctest" 2>&1 | tail -40; echo "exit ${PIPESTATUS[0]}"
done
echo "--- SwiftTests: xcrun xctest -XCTest All, swift testing only"; to 120 xcrun xctest -XCTest All "$M/SwiftTests.xctest" 2>&1 | tail -20

echo "=== INIX-195 IOS-SIM"
S="$W/iossimulator/UIProbe.app"
RT=$(xcrun simctl list -j runtimes | python3 -c 'import json,sys;r=[x for x in json.load(sys.stdin)["runtimes"] if x["isAvailable"] and x["identifier"].split(".")[-1].startswith("iOS")];print(r[-1]["identifier"] if r else "")')
DT=$(xcrun simctl list -j runtimes | python3 -c 'import json,sys;rt=[x for x in json.load(sys.stdin)["runtimes"] if x["isAvailable"] and x["identifier"].split(".")[-1].startswith("iOS")][-1];t=[d for d in rt["supportedDeviceTypes"] if d["name"].startswith("iPhone")];print(next((d for d in t if d["name"]=="iPhone 17"),t[-1])["identifier"])')
echo "runtime $RT devicetype $DT"
U=$(xcrun simctl create inix-195 "$DT" "$RT"); echo "udid $U"
xcrun simctl boot "$U" && xcrun simctl bootstatus "$U" -b >/dev/null 2>&1
for b in UnitTests SwiftTests UITests; do codesign --force -s - "$S/PlugIns/$b.xctest" 2>&1 | tail -1; done
codesign --force -s - "$S" 2>&1 | tail -1
echo "--- install"; xcrun simctl install "$U" "$S"; echo "exit $?"
SIMDEV="$DEV/Platforms/iPhoneOS.platform/Developer"; SIMP="$DEV/Platforms/iPhoneSimulator.platform/Developer"
XCT="$SIMP/Library/Xcode/Agents/xctest"; [ -x "$XCT" ] || XCT=$(ls "$SIMP"/Library/Xcode/Agents/xctest "$SIMP"/usr/bin/xctest 2>/dev/null | head -1)
echo "sim xctest: $XCT"; ls "$SIMP/Library/Xcode/Agents" 2>&1 | head
APPC=$(xcrun simctl get_app_container "$U" uk.co.dynacom.inix.uiprobe app); echo "container $APPC"
for b in UnitTests SwiftTests UITests; do
  echo "--- $b: simctl spawn xctest"
  SIMCTL_CHILD_DYLD_FRAMEWORK_PATH="$SIMP/Library/Frameworks:$SIMP/Library/PrivateFrameworks" SIMCTL_CHILD_DYLD_LIBRARY_PATH="$SIMP/usr/lib" \
    to 180 xcrun simctl spawn "$U" "$XCT" "$APPC/PlugIns/$b.xctest" 2>&1 | tail -40; echo "exit ${PIPESTATUS[0]}"
done
xcrun simctl shutdown "$U"; xcrun simctl delete "$U"
echo "=== INIX-195 END"
