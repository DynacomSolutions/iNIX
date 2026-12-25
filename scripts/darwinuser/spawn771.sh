#!/bin/bash
# 10.INIX-771: the watchOS simulator spawn probes (the spawn part of cell watchos-sim-probes, scripts/watch-vision-probes/vm_run.py), the same steps
# on a Mac (the oracle) and on Linux under dxrun (no Mac).
#   scripts/darwinuser/spawn771.sh > capture.txt
# The 19 non-UI probe bundles of examples/runtime-artefacts/WatchVisionProbes-sim.zip (built on Linux for watchOS 10.0, simulator) are run one by one with
# `simctl spawn UDID Probe.app/Probe` on a new Apple Watch Series 11 (46mm) device of the watchOS 27.0 runtime. The result of a probe is its exit code,
# its stdout and its stderr. The launch probes (ui-*) are dropped with the Macs (10.INIX-737) and are not run.
# Mac: `xcrun simctl` and `codesign -f -s -` (workflow xctest-oracle.yml, runner xcode27, script scripts/darwinuser/oracle771.sh), as vm_run.py does.
# Linux: scripts/darwinuser/simctl.py under dxrun, with the runtime as for wv674.sh: INIX_SIMRUNTIME (the .simruntime, by a path without spaces),
#   DXRUN, DXROOT, MACHBROKER (optional); the runtime fetched with FETCHSIM_NO_PATCH=1.
# Only Apple's command-line tools are run; nothing is disassembled or patched. scripts/darwinuser/spawn771_eq.py compares two captures.
# Every step is bounded (perl alarm on the Mac, timeout(1) on Linux; both are written as exit 124); stdout, stderr and the exit code are kept apart.
set +e
cd "$(dirname "$0")/../.." || exit 1
R=$PWD
RTS=watchOS-27-0; DT=com.apple.CoreSimulator.SimDeviceType.Apple-Watch-Series-11-46mm
PROBE_S=${PROBE_S:-120}
# 10.INIX-926: PROBE_ONLY="pn-network pn-keychain" runs those probes only; PROBE_REPEAT=N runs each N times (steps named spawn-PROBE#I), to see
# whether a result changes from run to run on one host.
# PROBE_ARCHIVE can point to a rebuilt archive from scripts/watch-vision-probes/pack_sim.py.
PROBE_ONLY=${PROBE_ONLY:-}; PROBE_REPEAT=${PROBE_REPEAT:-1}
W=$(mktemp -d "${TMPDIR:-/tmp}/inix-771.XXXXXX")
if [ "$(uname -s)" = Darwin ]; then
  MAC=1; SIMCTL="xcrun simctl"; to() { local s=$1; shift; [ "$s" -gt 300 ] && s=300; perl -e 'alarm shift; exec @ARGV' "$s" "$@"; }
  sign() { codesign -f -s - "$@" >/dev/null 2>&1; }
else
  MAC=; : "${INIX_SIMRUNTIME:?the watchOS 27.0 .simruntime}"
  case $INIX_SIMRUNTIME in *" "*) echo "INIX_SIMRUNTIME must not contain spaces (SIM_EXTRA_ENV is word-split)"; exit 2;; esac
  export INIX_CORESIM_HOME=$W/home INIX_CORESIM_CATALOGUE=$R/scripts/darwinuser/coresim_catalogue_watchos.json
  export SIMROOT=$INIX_SIMRUNTIME/Contents/Resources/RuntimeRoot SIMHOME=$W/data
  SIMCTL="python3 -I $R/scripts/darwinuser/simctl.py"; to() { timeout -k 5 "$@"; }; sign() { :; }
fi
step() { # step NAME SECONDS CMD...  (a timeout is exit 124 on both hosts)
  local n=$1 s=$2; shift 2
  to "$s" "$@" >"$W/o" 2>"$W/e"; local rc=$?
  [ "$rc" = 142 ] && rc=124
  echo "--- $n"; cat "$W/o"; echo "--- $n stderr"; cat "$W/e"; echo "--- $n exit $rc"
}
echo "=== INIX-771 HOST"; uname -sm; [ -n "$MAC" ] && { sw_vers; xcodebuild -version; }

echo "=== INIX-771 UNPACK"
A=${PROBE_ARCHIVE:-examples/runtime-artefacts/WatchVisionProbes-sim.zip}
echo "artefact sha256 $(shasum -a 256 "$A" 2>/dev/null | cut -c1-64)$(sha256sum "$A" 2>/dev/null | cut -c1-64)"
mkdir -p "$W/p"
unzip -q "$A" -d "$W/p" || { rm -rf "$W"; exit 1; }
IDS=$(python3 -I -c 'import json,sys
for m in sorted(json.load(open(sys.argv[1])), key=lambda m: m["id"]):
    if m["platform"] == "watchos" and not m["probe"].startswith("ui-"): print(m["id"], m["probe"])' "$W/p/probes/manifest.json")
[ -n "$PROBE_ONLY" ] && IDS=$(echo "$IDS" | awk -v want=" $PROBE_ONLY " 'index(want, " " $2 " ")')
echo "$IDS" | awk '{print "probe " $2}'
find "$W/p/probes" -type f \( -name Probe -o -name '*.dylib' \) -exec chmod +x {} +
echo "$IDS" | while read -r id probe; do sign "$W/p/probes/$id/Probe.app"; done

echo "=== INIX-771 CATALOGUE"
RT=$($SIMCTL list -j runtimes | python3 -c 'import json,sys;r=[x for x in json.load(sys.stdin)["runtimes"] if x["isAvailable"] and x["identifier"].endswith(sys.argv[1])];print(r[0]["identifier"] if r else "none")' "$RTS")
echo "runtime $RT"
[ "$RT" = none ] && { echo "=== INIX-771 NO-RUNTIME"; rm -rf "$W"; exit 0; }

echo "=== INIX-771 CREATE"
step create 120 $SIMCTL create inix-771 $DT "$RT"
U=$(tr -d '\n' <"$W/o"); echo "udid $U"
echo "=== INIX-771 BOOT"
step boot 600 $SIMCTL boot "$U"
step bootstatus 600 $SIMCTL bootstatus "$U" -b

echo "=== INIX-771 SPAWN"
echo "$IDS" | while read -r id probe; do
  i=1; while [ "$i" -le "$PROBE_REPEAT" ]; do
    sfx=; [ "$PROBE_REPEAT" -gt 1 ] && sfx="#$i"
    step "spawn-$probe$sfx" "$PROBE_S" $SIMCTL spawn "$U" "$W/p/probes/$id/Probe.app/Probe" </dev/null
    i=$((i + 1))
  done
done

echo "=== INIX-771 SHUTDOWN"
step shutdown 300 $SIMCTL shutdown "$U"
echo "=== INIX-771 DELETE"
step delete 300 $SIMCTL delete "$U"
rm -rf "$W"
echo "=== INIX-771 END"
