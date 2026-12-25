#!/bin/bash
# 14.INIX-830 for R3 (14.INIX-809): how runningboardd launches an on-demand LaunchAngel job through launchd_sim, on the Mac only.
# com.apple.InputUI (System/Library/LaunchAngels, RunAtLoad false, KeepAlive false) is killed, then SpringBoard is restarted: SpringBoard
# bootstraps osservice<com.apple.InputUI> through runningboardd, which looks the job up (copyJobWithLabel, 0x3ed) and starts it.
# The plain Mach message logger fixtures/msglog830.c (no peek, no dispatch hook) is in runningboardd for one restart; recorded, decoded
# with xpcwire.py: every job routine runningboardd sends after the kill (look-ups by pid or endpoint only when they name InputUI) with
# launchd_sim's reply, raw bytes for the job routines, launchctl print of InputUI at each step, and runningboardd's log lines on InputUI.
# Capture only; nothing ships. Dispatch: gh workflow run xctest-oracle.yml -f ref=BRANCH -f runner=xcode27 -f script=scripts/darwinuser/osservice830_iu.sh
# Output between "===== IU830 BEGIN =====" and "===== IU830 END =====" (docs/research/artifacts/inix-830/mac-oracle-iu-RUN.txt).
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
W=${RUNNER_TEMP:-/tmp}/iu830; rm -rf "$W"; mkdir -p "$W"
xcrun -sdk iphonesimulator clang -target arm64-apple-ios17.0-simulator -dynamiclib -o "$W/msglog830.dylib" "$HERE/fixtures/msglog830.c" || exit 1
codesign -f -s - "$W/msglog830.dylib" >/dev/null 2>&1
rt=$(xcrun simctl list runtimes -j | python3 -c 'import json,sys; r=[x for x in json.load(sys.stdin)["runtimes"] if x["platform"]=="iOS" and x["isAvailable"]]; print(r[-1]["identifier"])')
udid=$(xcrun simctl create iu830 "iPhone 17 Pro" "$rt" 2>/dev/null || xcrun simctl create iu830 com.apple.CoreSimulator.SimDeviceType.iPhone-16 "$rt")
xcrun simctl boot "$udid"; timeout 600 xcrun simctl bootstatus "$udid" -b >/dev/null 2>&1
trap 'xcrun simctl shutdown "$udid" >/dev/null 2>&1; xcrun simctl delete "$udid" >/dev/null 2>&1' EXIT
sleep 10
S() { xcrun simctl spawn "$udid" "$@"; }
LOG=$W/rb-msglog.txt; : > "$LOG"
now() { python3 -c 'import time; print(time.clock_gettime_ns(time.CLOCK_UPTIME_RAW))'; }
mark() { echo "msglog: MARK $1 at $(now) ns wall $(python3 -c 'import time; print("%.6f" % time.time())')" >> "$LOG"; }
iu() { S launchctl print user/501/com.apple.InputUI 2>&1 | grep -E "^[[:space:]]*(state|pid|runs|immediate reason|last exit code|spawn type) =" | tr -d '\t' | tr '\n' ';'; echo; }
echo "===== IU830 BEGIN ====="
echo "== runtime $rt"; sw_vers -productVersion | sed 's/^/macos /'
echo "== InputUI at boot: $(iu)"
for x in MSGLOG_NOPEEK MSGLOG_NODMSG; do S launchctl setenv $x 1; done
S launchctl setenv MSGLOG_PROCS runningboardd; S launchctl setenv MSGLOG_PATH "$LOG"; S launchctl setenv MSGLOG_CAP 65536
S launchctl setenv DYLD_INSERT_LIBRARIES "$W/msglog830.dylib"
mark "rb restart"
echo "== kickstart -k runningboardd: $(S launchctl kickstart -k user/501/com.apple.runningboardd 2>&1; echo rc $?)"
sleep 8
S launchctl unsetenv DYLD_INSERT_LIBRARIES; for x in MSGLOG_PATH MSGLOG_CAP MSGLOG_PROCS MSGLOG_NOPEEK MSGLOG_NODMSG; do S launchctl unsetenv $x; done
echo "== InputUI after runningboardd restart: $(iu)"
p=$(S launchctl list | awk '$3 == "com.apple.InputUI" {print $1}'); echo "== InputUI pid $p"
mark "kill"
[ -n "$p" ] && [ "$p" != "-" ] && S kill -9 "$p"
sleep 10
echo "== InputUI after kill: $(iu)"
mark "sb restart"
echo "== kickstart -k SpringBoard: $(S launchctl kickstart -k user/501/com.apple.SpringBoard 2>&1; echo rc $?)"
sleep 25
echo "== InputUI after SpringBoard restart: $(iu)"
mark "end"
echo "== log lines $(wc -l < "$LOG")"
echo "== runningboardd log on InputUI:"
S log show --last 3m --style compact --predicate 'process == "runningboardd" AND eventMessage CONTAINS[c] "InputUI"' 2>/dev/null | grep -v '^Timestamp' | cut -c1-400 | head -100
python3 - "$LOG" "$HERE" <<'PYEOF'
import re, sys
log, here = sys.argv[1], sys.argv[2]
sys.path.insert(0, here)
import xpcwire
ls = open(log, errors="replace").read().splitlines()
def body(l):
    m = re.search(r"bytes \d+: (.*)", l)
    if not m: return None
    try: return xpcwire.decode(bytes.fromhex(m.group(1).replace(" ", "")))
    except Exception as e: return "(not decoded: %s)" % e
def reply(i, l):
    m = re.search(r" local (0x[0-9a-f]+) ", l)
    for k in ls[i + 1:i + 3000]:
        if m and k.startswith("msglog: recv") and " id 536870912 " in k and (" local %s " % m.group(1)) in k: return k
    return None
def t(l):
    m = re.search(r" t (\d+)", l); return int(m.group(1)) if m else None
# 1 s after each copyJobWithLabel (0x3ed): every message runningboardd sends or receives, any id (what starts the job)
for i, l in enumerate(ls):
    m = re.match(r"^msglog: send\S* id (-?\d+) ", l)
    if not m or (int(m.group(1)) & 0xffffff) != 0x3ed: continue
    q = body(l); t0 = t(l)
    print("== AFTER-3ED %s t %s" % (q, t0))
    for k in ls[i + 1:i + 4000]:
        tk = t(k)
        if tk is not None and t0 is not None and tk - t0 > 1000000000: break
        if not k.startswith("msglog: send") and not k.startswith("msglog: recv"): continue
        hd = k[:k.find(" bytes")] if " bytes" in k else k[:200]
        print("==   %+.1f ms %s %s" % (((tk or t0) - t0) / 1e6, hd[:220], str(body(k))[:1500]))
on = False
for i, l in enumerate(ls):
    if l.startswith("msglog: MARK"):
        print("== " + l); on = on or " rb restart " in l
        continue
    if not on: continue
    m = re.match(r"^msglog: send\S* id (-?\d+) ", l)
    if not m or (int(m.group(1)) & 0xff000000) != 0x40000000: continue
    rid = int(m.group(1)) & 0xffffff
    q = body(l)
    r = reply(i, l); rv = body(r) if r else "NOREPLY"
    if rid in (0x2c8, 0x3f0, 0x3f4, 0x3f5, 0x3f1) and "InputUI" not in str(q) + str(rv): continue  # look-ups of other processes
    print("== ROUTINE 0x%x request %s" % (rid, q))
    print("==   reply %s" % (str(rv)[:3000],))
    if rid not in (0x2c8, 0x3f0, 0x3f4, 0x3f5, 0x3f1) and r: print("== RAW %x %s" % (rid, r[:20000]))
PYEOF
echo "===== IU830 END ====="
