#!/bin/bash
# 10.INIX-694 Mac oracle: ATTR_DIR_ENTRYCOUNT by path and by descriptor (fixtures/entrycount694.c), in the simulator and on the host, for
# directories of 0, 2 files, 2 files + 1 subdirectory, and 1 hidden file. Workflow xctest-oracle.yml, runner xcode27. Markers "=== INIX-694g".
to() { local s=$1; shift; perl -e 'alarm shift; exec @ARGV' "$s" "$@"; }
step() { local n=$1 s=$2; shift 2; echo "--- $n"; to "$s" "$@" 2>&1; echo "--- $n exit $?"; }
HERE=$(cd "$(dirname "$0")" && pwd); W=${RUNNER_TEMP:-/tmp}/oracle694g; rm -rf "$W"; mkdir -p "$W"
echo "=== INIX-694g begin"
sw_vers -productVersion
rt=$(xcrun simctl list runtimes -j | python3 -c 'import json,sys; r=[x for x in json.load(sys.stdin)["runtimes"] if x["platform"]=="iOS" and x["isAvailable"]]; print(r[-1]["identifier"])')
step build-sim 120 xcrun -sdk iphonesimulator clang -target arm64-apple-ios17.0-simulator -o "$W/ec-sim" "$HERE/fixtures/entrycount694.c"
step build-host 120 xcrun -sdk macosx clang -o "$W/ec-host" "$HERE/fixtures/entrycount694.c"
codesign -f -s - "$W/ec-sim" "$W/ec-host" >/dev/null 2>&1
U=$(xcrun simctl create inix-694g "iPhone 17 Pro" "$rt" 2>/dev/null || xcrun simctl create inix-694g com.apple.CoreSimulator.SimDeviceType.iPhone-16 "$rt")
trap 'xcrun simctl shutdown "$U" >/dev/null 2>&1; xcrun simctl delete "$U" >/dev/null 2>&1' EXIT
step boot 600 xcrun simctl bootstatus "$U" -b >/dev/null
D=~/Library/Developer/CoreSimulator/Devices/$U/data/Library/Caches/inix-694g; mkdir -p "$D/empty" "$D/files.app" "$D/mixed.app/sub" "$D/hidden"
: > "$D/files.app/Info.plist"; : > "$D/files.app/RBSProbe"; : > "$D/mixed.app/Info.plist"; : > "$D/mixed.app/RBSProbe"; : > "$D/hidden/.dot"
step sim 60 xcrun simctl spawn "$U" "$W/ec-sim" "$D/empty" "$D/files.app" "$D/mixed.app" "$D/hidden"
step host 60 "$W/ec-host" "$D/empty" "$D/files.app" "$D/mixed.app" "$D/hidden"
echo "=== INIX-694g end"
exit 0
