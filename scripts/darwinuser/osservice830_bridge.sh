#!/bin/bash
# 14.INIX-830 for R3 (14.INIX-809): launchd's answers to runningboardd while SpringBoard asks it to launch osservice<com.apple.CoreSimulator.bridge>
# (requiredExistingProcess = the running bridge), on the Mac only. The Mach message logger fixtures/msglog830.c (plain: no peek, no dispatch
# hook, as in 43610575975) goes into the simulator's runningboardd for one restart; then SpringBoard and the bridge are restarted
# (kickstart -k), so runningboardd sees SpringBoard's launch request again. Logged: every 0x3f0 {pid} and 0x3ec copyJobsManagedBy with
# launchd_sim's reply, the routines around them, the pids named (ps), and runningboardd's log lines on the bridge. Capture only; nothing ships.
# Dispatch: gh workflow run xctest-oracle.yml -f ref=BRANCH -f runner=xcode27 -f script=scripts/darwinuser/osservice830_bridge.sh
# Output between "===== BR830 BEGIN =====" and "===== BR830 END =====" (docs/research/artifacts/inix-830/mac-oracle-br-RUN.txt).
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
W=${RUNNER_TEMP:-/tmp}/br830; rm -rf "$W"; mkdir -p "$W"
xcrun -sdk iphonesimulator clang -target arm64-apple-ios17.0-simulator -dynamiclib -o "$W/msglog830.dylib" "$HERE/fixtures/msglog830.c" || exit 1
codesign -f -s - "$W/msglog830.dylib" >/dev/null 2>&1
rt=$(xcrun simctl list runtimes -j | python3 -c 'import json,sys; r=[x for x in json.load(sys.stdin)["runtimes"] if x["platform"]=="iOS" and x["isAvailable"]]; print(r[-1]["identifier"])')
udid=$(xcrun simctl create br830 "iPhone 17 Pro" "$rt" 2>/dev/null || xcrun simctl create br830 com.apple.CoreSimulator.SimDeviceType.iPhone-16 "$rt")
xcrun simctl boot "$udid"; timeout 600 xcrun simctl bootstatus "$udid" -b >/dev/null 2>&1
trap 'xcrun simctl shutdown "$udid" >/dev/null 2>&1; xcrun simctl delete "$udid" >/dev/null 2>&1' EXIT
sleep 10
S() { xcrun simctl spawn "$udid" "$@"; }
LOG=$W/rb-msglog.txt; : > "$LOG"
now() { python3 -c 'import time; print(time.clock_gettime_ns(time.CLOCK_UPTIME_RAW))'; }
echo "===== BR830 BEGIN ====="
echo "== runtime $rt"; sw_vers -productVersion | sed 's/^/macos /'
echo "== jobs:"; S launchctl list | grep -Ei "bridge|SpringBoard|runningboardd" | sed 's/^/   /'
BL=$(S launchctl list | awk '$3 ~ /CoreSimulator\.bridge/ {print $3; exit}'); BL=${BL:-com.apple.CoreSimulator.bridge}
echo "== bridge job $BL:"; S launchctl print "user/501/$BL" 2>&1 | grep -E "^\s*(state|pid|runs|program|spawn type|path) =" | tr -d '\t'
for x in MSGLOG_NOPEEK MSGLOG_NODMSG; do S launchctl setenv $x 1; done
S launchctl setenv MSGLOG_PROCS runningboardd; S launchctl setenv MSGLOG_PATH "$LOG"; S launchctl setenv MSGLOG_CAP 65536
S launchctl setenv DYLD_INSERT_LIBRARIES "$W/msglog830.dylib"
echo "msglog: MARK rb restart at $(now) ns" >> "$LOG"
echo "== kickstart -k runningboardd: $(S launchctl kickstart -k user/501/com.apple.runningboardd 2>&1; echo rc $?)"
sleep 8
S launchctl unsetenv DYLD_INSERT_LIBRARIES; for x in MSGLOG_PATH MSGLOG_CAP MSGLOG_PROCS MSGLOG_NOPEEK MSGLOG_NODMSG; do S launchctl unsetenv $x; done
echo "== runningboardd pid $(S launchctl list | awk '$3 == "com.apple.runningboardd" {print $1}'), log lines $(wc -l < "$LOG")"
for J in com.apple.SpringBoard "$BL"; do
  echo "msglog: MARK kickstart $J at $(now) ns" >> "$LOG"
  echo "== kickstart -k $J: $(S launchctl kickstart -k "user/501/$J" 2>&1; echo rc $?)"
  sleep 20
  S launchctl print "user/501/$J" 2>&1 | grep -E "^\s*(state|pid|runs) =" | tr -d '\t' | sed "s/^/   $J /"
done
echo "msglog: MARK end at $(now) ns" >> "$LOG"
echo "== runningboardd at the end: pid $(S launchctl list | awk '$3 == "com.apple.runningboardd" {print $1}'); log lines $(wc -l < "$LOG")"
# the processes named (simulator processes are host processes)
ps -axo pid=,comm= > "$W/ps.txt"
echo "== runningboardd log on the bridge and launch requests:"
S log show --last 3m --style compact --predicate 'process == "runningboardd" AND (eventMessage CONTAINS[c] "bridge" OR eventMessage CONTAINS "launch request" OR eventMessage CONTAINS "Now tracking" OR eventMessage CONTAINS "requiredExistingProcess" OR eventMessage CONTAINS "not authorized")' 2>/dev/null | tail -n 80 | cut -c1-400
python3 - "$LOG" "$W/ps.txt" <<'EOF'
import re, sys, collections
ls = open(sys.argv[1], errors="replace").read().splitlines()
ps = {}
for l in open(sys.argv[2]):
    p = l.split(None, 1)
    if len(p) == 2: ps[p[0]] = p[1].strip()
c = collections.Counter()
for l in ls:
    m = re.match(r"^msglog: send\S* id (-?\d+)", l)
    if m and (int(m.group(1)) & 0xff000000) == 0x40000000: c[int(m.group(1)) & 0xffffff] += 1
print("== launchd routines sent: " + " ".join("0x%x:%d" % (k, v) for k, v in sorted(c.items())))
# every job routine (all of 0x3f0 and 0x3ec; up to 40 of the others) with the reply on its reply port; pids in requests named by ps
want = {0x3f0: 10**6, 0x3ec: 10**6, 0x2c8: 40, 0x2cf: 40, 0x3e8: 40, 0x3e9: 40, 0x3eb: 40, 0x3ee: 40, 0x3f1: 40, 0x2ce: 40, 0x3ed: 40, 0x3ef: 40, 0x3f2: 40}
per = collections.Counter()
for i, l in enumerate(ls):
    if l.startswith("msglog: MARK"): print("== " + l); continue
    m = re.match(r"^msglog: send\S* id (-?\d+) .*?local (0x[0-9a-f]+)", l)
    if not m or (int(m.group(1)) & 0xff000000) != 0x40000000: continue
    rid = int(m.group(1)) & 0xffffff
    if rid not in want or per[rid] >= want[rid]: continue
    per[rid] += 1
    print("== REQ " + l[:20000] + (" " + ls[i + 1][:20000] if "(vector)" in l and i + 1 < len(ls) else ""))
    for k in ls[i + 1:i + 3000]:
        if k.startswith("msglog: recv") and " id 536870912 " in k and (" local %s " % m.group(2)) in k:
            print("== REPLY " + k[:70000]); break
    else: print("== NOREPLY")
pids = set()
for l in ls:
    if " id 1073742832 " in l:
        h = re.search(r"bytes \d+: (.*)", l)
        if h:
            b = bytes.fromhex(h.group(1).replace(" ", ""))
            i = b.find(b"pid\0")
            if i >= 0: pids.add(int.from_bytes(b[i + 8:i + 16], "little"))
for p in sorted(pids): print("== PID %d %s" % (p, ps.get(str(p), "(gone)")))
EOF
echo "===== BR830 END ====="
