#!/bin/bash
# 14.INIX-830 for R3 (14.INIX-809): what runningboardd holds about osservice<com.apple.CoreSimulator.bridge> when SpringBoard asks it to launch
# that identity with requiredExistingProcess = the running bridge, on an app open (simctl launch), on the Mac only. The Mach message logger
# fixtures/msglog830.c (plain: no peek, no dispatch hook, as in 43610575975) goes into the simulator's runningboardd for one restart; then the
# bridge is restarted (kickstart -k: runningboardd sees it start, as at boot) and an app is opened. Recorded, decoded with xpcwire.py:
#   - runningboardd's 0x2c8 {pid} for the bridge's pid and launchd_sim's reply (field by field), and every job routine about the bridge
#     (by pid, label or job handle) with its reply;
#   - every message runningboardd receives that names com.apple.CoreSimulator.bridge or the bridge's pid (the job-state and monitor messages
#     of launchd_sim among them), from the bridge's restart to 20 s after the open;
#   - runningboardd's requests to launchd in the second around each "Executing launch request" / "Resolved pid" / "Now tracking" line of
#     its log that names the bridge (log times put on the logger's clock with a mark taken on both).
# Capture only; nothing ships. Dispatch: gh workflow run xctest-oracle.yml -f ref=BRANCH -f runner=xcode27 -f script=scripts/darwinuser/osservice830_open.sh
# Output between "===== OP830 BEGIN =====" and "===== OP830 END =====" (docs/research/artifacts/inix-830/mac-oracle-op-RUN.txt).
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
W=${RUNNER_TEMP:-/tmp}/op830; rm -rf "$W"; mkdir -p "$W"
xcrun -sdk iphonesimulator clang -target arm64-apple-ios17.0-simulator -dynamiclib -o "$W/msglog830.dylib" "$HERE/fixtures/msglog830.c" || exit 1
codesign -f -s - "$W/msglog830.dylib" >/dev/null 2>&1
rt=$(xcrun simctl list runtimes -j | python3 -c 'import json,sys; r=[x for x in json.load(sys.stdin)["runtimes"] if x["platform"]=="iOS" and x["isAvailable"]]; print(r[-1]["identifier"])')
udid=$(xcrun simctl create op830 "iPhone 17 Pro" "$rt" 2>/dev/null || xcrun simctl create op830 com.apple.CoreSimulator.SimDeviceType.iPhone-16 "$rt")
xcrun simctl boot "$udid"; timeout 600 xcrun simctl bootstatus "$udid" -b >/dev/null 2>&1
trap 'xcrun simctl shutdown "$udid" >/dev/null 2>&1; xcrun simctl delete "$udid" >/dev/null 2>&1' EXIT
sleep 10
S() { xcrun simctl spawn "$udid" "$@"; }
LOG=$W/rb-msglog.txt; : > "$LOG"
now() { python3 -c 'import time; print(time.clock_gettime_ns(time.CLOCK_UPTIME_RAW))'; }
# a mark on both clocks: the logger's (CLOCK_UPTIME_RAW ns) and the wall clock that `log show` prints
mark() { echo "msglog: MARK $1 at $(now) ns wall $(python3 -c 'import time; print("%.6f" % time.time())')" >> "$LOG"; }
echo "===== OP830 BEGIN ====="
echo "== runtime $rt"; sw_vers -productVersion | sed 's/^/macos /'
BL=$(S launchctl list | awk '$3 ~ /CoreSimulator\.bridge/ {print $3; exit}'); BL=${BL:-com.apple.CoreSimulator.bridge}
for x in MSGLOG_NOPEEK MSGLOG_NODMSG; do S launchctl setenv $x 1; done
S launchctl setenv MSGLOG_PROCS runningboardd; S launchctl setenv MSGLOG_PATH "$LOG"; S launchctl setenv MSGLOG_CAP 65536
S launchctl setenv DYLD_INSERT_LIBRARIES "$W/msglog830.dylib"
mark "rb restart"
echo "== kickstart -k runningboardd: $(S launchctl kickstart -k user/501/com.apple.runningboardd 2>&1; echo rc $?)"
sleep 8
S launchctl unsetenv DYLD_INSERT_LIBRARIES; for x in MSGLOG_PATH MSGLOG_CAP MSGLOG_PROCS MSGLOG_NOPEEK MSGLOG_NODMSG; do S launchctl unsetenv $x; done
echo "== runningboardd pid $(S launchctl list | awk '$3 == "com.apple.runningboardd" {print $1}'), log lines $(wc -l < "$LOG")"
mark "bridge restart"
echo "== kickstart -k $BL: $(S launchctl kickstart -k "user/501/$BL" 2>&1; echo rc $?)"
sleep 15
bp=$(S launchctl list | awk -v l="$BL" '$3 == l {print $1}')
echo "== bridge pid $bp"; S launchctl print "user/501/$BL" 2>&1 | grep -E "^\s*(state|pid|runs|spawn type) =" | tr -d '\t'
mark "open"
echo "== open (simctl launch com.apple.Preferences): $(xcrun simctl launch "$udid" com.apple.Preferences 2>&1)"
sleep 20
mark "end"
echo "== log lines $(wc -l < "$LOG")"
S log show --last 3m --style compact --predicate 'process == "runningboardd" AND eventMessage CONTAINS[c] "CoreSimulator.bridge"' 2>/dev/null \
  | grep -v '^Timestamp' | cut -c1-600 > "$W/rblog.txt"
echo "== runningboardd log on the bridge: $(wc -l < "$W/rblog.txt") lines"; cat "$W/rblog.txt"
python3 - "$LOG" "$HERE" "$bp" "$BL" "$W/rblog.txt" <<'EOF'
import re, sys, datetime
log, here, bp, bl, rblog = sys.argv[1], sys.argv[2], int(sys.argv[3] or 0), sys.argv[4], sys.argv[5]
sys.path.insert(0, here)
import xpcwire
ls = open(log, errors="replace").read().splitlines()
marks = {}
for l in ls:
    m = re.match(r"^msglog: MARK (.+?) at (\d+) ns wall ([\d.]+)", l)
    if m: marks[m.group(1)] = (int(m.group(2)), float(m.group(3))); print("== " + l)
def body(l):
    m = re.search(r"bytes \d+: (.*)", l)
    if not m: return None
    try: return xpcwire.decode(bytes.fromhex(m.group(1).replace(" ", "")))
    except Exception as e: return "(not decoded: %s)" % e
def t(l):
    m = re.search(r" t (\d+)", l); return int(m.group(1)) if m else None
def names(v, pids):
    if isinstance(v, str): return bl in v
    if isinstance(v, dict): return any(names(k, pids) or names(x, pids) for k, x in v.items())
    if isinstance(v, tuple) and len(v) == 2 and v[0] == "u64": return v[1] in pids
    if isinstance(v, (list, tuple)): return any(names(x, pids) for x in v)
    return isinstance(v, int) and not isinstance(v, bool) and v in pids
def reply(i, l):
    m = re.search(r" local (0x[0-9a-f]+) ", l)
    for k in ls[i + 1:i + 3000]:
        if m and k.startswith("msglog: recv") and " id 536870912 " in k and (" local %s " % m.group(1)) in k: return k
    return None
t0 = marks.get("bridge restart", (0,))[0]; t1 = marks.get("end", (1 << 63,))[0]
pids = {bp} if bp else set()
# the bridge's job handle: the reply to 0x3f0 {pid: bridge}; later requests that carry it are about the bridge
handles = set()
for i, l in enumerate(ls):
    if l.startswith("msglog: send") and " id 1073742832 " in l:
        q = body(l)
        if isinstance(q, dict) and q.get("pid") in pids:
            r = reply(i, l); rv = body(r) if r else None
            if isinstance(rv, dict) and "job-handle" in rv: handles.add(rv["job-handle"][1])
print("== bridge pid %s, job handles %s" % (bp, sorted(handles)))
print("== job routines about the bridge (request, then launchd_sim's reply), any time:")
for i, l in enumerate(ls):
    m = re.match(r"^msglog: send\S* id (-?\d+) ", l)
    if not m or (int(m.group(1)) & 0xff000000) != 0x40000000: continue
    q = body(l)
    about = names(q, pids) or (isinstance(q, dict) and isinstance(q.get("job-handle"), tuple) and q["job-handle"][1] in handles)
    if not about: continue
    r = reply(i, l)
    print("== ROUTINE 0x%x t %s" % (int(m.group(1)) & 0xffffff, t(l)))
    print("==   request %s" % (q,))
    print("==   reply   %s" % (body(r) if r else "NOREPLY",))
    if (int(m.group(1)) & 0xffffff) == 0x2c8 and r: print("== RAW2C8 " + r[:70000])
print("== messages runningboardd received that name the bridge or its pid (bridge restart .. end):")
n = 0
for i, l in enumerate(ls):
    if not l.startswith("msglog: recv"): continue
    tt = t(l)
    if tt is None or not (t0 <= tt <= t1): continue
    v = body(l)
    if v is None or not names(v, pids): continue
    n += 1
    print("== RECV %s" % l[:l.find(" bytes")] if " bytes" in l else "== RECV " + l[:200])
    print("==   %s" % (v,))
    for d in ls[i + 1:i + 6]:
        if d.startswith("msglog:   desc"): print("==   " + d)
        else: break
print("== %d received" % n)
# the log lines on the logger's clock (wall to uptime by the "open" mark), and runningboardd's requests in the second around each
if "open" in marks:
    up, wall = marks["open"]
    for k in open(rblog, errors="replace"):
        mm = re.match(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d+)", k)
        if not mm or not re.search(r"Executing launch request|Resolved pid|Now tracking|requiredExistingProcess|reported to RB", k): continue
        w = datetime.datetime.strptime(mm.group(1)[:26], "%Y-%m-%d %H:%M:%S.%f").timestamp()
        u = up + int((w - wall) * 1e9)
        print("== AROUND %s" % k.strip()[:300])
        for i, l in enumerate(ls):
            tt = t(l)
            if tt is None or abs(tt - u) > 1_000_000_000 or not l.startswith("msglog: send"): continue
            mid = re.match(r"^msglog: send\S* id (-?\d+) ", l)
            if not mid or (int(mid.group(1)) & 0xff000000) != 0x40000000: continue
            r = reply(i, l)
            print("==   %+8.1f ms 0x%x %s -> %s" % ((tt - u) / 1e6, int(mid.group(1)) & 0xffffff, body(l), body(r) if r else "NOREPLY"))
EOF
echo "===== OP830 END ====="
