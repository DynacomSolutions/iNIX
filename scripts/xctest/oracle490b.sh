#!/bin/bash
# 2.INIX-490, run 3: Swift Testing through hostless .xctestrun files (no app host, so no UIScene abort): macOS destination, and the iOS 27.0 simulator.
# Workflow xctest-oracle.yml job xctest-oracle27. Results print between markers; exits 1 on a FAIL verdict (2.INIX-539).
set +e
cd "$(dirname "$0")/../.." || exit 1
. scripts/xctest/verdict.sh
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }
W="${RUNNER_TEMP:-/tmp}/inix490b"; rm -rf "$W"; mkdir -p "$W"; tar -C "$W" -xzf examples/xctest-oracle/bundles-avail.tar.gz
echo "=== INIX-490B HOST"; xcodebuild -version
mk() { # mk OUT BUNDLEDIR_TEMPLATE PLATFORMDIR DYLD
python3 - "$@" <<'PY'
import plistlib, sys
out, d, plat, ins = sys.argv[1:5]
def e(n):
    t = {"DYLD_FRAMEWORK_PATH": f"__PLATFORMS__/{plat}.platform/Developer/Library/Frameworks:__PLATFORMS__/{plat}.platform/Developer/Library/PrivateFrameworks",
         "DYLD_LIBRARY_PATH": f"__PLATFORMS__/{plat}.platform/Developer/usr/lib"}
    if ins: t["DYLD_INSERT_LIBRARIES"] = ins
    return {"BlueprintName": n, "ProductModuleName": n, "TestBundlePath": f"__TESTROOT__/{n}.xctest", "DependentProductPaths": [f"__TESTROOT__/{n}.xctest"],
            "TestHostPath": "__PLATFORMS__/%s.platform/Developer/Library/Xcode/Agents/xctest" % plat, "CommandLineArguments": [], "TestingEnvironmentVariables": t}
plistlib.dump({"SwiftTests": e("SwiftTests"), "UnitTests": e("UnitTests"), "__xctestrun_metadata__": {"FormatVersion": 1}}, open(out, "wb"))
PY
}
echo "=== INIX-490B MACOS"
M="$W/macos/UIProbe.app/Contents/PlugIns"; mkdir -p "$W/mt"; cp -R "$M"/SwiftTests.xctest "$M"/UnitTests.xctest "$W/mt/"
for b in "$W"/mt/*.xctest; do codesign --force -s - "$b" 2>&1 | tail -1; done
mk "$W/mt/m.xctestrun" "" MacOSX ""
to 300 xcodebuild test-without-building -xctestrun "$W/mt/m.xctestrun" -destination "platform=macOS" >"$W/m.log" 2>&1; X=$?; echo "xcodebuild exit $X"; verdict "macos hostless" $X "$W/m.log"
grep -v -E "^\s*$|Malformed bundle" "$W/m.log" | cut -c1-300 | tail -50
echo "=== INIX-490B IOSSIM"
U=$(to 120 scripts/xctest/sim_create.sh inix-490b); to 180 xcrun simctl boot "$U"; to 300 xcrun simctl bootstatus "$U" -b >/dev/null 2>&1
S="$W/iossimulator/UIProbe.app/PlugIns"; mkdir -p "$W/st"; cp -R "$S"/SwiftTests.xctest "$S"/UnitTests.xctest "$W/st/"
for b in "$W"/st/*.xctest; do codesign --force -s - "$b" 2>&1 | tail -1; done
mk "$W/st/s.xctestrun" "" iPhoneSimulator "__SIMRUNTIMEROOT__/usr/lib/libMainThreadChecker.dylib:/usr/lib/libRPAC.dylib"
to 300 xcodebuild test-without-building -xctestrun "$W/st/s.xctestrun" -destination "id=$U" >"$W/s.log" 2>&1; X=$?; echo "xcodebuild exit $X"; verdict "iossim hostless" $X "$W/s.log"
grep -v -E "^\s*$|Malformed bundle" "$W/s.log" | cut -c1-300 | tail -50
to 120 xcrun simctl shutdown "$U"; to 120 xcrun simctl delete "$U"
echo "=== INIX-490B END"
exit $V_FAIL
