#!/bin/bash
# 10.INIX-739: the cells of codesign-verify-inix-178/179/435.yml (scripts/install/sim_pair.py) that are not the watch app launch or
# WatchConnectivity traffic, the same steps on a Mac (the oracle) and on Linux (no Mac). Owner decision 10.INIX-737: the watch app launch
# and the iPhone-Watch traffic are dropped with the Macs, so they are not run here.
#   scripts/darwinuser/pair739.sh > capture.txt
# On Darwin it runs Apple's `xcrun simctl` and `codesign` (workflow xctest-oracle.yml, runner xcode27, script scripts/darwinuser/oracle739.sh).
# On Linux it runs scripts/darwinuser/simctl.py with the iOS 27.0 and watchOS 27.0 runtimes as pair675.sh does (INIX_SIMRUNTIME_IOS,
# INIX_SIMRUNTIME_WATCHOS, DXRUN, DXROOT, MACHBROKER), and Apple's codesign under dxrun as pac723.py does (CS_DXROOT: a root with
# /usr/bin/codesign; CS_DXTRAP: dxtrap.so; CS_QEMU: the pinned qemu-aarch64; only codesign gets them).
# Steps, per Linux-built pair IPA (examples/install-artefacts/pair-standin*.ipa, as in the draft releases of 178 and 179):
# `codesign --verify --deep --strict` of the iPhone app and of its watch app; on a paired iPhone and Apple Watch: the IOSLab control
# (install, launch, terminate), install of the iPhone app, is the watch app on the paired watch after 90 s and after the iPhone app is
# launched (the companion push; the Mac never pushes it, inix-178-watchconnectivity.md section 2), install of the watch app on the watch
# directly, launch and terminate of the iPhone app; then the late pair: the iPhone app on a phone that is paired with a fresh watch only
# afterwards. Only Apple's command-line tools are run; nothing is disassembled or patched. pair739_eq.py compares two captures.
# 10.INIX-770: each iPhone app launch (IOSLab control, the pair's SwiftUI app) is followed 5 s later by `ps -p PID` (alive, as runtime-sim's
# `--alive 5`), the terminate, and `ps -p PID` again (gone). On Linux simctl.py starts the runtime's backboardd beside the app
# (coresim_catalogue.json launchDaemons), as 10.INIX-699 does for tvOS.
set +e
cd "$(dirname "$0")/../.." || exit 1
R=$PWD
W=$(mktemp -d "${TMPDIR:-/tmp}/inix-739.XXXXXX")
if [ "$(uname -s)" = Darwin ]; then
  MAC=1; SIMCTL="xcrun simctl"; to() { local s=$1; shift; [ "$s" -gt 300 ] && s=300; perl -e 'alarm shift; exec @ARGV' "$s" "$@"; }
  cs() { codesign "$@"; }
  plist() { plutil -extract "$2" raw "$1"; }
else
  MAC=; : "${INIX_SIMRUNTIME_IOS:?the iOS 27.0 .simruntime}" "${INIX_SIMRUNTIME_WATCHOS:?the watchOS 27.0 .simruntime}" "${CS_DXROOT:?a root with /usr/bin/codesign}"
  export INIX_CORESIM_HOME=$W/home
  export INIX_SIMRUNTIMES="$INIX_SIMRUNTIME_IOS=$R/scripts/darwinuser/coresim_catalogue.json:$INIX_SIMRUNTIME_WATCHOS=$R/scripts/darwinuser/coresim_catalogue_watchos.json"
  SIMCTL="python3 -I $R/scripts/darwinuser/simctl.py"; to() { timeout -k 5 "$@"; }
  cs() { DXROOT=$CS_DXROOT DXTRAP=${CS_DXTRAP:-} QEMU=${CS_QEMU:-} sh "$R/scripts/darwinuser/run.sh" 300 /usr/bin/codesign "$@"; }   # Apple's codesign under dxrun
  plist() { python3 -I -c 'import plistlib,sys;print(plistlib.load(open(sys.argv[1],"rb"))[sys.argv[2]])' "$1" "$2"; }
fi
step() { # step NAME SECONDS CMD...
  local n=$1 s=$2; shift 2
  to "$s" "$@" >"$W/o" 2>"$W/e"; local rc=$?
  echo "--- $n"; cat "$W/o"; echo "--- $n stderr"; cat "$W/e"; echo "--- $n exit $rc"
}
csstep() { # csstep NAME PATH: codesign --verify of a bundle, its path shown relative to the unpacked IPA
  local n=$1 p=$2
  cs --verify --deep --strict --verbose=2 "$p" >"$W/o" 2>"$W/e"; local rc=$?
  # dxrun's own diagnostics (dxrun: ...) are dropped; the Mac may print the temporary directory under /private
  echo "--- $n"; sed "s#\(/private\)\{0,1\}$W/##g" "$W/o"; echo "--- $n stderr"; grep -v '^dxrun:' "$W/e" | sed "s#\(/private\)\{0,1\}$W/##g"; echo "--- $n exit $rc"
}
has() { # has NAME UDID BUNDLE_ID: "present" or "absent" in listapps (the bundle ID as a whole word; the Mac prints old-style text, simctl.py XML)
  step "$1" 120 sh -c "$SIMCTL listapps '$2' | grep -q -E '(^|[^.[:alnum:]])$(echo "$3" | sed 's/\./\\./g')([^.[:alnum:]]|\$)' && echo present || echo absent"
}
pj() { python3 -c "$1" "${@:2}"; }
echo "=== INIX-739 HOST"; uname -sm; [ -n "$MAC" ] && { sw_vers; xcodebuild -version; }

echo "=== INIX-739 CATALOGUE"
RTJ=$($SIMCTL list -j runtimes)
rt() { echo "$RTJ" | pj 'import json,sys;r=[x for x in json.load(sys.stdin)["runtimes"] if x["isAvailable"] and x["identifier"].endswith(sys.argv[1])];print(r[0]["identifier"] if r else "none")' "$1"; }
RTI=$(rt iOS-27-0); RTW=$(rt watchOS-27-0); echo "runtime ios $RTI"; echo "runtime watchos $RTW"
{ [ "$RTI" = none ] || [ "$RTW" = none ]; } && { echo "=== INIX-739 NO-RUNTIME"; rm -rf "$W"; exit 0; }

mkdir -p "$W/ioslab"; unzip -q examples/install-artefacts/IOSLab-iphonesimulator.ipa -d "$W/ioslab"; IOSLAB=$(ls -d "$W"/ioslab/Payload/*.app)
IOSLAB_BID=$(plist "$IOSLAB/Info.plist" CFBundleIdentifier)
CASES="pair-standin pair-standin-independent"
for c in $CASES; do mkdir -p "$W/$c"; unzip -q "examples/install-artefacts/$c.ipa" -d "$W/$c"; done

echo "=== INIX-739 CODESIGN"
for c in $CASES; do
  A=$(ls -d "$W/$c"/Payload/*.app); WA=$(ls -d "$A"/Watch/*.app)
  csstep "codesign-phone-$c" "$A"
  csstep "codesign-watch-$c" "$WA"
done

echo "=== INIX-739 CREATE"
mk() { $SIMCTL create "$1" "$2" "$3" 2>/dev/null | tr -d '\n'; }
PH=$(mk inix-739-phone com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro "$RTI"); echo "id PHONE $PH"
W1=$(mk inix-739-watch com.apple.CoreSimulator.SimDeviceType.Apple-Watch-Series-11-46mm "$RTW"); echo "id WATCH $W1"
step pair 120 $SIMCTL pair "$W1" "$PH"
P1=$(tr -d '\n' <"$W/o"); echo "id PAIR $P1"
step boot-phone 600 $SIMCTL boot "$PH"
step boot-watch 600 $SIMCTL boot "$W1"
step bootstatus-phone 600 $SIMCTL bootstatus "$PH" -b
step bootstatus-watch 600 $SIMCTL bootstatus "$W1" -b

echo "=== INIX-739 CONTROL"
step control-install 600 $SIMCTL install "$PH" "$IOSLAB"
step control-launch 300 $SIMCTL launch "$PH" "$IOSLAB_BID"
PID=$(sed -n "s/^$IOSLAB_BID: \([0-9]*\)$/\1/p" "$W/o")
sleep 5
step control-alive 60 ps -p "${PID:-0}" -o pid=
step control-terminate 120 $SIMCTL terminate "$PH" "$IOSLAB_BID"
sleep 2
step control-gone 60 ps -p "${PID:-0}" -o pid=
step control-uninstall 300 $SIMCTL uninstall "$PH" "$IOSLAB_BID"

for c in $CASES; do
  echo "=== INIX-739 CASE $c"
  A=$(ls -d "$W/$c"/Payload/*.app); WA=$(ls -d "$A"/Watch/*.app)
  PB=$(plist "$A/Info.plist" CFBundleIdentifier); WB=$(plist "$WA/Info.plist" CFBundleIdentifier); echo "bundles $PB $WB"
  step "install-phone-$c" 600 $SIMCTL install "$PH" "$A"
  has "listapps-phone-$c" "$PH" "$PB"
  sleep 90
  has "watch-app-after-install-$c" "$W1" "$WB"
  step "launch-phone-$c" 300 $SIMCTL launch "$PH" "$PB"
  PID=$(sed -n "s/^$PB: \([0-9]*\)$/\1/p" "$W/o")
  sleep 5
  step "alive-phone-$c" 60 ps -p "${PID:-0}" -o pid=
  step "terminate-phone-$c" 120 $SIMCTL terminate "$PH" "$PB"
  sleep 2
  step "gone-phone-$c" 60 ps -p "${PID:-0}" -o pid=
  sleep 60
  has "watch-app-after-phone-launch-$c" "$W1" "$WB"
  step "install-watch-directly-$c" 600 $SIMCTL install "$W1" "$WA"
  has "listapps-watch-$c" "$W1" "$WB"
  step "uninstall-watch-$c" 300 $SIMCTL uninstall "$W1" "$WB"
  step "uninstall-phone-$c" 300 $SIMCTL uninstall "$PH" "$PB"
  has "watch-app-after-phone-uninstall-$c" "$W1" "$WB"
done

echo "=== INIX-739 LATE-PAIR"
# sim_pair.py --late-pair: the iPhone app goes on first, the watch is paired afterwards
c=pair-standin; A=$(ls -d "$W/$c"/Payload/*.app); WA=$(ls -d "$A"/Watch/*.app)
PB=$(plist "$A/Info.plist" CFBundleIdentifier); WB=$(plist "$WA/Info.plist" CFBundleIdentifier)
for u in $W1 $PH; do $SIMCTL shutdown "$u" >/dev/null 2>&1; done
PH2=$(mk inix-739-latephone com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro "$RTI"); echo "id PHONE2 $PH2"
step late-boot-phone 600 $SIMCTL boot "$PH2"
step late-bootstatus-phone 600 $SIMCTL bootstatus "$PH2" -b
step late-install-phone 600 $SIMCTL install "$PH2" "$A"
W2=$(mk inix-739-latewatch com.apple.CoreSimulator.SimDeviceType.Apple-Watch-Series-11-46mm "$RTW"); echo "id WATCH2 $W2"
step late-pair 120 $SIMCTL pair "$W2" "$PH2"
P2=$(tr -d '\n' <"$W/o"); echo "id PAIR2 $P2"
step late-boot-watch 600 $SIMCTL boot "$W2"
step late-bootstatus-watch 600 $SIMCTL bootstatus "$W2" -b
sleep 90
has late-watch-app-after-pair "$W2" "$WB"

echo "=== INIX-739 DELETE"
for u in $PH2 $W2; do $SIMCTL shutdown "$u" >/dev/null 2>&1; done
step delete 300 $SIMCTL delete "$PH" "$W1" "$PH2" "$W2"
rm -rf "$W"
echo "=== INIX-739 END"
