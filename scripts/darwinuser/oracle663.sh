#!/bin/bash
# 10.INIX-663: black-box capture of the simctl operations iNIX's flows use (create, list, boot, bootstatus, spawn, install,
# get_app_container, listapps, launch, terminate, uninstall, shutdown, delete), with their exact stdout, stderr and exit codes,
# the device directory CoreSimulator writes, and what a simulator process sees of IOKit and IOSurface (fixtures/iosurf.c).
# scripts/darwinuser/coresim_eq.py compares this capture with the same sequence run by scripts/darwinuser/simctl.py on Linux.
# Only Apple's command-line tools are run; nothing is disassembled.
# Workflow xctest-oracle.yml (runner xcode27), script scripts/darwinuser/oracle663.sh. Output is between "=== INIX-663" markers.
set +e
cd "$(dirname "$0")/../.." || exit 1
R=$PWD
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }
W=$(mktemp -d)
step() { # step NAME CMD...: stdout, stderr and the exit code of one command, kept apart
  local n=$1; shift
  to 300 "$@" >"$W/o" 2>"$W/e"; local rc=$?
  echo "--- $n"; cat "$W/o"; echo "--- $n stderr"; cat "$W/e"; echo "--- $n exit $rc"
}
echo "=== INIX-663 HOST"; sw_vers; xcodebuild -version; uname -m

echo "=== INIX-663 BUILD"
SDK=$(xcrun --sdk iphonesimulator --show-sdk-path)
CC="xcrun --sdk iphonesimulator clang -target arm64-apple-ios18.0-simulator -isysroot $SDK -O1"
$CC -o "$W/simprobe" scripts/darwinuser/fixtures/simprobe.c && codesign -f -s - "$W/simprobe"
$CC -framework IOKit -framework IOSurface -framework CoreFoundation -o "$W/iosurf" scripts/darwinuser/fixtures/iosurf.c && codesign -f -s - "$W/iosurf"
A="$W/InixProbe.app"; mkdir -p "$A"; cp scripts/darwinuser/fixtures/InixProbe-Info.plist "$A/Info.plist"; cp "$W/simprobe" "$A/InixProbe"
codesign -f -s - "$A"; echo "built: $(ls "$A")"
mkdir -p "$W/ioslab" "$W/devipa"
unzip -q examples/install-artefacts/IOSLab-iphonesimulator.ipa -d "$W/ioslab"; IOSLAB=$(ls -d "$W"/ioslab/Payload/*.app)
unzip -q examples/install-artefacts/iphoneos-development.ipa -d "$W/devipa"; DEVAPP=$(ls -d "$W"/devipa/Payload/*.app)
IOSLAB_BID=$(plutil -extract CFBundleIdentifier raw "$IOSLAB/Info.plist"); echo "ioslab $IOSLAB_BID"

echo "=== INIX-663 CATALOGUE"
RTJ=$(xcrun simctl list -j runtimes)
RT=$(python3 -c 'import json,sys;print([x for x in json.load(sys.stdin)["runtimes"] if x["isAvailable"] and x["identifier"].endswith("iOS-27-0")][0]["identifier"])' <<<"$RTJ")
echo "runtime $RT"
step list-runtimes xcrun simctl list runtimes
python3 -c 'import json,sys;print(json.dumps([x for x in json.load(sys.stdin)["runtimes"] if x["identifier"].endswith("iOS-27-0")],indent=2,sort_keys=True))' <<<"$RTJ"
step list-devicetypes-iphone17pro sh -c 'xcrun simctl list devicetypes | grep -E "^== |iPhone 17 Pro"'
xcrun simctl list -j devicetypes | python3 -c 'import json,sys;print(json.dumps([x for x in json.load(sys.stdin)["devicetypes"] if x["name"]=="iPhone 17 Pro"],indent=2,sort_keys=True))'

echo "=== INIX-663 CREATE"
step create xcrun simctl create inix-663 com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro "$RT"
U=$(tr -d '\n' <"$W/o")
echo "udid $U"
step create-by-name xcrun simctl create inix-663b "iPhone 17 Pro" "$RT"; U2=$(tr -d '\n' <"$W/o"); xcrun simctl delete "$U2"
step create-bad-devicetype xcrun simctl create inix-663x com.apple.CoreSimulator.SimDeviceType.NoSuch "$RT"
step create-bad-runtime xcrun simctl create inix-663x com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro com.apple.CoreSimulator.SimRuntime.iOS-1-0
D="$HOME/Library/Developer/CoreSimulator/Devices/$U"
echo "--- device.plist"; plutil -p "$D/device.plist"
echo "--- device tree"; (cd "$D" && find . -maxdepth 4 | sort)
step list-devices-shutdown sh -c "xcrun simctl list devices | grep -E '^== |^-- iOS 27|$U'"
step list-json-shutdown sh -c "xcrun simctl list -j devices | python3 -c 'import json,sys;d=json.load(sys.stdin)[\"devices\"];print(json.dumps({k:[x for x in v if x[\"udid\"]==\"$U\"] for k,v in d.items() if any(x[\"udid\"]==\"$U\" for x in v)},indent=2,sort_keys=True))'"
step spawn-shutdown xcrun simctl spawn "$U" "$W/simprobe"

echo "=== INIX-663 BOOT"
step boot xcrun simctl boot "$U"
step boot-again xcrun simctl boot "$U"
step bootstatus xcrun simctl bootstatus "$U" -b
step bootstatus-again xcrun simctl bootstatus "$U"
step list-devices-booted sh -c "xcrun simctl list devices booted | grep -E '^== |^-- iOS 27|$U'"
step list-json-booted sh -c "xcrun simctl list -j devices | python3 -c 'import json,sys;d=json.load(sys.stdin)[\"devices\"];print(json.dumps({k:[x for x in v if x[\"udid\"]==\"$U\"] for k,v in d.items() if any(x[\"udid\"]==\"$U\" for x in v)},indent=2,sort_keys=True))'"
echo "--- device.plist booted"; plutil -p "$D/device.plist"

echo "=== INIX-663 SPAWN"
step spawn env SIMCTL_CHILD_INIX_FOO=bar xcrun simctl spawn "$U" "$W/simprobe" 7 a "b c"
step spawn-booted xcrun simctl spawn booted "$W/simprobe" 0
step spawn-missing xcrun simctl spawn "$U" /no/such/program
step spawn-bad-udid xcrun simctl spawn 00000000-0000-0000-0000-000000000000 "$W/simprobe"
step iosurf xcrun simctl spawn "$U" "$W/iosurf"

echo "=== INIX-663 INSTALL"
step install xcrun simctl install "$U" "$A"
step container xcrun simctl get_app_container "$U" dev.inix.probe663
step container-app xcrun simctl get_app_container "$U" dev.inix.probe663 app
step container-data xcrun simctl get_app_container "$U" dev.inix.probe663 data
step container-groups xcrun simctl get_app_container "$U" dev.inix.probe663 groups
step container-missing xcrun simctl get_app_container "$U" dev.inix.nosuch app
step listapps-probe sh -c "xcrun simctl listapps '$U' | plutil -convert json -o - - | python3 -c 'import json,sys;print(json.dumps(json.load(sys.stdin).get(\"dev.inix.probe663\"),indent=2,sort_keys=True))'"
echo "--- installed tree"; (cd "$D/data/Containers" && find . -maxdepth 4 | sed -E 's/[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}/<UUID>/g' | grep -E 'Bundle|Data/Application' | sort | uniq)
step install-again xcrun simctl install "$U" "$A"
step install-device-build xcrun simctl install "$U" "$DEVAPP"
step install-missing xcrun simctl install "$U" /no/such.app

echo "=== INIX-663 LAUNCH"
step launch xcrun simctl launch "$U" dev.inix.probe663
step launch-console env SIMCTL_CHILD_INIX_FOO=bar xcrun simctl launch --console-pty "$U" dev.inix.probe663 3 x
step launch-missing xcrun simctl launch "$U" dev.inix.nosuch
step terminate-not-running xcrun simctl terminate "$U" dev.inix.probe663
step terminate-missing xcrun simctl terminate "$U" dev.inix.nosuch
step install-ioslab xcrun simctl install "$U" "$IOSLAB"
step launch-ioslab xcrun simctl launch "$U" "$IOSLAB_BID"
sleep 3
step ioslab-alive sh -c "xcrun simctl spawn '$U' launchctl list | grep -c '$IOSLAB_BID'"
step terminate-ioslab xcrun simctl terminate "$U" "$IOSLAB_BID"
step uninstall-ioslab xcrun simctl uninstall "$U" "$IOSLAB_BID"
step uninstall xcrun simctl uninstall "$U" dev.inix.probe663
step container-after-uninstall xcrun simctl get_app_container "$U" dev.inix.probe663 app
step uninstall-again xcrun simctl uninstall "$U" dev.inix.probe663

echo "=== INIX-663 SHUTDOWN"
step shutdown xcrun simctl shutdown "$U"
step shutdown-again xcrun simctl shutdown "$U"
step list-devices-after-shutdown sh -c "xcrun simctl list devices | grep -E '$U'"
step install-shutdown xcrun simctl install "$U" "$A"
step launch-shutdown xcrun simctl launch "$U" dev.inix.probe663

echo "=== INIX-663 DELETE"
step delete xcrun simctl delete "$U"
step delete-again xcrun simctl delete "$U"
step boot-deleted xcrun simctl boot "$U"
step device-dir-after-delete test -e "$D"
rm -rf "$W"
echo "=== INIX-663 END"
