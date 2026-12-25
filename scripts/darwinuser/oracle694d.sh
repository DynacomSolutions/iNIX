#!/bin/bash
# 10.INIX-694 Mac oracle (iOS simulator), the merge rule of the 0x2ce reply: launchd's own reply to an XPC service's request
# {self: true, type: 6}, for a bundle whose XPCService dictionary holds RunLoopType NSRunLoop and EnableTransactions false besides
# ServiceType System (run 43581973670: with ServiceType only, the reply's xpcservice-dict also had EnableTransactions and
# EnablePressuredExit true). Workflow xctest-oracle.yml, runner xcode27, script scripts/darwinuser/oracle694d.sh.
# Output between "=== INIX-694d" markers. Observation only: no Apple binary is changed.
to() { local s=$1; shift; perl -e 'alarm shift; exec @ARGV' "$s" "$@"; }
step() { local n=$1 s=$2; shift 2; echo "--- $n"; to "$s" "$@" 2>&1; echo "--- $n exit $?"; }
HERE=$(cd "$(dirname "$0")" && pwd)
W=${RUNNER_TEMP:-/tmp}/oracle694d; rm -rf "$W"; mkdir -p "$W"
XID=uk.co.dynacom.inix.xpc694
echo "=== INIX-694d begin"
sw_vers -productVersion; xcodebuild -version | head -1
rt=$(xcrun simctl list runtimes -j | python3 -c 'import json,sys; r=[x for x in json.load(sys.stdin)["runtimes"] if x["platform"]=="iOS" and x["isAvailable"]]; print(r[-1]["identifier"])')
echo "runtime $rt"
X=$W/xpc694.xpc; mkdir -p "$X"
# the simulator compiler as a script: `step` runs its command through perl's exec, which does not see a shell function
printf '#!/bin/sh\nexec xcrun -sdk iphonesimulator clang -target arm64-apple-ios17.0-simulator "$@"\n' > "$W/simcc"; chmod +x "$W/simcc"
step build-xpc 120 "$W/simcc" -DOUT_FILE="\"$W/xpc694.txt\"" -o "$X/xpc694" "$HERE/fixtures/xpc694.c"
step build-client 120 "$W/simcc" -o "$W/xpcclient694" "$HERE/fixtures/xpcclient694.c"
codesign -f -s - "$W/xpcclient694" >/dev/null 2>&1
cat > "$X/Info.plist" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleExecutable</key><string>xpc694</string>
  <key>CFBundleIdentifier</key><string>$XID</string>
  <key>CFBundleName</key><string>xpc694</string>
  <key>CFBundlePackageType</key><string>XPC!</string>
  <key>CFBundleSupportedPlatforms</key><array><string>iPhoneSimulator</string></array>
  <key>XPCService</key><dict>
    <key>RunLoopType</key><string>NSRunLoop</string>
    <key>EnableTransactions</key><false/>
    <key>ServiceType</key><string>System</string>
  </dict>
</dict></plist>
PL
codesign -f -s - "$X" >/dev/null 2>&1
step bundle-plist 30 plutil -p "$X/Info.plist"
U=$(xcrun simctl create inix-694d "iPhone 17 Pro" "$rt" 2>/dev/null || xcrun simctl create inix-694d com.apple.CoreSimulator.SimDeviceType.iPhone-16 "$rt")
trap 'xcrun simctl shutdown "$U" >/dev/null 2>&1; xcrun simctl delete "$U" >/dev/null 2>&1' EXIT
step boot 600 xcrun simctl bootstatus "$U" -b
: > "$W/xpc694.txt"
step bootstrap 60 xcrun simctl spawn "$U" launchctl bootstrap system "$X"
step kickstart 60 xcrun simctl spawn "$U" launchctl kickstart -p "user/foreground/$XID"
# the job stays in xpcproxy until a client connects (run 43591269681); run 43581973670 got the service's lines after the Mach-service client
step client-mach 60 xcrun simctl spawn "$U" "$W/xpcclient694" "$XID" mach
for _ in $(seq 20); do grep -q 'xpc_main' "$W/xpc694.txt" && break; sleep 1; done
step xpc694-out 30 cat "$W/xpc694.txt"
step print 60 sh -c "xcrun simctl spawn '$U' launchctl print user/foreground/$XID 2>&1 | grep -E 'type|state|properties|immediate reason'"
step bootout 60 xcrun simctl spawn "$U" launchctl bootout "user/foreground/$XID"
echo "=== INIX-694d end"
exit 0
