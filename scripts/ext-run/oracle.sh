#!/bin/bash
# 10.INIX-515: run the Linux-built extensions on the Mac VM. tvOS Top Shelf provider and its XCTest on a tvOS simulator, macOS XPC service, login item, helper and plug-in on the host.
# Inputs: examples/ext-run/ext-run.tar.gz (scripts/ext-run/build.py) and the prebuilt TVLab and MacLab zips in examples/runtime-artefacts. Runs via workflow xctest-oracle.yml (script input).
# Nothing is built. Results print between markers; always exits 0 so every step reports. INIX_515_AQUA=true runs the macOS probe in the logged-in user's Aqua session.
set +e
cd "$(dirname "$0")/../.." || exit 1
R="$PWD"; W="${RUNNER_TEMP:-/tmp}/inix515"; rm -rf "$W"; mkdir -p "$W/x" "$W/tv" "$W/mac"; tar -C "$W/x" -xzf examples/ext-run/ext-run.tar.gz
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }
DEV="$(xcode-select -p)"
echo "=== INIX-515 HOST"; sw_vers; uname -m; xcodebuild -version; xcrun simctl list runtimes
AQ=""
if [ "$INIX_515_AQUA" = true ]; then U0=$(id -un); AQ="sudo -n launchctl asuser $(id -u) sudo -n -E -u $U0 -H"; $AQ true || { echo "aqua wrapper refused"; AQ=""; }; fi
echo "session: $(launchctl managername); aqua wrapper: ${AQ:-none}"

echo "=== INIX-515 TVOS"
RTJ=$(xcrun simctl list -j runtimes)
RT=$(echo "$RTJ" | python3 -c 'import json,sys;r=[x for x in json.load(sys.stdin)["runtimes"] if x["isAvailable"] and x["identifier"].split(".")[-1].startswith("tvOS")];print(r[-1]["identifier"]+" "+r[-1]["version"] if r else "")')
set -- $RT; RTID="$1"; RTV="$2"; echo "runtime $RTID $RTV"
case "$RTV" in 27*) ZIP=TVLab-appletvsimulator-arm64-min27.zip;; *) ZIP=TVLab-appletvsimulator-arm64.zip;; esac
unzip -q -o "examples/runtime-artefacts/$ZIP" -d "$W/tv"; APP="$W/tv/TVLab.app"; APPEX="$APP/PlugIns/TopShelf.appex"
DT=$(echo "$RTJ" | python3 -c 'import json,sys;rt=[x for x in json.load(sys.stdin)["runtimes"] if x["isAvailable"] and x["identifier"].split(".")[-1].startswith("tvOS")][-1];t=[d for d in rt["supportedDeviceTypes"] if d["name"].startswith("Apple TV")];print(next((d for d in t if d["name"]=="Apple TV 4K (3rd generation)"),t[-1])["identifier"])')
UD=$(xcrun simctl create inix-515 "$DT" "$RTID"); echo "udid $UD devicetype $DT"
xcrun simctl boot "$UD" && to 300 xcrun simctl bootstatus "$UD" -b >/dev/null 2>&1
PROBE="$W/x/tvos/TopShelfProbe"; BUN="$W/x/tvos/TopShelfProvider.bundle"; XCB="$W/x/tvos/TopShelfTests.xctest"; chmod +x "$PROBE"
for p in "$PROBE" "$BUN" "$XCB" "$APPEX" "$APP"; do codesign -f -s - "$p" 2>&1 | tail -1; done
echo "--- install TVLab (extension registration)"; xcrun simctl install "$UD" "$APP"; echo "exit $?"
echo "--- pluginkit in the simulator"; to 60 xcrun simctl spawn "$UD" pluginkit -mAvv -p com.apple.tv-top-shelf 2>&1 | head -20
echo "--- appex Mach-O"; file "$APPEX/TopShelf"; lipo -archs "$APPEX/TopShelf"; otool -hv "$APPEX/TopShelf" | tail -2
echo "--- TopShelfProbe: provider invoked (appex first, then the MH_BUNDLE link of the same source)"
to 120 xcrun simctl spawn "$UD" "$PROBE" "$APPEX/TopShelf" "$BUN" 2>&1 | tail -20; echo "exit ${PIPESTATUS[0]}"
echo "--- TopShelf.appex executable itself, spawned host-less for 6 s (the extension runtime needs the Top Shelf host to connect)"
( to 6 xcrun simctl spawn "$UD" "$APPEX/TopShelf" 2>&1 | tail -5; echo "exit ${PIPESTATUS[0]}" )
SIMP="$DEV/Platforms/AppleTVSimulator.platform/Developer"; XCT="$SIMP/Library/Xcode/Agents/xctest"; [ -x "$XCT" ] || XCT=$(ls "$SIMP"/Library/Xcode/Agents/xctest "$SIMP"/usr/bin/xctest 2>/dev/null | head -1)
echo "sim xctest: $XCT"
echo "--- TopShelfTests: simctl spawn xctest"
SIMCTL_CHILD_DYLD_FRAMEWORK_PATH="$SIMP/Library/Frameworks:$SIMP/Library/PrivateFrameworks" SIMCTL_CHILD_DYLD_LIBRARY_PATH="$SIMP/usr/lib" SIMCTL_CHILD_INIX_PROVIDER="$APPEX/TopShelf:$BUN" \
  to 180 xcrun simctl spawn "$UD" "$XCT" "$XCB" 2>&1 | tail -30; echo "exit ${PIPESTATUS[0]}"
xcrun simctl shutdown "$UD"; xcrun simctl delete "$UD"

echo "=== INIX-515 MACOS"
unzip -q -o examples/runtime-artefacts/MacLab-macos-universal.zip -d "$W/mac"; MA="$W/mac/MacLab.app"; cp "$W/x/macos/MacProbe" "$MA/Contents/MacOS/MacProbe"; chmod +x "$MA/Contents/MacOS/MacProbe"
RES=examples/macos-lab/Resources
sign() { # sign A|B: A keeps the lab's sandbox entitlements, B signs without entitlements (diagnosis)
  e() { [ "$1" = A ] && echo "--entitlements $RES/$2"; }
  codesign -f -s - $(e $1 XPCService.entitlements) "$MA/Contents/XPCServices/LabXPCService.xpc"
  codesign -f -s - $(e $1 LoginItem.entitlements) "$MA/Contents/Library/LoginItems/LabLoginItem.app"
  codesign -f -s - $(e $1 Tool.entitlements) "$MA/Contents/Helpers/lab-helper"
  codesign -f -s - "$MA/Contents/PlugIns/LabPlugIn.bundle"
  codesign -f -s - $(e $1 App.entitlements) "$MA/Contents/MacOS/MacProbe"
  codesign -f -s - $(e $1 App.entitlements) "$MA"
}
for V in A B; do
  echo "--- MacProbe variant $V ($([ $V = A ] && echo sandboxed || echo unsandboxed)): XPC service, login item, helper"
  sign $V 2>&1 | grep -v "replacing existing signature"
  codesign -d --entitlements - "$MA/Contents/XPCServices/LabXPCService.xpc" 2>&1 | grep -c "app-sandbox" | sed 's/^/xpc sandbox entitlement count: /'
  to 120 $AQ "$MA/Contents/MacOS/MacProbe" 2>&1 | tail -20; echo "exit ${PIPESTATUS[0]}"
  [ $V = A ] && sudo -n sfltool dumpbtm 2>/dev/null | grep -i -B2 -A8 "macoslab" | head -30
done
sign A >/dev/null 2>&1
echo "--- MacTests: xcrun xctest"
codesign -f -s - "$W/x/macos/MacTests.xctest" 2>&1 | tail -1
INIX_APP="$MA" to 120 xcrun xctest "$W/x/macos/MacTests.xctest" 2>&1 | tail -30; echo "exit ${PIPESTATUS[0]}"
echo "=== INIX-515 END"
