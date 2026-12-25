#!/bin/bash
# 10.INIX-675: the paired iPhone and Apple Watch simulator lane, the same steps on a Mac (the oracle) and on Linux (no Mac).
#   scripts/darwinuser/pair675.sh > capture.txt
# On Darwin it runs Apple's `xcrun simctl` (workflow xctest-oracle.yml, runner xcode27, script scripts/darwinuser/oracle675.sh). On Linux
# it runs scripts/darwinuser/simctl.py with two runtimes in one device set (INIX_SIMRUNTIMES): iOS 27.0 (INIX_SIMRUNTIME_IOS) and
# watchOS 27.0 (INIX_SIMRUNTIME_WATCHOS), both from the public Cirrus Xcode 27 image, fetched with FETCHSIM_NO_PATCH=1; DXRUN, DXROOT and
# MACHBROKER as for wv674.sh.
# Steps: the two runtimes, create two phones and two watches, `simctl pair` (and the cases it refuses), `list pairs` in text and JSON,
# `pair_activate`, boot (by device and by pair), the pair state as each side boots and shuts down, the WatchLab install and launch on the
# paired watch, `unpair`, delete of a paired device. `list pairs` is cut down to this lane's pairs (a Mac has others), in the order the
# lane made them. Only Apple's command-line tools are run; nothing is disassembled or patched. scripts/darwinuser/pair675_eq.py compares
# two captures. Every step is bounded (perl alarm on the Mac, timeout(1) on Linux); stdout, stderr and the exit code are kept apart.
set +e
cd "$(dirname "$0")/../.." || exit 1
R=$PWD
W=$(mktemp -d "${TMPDIR:-/tmp}/inix-675.XXXXXX")
if [ "$(uname -s)" = Darwin ]; then
  MAC=1; SIMCTL="xcrun simctl"; to() { local s=$1; shift; [ "$s" -gt 300 ] && s=300; perl -e 'alarm shift; exec @ARGV' "$s" "$@"; }
  SET="$HOME/Library/Developer/CoreSimulator/Devices"
  plist() { plutil -extract "$2" raw "$1"; }
else
  MAC=; : "${INIX_SIMRUNTIME_IOS:?the iOS 27.0 .simruntime}" "${INIX_SIMRUNTIME_WATCHOS:?the watchOS 27.0 .simruntime}"
  export INIX_CORESIM_HOME=$W/home
  export INIX_SIMRUNTIMES="$INIX_SIMRUNTIME_IOS=$R/scripts/darwinuser/coresim_catalogue.json:$INIX_SIMRUNTIME_WATCHOS=$R/scripts/darwinuser/coresim_catalogue_watchos.json"
  SIMCTL="python3 -I $R/scripts/darwinuser/simctl.py"; to() { timeout -k 5 "$@"; }
  SET="$INIX_CORESIM_HOME/Library/Developer/CoreSimulator/Devices"
  plist() { python3 -I -c 'import plistlib,sys;print(plistlib.load(open(sys.argv[1],"rb"))[sys.argv[2]])' "$1" "$2"; }
fi
step() { # step NAME SECONDS CMD...
  local n=$1 s=$2; shift 2
  to "$s" "$@" >"$W/o" 2>"$W/e"; local rc=$?
  echo "--- $n"; cat "$W/o"; echo "--- $n stderr"; cat "$W/e"; echo "--- $n exit $rc"
}
pj() { python3 -c "$1" "${@:2}"; }
# this lane's pairs only, in the order given: the text form (a block per pair) or the JSON form
PAIRS_TXT='import sys
want=sys.argv[1:]; blocks={}; cur=None; head=[]
for l in sys.stdin.read().splitlines():
    if l.startswith("=="): head.append(l); continue
    if l and not l[0].isspace(): cur=l.split(" ",1)[0]; blocks[cur]=[l]
    elif cur: blocks[cur].append(l)
print("\n".join(head))
for p in want:
    if p in blocks: print("\n".join(blocks[p]))'
PAIRS_JSON='import json,sys
d=json.load(sys.stdin); d=d.get("pairs",d); print(json.dumps({"pairs":{p:d[p] for p in sys.argv[1:] if p in d}},indent=2,sort_keys=True))'
cut() { # cut NAME FILTER SIMCTL-ARGS...: a list step with its output cut to P1 and P2
  local n=$1 f=$2; shift 2
  to 120 $SIMCTL "$@" >"$W/lp" 2>"$W/e"; local rc=$?
  echo "--- $n"; python3 -c "$f" $P1 $P2 <"$W/lp"; echo "--- $n stderr"; cat "$W/e"; echo "--- $n exit $rc"
}
pairs() { cut "$1" "$PAIRS_TXT" list pairs; cut "$1-json" "$PAIRS_JSON" list -j pairs; }
devs() { step "$1" 120 sh -c "$SIMCTL list devices | grep -E '$PH|$PH2|$W1|$W2' | LC_ALL=C sort"; }
echo "=== INIX-675 HOST"; uname -sm; [ -n "$MAC" ] && { sw_vers; xcodebuild -version; }
mkdir -p "$W/lab"; unzip -q examples/install-artefacts/WatchLab-watchsimulator.ipa -d "$W/lab"; LABAPP=$(ls -d "$W"/lab/Payload/*.app)
LAB_BID=$(plist "$LABAPP/Info.plist" CFBundleIdentifier); echo "lab $LAB_BID"

echo "=== INIX-675 CATALOGUE"
RTJ=$($SIMCTL list -j runtimes)
rt() { echo "$RTJ" | pj 'import json,sys;r=[x for x in json.load(sys.stdin)["runtimes"] if x["isAvailable"] and x["identifier"].endswith(sys.argv[1])];print(r[0]["identifier"] if r else "none")' "$1"; }
RTI=$(rt iOS-27-0); RTW=$(rt watchOS-27-0); echo "runtime ios $RTI"; echo "runtime watchos $RTW"
step list-runtimes 120 sh -c "$SIMCTL list runtimes | grep -E '^== |iOS-27-0$|watchOS-27-0$'"
{ [ "$RTI" = none ] || [ "$RTW" = none ]; } && { echo "=== INIX-675 NO-RUNTIME"; rm -rf "$W"; exit 0; }

echo "=== INIX-675 CREATE"
mk() { $SIMCTL create "$1" "$2" "$3" 2>/dev/null | tr -d '\n'; }
PH=$(mk inix-675-phone com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro "$RTI"); echo "id PHONE $PH"
PH2=$(mk inix-675-phone2 com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro "$RTI"); echo "id PHONE2 $PH2"
W1=$(mk inix-675-watch com.apple.CoreSimulator.SimDeviceType.Apple-Watch-Series-11-46mm "$RTW"); echo "id WATCH $W1"
W2=$(mk inix-675-watch2 com.apple.CoreSimulator.SimDeviceType.Apple-Watch-Series-11-42mm "$RTW"); echo "id WATCH2 $W2"
devs list-devices-created

echo "=== INIX-675 PAIR"
step pair-bad-watch 120 $SIMCTL pair 00000000-0000-0000-0000-000000000000 "$PH"
step pair-bad-phone 120 $SIMCTL pair "$W1" 00000000-0000-0000-0000-000000000000
step pair-two-phones 120 $SIMCTL pair "$PH" "$PH2"
step pair-two-watches 120 $SIMCTL pair "$W1" "$W2"
# the Mac takes the two devices in either order (oracle run 42087004564): the phone first here, then the watch first is refused
step pair 120 $SIMCTL pair "$PH" "$W1"
P1=$(tr -d '\n' <"$W/o"); echo "id PAIR $P1"
P2=none
pairs pairs-one
step pair-again 120 $SIMCTL pair "$W1" "$PH"
step pair-watch-to-phone2 120 $SIMCTL pair "$W1" "$PH2"
step pair-second-watch 120 $SIMCTL pair "$W2" "$PH"
P2=$(tr -d '\n' <"$W/o"); echo "id PAIR2 $P2"
pairs pairs-two
step pair-activate-bad 120 $SIMCTL pair_activate 00000000-0000-0000-0000-000000000000
step pair-activate-device 120 $SIMCTL pair_activate "$W1"
step pair-activate-shutdown 120 $SIMCTL pair_activate "$P1"
pairs pairs-activated-shutdown

echo "=== INIX-675 BOOT"
step boot-phone 600 $SIMCTL boot "$PH"
pairs pairs-phone-booted
step boot-watch 600 $SIMCTL boot "$W1"
step bootstatus-phone 600 $SIMCTL bootstatus "$PH" -b
step bootstatus-watch 600 $SIMCTL bootstatus "$W1" -b
pairs pairs-both-booted
# with the phone booted, the Mac's pair_activate of the inactive pair gave no answer within 120 s (run 42087004564)
step pair-activate-booted 60 $SIMCTL pair_activate "$P2"
pairs pairs-activated-booted
step pair-activate-active 60 $SIMCTL pair_activate "$P1"
pairs pairs-activated-active

echo "=== INIX-675 WATCHAPP"
step install-lab 600 $SIMCTL install "$W1" "$LABAPP"
step listapps-lab 120 sh -c "$SIMCTL listapps '$W1' | grep -c '$LAB_BID'"
step launch-lab 300 $SIMCTL launch "$W1" "$LAB_BID"
sleep 5
step terminate-lab 120 $SIMCTL terminate "$W1" "$LAB_BID"
step uninstall-lab 300 $SIMCTL uninstall "$W1" "$LAB_BID"
[ -z "$MAC" ] && { echo "--- launch log"; head -20 "$INIX_CORESIM_HOME/Library/Logs/CoreSimulator/$W1/launch-$LAB_BID.log" 2>/dev/null; }

echo "=== INIX-675 SHUTDOWN"
step shutdown-watch 300 $SIMCTL shutdown "$W1"
pairs pairs-watch-shutdown
step shutdown-phone 300 $SIMCTL shutdown "$PH"
pairs pairs-shutdown
step boot-pair-bad 120 $SIMCTL boot 00000000-0000-0000-0000-000000000000
step boot-pair 600 $SIMCTL boot "$P1"
devs list-devices-pair-booted
pairs pairs-pair-booted
for u in $PH $W1; do $SIMCTL shutdown "$u" >/dev/null 2>&1; done
devs list-devices-pair-shutdown

echo "=== INIX-675 UNPAIR"
step unpair-bad 120 $SIMCTL unpair 00000000-0000-0000-0000-000000000000
step unpair-device 120 $SIMCTL unpair "$W2"
echo "--- device-set pairs"
pj 'import plistlib,sys,json
try: d=plistlib.load(open(sys.argv[1],"rb"))
except Exception as e: print("unreadable", type(e).__name__); sys.exit()
dp=d.get("DevicePairs",{}); print("keys", sorted(d))
for p in sys.argv[2:]:
    if p in dp: print(p, json.dumps(dp[p],sort_keys=True,default=str))' "$SET/device_set.plist" "$P1" "$P2"
step unpair 120 $SIMCTL unpair "$P2"
pairs pairs-unpaired
step unpair-again 120 $SIMCTL unpair "$P2"
step delete-paired-watch 300 $SIMCTL delete "$W1"
pairs pairs-after-delete
step pair-after-delete 120 $SIMCTL pair "$W2" "$PH"
P3=$(tr -d '\n' <"$W/o"); echo "id PAIR3 $P3"
step delete-paired-phone 300 $SIMCTL delete "$PH"
step pairs-after-phone-delete 120 sh -c "$SIMCTL list pairs | grep -c '$P3'"

echo "=== INIX-675 DELETE"
step delete 300 $SIMCTL delete "$PH2" "$W2"
devs list-devices-deleted
rm -rf "$W"
echo "=== INIX-675 END"
