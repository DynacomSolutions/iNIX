#!/bin/bash
# 10.INIX-662: black-box Mac oracle for a hosted XCTest bundle on an iOS 27 simulator, so that dxrun and machbroker can be compared with it.
# Two ways a bundle runs inside a host app are captured:
#  - Apple's chain: xcodebuild test-without-building with an IsAppHostedTestBundle xctestrun. The host gets libXCTestBundleInject, an empty
#    XCTestConfigurationFilePath and an XCTestSessionIdentifier, and fetches its configuration from testmanagerd. Hosts: the UIScene UIProbe
#    app (examples/xctest-oracle/bundles-avail.tar.gz) and ToolHost (examples/xctest-oracle/toolhost.tar.gz, Foundation only).
#  - A configuration file: xcconfig (same tarball) archives an XCTestConfiguration that does not report to an IDE, and the host is started
#    with XCTestConfigurationFilePath naming it, by simctl spawn (as dxrun runs it), by simctl launch, and with testmanagerd booted out.
# Also captured: the host's environment, XCTestConfiguration's declared properties, testmanagerd's job and the files it maps, and the unified
# log. Nothing is disassembled; only Apple's tools and the repository's own binaries are run.
# Workflow xctest-oracle.yml (runner xcode27), script scripts/darwinuser/oracle662.sh. Output is between "=== INIX-662" markers; exits 0.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }
W="${RUNNER_TEMP:-/tmp}/inix662"; rm -rf "$W"; mkdir -p "$W/a" "$W/cap" "$W/h"
tar -C "$W/a" -xzf examples/xctest-oracle/bundles-avail.tar.gz; tar -C "$W/h" -xzf examples/xctest-oracle/toolhost.tar.gz
DEV="$(xcode-select -p)"; P="$DEV/Platforms/iPhoneSimulator.platform/Developer"
echo "=== INIX-662 HOST"; sw_vers; xcodebuild -version
U=$(to 120 scripts/xctest/sim_create.sh inix-662 iOS); echo "udid $U"
to 180 xcrun simctl boot "$U"; to 300 xcrun simctl bootstatus "$U" -b >/dev/null 2>&1; echo "bootstatus exit $?"
D="$HOME/Library/Developer/CoreSimulator/Devices/$U"
RTR=$(xcrun simctl list -j runtimes | python3 -c 'import json,sys;r=[x for x in json.load(sys.stdin)["runtimes"] if x["isAvailable"] and x["identifier"].split(".")[-1].startswith("iOS")];print(r[-1]["runtimeRoot"])')
echo "runtime root $RTR"
cp -R "$W/a/iossimulator/UIProbe.app" "$W/h/UIProbe.app"
for f in "$W"/h/*.app/PlugIns/*.xctest "$W"/h/*.app "$W/h/xcconfig"; do codesign --force --sign - --timestamp=none "$f" 2>&1 | tail -1; done
python3 - "$W/h" <<'PY'
import plistlib, sys
W = sys.argv[1]; root = "__TESTROOT__"; P = "__PLATFORMS__/iPhoneSimulator.platform/Developer"
for host, bid in (("UIProbe", "uk.co.dynacom.inix.uiprobe"), ("ToolHost", "uk.co.dynacom.inix.toolhost")):
    run = {"__xctestrun_metadata__": {"FormatVersion": 1}}
    for b in ("UnitTests", "SwiftTests"):
        run[b] = {"BlueprintName": b, "ProductModuleName": b, "IsAppHostedTestBundle": True, "TestHostPath": f"{root}/{host}.app",
                  "TestBundlePath": f"__TESTHOST__/PlugIns/{b}.xctest", "TestHostBundleIdentifier": bid,
                  "DependentProductPaths": [f"{root}/{host}.app", f"{root}/{host}.app/PlugIns/{b}.xctest"], "CommandLineArguments": [],
                  "EnvironmentVariables": {"OS_ACTIVITY_DT_MODE": "YES", "TERM": "dumb"},
                  "TestingEnvironmentVariables": {"DYLD_FRAMEWORK_PATH": f"{root}:{P}/Library/Frameworks:{P}/Library/PrivateFrameworks", "DYLD_LIBRARY_PATH": f"{root}:{P}/usr/lib",
                                                  "DYLD_INSERT_LIBRARIES": f"{P}/usr/lib/libXCTestBundleInject.dylib", "XCInjectBundleInto": "unused"}}
    plistlib.dump(run, open(f"{W}/{host}.xctestrun", "wb"))
PY
# The sampler keeps the first environment of every host process and testmanagerd's environment and mapped files while they exist.
( end=$((SECONDS+900)); while [ $SECONDS -lt $end ]; do
    for p in $(pgrep -f "(UIProbe|ToolHost).app/(UIProbe|ToolHost)"); do [ -f "$W/cap/host-$p.env" ] || ps -wwE -o pid,ppid,command -p "$p" >"$W/cap/host-$p.env" 2>&1; done
    for p in $(pgrep -f "usr/libexec/testmanagerd"); do [ -f "$W/cap/tmd-$p.env" ] || { ps -wwE -o pid,ppid,command -p "$p" >"$W/cap/tmd-$p.env" 2>&1; lsof -p "$p" >"$W/cap/tmd-$p.lsof" 2>&1; }; done
    sleep 0.3; done ) & SAMPLER=$!
T0=$(date '+%Y-%m-%d %H:%M:%S')
for host in UIProbe ToolHost; do for b in UnitTests SwiftTests; do
  echo "=== INIX-662 XCODEBUILD $host $b"
  to 300 xcodebuild test-without-building -xctestrun "$W/h/$host.xctestrun" -only-testing:"$b" -destination "id=$U" -resultBundlePath "$W/r-$host-$b.xcresult" >"$W/x-$host-$b.log" 2>&1; echo "xcodebuild exit $?"
  grep -v -E "^\s*$|Malformed bundle|DVTAssert|^Details|^Object|^Method|^Thread|feedbackassistant|IDETestOperations" "$W/x-$host-$b.log" | cut -c1-400 | tail -60
  echo "--- result bundle"
  to 120 xcrun xcresulttool get test-results tests --path "$W/r-$host-$b.xcresult" 2>&1 | grep -E '"(name|result|nodeType)"' | head -40
  to 120 xcrun xcresulttool export diagnostics --path "$W/r-$host-$b.xcresult" --output-path "$W/diag-$host-$b" >/dev/null 2>&1
  find "$W/diag-$host-$b" -name 'StandardOutputAndStandardError*' 2>/dev/null | while read -r f; do echo "--- stdout+stderr $(basename "$(dirname "$f")")"; cat "$f"; done
done; done
echo "=== INIX-662 HOST ENVIRONMENT"
for f in "$W"/cap/host-*.env; do echo "--- $(basename "$f")"; tr ' ' '\n' <"$f" | grep -E "^(XCTest|DYLD_INSERT|XCInject|TESTMANAGERD|XPC_SERVICE_NAME|/)" | sed -E 's#/Users/[^ ]*/(Devices|Containers)/[^ ]*#\1/...#' | head -20; done
echo "=== INIX-662 TESTMANAGERD"
for f in "$W"/cap/tmd-*.lsof; do echo "--- $(basename "$f")"; grep -E "txt|DTX|DVT|XCT|sock|unix" "$f" | head -60; done
for fw in DTXConnectionServices DVTInstrumentsFoundation; do for d in "$RTR/Developer/Library/PrivateFrameworks/$fw.framework" "$RTR/System/Library/PrivateFrameworks/$fw.framework"; do echo "--- $d"; ls -la "$d/" 2>&1 | head -8; done; done
to 60 xcrun simctl spawn "$U" launchctl print system/com.apple.testmanagerd 2>&1 | grep -E "state|program|pid|endpoints|com.apple" | head -30
# The configuration-file runs: ToolHost and UIProbe installed, xcconfig run in the simulator with XCTest's framework path.
FWP="$P/Library/Frameworks:$P/Library/PrivateFrameworks"
sx() { ( export SIMCTL_CHILD_DYLD_FRAMEWORK_PATH="$FWP" SIMCTL_CHILD_DYLD_LIBRARY_PATH="$P/usr/lib"; to 120 xcrun simctl spawn "$U" "$W/h/xcconfig" "$@" ); }
inj() { local c="$1"; shift; ( export SIMCTL_CHILD_DYLD_INSERT_LIBRARIES="$P/usr/lib/libXCTestBundleInject.dylib" SIMCTL_CHILD_XCTestConfigurationFilePath="$c" SIMCTL_CHILD_XCInjectBundleInto=unused \
    SIMCTL_CHILD_DYLD_FRAMEWORK_PATH="$FWP" SIMCTL_CHILD_DYLD_LIBRARY_PATH="$P/usr/lib" SIMCTL_CHILD_NSUnbufferedIO=YES; to "$@" ); }
echo "=== INIX-662 XCCONFIG PROPS"
sx props 2>&1; echo "exit $?"
for host in ToolHost UIProbe; do to 120 xcrun simctl install "$U" "$W/h/$host.app"; done
XT=$(xcrun simctl get_app_container "$U" uk.co.dynacom.inix.toolhost app); XU=$(xcrun simctl get_app_container "$U" uk.co.dynacom.inix.uiprobe app)
echo "toolhost container ${XT##*/Application/}"; mkdir -p "$D/data/tmp"
for b in UnitTests SwiftTests; do sx make "$D/data/tmp/$b.xctestconfiguration" "$XT/PlugIns/$b.xctest" "$b" 2>&1 | sed "s#$D#\$DEVICE#"; sx make "$D/data/tmp/ui-$b.xctestconfiguration" "$XU/PlugIns/$b.xctest" "$b" >/dev/null 2>&1; done
echo "=== INIX-662 XCCONFIG DUMP UnitTests"
sx dump "$D/data/tmp/UnitTests.xctestconfiguration" 2>&1 | sed -E "s#$XT#\$TOOLHOST#; s#[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}#UUID#; s#0x[0-9a-f]+#0xADDR#g"
for b in UnitTests SwiftTests; do
  echo "=== INIX-662 TOOLHOST SPAWN $b"
  inj "$D/data/tmp/$b.xctestconfiguration" 120 xcrun simctl spawn "$U" "$XT/ToolHost" 2>&1 | cut -c1-400 | head -80; echo "exit ${PIPESTATUS[0]}"
  echo "=== INIX-662 TOOLHOST SPAWN $b NO LAUNCH NOTE"
  ( export SIMCTL_CHILD_TOOLHOST_NO_LAUNCH_NOTE=1; inj "$D/data/tmp/$b.xctestconfiguration" 30 xcrun simctl spawn "$U" "$XT/ToolHost" 2>&1 | cut -c1-400 | head -20; echo "exit ${PIPESTATUS[0]}" )
  echo "=== INIX-662 TOOLHOST LAUNCH $b"
  inj "$D/data/tmp/$b.xctestconfiguration" 120 xcrun simctl launch --console-pty --terminate-running-process "$U" uk.co.dynacom.inix.toolhost 2>&1 | tr -d '\r' | cut -c1-400 | head -80; echo "exit ${PIPESTATUS[0]}"
  echo "=== INIX-662 UIPROBE LAUNCH $b"
  inj "$D/data/tmp/ui-$b.xctestconfiguration" 120 xcrun simctl launch --console-pty --terminate-running-process "$U" uk.co.dynacom.inix.uiprobe 2>&1 | tr -d '\r' | cut -c1-400 | head -80; echo "exit ${PIPESTATUS[0]}"
done
echo "=== INIX-662 NO TESTMANAGERD"
to 60 xcrun simctl spawn "$U" launchctl bootout system/com.apple.testmanagerd 2>&1; echo "bootout exit $?"
to 30 xcrun simctl spawn "$U" launchctl print system/com.apple.testmanagerd 2>&1 | head -2; pgrep -fl "usr/libexec/testmanagerd" | grep -v Xcode.app
for b in UnitTests SwiftTests; do
  echo "--- toolhost spawn $b"
  inj "$D/data/tmp/$b.xctestconfiguration" 120 xcrun simctl spawn "$U" "$XT/ToolHost" 2>&1 | cut -c1-400 | head -80; echo "exit ${PIPESTATUS[0]}"
done
echo "=== INIX-662 UNIFIED LOG"
to 180 xcrun simctl spawn "$U" log show --start "$T0" --style compact --info \
  --predicate 'process == "testmanagerd" OR process == "ToolHost" OR subsystem BEGINSWITH "com.apple.dt.xctest" OR subsystem == "com.apple.xctest"' 2>&1 | cut -c1-300 | grep -v -E "^\s*$" | head -300
kill "$SAMPLER" 2>/dev/null
to 120 xcrun simctl shutdown "$U"; to 120 xcrun simctl delete "$U"
echo "=== INIX-662 END"
