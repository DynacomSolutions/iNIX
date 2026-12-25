#!/bin/bash
# 14.INIX-922: Mac oracle. Installs the pinned idb for this job (idb_install_mac.sh, under the job's temp dir), runs the AX build of ScreenProbe
# (fixtures/screenprobe.m, -DSCREENPROBE_AX) on an iPhone 17 Pro and records the real `idb ui describe-all --json` (flat and --nested), the text form
# and `idb ui describe-point --json` for fixed points. Workflow xctest-oracle.yml (runner xcode27), script scripts/darwinuser/oracle922.sh.
# Output between "=== INIX-922" markers; each step prints "--- NAME", its stdout, "--- NAME stderr", the stderr tail and "--- NAME exit N".
set +e
cd "$(dirname "$0")/../.." || exit 1
W=$(mktemp -d)
CPID=""; CPID2=""
cleanup() { [ -n "$CPID" ] && kill "$CPID" 2>/dev/null; [ -n "$CPID2" ] && kill "$CPID2" 2>/dev/null; [ -n "$U" ] && { xcrun simctl shutdown "$U" >/dev/null 2>&1; xcrun simctl delete "$U" >/dev/null 2>&1; }; rm -rf "$W"; }
trap cleanup EXIT
step() { local n=$1; shift; perl -e 'alarm shift; exec @ARGV' 300 "$@" >"$W/o" 2>"$W/e"; local rc=$?
  echo "--- $n"; cat "$W/o"; echo "--- $n stderr"; tail -20 "$W/e"; echo "--- $n exit $rc"; return $rc; }
echo "=== INIX-922 HOST"; sw_vers; xcodebuild -version | head -1; python3 --version
step install-idb bash scripts/darwinuser/idb_install_mac.sh "$W/idb-tools" || { echo "=== INIX-922 INSTALL FAILED"; echo "=== INIX-922 END"; exit 0; }
export PATH="$W/idb-tools/companion:$W/idb-tools/venv/bin:$PATH"
SIM=$(xcrun --sdk iphonesimulator --show-sdk-path)
mkdir -p "$W/ScreenProbe.app"; cp scripts/darwinuser/fixtures/screenprobe-Info.plist "$W/ScreenProbe.app/Info.plist"
step build-screenprobe xcrun clang --target=arm64-apple-ios16.0-simulator -isysroot "$SIM" -fobjc-arc -DSCREENPROBE_AX -DSCREENPROBE_AX_KEEP -framework UIKit -framework Foundation \
  -framework CoreGraphics -o "$W/ScreenProbe.app/ScreenProbe" scripts/darwinuser/fixtures/screenprobe.m
step sign-screenprobe codesign -s - -f "$W/ScreenProbe.app"
RT=$(xcrun simctl list runtimes | grep -o 'com.apple.CoreSimulator.SimRuntime.iOS-27-0' | head -1)
U=$(xcrun simctl create inix-922 com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro "$RT"); echo "device $U"
xcrun simctl bootstatus "$U" -b >/dev/null 2>&1
step install xcrun simctl install "$U" "$W/ScreenProbe.app"
xcrun simctl launch --console "$U" uk.co.dynacom.inix.screenprobe >"$W/sp.out" 2>&1 & CPID2=$!
sleep 25
echo "--- screenprobe own tree (ax lines)"; grep -a "screenprobe: ax" "$W/sp.out" | cut -c1-300
step idb-list-targets idb list-targets
step describe-all-json idb ui describe-all --udid "$U" --json
step describe-all-nested idb ui describe-all --udid "$U" --json --nested
step describe-all-text idb ui describe-all --udid "$U"
for p in "30 130" "60 180" "40 224" "100 265" "100 305" "300 600" "5 5" "201 135"; do
  set -- $p; step "describe-point-$1-$2" idb ui describe-point --udid "$U" "$1" "$2" --json
done
step describe-point-text idb ui describe-point --udid "$U" 60 180
echo "=== INIX-922 END"; exit 0
