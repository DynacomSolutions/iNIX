#!/bin/bash
# 10.INIX-694 Mac oracle (iOS simulator): who asks installcoordinationd for a `simctl install`. Run 43579508197 showed installd's client is
# installcoordinationd (placeholder, then the install from its PromiseStaging); this records installcoordinationd's own client: its log
# (and CoreSimulatorBridge's, and any process of the device) during the install, the device's processes and their parents before and after,
# and the bridge's job. Workflow xctest-oracle.yml, runner xcode27, script scripts/darwinuser/oracle694e.sh. Output between "=== INIX-694e" markers.
to() { local s=$1; shift; perl -e 'alarm shift; exec @ARGV' "$s" "$@"; }
step() { local n=$1 s=$2; shift 2; echo "--- $n"; to "$s" "$@" 2>&1; echo "--- $n exit $?"; }
W=${RUNNER_TEMP:-/tmp}/oracle694e; rm -rf "$W"; mkdir -p "$W/RBSProbe.app"
BID=uk.co.dynacom.inix.rbsprobe
echo "=== INIX-694e begin"
sw_vers -productVersion; xcodebuild -version | head -1
rt=$(xcrun simctl list runtimes -j | python3 -c 'import json,sys; r=[x for x in json.load(sys.stdin)["runtimes"] if x["platform"]=="iOS" and x["isAvailable"]]; print(r[-1]["identifier"])')
printf 'int main(void){return 0;}\n' > "$W/m.c"
xcrun -sdk iphonesimulator clang -target arm64-apple-ios17.0-simulator -o "$W/RBSProbe.app/RBSProbe" "$W/m.c"
cat > "$W/RBSProbe.app/Info.plist" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleExecutable</key><string>RBSProbe</string><key>CFBundleIdentifier</key><string>$BID</string>
  <key>CFBundleName</key><string>RBSProbe</string><key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string><key>CFBundleVersion</key><string>1</string>
  <key>CFBundleSupportedPlatforms</key><array><string>iPhoneSimulator</string></array><key>MinimumOSVersion</key><string>17.0</string>
</dict></plist>
PL
codesign -f -s - "$W/RBSProbe.app" >/dev/null 2>&1
U=$(xcrun simctl create inix-694e "iPhone 17 Pro" "$rt" 2>/dev/null || xcrun simctl create inix-694e com.apple.CoreSimulator.SimDeviceType.iPhone-16 "$rt")
trap 'xcrun simctl shutdown "$U" >/dev/null 2>&1; xcrun simctl delete "$U" >/dev/null 2>&1' EXIT
sh_() { sed "s#/Users/[^ ]*/Devices/$U/data#DATA#g; s#/Volumes/Xcode/Runtimes/[^/]*/Contents/Resources/RuntimeRoot#RR#g; s#/Users/[^/ ]*#~#g"; }
step boot 600 xcrun simctl bootstatus "$U" -b
L=$(ps -axo pid=,command= | awk -v u="$U" '$2 ~ /launchd_sim$/ && index($0, u) {print $1; exit}'); echo "launchd_sim pid ${L:-none}"
echo "--- device processes before (pid ppid command; launchd_sim's children)"
ps -axo pid=,ppid=,command= | awk -v p="$L" '$2==p' | sh_ | awk '{print $1, $2, $3}'
echo "--- launchctl list: bridge, installcoordinationd, installd"
xcrun simctl spawn "$U" launchctl list | grep -i -E 'bridge|installcoordination|installd|PID' | sh_
T=$(date '+%Y-%m-%d %H:%M:%S')
step install 120 xcrun simctl install "$U" "$W/RBSProbe.app"
sleep 2
echo "--- device processes after"
ps -axo pid=,ppid=,command= | awk -v p="$L" '$2==p' | sh_ | awk '{print $1, $2, $3}'
echo "--- host processes with CoreSimulator in the name"
ps -axo pid=,ppid=,command= | grep -i coresimulator | grep -v grep | sh_ | awk '{print $1, $2, $3}' | head -20
step log-ixd 300 sh -c "xcrun simctl spawn '$U' log show --start '$T' --info --debug --style compact --predicate 'process == \"installcoordinationd\" OR process == \"CoreSimulatorBridge\" OR (process == \"installd\" AND eventMessage CONTAINS \"requested by\")' | grep -v 'binding map' | head -400"
step log-clients 300 sh -c "xcrun simctl spawn '$U' log show --start '$T' --info --debug --style compact --predicate 'eventMessage CONTAINS[c] \"client\" OR eventMessage CONTAINS[c] \"requested by\" OR eventMessage CONTAINS[c] \"connection from\"' | grep -v 'binding map' | head -200"
step bridge-print 60 sh -c "xcrun simctl spawn '$U' launchctl print user/foreground/com.apple.CoreSimulator.bridge 2>&1 | grep -E 'path|program|type|state|pid|endpoints|\"' | head -40"
echo "=== INIX-694e end"
exit 0
