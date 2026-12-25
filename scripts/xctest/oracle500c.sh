#!/bin/bash
# 2.INIX-500, run 4: (1) hosted Swift Testing with libXCTestBundleInject in the host's DYLD_INSERT_LIBRARIES (the app-hosted .xctestrun of Xcode);
# (2) VoiceOver navigation style values for moveIn/moveOut. Workflow xctest-oracle.yml job xctest-oracle27. Results print between markers; always exits 0.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }
W="${RUNNER_TEMP:-/tmp}/inix500c"; rm -rf "$W"; mkdir -p "$W/a"; tar -C "$W/a" -xzf examples/xctest-oracle/bundles-avail.tar.gz
H="$W/a/iossimulator/UIProbe.app"; DEV="$(xcode-select -p)"
U=$(to 120 scripts/xctest/sim_create.sh inix-500c); to 180 xcrun simctl boot "$U"; to 300 xcrun simctl bootstatus "$U" -b >/dev/null 2>&1
for f in "$H"/PlugIns/*.xctest "$H"; do codesign --force --sign - --timestamp=none "$f" 2>&1 | tail -1; done
echo "=== INIX-500C HOSTED"
python3 - "$W" <<'PY'
import plistlib, sys
W = sys.argv[1]; root = "__TESTROOT__"; P = "__PLATFORMS__/iPhoneSimulator.platform/Developer"
def entry(n):
    return {"BlueprintName": n, "ProductModuleName": n, "IsAppHostedTestBundle": True, "TestHostPath": f"{root}/UIProbe.app", "TestBundlePath": f"__TESTHOST__/PlugIns/{n}.xctest",
            "TestHostBundleIdentifier": "uk.co.dynacom.inix.uiprobe", "DependentProductPaths": [f"{root}/UIProbe.app", f"{root}/UIProbe.app/PlugIns/{n}.xctest"], "CommandLineArguments": [],
            "EnvironmentVariables": {"OS_ACTIVITY_DT_MODE": "YES", "TERM": "dumb"},
            "TestingEnvironmentVariables": {"DYLD_FRAMEWORK_PATH": f"{root}:{P}/Library/Frameworks:{P}/Library/PrivateFrameworks", "DYLD_LIBRARY_PATH": f"{root}:{P}/usr/lib",
                                            "DYLD_INSERT_LIBRARIES": f"__SIMRUNTIMEROOT__/usr/lib/libMainThreadChecker.dylib:{P}/usr/lib/libXCTestBundleInject.dylib:/usr/lib/libRPAC.dylib",
                                            "XCInjectBundleInto": f"unused"}}
plistlib.dump({"SwiftTests": entry("SwiftTests"), "UnitTests": entry("UnitTests"), "__xctestrun_metadata__": {"FormatVersion": 1}}, open(f"{W}/hosted.xctestrun", "wb"))
PY
rm -rf "$W/h"; mkdir "$W/h"; cp -R "$H" "$W/h/UIProbe.app"; cp "$W/hosted.xctestrun" "$W/h/"
ls "$DEV/Platforms/iPhoneSimulator.platform/Developer/usr/lib" | grep -i inject
to 240 xcodebuild test-without-building -xctestrun "$W/h/hosted.xctestrun" -destination "id=$U" >"$W/hosted.log" 2>&1; echo "xcodebuild exit $?"
grep -v -E "^\s*$|Malformed bundle|DVTAssert|^Details|^Object|^Method|^Thread|feedbackassistant|IDETestOperations" "$W/hosted.log" | cut -c1-300 | tail -40
echo "=== INIX-500C GROUPS"
T=UITests; P="$W/p"; D="$P/Debug-iphonesimulator"; R="$D/$T-Runner.app"
python3 -I scripts/xctest/uitest_layout.py --host-app "$H" --xctest "$H/PlugIns/$T.xctest" --xcode "$DEV" --out "$P"
for f in "$R"/Frameworks/*.framework "$R"/Frameworks/*.dylib "$R/PlugIns/$T.xctest" "$R" "$D/UIProbe.app"; do codesign --force --sign - --timestamp=none "$f" 2>&1 | tail -1; done
sp() { to 60 xcrun simctl spawn "$U" "$@" 2>&1; }
for spec in "int 0" "int 2" "int 3" "string Groups" "string groups"; do
  set -- $spec
  for dom in com.apple.VoiceOverTouch com.apple.Accessibility; do for k in VoiceOverNavigationStyle NavigationStyle VoiceOverTouchNavigationStyle; do sp defaults write $dom $k -$1 $2 >/dev/null; done; done
  echo "--- style $spec"
  to 300 xcodebuild test-without-building -xctestrun "$P/$T.xctestrun" -destination "id=$U" >"$W/vo.log" 2>&1; echo "xcodebuild exit $?"
  grep -E "INIX490 (moveIn|moveOut)|INIX490 moveForward" "$W/vo.log" | cut -c1-300
done
echo "--- full VoiceOverTouch domain"; sp defaults read com.apple.VoiceOverTouch | head -80
to 120 xcrun simctl shutdown "$U"; to 120 xcrun simctl delete "$U"
echo "=== INIX-500C END"
