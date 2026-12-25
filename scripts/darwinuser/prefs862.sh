#!/bin/bash
# 10.INIX-862: a live preference change reaches another process of the device (fixtures/prefs862.m), the Mac side. Builds Prefs862.app for
# the iOS simulator, boots an iPhone simulator, and runs it twice: `simctl launch --console` (the app; sim-launch's counterpart) and
# `simctl spawn` of its executable (a plain device process, HOME = the device data). Also records the device's cfprefsd job.
# Dispatch only through scratch/r3/oracle-dispatch.sh style: gh workflow run xctest-oracle.yml -f ref=BRANCH -f runner=xcode27
#   -f script=scripts/darwinuser/prefs862.sh
# Output between "===== PREFS862 BEGIN =====" and "===== PREFS862 END =====" (docs/research/artifacts/inix-862/mac-oracle-RUN.txt).
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
W=${RUNNER_TEMP:-/tmp}/prefs862; rm -rf "$W"; mkdir -p "$W/Prefs862.app"
BID=uk.co.dynacom.inix.prefs862
xcrun -sdk iphonesimulator clang -target arm64-apple-ios17.0-simulator -fobjc-arc -framework Foundation -o "$W/Prefs862.app/Prefs862" "$HERE/fixtures/prefs862.m" || exit 1
cat > "$W/Prefs862.app/Info.plist" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleExecutable</key><string>Prefs862</string>
  <key>CFBundleIdentifier</key><string>$BID</string>
  <key>CFBundleName</key><string>Prefs862</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>CFBundleSupportedPlatforms</key><array><string>iPhoneSimulator</string></array>
  <key>MinimumOSVersion</key><string>17.0</string>
</dict></plist>
PL
codesign -f -s - "$W/Prefs862.app" >/dev/null 2>&1
rt=$(xcrun simctl list runtimes -j | python3 -c 'import json,sys; r=[x for x in json.load(sys.stdin)["runtimes"] if x["platform"]=="iOS" and x["isAvailable"]]; print(r[-1]["identifier"])')
udid=$(xcrun simctl create prefs862 "iPhone 17 Pro" "$rt" 2>/dev/null || xcrun simctl create prefs862 com.apple.CoreSimulator.SimDeviceType.iPhone-16 "$rt")
xcrun simctl boot "$udid"; xcrun simctl bootstatus "$udid" -b >/dev/null
trap 'xcrun simctl shutdown "$udid" >/dev/null 2>&1; xcrun simctl delete "$udid" >/dev/null 2>&1' EXIT
xcrun simctl install "$udid" "$W/Prefs862.app"
echo "===== PREFS862 BEGIN ====="
echo "== runtime $rt"; sw_vers -productVersion | sed 's/^/macos /'
echo "== app"
perl -e 'alarm shift; exec @ARGV' 300 xcrun simctl launch --console "$udid" "$BID" 120 > "$W/app.txt" 2>&1; lrc=$?
grep '^prefs862: ' "$W/app.txt"
echo "== launch rc $lrc"
echo "== spawn"
exe=$(xcrun simctl get_app_container "$udid" "$BID")/Prefs862
perl -e 'alarm shift; exec @ARGV' 300 xcrun simctl spawn "$udid" "$exe" 120 > "$W/spawn.txt" 2>&1; src=$?
grep '^prefs862: ' "$W/spawn.txt"
echo "== spawn rc $src"
echo "== cfprefsd job"
xcrun simctl spawn "$udid" launchctl print system/com.apple.cfprefsd.xpc.daemon 2>&1 | grep -E '^\s*(state|program|pid|active count|path)\s*=' | head -8
echo "== cfprefsd environment"
xcrun simctl spawn "$udid" launchctl print system/com.apple.cfprefsd.xpc.daemon 2>&1 | sed -n '/environment = {/,/}/p' | head -20
echo "===== PREFS862 END ====="
