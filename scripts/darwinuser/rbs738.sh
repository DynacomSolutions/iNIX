#!/bin/bash
# 10.INIX-738 (render plan R2): runningboardd and the app's process, the Mac side. Builds fixtures/rbsprobe.m for the iOS simulator, packs it as
# RBSProbe.app, boots an iPhone simulator, installs and launches it (`simctl launch --console`), and records the probe's lines and what the
# simulator's launchd says about runningboardd and the app's job (`launchctl print` through `simctl spawn`).
# Dispatch: gh workflow run xctest-oracle.yml -f ref=BRANCH -f runner=xcode27 -f script=scripts/darwinuser/rbs738.sh
# Output between "===== RBS738 BEGIN =====" and "===== RBS738 END =====" (docs/research/artifacts/inix-738/mac-oracle-RUN.txt).
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
W=${RUNNER_TEMP:-/tmp}/rbs738; rm -rf "$W"; mkdir -p "$W/RBSProbe.app"
BID=uk.co.dynacom.inix.rbsprobe
xcrun -sdk iphonesimulator clang -target arm64-apple-ios17.0-simulator -fobjc-arc -framework Foundation -o "$W/RBSProbe.app/RBSProbe" "$HERE/fixtures/rbsprobe.m" || exit 1
cat > "$W/RBSProbe.app/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleExecutable</key><string>RBSProbe</string>
  <key>CFBundleIdentifier</key><string>$BID</string>
  <key>CFBundleName</key><string>RBSProbe</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>CFBundleSupportedPlatforms</key><array><string>iPhoneSimulator</string></array>
  <key>MinimumOSVersion</key><string>17.0</string>
</dict></plist>
EOF
codesign -f -s - "$W/RBSProbe.app" >/dev/null 2>&1
rt=$(xcrun simctl list runtimes -j | python3 -c 'import json,sys; r=[x for x in json.load(sys.stdin)["runtimes"] if x["platform"]=="iOS" and x["isAvailable"]]; print(r[-1]["identifier"])')
udid=$(xcrun simctl create rbs738 "iPhone 17 Pro" "$rt" 2>/dev/null || xcrun simctl create rbs738 com.apple.CoreSimulator.SimDeviceType.iPhone-16 "$rt")
xcrun simctl boot "$udid"; xcrun simctl bootstatus "$udid" -b >/dev/null
trap 'xcrun simctl shutdown "$udid" >/dev/null 2>&1; xcrun simctl delete "$udid" >/dev/null 2>&1' EXIT
xcrun simctl install "$udid" "$W/RBSProbe.app"
echo "===== RBS738 BEGIN ====="
echo "== runtime $rt"; sw_vers -productVersion | sed 's/^/macos /'
xcrun simctl launch --console "$udid" "$BID" 20 > "$W/probe.txt" 2>&1 &
lp=$!
for _ in $(seq 60); do grep -q '^rbs: done' "$W/probe.txt" && break; sleep 1; done
echo "== probe"; cat "$W/probe.txt"
echo "== launchctl list (app and runningboardd lines)"
xcrun simctl spawn "$udid" launchctl list | grep -E "rbsprobe|runningboard|PID" || true
lab=$(xcrun simctl spawn "$udid" launchctl list | awk -v b="$BID" '$3 ~ b {print $3; exit}')
echo "== app job label: ${lab:-none}"
echo "== launchctl print app job"
[ -n "$lab" ] && xcrun simctl spawn "$udid" launchctl print "user/$(xcrun simctl spawn "$udid" id -u 2>/dev/null || echo 501)/$lab" 2>&1 | head -120
[ -n "$lab" ] && xcrun simctl spawn "$udid" launchctl print "system/$lab" 2>&1 | head -120
echo "== launchctl print runningboardd"
xcrun simctl spawn "$udid" launchctl print system/com.apple.runningboardd 2>&1 | head -150
echo "== runningboardd plist"
plutil -p "$(xcrun simctl runtime list -j 2>/dev/null >/dev/null; xcrun simctl list runtimes -j | python3 -c 'import json,sys; r=[x for x in json.load(sys.stdin)["runtimes"] if x["platform"]=="iOS" and x["isAvailable"]]; print(r[-1]["runtimeRoot"])')/System/Library/LaunchDaemons/com.apple.runningboardd.plist" 2>&1 | head -80
# the code-signature entitlements of the runtime's launch clients and daemons (metadata of the signature, as codesign shows it)
RR=$(xcrun simctl list runtimes -j | python3 -c 'import json,sys; r=[x for x in json.load(sys.stdin)["runtimes"] if x["platform"]=="iOS" and x["isAvailable"]]; print(r[-1]["runtimeRoot"])')
for b in System/Library/CoreServices/SpringBoard.app usr/libexec/runningboardd usr/libexec/backboardd; do
  echo "== entitlements $b"; codesign -d --entitlements - --xml "$RR/$b" 2>/dev/null | plutil -convert xml1 -o - - 2>/dev/null | grep -o '<key>[^<]*</key>' | sed 's/<[/]*key>//g'
done
wait "$lp"; echo "== launch rc $?"
echo "===== RBS738 END ====="
