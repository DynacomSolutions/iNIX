#!/bin/bash
# 10.INIX-673: the tvOS simulator lane on Linux, with no Mac. It builds the tvOS-simulator fixtures with clang and lld, then runs, under
# dxrun and scripts/darwinuser/simctl.py with the tvOS 27.0 (24J360) runtime from the public Cirrus Xcode 27 image:
#   the simctl lifecycle of the tvOS example app (examples/install-artefacts/TVLab-appletvsimulator.ipa): create an Apple TV 4K
#   (3rd generation), boot, spawn, install, launch, alive after 5 s, terminate, gone, uninstall, the device-signed build refused, shutdown, delete;
#   XCTest: scripts/darwinuser/tvos_oracle.py (hostless and hosted UnitTests, hosted Swift Testing, the negative control).
# scripts/darwinuser/tvos673_eq.py compares the capture with the Mac evidence.
#   scripts/darwinuser/tvos673.sh > ours.txt
#   DXRUN, DXROOT: as for run.sh (DXROOT with the AppleTVSimulator platform's XCTest trees, root/data.txt); INIX_SIMRUNTIME: the tvOS
#   27.0 .simruntime, by a path without spaces; SDK: the AppleTVSimulator SDK; MACHBROKER: a prebuilt broker (optional).
# Each step is bounded by timeout(1); simulator processes are bounded by run.sh and simctl.py.
set +e
cd "$(dirname "$0")/../.." || exit 1
R=$PWD
: "${INIX_SIMRUNTIME:?the tvOS 27.0 .simruntime}" "${SDK:?the AppleTVSimulator SDK}"
case $INIX_SIMRUNTIME in *" "*) echo "INIX_SIMRUNTIME must not contain spaces (SIM_EXTRA_ENV is word-split)"; exit 2;; esac
W=$(mktemp -d /var/tmp/inix-673-tvos.XXXXXX)
export INIX_CORESIM_HOME=$W/home INIX_CORESIM_CATALOGUE=$R/scripts/darwinuser/coresim_catalogue_tvos.json
export SIMROOT=$INIX_SIMRUNTIME/Contents/Resources/RuntimeRoot SIMHOME=$W/data
export INIX_SIM_SDK=${INIX_SIM_SDK:-$SDK}  # 10.INIX-699: simctl.py builds the bootstrap stand-in (fixtures/lshost.c) with it
SIMCTL="python3 -I $R/scripts/darwinuser/simctl.py"
step() { # step NAME CMD...: stdout, stderr and the exit code of one command, kept apart
  local n=$1; shift
  timeout -k 5 "${STEP_SECONDS:-600}" "$@" >"$W/o" 2>"$W/e"; local rc=$?
  echo "--- $n"; cat "$W/o"; echo "--- $n stderr"; cat "$W/e"; echo "--- $n exit $rc"
}
pj() { python3 -I -c "$1" "${@:2}"; }
echo "=== INIX-673 HOST"; uname -sm

echo "=== INIX-673 BUILD"
F=$W/fx; mkdir -p "$F/Control.xctest"
TVP=$DXROOT/Applications/Xcode_27.app/Contents/Developer/Platforms/AppleTVSimulator.platform/Developer
CC="clang --target=arm64-apple-tvos18.0-simulator -isysroot $SDK -fuse-ld=lld -O1"
$CC -o "$F/simprobe" scripts/darwinuser/fixtures/simprobe.c
$CC -fobjc-arc -framework Foundation -o "$F/ToolHost" scripts/darwinuser/fixtures/toolhost.m
$CC -fobjc-arc -framework Foundation -o "$F/xcconfig" scripts/darwinuser/fixtures/xcconfig.m
$CC -fobjc-arc -bundle -F"$TVP/Library/Frameworks" -framework XCTest -framework Foundation -framework UIKit -o "$F/Control.xctest/Control" scripts/darwinuser/fixtures/Control.m
pj 'import plistlib,sys
p=plistlib.load(open(sys.argv[1],"rb"))
p.update(CFBundleSupportedPlatforms=["AppleTVSimulator"],DTPlatformName="appletvsimulator",DTSDKName="appletvsimulator27.0",UIDeviceFamily=[3])
plistlib.dump(p,open(sys.argv[2],"wb"))
plistlib.dump(dict(CFBundleExecutable="Control",CFBundleIdentifier="uk.co.dynacom.inix.control",CFBundleName="Control",CFBundlePackageType="BNDL"),open(sys.argv[3],"wb"))' \
  scripts/darwinuser/fixtures/toolhost-Info.plist "$F/Info.plist" "$F/Control.xctest/Info.plist"
echo "built: $(cd "$F" && ls | tr '\n' ' ')"
for x in simprobe ToolHost xcconfig Control.xctest/Control; do echo "platform $x $(pj 'import sys;sys.path.insert(0,sys.argv[2]);import simctl;print(simctl.slices(sys.argv[1]))' "$F/$x" "$R/scripts/darwinuser")"; done
mkdir -p "$W/tvlab" "$W/devipa"
unzip -q examples/install-artefacts/TVLab-appletvsimulator.ipa -d "$W/tvlab"; TVLAB=$(ls -d "$W"/tvlab/Payload/*.app)
unzip -q examples/install-artefacts/appletvos-development.ipa -d "$W/devipa"; DEVAPP=$(ls -d "$W"/devipa/Payload/*.app)
TVLAB_BID=$(pj 'import plistlib,sys;print(plistlib.load(open(sys.argv[1],"rb"))["CFBundleIdentifier"])' "$TVLAB/Info.plist"); echo "tvlab $TVLAB_BID"
echo "ipa sha256 $(sha256sum examples/install-artefacts/TVLab-appletvsimulator.ipa | cut -c1-64) $(sha256sum examples/install-artefacts/appletvos-development.ipa | cut -c1-64)"

echo "=== INIX-673 CATALOGUE"
RTJ=$($SIMCTL list -j runtimes)
RT=$(pj 'import json,sys;print([x for x in json.load(sys.stdin)["runtimes"] if x["isAvailable"] and x["identifier"].endswith("tvOS-27-0")][0]["identifier"])' <<<"$RTJ")
echo "runtime $RT"
step list-runtimes $SIMCTL list runtimes
step list-devicetypes-appletv sh -c "$SIMCTL list devicetypes | grep -E '^== |Apple TV 4K \(3rd generation\)'"

echo "=== INIX-673 CREATE"
step create $SIMCTL create inix-673 com.apple.CoreSimulator.SimDeviceType.Apple-TV-4K-3rd-generation-4K "$RT"
U=$(tr -d '\n' <"$W/o")
echo "udid $U"
step list-devices-shutdown sh -c "$SIMCTL list devices | grep -E '^-- tvOS 27|$U'"

echo "=== INIX-673 BOOT"
step boot $SIMCTL boot "$U"
step bootstatus $SIMCTL bootstatus "$U" -b
step list-devices-booted sh -c "$SIMCTL list devices booted | grep -E '^-- tvOS 27|$U'"

echo "=== INIX-673 SPAWN"
step spawn env SIMCTL_CHILD_INIX_FOO=bar $SIMCTL spawn "$U" "$F/simprobe" 7 a "b c"

echo "=== INIX-673 INSTALL"
step install-tvlab $SIMCTL install "$U" "$TVLAB"
step container-tvlab $SIMCTL get_app_container "$U" "$TVLAB_BID" app
step listapps-tvlab sh -c "$SIMCTL listapps '$U' | python3 -I -c 'import json,plistlib,sys;r=plistlib.loads(sys.stdin.buffer.read()).get(\"$TVLAB_BID\") or {};print(json.dumps({k:r.get(k) for k in (\"CFBundleIdentifier\",\"CFBundleExecutable\",\"ApplicationType\")},sort_keys=True))'"
step install-device-build $SIMCTL install "$U" "$DEVAPP"

echo "=== INIX-673 LAUNCH"
step launch-tvlab $SIMCTL launch "$U" "$TVLAB_BID"
# 10.INIX-699: the process still runs 5 s later and is gone after terminate (oracle699.sh does the same on the Mac)
PID=$(sed -n "s/^$TVLAB_BID: \([0-9][0-9]*\)\$/\1/p" "$W/o"); sleep 5
step alive-tvlab ps -p "${PID:-0}" -o pid=
step terminate-tvlab $SIMCTL terminate "$U" "$TVLAB_BID"
sleep 2
step gone-tvlab ps -p "${PID:-0}" -o pid=
step uninstall-tvlab $SIMCTL uninstall "$U" "$TVLAB_BID"
step container-after-uninstall $SIMCTL get_app_container "$U" "$TVLAB_BID" app
# 10.INIX-699: the launch log holds backboardd's and the bootstrap stand-in's lines too; kept here: the stand-in's spawns and exits,
# dxrun's own lines, the app's lines and backboardd's failures (its HID set-up lines are many)
echo "--- launch log"; grep -a '^lshost: \(spawned\|pid\|service pid\|spawn \)\|^dxrun:\|^  x0 text\|TVLab\[\|backboardd\[.*Failed to init' \
  "$INIX_CORESIM_HOME/Library/Logs/CoreSimulator/$U/launch-$TVLAB_BID.log" 2>/dev/null | cut -c1-300 | head -40

echo "=== INIX-673 XCTEST"
STEP_SECONDS=3000 step xctest env SIM_DT_MODE=1 python3 -I scripts/darwinuser/tvos_oracle.py "$W/x" "$F"

echo "=== INIX-673 SHUTDOWN"
step shutdown $SIMCTL shutdown "$U"
echo "=== INIX-673 DELETE"
step delete $SIMCTL delete "$U"
step device-dir-after-delete test -e "$INIX_CORESIM_HOME/Library/Developer/CoreSimulator/Devices/$U"
rm -rf "$W"
echo "=== INIX-673 END"
