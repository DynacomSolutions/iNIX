#!/bin/bash
# 10.INIX-694 Mac oracle, fourth run (5th: fixtures built for the simulator, kickstart) (iOS simulator). Workflow xctest-oracle.yml, runner xcode27, script scripts/darwinuser/oracle694c.sh.
# What run 43577666804 (14.INIX-808, app's own 0x2c8/0x3f0/0x2ce) does not cover:
#  1. launchd's view of com.apple.MobileInstallationHelperService on iOS 27: launchctl print, the bundle's Info.plist, its process
#     (parent, environment) on the host.
#  2. the reply to the helper's own request (routine 0x2ce, {self: true, type: 6}) for a job of the helper's type: fixtures/xpc694.c,
#     an XPCService with ServiceType System, loaded into the device's system domain and started on demand by fixtures/xpcclient694.c.
#  3. the install -> lsd flow: `simctl install` of an app with RBSProbe's bundle ID (its executable is fixtures/lsregister.m), with the
#     installd/lsd/helper/containermanagerd log and their file calls in the device, then register (YES/NO), lookup and the app's own
#     bundle record (`simctl launch` ... self).
#  4. for 0x2c3 (the trampoline's host rendezvous): the host launchd job that runs the device's launchd_sim. The 0x2c3 request itself
#     is not sent: its body was never dumped, and a made-up request would be a guess.
# Output between "=== INIX-694c" markers. Observation only: no Apple binary is changed.
to() { local s=$1; shift; perl -e 'alarm shift; exec @ARGV' "$s" "$@"; }
step() { local n=$1 s=$2; shift 2; echo "--- $n"; to "$s" "$@" 2>&1; echo "--- $n exit $?"; }
HERE=$(cd "$(dirname "$0")" && pwd)
W=${RUNNER_TEMP:-/tmp}/oracle694c; rm -rf "$W"; mkdir -p "$W"
BID=uk.co.dynacom.inix.rbsprobe XID=uk.co.dynacom.inix.xpc694
echo "=== INIX-694c begin"
sw_vers; xcodebuild -version
rt=$(xcrun simctl list runtimes -j | python3 -c 'import json,sys; r=[x for x in json.load(sys.stdin)["runtimes"] if x["platform"]=="iOS" and x["isAvailable"]]; print(r[-1]["identifier"])')
RR=$(xcrun simctl list runtimes -j | python3 -c 'import json,sys; r=[x for x in json.load(sys.stdin)["runtimes"] if x["platform"]=="iOS" and x["isAvailable"]]; print(r[-1]["runtimeRoot"])')
echo "runtime $rt"
# simcc: the iOS simulator compiler, as a script, because `step` runs its command through perl's exec (a shell function is not seen there)
printf '#!/bin/sh\nexec xcrun -sdk iphonesimulator clang -target arm64-apple-ios17.0-simulator "$@"\n' > "$W/simcc"; chmod +x "$W/simcc"
# fixtures: the XPC service bundle (flat iOS layout, as the helper's), the client, and the app with RBSProbe's bundle ID
X=$W/xpc694.xpc; mkdir -p "$X" "$W/RBSProbe.app"
step build-xpc 120 "$W/simcc" -DOUT_FILE="\"$W/xpc694.txt\"" -o "$X/xpc694" "$HERE/fixtures/xpc694.c"
cat > "$X/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleExecutable</key><string>xpc694</string>
  <key>CFBundleIdentifier</key><string>$XID</string>
  <key>CFBundleName</key><string>xpc694</string>
  <key>CFBundlePackageType</key><string>XPC!</string>
  <key>CFBundleSupportedPlatforms</key><array><string>iPhoneSimulator</string></array>
  <key>XPCService</key><dict><key>ServiceType</key><string>System</string></dict>
</dict></plist>
EOF
step build-client 120 "$W/simcc" -o "$W/xpcclient694" "$HERE/fixtures/xpcclient694.c"
step build-lsregister 120 "$W/simcc" -fobjc-arc -framework Foundation -o "$W/RBSProbe.app/RBSProbe" "$HERE/fixtures/lsregister.m"
cp "$W/RBSProbe.app/RBSProbe" "$W/lsregister"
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
for b in "$X" "$W/RBSProbe.app" "$W/xpcclient694" "$W/lsregister"; do codesign -f -s - "$b" >/dev/null 2>&1; done
step fixture-platform 30 sh -c "for b in \"$X/xpc694\" \"$W/xpcclient694\" \"$W/lsregister\"; do vtool -show-build \"\$b\" | grep -E \"platform|minos\"; done"
U=$(xcrun simctl create inix-694c "iPhone 17 Pro" "$rt" 2>/dev/null || xcrun simctl create inix-694c com.apple.CoreSimulator.SimDeviceType.iPhone-16 "$rt")
D=~/Library/Developer/CoreSimulator/Devices/$U/data; echo "device $U"
trap 'xcrun simctl shutdown "$U" >/dev/null 2>&1; xcrun simctl delete "$U" >/dev/null 2>&1' EXIT
# sh_: shortens device, runtime and work paths; a script on PATH, so that `sh -c` steps can use it too
printf '#!/bin/sh\nexec sed "s#/Users/[^ ]*/Devices/%s/data#DATA#g; s#%s#RR#g; s#%s#W#g"\n' "$U" "$RR" "$W" > "$W/sh_"; chmod +x "$W/sh_"; export PATH=$W:$PATH
step boot 600 xcrun simctl bootstatus "$U" -b
step lsd-store 120 sh -c "ls -la '$D/var/db/lsd/' | sed 's#$D#DATA#'"

echo "=== INIX-694c 1 helper job"
HX="$RR/System/Library/PrivateFrameworks/MobileInstallation.framework/XPCServices/com.apple.MobileInstallationHelperService.xpc"
step helper-infoplist 60 plutil -p "$HX/Info.plist"
step helper-print 120 sh -c "xcrun simctl spawn '$U' launchctl print system/com.apple.MobileInstallationHelperService 2>&1 | grep -v '=>' | sh_"
HP=$(ps -axo pid=,command= | awk -v r="$HX" 'index($0, r) {print $1; exit}'); echo "helper pid ${HP:-none}"
if [ -n "$HP" ]; then
  step helper-ps 30 sh -c "ps -o pid,ppid,uid,command -ww -p $HP | sh_; ps -o pid,command -ww -p \$(ps -o ppid= -p $HP) | sh_"
  step helper-env 30 sh -c "ps eww -o command -p $HP | tr ' ' '\\n' | grep '=' | sh_ | head -60"
fi
step list-helper 60 sh -c "xcrun simctl spawn '$U' launchctl list | grep -E 'PID|MobileInstallation|installd|lsd|containermanagerd'"

echo "=== INIX-694c 2 xpcservice own job (0x2ce)"
: > "$W/xpc694.txt"
step bootstrap-system 60 xcrun simctl spawn "$U" launchctl bootstrap system "$X"
step print-before 60 sh -c "xcrun simctl spawn '$U' launchctl print system/$XID 2>&1 | grep -v '=>' | sh_"
# launchd starts the job as an XPC service on its own (no client): the 0x2ce request runs before xpc_main
step kickstart 60 xcrun simctl spawn "$U" launchctl kickstart -p "user/foreground/$XID"
sleep 3
step print-kicked 60 sh -c "xcrun simctl spawn '$U' launchctl print user/foreground/$XID 2>&1 | grep -E 'state|pid|runs|immediate reason|last exit|endpoints|port|active'"
step client-service 60 xcrun simctl spawn "$U" "$W/xpcclient694" "$XID"
step client-mach 60 xcrun simctl spawn "$U" "$W/xpcclient694" "$XID" mach
step print-after 60 sh -c "xcrun simctl spawn '$U' launchctl print system/$XID 2>&1 | grep -v '=>' | sh_"
step xpc694-out 30 sh -c "sh_ < '$W/xpc694.txt'"
XP=$(ps -axo pid=,command= | awk -v r="$X/xpc694" 'index($0, r) {print $1; exit}')
[ -n "$XP" ] && step xpc694-env 30 sh -c "ps -o pid,ppid,command -ww -p $XP | sh_; ps eww -o command -p $XP | tr ' ' '\\n' | grep '=' | sh_ | head -60"
step bootout 60 xcrun simctl spawn "$U" launchctl bootout "user/foreground/$XID"

echo "=== INIX-694c 3 install -> lsd"
# fs_usage of the device's installd, lsd and helper (host processes of the same names are left out: they touch no device path)
sudo -n fs_usage -w -f filesys -f pathname installd lsd com.apple.MobileInstallationHelperService containermanagerd > "$W/fs.txt" 2>&1 & FS=$!
sleep 2
T=$(date '+%Y-%m-%d %H:%M:%S'); T0=$(date +%s)
step install 120 xcrun simctl install "$U" "$W/RBSProbe.app"
echo "install took $(( $(date +%s) - T0 )) s"
sleep 3; sudo -n kill -INT $FS 2>/dev/null; sleep 2; sudo -n kill -9 $FS 2>/dev/null
step app-container 30 sh -c "xcrun simctl get_app_container '$U' $BID | sh_"
step lsd-store-after 30 sh -c "ls -la '$D/var/db/lsd/' | sed 's#$D#DATA#'"
step install-log 300 sh -c "xcrun simctl spawn '$U' log show --start '$T' --info --debug --style compact --predicate 'process == \"installd\" OR process == \"lsd\" OR process == \"com.apple.MobileInstallationHelperService\" OR process == \"containermanagerd\"' | grep -v 'binding map\\|Unable to create bundleRef' | sh_ | head -600"
awk -v u="$U" 'NR==FNR { if (index($0, "Devices/" u) || index($0, "RuntimeRoot")) t[$NF]=1; next } ($NF in t)' "$W/fs.txt" "$W/fs.txt" | sh_ > "$W/dev.txt"
step install-fs-count 30 sh -c "wc -l < '$W/fs.txt'; wc -l < '$W/dev.txt'; awk '{print \$NF}' '$W/dev.txt' | sed 's/\\.[0-9]*\$//' | sort | uniq -c"
step install-fs-lsd 60 sh -c "grep -E 'DATA/var/db/lsd|csstore|Bundle/Application|rename|clonefile' '$W/dev.txt' | head -300"
A=$(xcrun simctl get_app_container "$U" $BID 2>/dev/null)
step lookup 60 xcrun simctl spawn "$U" "$W/lsregister" lookup $BID
step register 120 xcrun simctl spawn "$U" "$W/lsregister" register "$A"
step lookup-after 60 xcrun simctl spawn "$U" "$W/lsregister" lookup $BID
step launch-self 60 xcrun simctl launch --console "$U" $BID self
step helper-print-after 60 sh -c "xcrun simctl spawn '$U' launchctl print system/com.apple.MobileInstallationHelperService 2>&1 | grep -E 'state|runs|pid|immediate reason|last exit'"

echo "=== INIX-694c 4 host job of launchd_sim (0x2c3 context)"
step host-simdevice-job 60 sh -c "launchctl list | grep -i 'SimDevice.$U' | sh_; launchctl print gui/\$(id -u) 2>/dev/null | grep -i 'sim.launchd.rendezvous\|SimDevice.$U' | sh_ | head -20"
L=$(ps -axo pid=,command= | awk -v u="$U" '$2=="launchd_sim" && index($0, u) {print $1; exit}'); echo "launchd_sim pid ${L:-none}"
[ -n "$L" ] && step launchd-sim-procinfo 60 sh -c "sudo -n launchctl procinfo $L 2>&1 | grep -v '=>' | sh_ | head -120"
echo "=== INIX-694c end"
exit 0
