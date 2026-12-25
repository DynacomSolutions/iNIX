#!/bin/bash
# 10.INIX-947: Mac oracle for 10.INIX-943. What does NWPathMonitor read in the watchOS 27.0 simulator, so that the first path is `satisfied`?
# On Linux (dxrun) the monitor of the pn-network probe stays `unsatisfied` with no interfaces and talks only to notifyd and logd. The Mac prints
# `true false false`. This script runs the same probe (pn-network of examples/runtime-artefacts/WatchVisionProbes-sim.zip) and a path-printing probe on a
# Mac and records, bounded and read-only:
#   HOST       the Mac's interfaces, routes, nwi state, DNS, SIP state and which trace tools work (dtrace is refused under SIP: 10.INIX-730)
#   DEVICE     the network jobs and processes of the watchOS device, scutil --nwi, notify keys
#   CLEAN      the probe and the path probe without any trace (the Mac output)
#   DEBUGENV   the probe with OS_ACTIVITY_MODE=debug, OS_ACTIVITY_DT_MODE=YES, NW_DEBUG=1, CFNETWORK_DIAGNOSTICS=3 (os_log goes to stderr)
#   INSTR      the probe and the path probe with two inserted libraries (DYLD_INSERT_LIBRARIES, as osservice830_*.sh): fixtures/msglog947.c
#              (bootstrap look-ups and every Mach message: id, ports, bytes) and fixtures/netlog947.c (socket, connect, sysctl, getifaddrs, ioctl,
#              open, dlopen, notify_*, xpc_connection_create*, necp_*). Both only pass calls through.
#   TRACE      with `sudo -n`: fs_usage (network and pathname), `log stream` on the host and in the device (notifyd, configd, mDNSResponder,
#              networkd, Network.framework subsystems), lsmp -v and sample of the running path probe, dtrace if SIP allows it.
# Workflow xctest-oracle.yml (runner xcode27), script scripts/darwinuser/oracle947.sh. Output between "===== ORACLE947 BEGIN =====" and "... END =====".
#   gh workflow run xctest-oracle.yml -R DynacomSolutions/iNIX --ref BRANCH -f ref=BRANCH -f script=scripts/darwinuser/oracle947.sh -f runner=xcode27
# Only Apple's command-line tools are run; nothing is disassembled or patched. Every step is bounded (perl alarm); the device is deleted on exit.
set +e
cd "$(dirname "$0")/../.." || exit 1
R=$PWD
W=${RUNNER_TEMP:-${TMPDIR:-/tmp}}/oracle947; rm -rf "$W"; mkdir -p "$W"
RTS=watchOS-27-0; DT=com.apple.CoreSimulator.SimDeviceType.Apple-Watch-Series-11-46mm
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }   # to SECONDS CMD...
sec() { echo; echo "== $*"; }
cap() { # cap N FILE: the first N lines of a file, with a note when more follow
  local n=$1 f=$2; [ -f "$f" ] || { echo "(no file $f)"; return; }
  local t; t=$(wc -l < "$f" | tr -d ' '); head -n "$n" "$f"; [ "$t" -gt "$n" ] && echo "... ($t lines, first $n shown)"; }
UDID=
cleanup() {
  for p in $(cat "$W/pids" 2>/dev/null); do kill "$p" 2>/dev/null; sudo -n kill "$p" 2>/dev/null; done
  if [ -n "$UDID" ]; then to 60 xcrun simctl shutdown "$UDID" >/dev/null 2>&1; to 60 xcrun simctl delete "$UDID" >/dev/null 2>&1; fi
  rm -rf "$W"
}
trap cleanup EXIT
bg() { # bg NAME SECONDS CMD...: a bounded background job, output in $W/NAME
  local n=$1 s=$2; shift 2
  perl -e 'alarm shift; exec @ARGV' "$s" "$@" > "$W/$n" 2>&1 &
  echo $! >> "$W/pids"
}
SUDO=no; sudo -n true 2>/dev/null && SUDO=yes
echo "===== ORACLE947 BEGIN ====="
sec "HOST"
sw_vers; uname -m; xcodebuild -version | head -2
echo "csrutil: $(csrutil status 2>&1 | head -1)"; echo "sudo -n: $SUDO"
for t in dtrace dtruss fs_usage lsmp sc_usage sample ktrace lsof nettop scutil; do echo "tool $t: $(command -v $t || echo none)"; done
echo "-- ifconfig (names and inet lines)"; ifconfig -a 2>&1 | grep -E '^[a-z0-9]+:|inet |status' | head -40
echo "-- route -n get default"; to 20 route -n get default 2>&1 | head -12
echo "-- netstat -rn (inet)"; to 20 netstat -rn -f inet 2>&1 | head -12
echo "-- scutil --nwi"; to 20 scutil --nwi 2>&1 | head -30
echo "-- scutil --dns (head)"; to 20 scutil --dns 2>&1 | head -14

sec "BUILD (watchOS simulator, arm64)"
SDKN=watchsimulator; TRIPLE=arm64-apple-watchos10.0-simulator
MSG=; NET=; PP=
# 10.INIX-947 run 46044827539: msglog830.c does not build for watchOS (mach_msg is "unavailable"): fixtures/msglog947.c. netlog947.dylib with all hooks aborted the
# probe at load time (exit 134, no message), so the libraries are built in variants after the boot and the richest one that passes a smoke test is used.
build_dylib() { # build_dylib OUT SRC [-D...]
  local out=$1 src=$2; shift 2
  to 120 xcrun --sdk $SDKN clang -target $TRIPLE -dynamiclib -O1 -o "$out" "$src" "$@" > "$out.log" 2>&1 && codesign -f -s - "$out" >/dev/null 2>&1
}
if to 180 xcrun --sdk $SDKN clang -target $TRIPLE -fobjc-arc -O1 -framework Foundation -framework Network -o "$W/pathprobe947" "$R/scripts/darwinuser/fixtures/pathprobe947.m" > "$W/b3" 2>&1; then
  codesign -f -s - "$W/pathprobe947" >/dev/null 2>&1; PP=$W/pathprobe947; echo "pathprobe947: built"
else echo "pathprobe947: BUILD FAILED"; cap 40 "$W/b3"; fi

sec "UNPACK"
A=examples/runtime-artefacts/WatchVisionProbes-sim.zip
echo "artefact sha256 $(shasum -a 256 "$A" | cut -c1-64)"
mkdir -p "$W/p"; unzip -q "$A" -d "$W/p"
ID=$(python3 -I -c 'import json,sys
for m in sorted(json.load(open(sys.argv[1])), key=lambda m: m["id"]):
    if m["platform"] == "watchos" and m["probe"] == "pn-network": print(m["id"]); break' "$W/p/probes/manifest.json")
echo "probe id $ID"
PROBE=$W/p/probes/$ID/Probe.app/Probe
find "$W/p/probes/$ID" -type f -name Probe -exec chmod +x {} +
codesign -f -s - "$W/p/probes/$ID/Probe.app" >/dev/null 2>&1
[ -x "$PROBE" ] || { echo "NO PROBE"; echo "===== ORACLE947 END ====="; exit 0; }

sec "DEVICE"
RT=$(to 60 xcrun simctl list -j runtimes | python3 -c 'import json,sys;r=[x for x in json.load(sys.stdin)["runtimes"] if x["isAvailable"] and x["identifier"].endswith(sys.argv[1])];print(r[0]["identifier"] if r else "none")' "$RTS")
echo "runtime $RT"
[ "$RT" = none ] && { to 60 xcrun simctl list runtimes; echo "===== ORACLE947 END ====="; exit 0; }
to 60 xcrun simctl list -j devices | python3 -c 'import json,sys
for v in json.load(sys.stdin)["devices"].values():
    for d in v:
        if d["name"] == "inix-947": print(d["udid"])' | while read -r old; do to 60 xcrun simctl shutdown "$old" >/dev/null 2>&1; to 60 xcrun simctl delete "$old" >/dev/null 2>&1; done
UDID=$(to 120 xcrun simctl create inix-947 $DT "$RT"); echo "udid $UDID"
[ -n "$UDID" ] || { echo "CREATE FAILED"; echo "===== ORACLE947 END ====="; exit 0; }
to 420 xcrun simctl boot "$UDID"; echo "boot rc $?"
to 420 xcrun simctl bootstatus "$UDID" -b >/dev/null 2>&1; echo "bootstatus rc $?"
S() { to "${SECS:-60}" xcrun simctl spawn "$UDID" "$@"; }
echo "-- launchctl list (network related)"; S launchctl list 2>&1 | grep -iE 'network|configd|mdns|notify|necp|symptoms|nesession|dns|SystemConfiguration|nw' | head -30
echo "-- device processes (host ps)"; ps -axo pid,command | grep -E "RuntimeRoot" | grep -iE 'configd|mDNS|networkd|notifyd|nesession|symptoms|nwi|necp' | grep -v grep | cut -c1-220 | head -20
echo "-- scutil --nwi (device)"; S scutil --nwi 2>&1 | head -30
echo "-- scutil --dns (device, head)"; S scutil --dns 2>&1 | head -14
echo "-- notifyutil (device)"; for k in com.apple.system.SystemConfiguration.nwi com.apple.system.networkd.settings com.apple.system.config.network_change com.apple.system.SystemConfiguration.dns_configuration; do echo "$k: $(S notifyutil -g $k 2>&1 | head -2 | tr '\n' ' ')"; done
echo "-- device ifconfig"; S ifconfig -a 2>&1 | grep -E '^[a-z0-9]+:|inet ' | head -20

sec "BUILD the inserted libraries (variants, smoke-tested on the clean probe)"
smoke() { # smoke LIBS: the probe with these libraries inserted must exit 0
  to 60 env SIMCTL_CHILD_DYLD_INSERT_LIBRARIES="$1" SIMCTL_CHILD_INIX947_LOG="$W/smoke.netlog" SIMCTL_CHILD_MSGLOG_PROCS=Probe SIMCTL_CHILD_MSGLOG_PATH="$W/smoke.msglog" \
    xcrun simctl spawn "$UDID" "$PROBE" > "$W/smoke.o" 2> "$W/smoke.e" < /dev/null; return $?
}
if build_dylib "$W/msglog947.dylib" "$R/scripts/darwinuser/fixtures/msglog947.c" -Wl,-undefined,dynamic_lookup; then
  smoke "$W/msglog947.dylib"; rc=$?; echo "msglog947.dylib: built, smoke exit $rc"; [ $rc = 0 ] && MSG=$W/msglog947.dylib || { cap 5 "$W/smoke.e"; }
else echo "msglog947.dylib: BUILD FAILED"; cap 30 "$W/msglog947.dylib.log"; fi
NETV=
for g in SOCK IF NOTIFY XPC NECP SYSCTL VARIADIC ROUTE; do   # one group at a time; a group that aborts the probe at load is left out
  fl=; for d in $NETV $g; do fl="$fl -DNL_$d"; done
  if build_dylib "$W/netlog.try.dylib" "$R/scripts/darwinuser/fixtures/netlog947.c" $fl; then
    rm -f "$W/smoke.netlog"; smoke "$W/netlog.try.dylib"; rc=$?
    echo "netlog group $g (set:$NETV $g): built, smoke exit $rc, log lines $(wc -l < "$W/smoke.netlog" 2>/dev/null | tr -d ' ')"
    if [ $rc = 0 ] && [ -s "$W/smoke.netlog" ]; then NETV="$NETV $g"; cp "$W/netlog.try.dylib" "$W/netlog947.dylib"; NET=$W/netlog947.dylib; else cap 3 "$W/smoke.e"; fi
  else echo "netlog group $g: BUILD FAILED"; cap 12 "$W/netlog.try.dylib.log"; fi
done
echo "netlog variant used: ${NETV:-none}"
if [ -z "$NET" ]; then
  echo "-- crash report of the last aborted probe (DiagnosticReports)"
  CR=$(ls -t "$HOME"/Library/Logs/DiagnosticReports/Probe-* 2>/dev/null | head -1); echo "report: ${CR:-none}"
  [ -n "$CR" ] && grep -aE 'termination|Termination|indicator|reason|Application Specific|dyld|Exception|"asi"|symbol|Library|Backtrace|faultingThread' "$CR" | cut -c1-300 | head -40
fi
if [ -n "$MSG" ] && [ -n "$NET" ]; then smoke "$MSG:$NET"; rc=$?; echo "both libraries: smoke exit $rc"; [ $rc = 0 ] || { cap 5 "$W/smoke.e"; MSG=; echo "msglog dropped"; }; fi

sec "CLEAN: the probe, 3 runs (no trace)"
i=1; while [ $i -le 3 ]; do
  SECS=60 S "$PROBE" > "$W/c$i.o" 2> "$W/c$i.e" < /dev/null; echo "run $i exit $?"; cat "$W/c$i.o" | sed 's/^/  out: /'; cat "$W/c$i.e" | sed 's/^/  err: /' | head -10; i=$((i+1)); done
if [ -n "$PP" ]; then sec "CLEAN: the path probe (8 s)"; SECS=60 S "$PP" 8 </dev/null 2>&1 | head -80; fi

sec "DEBUGENV: the probe with debug variables"
DBG="SIMCTL_CHILD_OS_ACTIVITY_MODE=debug SIMCTL_CHILD_OS_ACTIVITY_DT_MODE=YES SIMCTL_CHILD_NW_DEBUG=1 SIMCTL_CHILD_CFNETWORK_DIAGNOSTICS=3 SIMCTL_CHILD_DYLD_PRINT_LIBRARIES=1"
env $DBG perl -e 'alarm shift; exec @ARGV' 60 xcrun simctl spawn "$UDID" "$PROBE" > "$W/d.o" 2> "$W/d.e" < /dev/null; echo "exit $?"
echo "-- stdout"; cap 20 "$W/d.o"; echo "-- stderr, lines that are not a loaded image"; grep -av '^dyld\[' "$W/d.e" | head -n 120
echo "-- images loaded (network and config related)"; grep -aiE 'dyld\[.*(network|SystemConfiguration|libnetwork|NetworkInformation|nw|necp|CFNetwork|configd|notify|dnssd)' "$W/d.e" | sed 's/^dyld\[[0-9]*\]: *//' | sort -u | head -40

sec "TRACE start (sudo -n: $SUDO)"
PRED='process == "Probe" OR process == "pathprobe947" OR process IN {"notifyd","configd","configd_sim","mDNSResponder","networkd","nesessionmanager","symptomsd","nsurlsessiond"} OR subsystem BEGINSWITH "com.apple.network" OR subsystem BEGINSWITH "com.apple.SystemConfiguration" OR subsystem == "com.apple.libnotify"'
bg devlog 170 xcrun simctl spawn "$UDID" log stream --level debug --style compact --predicate "$PRED"
if [ $SUDO = yes ]; then
  bg fsnet 170 sudo -n fs_usage -w -f network
  bg fspath 170 sudo -n fs_usage -w -f pathname
  bg hostlog 170 sudo -n log stream --level debug --style compact --predicate "$PRED"
  echo "dtrace check: $(to 20 sudo -n dtrace -q -n 'BEGIN { trace("dtrace-ok"); exit(0); }' 2>&1 | head -2 | tr '\n' ' ')"
fi
sleep 5

sec "INSTR: the probe with msglog947 and netlog947 inserted"
INS=; [ -n "$MSG" ] && INS=$MSG; [ -n "$NET" ] && INS=${INS:+$INS:}$NET
echo "inserted: $INS"
run_instr() { # run_instr TAG EXE [ARGS]: stdout, stderr and the two logs of one run
  local tag=$1 exe=$2; shift 2
  : > "$W/$tag.msglog"; : > "$W/$tag.netlog"
  to 90 env SIMCTL_CHILD_DYLD_INSERT_LIBRARIES="$INS" SIMCTL_CHILD_MSGLOG_PROCS=Probe,pathprobe947 SIMCTL_CHILD_MSGLOG_PATH="$W/$tag.msglog" \
      SIMCTL_CHILD_MSGLOG_NOPEEK=1 SIMCTL_CHILD_MSGLOG_CAP=256 SIMCTL_CHILD_INIX947_LOG="$W/$tag.netlog" \
      xcrun simctl spawn "$UDID" "$exe" "$@" > "$W/$tag.o" 2> "$W/$tag.e" < /dev/null
  echo "exit $?"
}
run_instr probe "$PROBE"
echo "-- stdout"; cap 20 "$W/probe.o"; echo "-- stderr"; cap 20 "$W/probe.e"

if [ -n "$PP" ]; then
  sec "INSTR: the path probe (8 s) with lsmp, sample and lsof of the running process"
  ( run_instr pp "$PP" 8 ) &
  PPJOB=$!
  sleep 3
  PIDPP=$(pgrep -n pathprobe947); echo "path probe pid ${PIDPP:-none}"
  if [ -n "$PIDPP" ]; then
    lsof -p "$PIDPP" -n -P > "$W/lsof" 2>&1
    if [ $SUDO = yes ]; then
      to 30 sudo -n lsmp -p "$PIDPP" -v > "$W/lsmp" 2>&1
      to 30 sudo -n sample "$PIDPP" 2 -mayDie -file "$W/sample" > "$W/sample.out" 2>&1
    fi
  fi
  wait $PPJOB
  echo "-- stdout"; cap 80 "$W/pp.o"; echo "-- stderr"; cap 10 "$W/pp.e"
  echo "-- lsof -p (sockets and files of the path probe)"; grep -aE 'PIPE|unix|IPv|systm|ndrv|route|KQUEUE|NECP|necp|CHR|REG' "$W/lsof" | cut -c1-200 | head -60
  if [ $SUDO = yes ]; then
    echo "-- lsmp -p -v (Mach ports of the path probe)"; cap 120 "$W/lsmp"
    echo "-- sample (call graph, first 140 lines)"; cap 140 "$W/sample"
  fi
fi
sleep 3
sec "TRACE stop"
for p in $(cat "$W/pids" 2>/dev/null); do kill "$p" 2>/dev/null; sudo -n kill "$p" 2>/dev/null; done
sleep 2

sec "RESULT: bootstrap look-ups of the probe (msglog)"
grep -a 'look-up' "$W/probe.msglog" | cut -c1-200
sec "RESULT: bootstrap look-ups of the path probe (msglog)"
grep -a 'look-up' "$W/pp.msglog" | cut -c1-200
sec "RESULT: Mach messages of the probe (header only: direction, id, ports, size)"
grep -aE '^msglog: (send|recv|dmsg)' "$W/probe.msglog" | sed -E 's/ bytes ([0-9]+):.*/ bytes \1/' | head -300
sec "RESULT: Mach messages of the path probe (header only)"
grep -aE '^msglog: (send|recv|dmsg)' "$W/pp.msglog" | sed -E 's/ bytes ([0-9]+):.*/ bytes \1/' | head -400
sec "RESULT: Mach message bodies of the probe, first 160 bytes (for decoding with xpcwire.py)"
grep -aE '^msglog: (send|send2|dmsg)' "$W/probe.msglog" | cut -c1-520 | head -60
sec "RESULT: calls of the probe (netlog)"; cap 400 "$W/probe.netlog"
sec "RESULT: calls of the path probe (netlog)"; cap 500 "$W/pp.netlog"
if [ $SUDO = yes ]; then
  sec "RESULT: fs_usage network, lines of the probes (file $(wc -l < "$W/fsnet" | tr -d ' ') lines)"; head -3 "$W/fsnet" | cut -c1-200; grep -aE 'Probe|pathprobe947' "$W/fsnet" | cut -c1-240 | head -150
  sec "RESULT: fs_usage pathname, lines of the probes"; grep -aE 'Probe|pathprobe947' "$W/fspath" | cut -c1-240 | head -250
  sec "RESULT: host log stream (lines of the probes and network daemons)"; grep -av '^Filtering\|^Timestamp' "$W/hostlog" | cut -c1-300 | head -200
fi
sec "RESULT: device log stream"; grep -av '^Filtering\|^Timestamp' "$W/devlog" | cut -c1-300 | head -200
echo; echo "===== ORACLE947 END ====="
exit 0
