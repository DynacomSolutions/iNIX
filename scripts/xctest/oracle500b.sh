#!/bin/bash
# 2.INIX-500, run 3: (1) the hostless Swift Testing run of oracle490b.sh with the bundle that now links XCTest and libXCTestSwiftSupport as Xcode's does;
# (2) the same bundle hosted by the UIScene host; (3) the VoiceOver UI test after trying to set the VoiceOver navigation style to Groups in the simulator.
# Workflow xctest-oracle.yml job xctest-oracle27. Results print between markers; always exits 0.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }
echo "=== INIX-500B HOSTLESS"; bash scripts/xctest/oracle490b.sh 2>&1 | grep -v -E "Malformed bundle|DVTAssert|^Details|^Object|^Method|^Thread|feedbackassistant"
W="${RUNNER_TEMP:-/tmp}/inix500b"; rm -rf "$W"; mkdir -p "$W/a"; tar -C "$W/a" -xzf examples/xctest-oracle/bundles-avail.tar.gz
H="$W/a/iossimulator/UIProbe.app"; DEV="$(xcode-select -p)"
U=$(to 120 scripts/xctest/sim_create.sh inix-500b); to 180 xcrun simctl boot "$U"; to 300 xcrun simctl bootstatus "$U" -b >/dev/null 2>&1
echo "=== INIX-500B HOSTED"
for f in "$H"/PlugIns/*.xctest "$H"; do codesign --force --sign - --timestamp=none "$f" 2>&1 | tail -1; done
python3 - "$W" <<'PY'
import plistlib, sys
W = sys.argv[1]; root = "__TESTROOT__"
def entry(n):
    return {"BlueprintName": n, "ProductModuleName": n, "IsAppHostedTestBundle": True, "TestHostPath": f"{root}/UIProbe.app", "TestBundlePath": f"__TESTHOST__/PlugIns/{n}.xctest",
            "TestHostBundleIdentifier": "uk.co.dynacom.inix.uiprobe", "DependentProductPaths": [f"{root}/UIProbe.app", f"{root}/UIProbe.app/PlugIns/{n}.xctest"], "CommandLineArguments": [],
            "EnvironmentVariables": {"OS_ACTIVITY_DT_MODE": "YES", "TERM": "dumb"},
            "TestingEnvironmentVariables": {"DYLD_FRAMEWORK_PATH": root + ":__PLATFORMS__/iPhoneSimulator.platform/Developer/Library/Frameworks:__PLATFORMS__/iPhoneSimulator.platform/Developer/Library/PrivateFrameworks",
                                            "DYLD_LIBRARY_PATH": root + ":__PLATFORMS__/iPhoneSimulator.platform/Developer/usr/lib",
                                            "DYLD_INSERT_LIBRARIES": "__SIMRUNTIMEROOT__/usr/lib/libMainThreadChecker.dylib:/usr/lib/libRPAC.dylib"}}
plistlib.dump({"SwiftTests": entry("SwiftTests"), "UnitTests": entry("UnitTests"), "__xctestrun_metadata__": {"FormatVersion": 1}}, open(f"{W}/hosted.xctestrun", "wb"))
PY
rm -rf "$W/h"; mkdir "$W/h"; cp -R "$H" "$W/h/UIProbe.app"; cp "$W/hosted.xctestrun" "$W/h/"
to 240 xcodebuild test-without-building -xctestrun "$W/h/hosted.xctestrun" -destination "id=$U" >"$W/hosted.log" 2>&1; echo "xcodebuild exit $?"
grep -v -E "^\s*$|Malformed bundle|DVTAssert|^Details|^Object|^Method|^Thread|feedbackassistant" "$W/hosted.log" | cut -c1-300 | tail -40
echo "=== INIX-500B GROUPS"
sp() { to 60 xcrun simctl spawn "$U" "$@" 2>&1 | head -30; }
echo "--- domains before"; sp defaults read com.apple.Accessibility
echo "--- VoiceOverTouch before"; sp defaults read com.apple.VoiceOverTouch
for k in VoiceOverTouchNavigationStyle NavigationStyle VoiceOverNavigationStyle; do for dom in com.apple.Accessibility com.apple.VoiceOverTouch com.apple.voiceover; do sp defaults write $dom $k -int 1; done; done
echo "--- after"; sp defaults read com.apple.VoiceOverTouch
T=UITests; P="$W/p"; D="$P/Debug-iphonesimulator"; R="$D/$T-Runner.app"
python3 -I scripts/xctest/uitest_layout.py --host-app "$H" --xctest "$H/PlugIns/$T.xctest" --xcode "$DEV" --out "$P"
for f in "$R"/Frameworks/*.framework "$R"/Frameworks/*.dylib "$R/PlugIns/$T.xctest" "$R" "$D/UIProbe.app"; do codesign --force --sign - --timestamp=none "$f" 2>&1 | tail -1; done
to 420 xcodebuild test-without-building -xctestrun "$P/$T.xctestrun" -destination "id=$U" >"$W/vo.log" 2>&1; echo "xcodebuild exit $?"
grep -E "INIX490|Test Case|Executed|TEST EXECUTE" "$W/vo.log" | cut -c1-400 | tail -20
echo "--- VoiceOverTouch after test"; sp defaults read com.apple.VoiceOverTouch
to 120 xcrun simctl shutdown "$U"; to 120 xcrun simctl delete "$U"
echo "=== INIX-500B END"
