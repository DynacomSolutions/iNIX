#!/bin/bash
# 14.INIX-934: Mac oracle (from oracle922.sh). Installs the pinned idb for this job (idb_install_mac.sh, under the job's temp dir) and runs four AX builds of ScreenProbe
# (fixtures/screenprobe.m) on an iPhone 17 Pro, each with idb: variant "more" (-DSCREENPROBE_AX_MORE: the five controls and 16 more: stepper, segmented control, picker, sliders,
# text fields, switches, link, image, header, selected and disabled buttons), variant "traits" (-DSCREENPROBE_AX_TRAITS: the five controls and one plain view per trait bit 0 to 39) and variant "pairs" (-DSCREENPROBE_AX_PAIRS: pairs of the trait bits that give a type) and variant "mixed" (-DSCREENPROBE_AX_MIXED: those bits with the subrole and enabled bits, and bits 40 to 63).
# Both build with -DSCREENPROBE_AX_KEEP, so that the controls stay on screen. Per variant it records the real `idb ui describe-all --json` (flat and --nested) and
# `idb ui describe-point --json` for fixed points, and the app's own tree (`screenprobe: ax`, `axvalue` and `dump pid` lines). Workflow xctest-oracle.yml (runner xcode27).
# Output between "=== INIX-934" markers; each step prints "--- NAME", its stdout, "--- NAME stderr", the stderr tail and "--- NAME exit N".
set +e
cd "$(dirname "$0")/../.." || exit 1
W=$(mktemp -d)
CPID2=""
cleanup() { [ -n "$CPID2" ] && kill "$CPID2" 2>/dev/null; [ -n "$U" ] && { xcrun simctl shutdown "$U" >/dev/null 2>&1; xcrun simctl delete "$U" >/dev/null 2>&1; }; rm -rf "$W"; }
trap cleanup EXIT
step() { local n=$1; shift; perl -e 'alarm shift; exec @ARGV' 300 "$@" >"$W/o" 2>"$W/e"; local rc=$?
  echo "--- $n"; cat "$W/o"; echo "--- $n stderr"; tail -20 "$W/e"; echo "--- $n exit $rc"; return $rc; }
echo "=== INIX-934 HOST"; sw_vers; xcodebuild -version | head -1; python3 --version
step install-idb bash scripts/darwinuser/idb_install_mac.sh "$W/idb-tools" || { echo "=== INIX-934 INSTALL FAILED"; echo "=== INIX-934 END"; exit 0; }
export PATH="$W/idb-tools/companion:$W/idb-tools/venv/bin:$PATH"
SIM=$(xcrun --sdk iphonesimulator --show-sdk-path)
RT=$(xcrun simctl list runtimes | grep -o 'com.apple.CoreSimulator.SimRuntime.iOS-27-0' | head -1)
U=$(xcrun simctl create inix-934 com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro "$RT"); echo "device $U"
xcrun simctl bootstatus "$U" -b >/dev/null 2>&1
BID=uk.co.dynacom.inix.screenprobe
variant() {  # NAME FLAG POINTS...
  local v=$1 flag=$2; shift 2
  echo "=== INIX-934 VARIANT $v"
  rm -rf "$W/ScreenProbe.app"; mkdir -p "$W/ScreenProbe.app"; cp scripts/darwinuser/fixtures/screenprobe-Info.plist "$W/ScreenProbe.app/Info.plist"
  step "build-$v" xcrun clang --target=arm64-apple-ios16.0-simulator -isysroot "$SIM" -fobjc-arc -DSCREENPROBE_AX -DSCREENPROBE_AX_KEEP "-D$flag" -framework UIKit -framework Foundation \
    -framework CoreGraphics -o "$W/ScreenProbe.app/ScreenProbe" scripts/darwinuser/fixtures/screenprobe.m
  step "sign-$v" codesign -s - -f "$W/ScreenProbe.app"
  xcrun simctl terminate "$U" "$BID" >/dev/null 2>&1; [ -n "$CPID2" ] && kill "$CPID2" 2>/dev/null
  step "install-$v" xcrun simctl install "$U" "$W/ScreenProbe.app"
  xcrun simctl launch --console "$U" "$BID" >"$W/sp.out" 2>&1 & CPID2=$!
  for _ in $(seq 1 60); do grep -aq "screenprobe: ax end" "$W/sp.out" && break; sleep 3; done; sleep 5
  echo "--- own-tree-$v"; grep -a "screenprobe: ax\|screenprobe: dump pid" "$W/sp.out"
  echo "--- simctl-launch-$v"; head -2 "$W/sp.out" | cut -c1-200
  step "describe-all-$v" idb ui describe-all --udid "$U" --json
  step "describe-all-nested-$v" idb ui describe-all --udid "$U" --json --nested
  local p
  for p in "$@"; do
    set -- $p; step "describe-point-$v-$1-$2" idb ui describe-point --udid "$U" "$1" "$2" --json
  done
}
variant more SCREENPROBE_AX_MORE "30 130" "60 180" "40 224" "100 265" "100 305" "40 356" "90 356" "300 355" "50 400" "120 400" "190 400" "280 400" "100 445" "280 450" "60 495" "250 500" \
  "100 542" "270 540" "150 630" "40 716" "190 716" "90 762" "90 805" "280 805" "300 600" "5 5"
variant traits SCREENPROBE_AX_TRAITS "30 130" "50 706" "140 720" "230 734" "320 748"
variant pairs SCREENPROBE_AX_PAIRS "30 130" "40 340" "104 340" "40 364" "300 400" "168 460" "40 480"
variant mixed SCREENPROBE_AX_MIXED "30 130" "40 340" "104 340" "40 364" "300 400" "168 460" "40 480"
echo "=== INIX-934 END"; exit 0
