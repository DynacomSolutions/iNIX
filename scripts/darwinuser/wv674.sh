#!/bin/bash
# 10.INIX-674: the watchOS and visionOS simulator lane, the same steps on a Mac (the oracle) and on Linux under dxrun (no Mac).
#   scripts/darwinuser/wv674.sh watchos|xros > capture.txt
# On Darwin it runs Apple's `xcrun simctl` and builds the fixtures with `xcrun clang` (workflow xctest-oracle.yml, runner xcode27,
# script scripts/darwinuser/oracle674.sh). On Linux it runs scripts/darwinuser/simctl.py under dxrun with the watchOS 27.0 (24R362) or
# visionOS 27.0 (24M362) runtime from the public Cirrus Xcode 27 image, and builds the fixtures with clang and lld:
#   INIX_SIMRUNTIME (the .simruntime, by a path without spaces), DXRUN, DXROOT (with root/data.txt applied), MACHBROKER (optional),
#   the runtime fetched with FETCHSIM_NO_PATCH=1: the simulator cache file is used as Apple ships it (no simpatch rewrite).
# Steps: runtime and device-type lines, create, boot, spawn (simprobe), install the lab app (examples/install-artefacts), its container
# and listapps record, install and launch a non-UI probe app (InixProbe, executable simprobe), launch, alive, terminate and uninstall of
# the lab app, the container after uninstall, XCTest through the platform's `Agents/xctest` (the Control.xctest negative control, and the
# Linux-built UnitTests and SwiftTests: examples/xctest-oracle/bundles-tvwatch.tar.gz on watchOS, bundles-xr.tar.gz on visionOS), shutdown, delete.
# Only Apple's command-line tools are run; nothing is disassembled or patched. scripts/darwinuser/wv674_eq.py compares two captures.
# Every step is bounded (perl alarm on the Mac, timeout(1) on Linux); stdout, stderr and the exit code are kept apart.
set +e
cd "$(dirname "$0")/../.." || exit 1
R=$PWD; P=${1:?watchos or xros}
case $P in
  watchos) PL=watchOS; PF=WatchSimulator; SDKN=watchsimulator; TRIPLE=arm64-apple-watchos10.0-simulator; RTS=watchOS-27-0
           DT=com.apple.CoreSimulator.SimDeviceType.Apple-Watch-Series-11-46mm; DTN="Apple Watch Series 11 (46mm)"; LAB=WatchLab-watchsimulator.ipa
           FAM=4; DEVFW="-framework WatchKit"; DTGREP='Apple Watch Series 11 \(46mm\)';;
  xros)    PL=visionOS; PF=XRSimulator; SDKN=xrsimulator; TRIPLE=arm64-apple-xros2.0-simulator; RTS=xrOS-27-0
           DT=com.apple.CoreSimulator.SimDeviceType.Apple-Vision-Pro-4K; DTN="Apple Vision Pro"; LAB=VisionLab-xrsimulator.ipa
           FAM=7; DEVFW="-framework UIKit"; DTGREP='Apple Vision Pro \(';;
  *) echo "platform: watchos or xros"; exit 2;;
esac
W=$(mktemp -d "${TMPDIR:-/tmp}/inix-674-$P.XXXXXX")
if [ "$(uname -s)" = Darwin ]; then
  MAC=1; SIMCTL="xcrun simctl"; to() { local s=$1; shift; [ "$s" -gt 300 ] && s=300; perl -e 'alarm shift; exec @ARGV' "$s" "$@"; }
  SDK=$(xcrun --sdk $SDKN --show-sdk-path); PD=$(xcode-select -p)/Platforms/$PF.platform/Developer
  BPD=$PD; CC="xcrun --sdk $SDKN clang -target $TRIPLE -isysroot $SDK -O1"; sign() { codesign -f -s - "$@" 2>/dev/null; }
  plist() { plutil -extract "$2" raw "$1"; }; TOXML="plutil -convert xml1 -o - -"   # simctl listapps prints an OpenStep plist
else
  MAC=; : "${INIX_SIMRUNTIME:?the $PL 27.0 .simruntime}"
  case $INIX_SIMRUNTIME in *" "*) echo "INIX_SIMRUNTIME must not contain spaces (SIM_EXTRA_ENV is word-split)"; exit 2;; esac
  export INIX_CORESIM_HOME=$W/home INIX_CORESIM_CATALOGUE=$R/scripts/darwinuser/coresim_catalogue_$P.json
  export SIMROOT=$INIX_SIMRUNTIME/Contents/Resources/RuntimeRoot SIMHOME=$W/data
  SIMCTL="python3 -I $R/scripts/darwinuser/simctl.py"; to() { timeout -k 5 "$@"; }
  PD=/Applications/Xcode_27.app/Contents/Developer/Platforms/$PF.platform/Developer
  BPD=$DXROOT$PD; SDK=${SDK:-$BPD/SDKs/$PF.sdk}
  CC="clang --target=$TRIPLE -isysroot $SDK -fuse-ld=lld -O1"; sign() { :; }
  plist() { python3 -I -c 'import plistlib,sys;print(plistlib.load(open(sys.argv[1],"rb"))[sys.argv[2]])' "$1" "$2"; }; TOXML=cat
fi
step() { # step NAME SECONDS CMD...
  local n=$1 s=$2; shift 2
  to "$s" "$@" >"$W/o" 2>"$W/e"; local rc=$?
  echo "--- $n"; cat "$W/o"; echo "--- $n stderr"; cat "$W/e"; echo "--- $n exit $rc"
}
pj() { python3 -c "$1" "${@:2}"; }
echo "=== INIX-674 $P HOST"; uname -sm; [ -n "$MAC" ] && { sw_vers; xcodebuild -version; }

echo "=== INIX-674 $P BUILD"
F=$W/fx; mkdir -p "$F/Control.xctest" "$F/InixProbe.app"
$CC -o "$F/simprobe" scripts/darwinuser/fixtures/simprobe.c && sign "$F/simprobe"
$CC -fobjc-arc -bundle -F"$BPD/Library/Frameworks" -F"$SDK/System/Library/Frameworks" -framework XCTest -framework Foundation $DEVFW \
  -o "$F/Control.xctest/Control" scripts/darwinuser/fixtures/Control.m
cp "$F/simprobe" "$F/InixProbe.app/InixProbe"
pj 'import plistlib,sys
p,fam,pf,sdkn=sys.argv[1],int(sys.argv[2]),sys.argv[3],sys.argv[4]
i=plistlib.load(open(p,"rb")); i.update(CFBundleIdentifier="dev.inix.probe674",CFBundleSupportedPlatforms=[pf],DTPlatformName=sdkn,UIDeviceFamily=[fam],MinimumOSVersion="10.0" if fam==4 else "2.0")
if fam==4: i.update(WKWatchOnly=True,WKApplication=True)  # the watchOS 27 installer wants WKApplication (Mac oracle run 41917766976)
plistlib.dump(i,open(sys.argv[5],"wb"))
plistlib.dump(dict(CFBundleExecutable="Control",CFBundleIdentifier="uk.co.dynacom.inix.control",CFBundleName="Control",CFBundlePackageType="BNDL"),open(sys.argv[6],"wb"))' \
  scripts/darwinuser/fixtures/InixProbe-Info.plist $FAM $PF $SDKN "$F/InixProbe.app/Info.plist" "$F/Control.xctest/Info.plist"
sign "$F/InixProbe.app"; sign "$F/Control.xctest"
echo "built: $(cd "$F" && ls | tr '\n' ' ')"
mkdir -p "$W/lab"; unzip -q "examples/install-artefacts/$LAB" -d "$W/lab"; LABAPP=$(ls -d "$W"/lab/Payload/*.app)
LAB_BID=$(plist "$LABAPP/Info.plist" CFBundleIdentifier); echo "lab $LAB_BID"
echo "ipa sha256 $(shasum -a 256 "examples/install-artefacts/$LAB" 2>/dev/null | cut -c1-64)$(sha256sum "examples/install-artefacts/$LAB" 2>/dev/null | cut -c1-64)"
# the Linux-built UnitTests and SwiftTests: watchOS from bundles-tvwatch.tar.gz (2.INIX-524), visionOS from bundles-xr.tar.gz (10.INIX-695)
mkdir -p "$W/b"; case $P in watchos) tar xzf examples/xctest-oracle/bundles-tvwatch.tar.gz -C "$W/b" watchsimulator;; xros) tar xzf examples/xctest-oracle/bundles-xr.tar.gz -C "$W/b" xrsimulator;; esac

echo "=== INIX-674 $P CATALOGUE"
RT=$($SIMCTL list -j runtimes | pj 'import json,sys;r=[x for x in json.load(sys.stdin)["runtimes"] if x["isAvailable"] and x["identifier"].endswith(sys.argv[1])];print(r[0]["identifier"] if r else "none")' "$RTS")
echo "runtime $RT"
step list-runtimes 120 sh -c "$SIMCTL list runtimes | grep -E '^== |$RTS'"
step list-devicetypes 120 sh -c "$SIMCTL list devicetypes | grep -E '^== |$DTGREP'"
[ "$RT" = none ] && { echo "=== INIX-674 $P NO-RUNTIME"; rm -rf "$W"; exit 0; }

echo "=== INIX-674 $P CREATE"
step create 120 $SIMCTL create inix-674 $DT "$RT"
U=$(tr -d '\n' <"$W/o"); echo "udid $U"
step list-devices-shutdown 120 sh -c "$SIMCTL list devices | grep -E '$U'"

echo "=== INIX-674 $P BOOT"
step boot 600 $SIMCTL boot "$U"
step bootstatus 600 $SIMCTL bootstatus "$U" -b
step list-devices-booted 120 sh -c "$SIMCTL list devices booted | grep -E '$U'"

echo "=== INIX-674 $P SPAWN"
step spawn 600 env SIMCTL_CHILD_INIX_FOO=bar $SIMCTL spawn "$U" "$F/simprobe" 7 a "b c"

echo "=== INIX-674 $P INSTALL"
step install-lab 600 $SIMCTL install "$U" "$LABAPP"
step container-lab 120 $SIMCTL get_app_container "$U" "$LAB_BID" app
step listapps-lab 120 sh -c "$SIMCTL listapps '$U' | $TOXML | python3 -c 'import json,plistlib,sys;r=plistlib.loads(sys.stdin.buffer.read()).get(\"$LAB_BID\") or {};print(json.dumps({k:r.get(k) for k in (\"CFBundleIdentifier\",\"CFBundleExecutable\",\"ApplicationType\")},sort_keys=True))'"
step install-probe 600 $SIMCTL install "$U" "$F/InixProbe.app"

echo "=== INIX-674 $P LAUNCH"
step launch-probe 600 $SIMCTL launch --console-pty "$U" dev.inix.probe674 3 x
step launch-lab 300 $SIMCTL launch "$U" "$LAB_BID"
sleep 5
step lab-alive 120 sh -c "$SIMCTL spawn '$U' launchctl list | grep -c '$LAB_BID'"
step terminate-lab 120 $SIMCTL terminate "$U" "$LAB_BID"
step uninstall-lab 300 $SIMCTL uninstall "$U" "$LAB_BID"
step container-after-uninstall 120 $SIMCTL get_app_container "$U" "$LAB_BID" app
step uninstall-probe 300 $SIMCTL uninstall "$U" dev.inix.probe674
[ -z "$MAC" ] && { echo "--- launch log"; head -40 "$INIX_CORESIM_HOME/Library/Logs/CoreSimulator/$U/launch-$LAB_BID.log" 2>/dev/null; }

echo "=== INIX-674 $P XCTEST"
X="env SIMCTL_CHILD_DYLD_FRAMEWORK_PATH=$PD/Library/Frameworks:$PD/Library/PrivateFrameworks SIMCTL_CHILD_DYLD_LIBRARY_PATH=$PD/usr/lib SIMCTL_CHILD_OS_ACTIVITY_DT_MODE=1 $SIMCTL spawn $U $BPD/Library/Xcode/Agents/xctest"  # BPD: the host path of the guest PD (the same on the Mac)
step xctest-control 1800 $X "$F/Control.xctest"
step xctest-unittests 1800 $X "$W/b/$SDKN/UIProbe.app/PlugIns/UnitTests.xctest"
step xctest-swifttests 1800 $X "$W/b/$SDKN/UIProbe.app/PlugIns/SwiftTests.xctest"

echo "=== INIX-674 $P SHUTDOWN"
step shutdown 300 $SIMCTL shutdown "$U"
echo "=== INIX-674 $P DELETE"
step delete 300 $SIMCTL delete "$U"
if [ -n "$MAC" ]; then D="$HOME/Library/Developer/CoreSimulator/Devices/$U"; else D="$INIX_CORESIM_HOME/Library/Developer/CoreSimulator/Devices/$U"; fi
step device-dir-after-delete 30 test -e "$D"
rm -rf "$W"
echo "=== INIX-674 $P END"
