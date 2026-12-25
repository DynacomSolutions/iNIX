#!/bin/bash
# 2.INIX-490: (1) the VoiceOver UI test (bundle id launch, audit best effort, shim answers 1) from a Linux-assembled runner on the iOS 27.0 simulator;
# (2) Swift Testing and XCTest bundles run by `xcodebuild test-without-building` from a hosted .xctestrun, which runs @Test functions (the legacy `xctest` tool ran 0).
# Workflow xctest-oracle.yml job xctest-oracle27. Results print between markers; always exits 0.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }
W="${RUNNER_TEMP:-/tmp}/inix490"; rm -rf "$W"; mkdir -p "$W/a"
tar -C "$W/a" -xzf examples/xctest-oracle/bundles-avail.tar.gz
H="$W/a/iossimulator/UIProbe.app"; DEV="$(xcode-select -p)"
echo "=== INIX-490 HOST"; xcodebuild -version; sw_vers -productVersion
U=$(to 120 scripts/xctest/sim_create.sh inix-490); echo "udid $U"
to 180 xcrun simctl boot "$U"; to 300 xcrun simctl bootstatus "$U" -b >/dev/null 2>&1; echo "bootstatus exit $?"
echo "=== INIX-490 VOICEOVER"
T=UITests; P="$W/p"; D="$P/Debug-iphonesimulator"; R="$D/$T-Runner.app"
python3 -I scripts/xctest/uitest_layout.py --host-app "$H" --xctest "$H/PlugIns/$T.xctest" --xcode "$DEV" --out "$P"
for f in "$R"/Frameworks/*.framework "$R"/Frameworks/*.dylib "$R/PlugIns/$T.xctest" "$R" "$D/UIProbe.app"; do codesign --force --sign - --timestamp=none "$f" 2>&1 | tail -1; done
to 420 xcodebuild test-without-building -xctestrun "$P/$T.xctestrun" -destination "id=$U" >"$W/vo.log" 2>&1; echo "xcodebuild exit $?"
grep -E "INIX490|Test Case|Executed|error|TEST EXECUTE|Utterance|utterance" "$W/vo.log" | cut -c1-400 | tail -40
echo "=== INIX-490 HOSTED"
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
to 600 xcodebuild test-without-building -xctestrun "$W/h/hosted.xctestrun" -destination "id=$U" >"$W/hosted.log" 2>&1; echo "xcodebuild exit $?"
grep -v -E "^\s*$|Malformed bundle" "$W/hosted.log" | cut -c1-300 | tail -70
to 120 xcrun simctl shutdown "$U"; to 120 xcrun simctl delete "$U"
echo "=== INIX-490 END"
