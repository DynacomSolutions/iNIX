#!/bin/bash
# 2.INIX-524 (gap G9): Swift Testing and XCTest bundles built on Linux (examples/xctest-oracle/bundles-tvwatch.tar.gz, from `run.py --only tvsimulator,watchsimulator`)
# run through `xcodebuild test-without-building` on the tvOS and watchOS 27.0 simulators, hostless (platform xctest agent) and hosted (Linux-built host app + libXCTestBundleInject).
# INIX_524_TARGETS selects tvos and/or watchos. Workflow xctest-oracle.yml job xctest-oracle27. Results print between markers; exits 1 if any VERDICT line is FAIL (2.INIX-539).
set +e
cd "$(dirname "$0")/../.." || exit 1
. scripts/xctest/verdict.sh
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }
W="${RUNNER_TEMP:-/tmp}/inix524"; rm -rf "$W"; mkdir -p "$W"; tar -C "$W" -xzf examples/xctest-oracle/bundles-tvwatch.tar.gz
DEV="$(xcode-select -p)"; echo "=== INIX-524 HOST"; xcodebuild -version; xcrun simctl list runtimes | grep -E "tvOS|watchOS"
mk() { # mk OUT hostless|hosted PLATFORM(dir) HOSTBUNDLEID
python3 - "$@" <<'PY'
import plistlib, sys
out, mode, plat, hid = sys.argv[1:5]
P = f"__PLATFORMS__/{plat}.platform/Developer"; root = "__TESTROOT__"
ins = f"__SIMRUNTIMEROOT__/usr/lib/libMainThreadChecker.dylib:{P}/usr/lib/libXCTestBundleInject.dylib:/usr/lib/libRPAC.dylib" if mode == "hosted" else "__SIMRUNTIMEROOT__/usr/lib/libMainThreadChecker.dylib:/usr/lib/libRPAC.dylib"
def e(n):
    t = {"DYLD_FRAMEWORK_PATH": f"{root}:{P}/Library/Frameworks:{P}/Library/PrivateFrameworks", "DYLD_LIBRARY_PATH": f"{root}:{P}/usr/lib", "DYLD_INSERT_LIBRARIES": ins}
    if mode == "hosted":
        return {"BlueprintName": n, "ProductModuleName": n, "IsAppHostedTestBundle": True, "TestHostPath": f"{root}/UIProbe.app", "TestBundlePath": f"__TESTHOST__/PlugIns/{n}.xctest",
                "TestHostBundleIdentifier": hid, "DependentProductPaths": [f"{root}/UIProbe.app", f"{root}/UIProbe.app/PlugIns/{n}.xctest"], "CommandLineArguments": [],
                "EnvironmentVariables": {"OS_ACTIVITY_DT_MODE": "YES", "TERM": "dumb"}, "TestingEnvironmentVariables": {**t, "XCInjectBundleInto": "unused"}}
    return {"BlueprintName": n, "ProductModuleName": n, "TestBundlePath": f"{root}/{n}.xctest", "DependentProductPaths": [f"{root}/{n}.xctest"],
            "TestHostPath": f"{P}/Library/Xcode/Agents/xctest", "CommandLineArguments": [], "TestingEnvironmentVariables": t}
plistlib.dump({"SwiftTests": e("SwiftTests"), "UnitTests": e("UnitTests"), "__xctestrun_metadata__": {"FormatVersion": 1}}, open(out, "wb"))
PY
}
F='^\s*$|Malformed bundle|DVTAssert|^Details|^Object|^Method|^Thread|feedbackassistant|IDETestOperations'
for T in ${INIX_524_TARGETS:-tvos watchos}; do
  case $T in tvos) PL=tvOS; PF=AppleTVSimulator; D=tvsimulator;; watchos) PL=watchOS; PF=WatchSimulator; D=watchsimulator;; esac
  echo "=== INIX-524 $T"
  ls "$DEV/Platforms/$PF.platform/Developer/Library/Xcode/Agents" 2>&1 | head; ls "$DEV/Platforms/$PF.platform/Developer/usr/lib" | grep -i inject
  U=$(to 120 scripts/xctest/sim_create.sh inix-524-$T $PL); echo "udid $U"; to 180 xcrun simctl boot "$U"; to 300 xcrun simctl bootstatus "$U" -b >/dev/null 2>&1; echo "bootstatus exit $?"
  H="$W/$D/UIProbe.app"
  for f in "$H"/PlugIns/*.xctest "$H"; do codesign --force --sign - --timestamp=none "$f" 2>&1 | tail -1; done
  echo "--- $T HOSTLESS"; rm -rf "$W/$T-hl"; mkdir "$W/$T-hl"; cp -R "$H"/PlugIns/SwiftTests.xctest "$H"/PlugIns/UnitTests.xctest "$W/$T-hl/"
  mk "$W/$T-hl/hl.xctestrun" hostless $PF x
  to 300 xcodebuild test-without-building -xctestrun "$W/$T-hl/hl.xctestrun" -destination "id=$U" >"$W/$T-hl.log" 2>&1; X=$?; echo "xcodebuild exit $X"; verdict "$T hostless" $X "$W/$T-hl.log"
  grep -v -E "$F" "$W/$T-hl.log" | cut -c1-300 | tail -40
  echo "--- $T HOSTED"; rm -rf "$W/$T-h"; mkdir "$W/$T-h"; cp -R "$H" "$W/$T-h/UIProbe.app"
  mk "$W/$T-h/h.xctestrun" hosted $PF uk.co.dynacom.inix.uiprobe
  to 240 xcodebuild test-without-building -xctestrun "$W/$T-h/h.xctestrun" -destination "id=$U" >"$W/$T-h.log" 2>&1; X=$?; echo "xcodebuild exit $X"; verdict "$T hosted" $X "$W/$T-h.log"
  grep -v -E "$F|param_|^ +\"" "$W/$T-h.log" | cut -c1-300 | tail -60
  to 120 xcrun simctl shutdown "$U"; to 120 xcrun simctl delete "$U"
done
echo "=== INIX-524 END"
exit $V_FAIL
