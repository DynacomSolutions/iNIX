#!/bin/bash
# 10.INIX-663: the Linux side of scripts/darwinuser/oracle663.sh. The same steps, in the same order and with the same names, run by
# scripts/darwinuser/simctl.py on dxrun instead of `xcrun simctl` on a Mac; scripts/darwinuser/coresim_eq.py compares the two captures.
#   scripts/darwinuser/coresim663.sh > ours.txt
#   DXRUN, DXROOT: as for run.sh; INIX_SIMRUNTIME: the iOS 27.0 .simruntime; SDK: the iPhoneSimulator SDK (default: the one in DXROOT)
# Each step is bounded by timeout(1); spawned simulator processes are bounded by run.sh.
set +e
cd "$(dirname "$0")/../.." || exit 1
R=$PWD
W=$(mktemp -d /var/tmp/inix-663-coresim.XXXXXX)
export INIX_CORESIM_HOME=$W/home
SIMCTL="python3 -I $R/scripts/darwinuser/simctl.py"
step() { # step NAME CMD...: stdout, stderr and the exit code of one command, kept apart
  local n=$1; shift
  timeout -k 5 300 "$@" >"$W/o" 2>"$W/e"; local rc=$?
  echo "--- $n"; cat "$W/o"; echo "--- $n stderr"; cat "$W/e"; echo "--- $n exit $rc"
}
pj() { python3 -I -c "$1" "${@:2}"; }
echo "=== INIX-663 HOST"; uname -sm

echo "=== INIX-663 BUILD"
SDK=${SDK:-${DXROOT:-/var/tmp/inix-596/root}/Applications/Xcode_27.app/Contents/Developer/Platforms/iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk}
CC="clang --target=arm64-apple-ios18.0-simulator -isysroot $SDK -fuse-ld=lld -O1"
$CC -o "$W/simprobe" scripts/darwinuser/fixtures/simprobe.c
$CC -framework IOKit -framework IOSurface -framework CoreFoundation -o "$W/iosurf" scripts/darwinuser/fixtures/iosurf.c
A="$W/InixProbe.app"; mkdir -p "$A"; cp scripts/darwinuser/fixtures/InixProbe-Info.plist "$A/Info.plist"; cp "$W/simprobe" "$A/InixProbe"
echo "built: $(ls "$A")"
mkdir -p "$W/ioslab" "$W/devipa"
unzip -q examples/install-artefacts/IOSLab-iphonesimulator.ipa -d "$W/ioslab"; IOSLAB=$(ls -d "$W"/ioslab/Payload/*.app)
unzip -q examples/install-artefacts/iphoneos-development.ipa -d "$W/devipa"; DEVAPP=$(ls -d "$W"/devipa/Payload/*.app)
IOSLAB_BID=$(pj 'import plistlib,sys;print(plistlib.load(open(sys.argv[1],"rb"))["CFBundleIdentifier"])' "$IOSLAB/Info.plist"); echo "ioslab $IOSLAB_BID"

echo "=== INIX-663 CATALOGUE"
RTJ=$($SIMCTL list -j runtimes)
RT=$(pj 'import json,sys;print([x for x in json.load(sys.stdin)["runtimes"] if x["isAvailable"] and x["identifier"].endswith("iOS-27-0")][0]["identifier"])' <<<"$RTJ")
echo "runtime $RT"
step list-runtimes $SIMCTL list runtimes
pj 'import json,sys;print(json.dumps([x for x in json.load(sys.stdin)["runtimes"] if x["identifier"].endswith("iOS-27-0")],indent=2,sort_keys=True))' <<<"$RTJ"
step list-devicetypes-iphone17pro sh -c "$SIMCTL list devicetypes | grep -E '^== |iPhone 17 Pro'"
$SIMCTL list -j devicetypes | pj 'import json,sys;print(json.dumps([x for x in json.load(sys.stdin)["devicetypes"] if x["name"]=="iPhone 17 Pro"],indent=2,sort_keys=True))'

echo "=== INIX-663 CREATE"
step create $SIMCTL create inix-663 com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro "$RT"
U=$(tr -d '\n' <"$W/o")
echo "udid $U"
step create-by-name $SIMCTL create inix-663b "iPhone 17 Pro" "$RT"; U2=$(tr -d '\n' <"$W/o"); $SIMCTL delete "$U2"
step create-bad-devicetype $SIMCTL create inix-663x com.apple.CoreSimulator.SimDeviceType.NoSuch "$RT"
step create-bad-runtime $SIMCTL create inix-663x com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro com.apple.CoreSimulator.SimRuntime.iOS-1-0
D="$INIX_CORESIM_HOME/Library/Developer/CoreSimulator/Devices/$U"
echo "--- device.plist"; pj 'import plistlib,sys,pprint;pprint.pprint(plistlib.load(open(sys.argv[1],"rb")))' "$D/device.plist"
echo "--- device tree"; (cd "$D" && find . -maxdepth 4 | sort)
LISTJ="import json,sys;u=sys.argv[1];d=json.load(sys.stdin)['devices'];print(json.dumps({k:[x for x in v if x['udid']==u] for k,v in d.items() if any(x['udid']==u for x in v)},indent=2,sort_keys=True))"
step list-devices-shutdown sh -c "$SIMCTL list devices | grep -E '^== |^-- iOS 27|$U'"
step list-json-shutdown sh -c "$SIMCTL list -j devices | python3 -I -c \"$LISTJ\" $U"
step spawn-shutdown $SIMCTL spawn "$U" "$W/simprobe"

echo "=== INIX-663 BOOT"
step boot $SIMCTL boot "$U"
step boot-again $SIMCTL boot "$U"
step bootstatus $SIMCTL bootstatus "$U" -b
step bootstatus-again $SIMCTL bootstatus "$U"
step list-devices-booted sh -c "$SIMCTL list devices booted | grep -E '^== |^-- iOS 27|$U'"
step list-json-booted sh -c "$SIMCTL list -j devices | python3 -I -c \"$LISTJ\" $U"
echo "--- device.plist booted"; pj 'import plistlib,sys,pprint;pprint.pprint(plistlib.load(open(sys.argv[1],"rb")))' "$D/device.plist"

echo "=== INIX-663 SPAWN"
step spawn env SIMCTL_CHILD_INIX_FOO=bar $SIMCTL spawn "$U" "$W/simprobe" 7 a "b c"
step spawn-booted $SIMCTL spawn booted "$W/simprobe" 0
step spawn-missing $SIMCTL spawn "$U" /no/such/program
step spawn-bad-udid $SIMCTL spawn 00000000-0000-0000-0000-000000000000 "$W/simprobe"
step iosurf $SIMCTL spawn "$U" "$W/iosurf"

echo "=== INIX-663 INSTALL"
step install $SIMCTL install "$U" "$A"
step container $SIMCTL get_app_container "$U" dev.inix.probe663
step container-app $SIMCTL get_app_container "$U" dev.inix.probe663 app
step container-data $SIMCTL get_app_container "$U" dev.inix.probe663 data
step container-groups $SIMCTL get_app_container "$U" dev.inix.probe663 groups
step container-missing $SIMCTL get_app_container "$U" dev.inix.nosuch app
step listapps-probe sh -c "$SIMCTL listapps '$U' | python3 -I -c 'import json,plistlib,sys;print(json.dumps(plistlib.loads(sys.stdin.buffer.read()).get(\"dev.inix.probe663\"),indent=2,sort_keys=True))'"
echo "--- installed tree"; (cd "$D/data/Containers" && find . -maxdepth 4 | sed -E 's/[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}/<UUID>/g' | grep -E 'Bundle|Data/Application' | sort | uniq)
step install-again $SIMCTL install "$U" "$A"
step install-device-build $SIMCTL install "$U" "$DEVAPP"
step install-missing $SIMCTL install "$U" /no/such.app

echo "=== INIX-663 LAUNCH"
step launch $SIMCTL launch "$U" dev.inix.probe663
step launch-console env SIMCTL_CHILD_INIX_FOO=bar $SIMCTL launch --console-pty "$U" dev.inix.probe663 3 x
step launch-missing $SIMCTL launch "$U" dev.inix.nosuch
step terminate-not-running $SIMCTL terminate "$U" dev.inix.probe663
step terminate-missing $SIMCTL terminate "$U" dev.inix.nosuch
step install-ioslab $SIMCTL install "$U" "$IOSLAB"
step launch-ioslab $SIMCTL launch "$U" "$IOSLAB_BID"
step terminate-ioslab $SIMCTL terminate "$U" "$IOSLAB_BID"
step uninstall-ioslab $SIMCTL uninstall "$U" "$IOSLAB_BID"
step uninstall $SIMCTL uninstall "$U" dev.inix.probe663
step container-after-uninstall $SIMCTL get_app_container "$U" dev.inix.probe663 app
step uninstall-again $SIMCTL uninstall "$U" dev.inix.probe663

echo "=== INIX-663 SHUTDOWN"
step shutdown $SIMCTL shutdown "$U"
step shutdown-again $SIMCTL shutdown "$U"
step list-devices-after-shutdown sh -c "$SIMCTL list devices | grep -E '$U'"
step install-shutdown $SIMCTL install "$U" "$A"
step launch-shutdown $SIMCTL launch "$U" dev.inix.probe663

echo "=== INIX-663 DELETE"
step delete $SIMCTL delete "$U"
step delete-again $SIMCTL delete "$U"
step boot-deleted $SIMCTL boot "$U"
step device-dir-after-delete test -e "$D"
rm -rf "$W"
echo "=== INIX-663 END"
