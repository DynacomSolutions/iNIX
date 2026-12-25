#!/bin/bash
# 10.INIX-862: a live preference change reaches another process of the device (fixtures/prefs862.m), the Linux side: sim-launch starts
# Prefs862.app; the app observes a key of its suite, starts itself as the writer (posix_spawn: the same bootstrap port and HOME), and
# waits for the change notification. The counterpart of scripts/darwinuser/prefs862.sh (the Mac, `simctl launch --console`).
#   bash scripts/darwinuser/prefs862_linux.sh OUT_DIR    (the consumer entry's sim-launch environment: env.sh of the setup action)
# Writes OUT_DIR/prefs862.txt between "===== PREFS862 BEGIN =====" and "===== PREFS862 END ====="; prefs862_eq.py compares it with the
# Mac record (docs/research/artifacts/inix-862/). Exit 0 when the app printed PASS.
set -uo pipefail
OUT=${1:?out dir}; mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd)
HERE=$(cd "$(dirname "$0")" && pwd)
: "${INIX_CLANG:?}" "${INIX_SDK_IPHONESIMULATOR:?}" "${INIX_RCODESIGN:?}" "${SIMROOT:?}"
BID=uk.co.dynacom.inix.prefs862
W=$OUT/work; rm -rf "$W"; mkdir -p "$W/Prefs862.app"
"$INIX_CLANG" --target=arm64-apple-ios17.0-simulator -isysroot "$INIX_SDK_IPHONESIMULATOR" -fobjc-arc -framework Foundation -fuse-ld=lld -O1 \
  -o "$W/Prefs862.app/Prefs862" "$HERE/fixtures/prefs862.m" || exit 1
python3 -I - "$W/Prefs862.app/Info.plist" "$BID" <<'PY'
import plistlib, sys
plistlib.dump({"CFBundleExecutable": "Prefs862", "CFBundleIdentifier": sys.argv[2], "CFBundleName": "Prefs862", "CFBundlePackageType": "APPL",
               "CFBundleShortVersionString": "1.0", "CFBundleVersion": "1", "CFBundleSupportedPlatforms": ["iPhoneSimulator"],
               "MinimumOSVersion": "17.0"}, open(sys.argv[1], "wb"))
PY
"$INIX_RCODESIGN" sign "$W/Prefs862.app" > "$W/sign.log" 2>&1 || { cat "$W/sign.log"; exit 1; }
export SIM_LAUNCH_HOME=$W/devices
rc=0
timeout 1200 python3 -I "$HERE/simlaunch.py" --until-exit --timeout 900 "$W/Prefs862.app" 120 > "$W/sim-launch.out" 2> "$W/sim-launch.err" || rc=$?
log=$(ls -t "$W"/devices/*/Logs/launch-$BID.log 2>/dev/null | head -n 1)
{
  echo "===== PREFS862 BEGIN ====="
  echo "== app"
  grep -h '^prefs862: ' "$W/sim-launch.err" "$W/sim-launch.out"
  echo "== launch rc $rc"
  echo "===== PREFS862 END ====="
} > "$OUT/prefs862.txt"
cat "$OUT/prefs862.txt"
[ -n "$log" ] && { echo "== launch log tail ($log)"; grep -E 'cfprefsd|lshost: (spawned|job)' "$log" | head -20; }
grep -q '^prefs862: PASS' "$OUT/prefs862.txt"
