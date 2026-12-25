#!/bin/bash
# 14.INIX-830: launchd's answers to runningboardd's own requests (it holds com.apple.private.xpc.launchd.job-manager), on the Mac only.
# An unentitled probe gets {error: 144} for any loaded job (osservice830.sh), so this records them in runningboardd itself: the Mach message
# logger fixtures/msglog830.c is inserted into the simulator's runningboardd of a throwaway device for one restart (launchctl setenv
# DYLD_INSERT_LIBRARIES, kickstart -k, unsetenv), then probe daemons are loaded and exit, and an app is launched, so runningboardd asks launchd
# about them (0x2cf by label, 0x2c8 by pid). Capture technique only: nothing of it ships; Linux runs Apple's runningboardd unchanged.
# Dispatch: gh workflow run xctest-oracle.yml -f ref=BRANCH -f runner=xcode27 -f script=scripts/darwinuser/osservice830_rb.sh
# Output between "===== RB830 BEGIN =====" and "===== RB830 END =====" (docs/research/artifacts/inix-830/mac-oracle-rb-RUN.txt).
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
W=${RUNNER_TEMP:-/tmp}/rb830; rm -rf "$W"; mkdir -p "$W"
SDK=$(xcrun -sdk iphonesimulator --show-sdk-path)
xcrun -sdk iphonesimulator clang -target arm64-apple-ios17.0-simulator -dynamiclib -o "$W/msglog830.dylib" "$HERE/fixtures/msglog830.c" || exit 1
xcrun -sdk iphonesimulator clang -target arm64-apple-ios17.0-simulator -fobjc-arc -framework Foundation -o "$W/osprobe" "$HERE/fixtures/osprobe.m" || exit 1
codesign -f -s - "$W/msglog830.dylib" "$W/osprobe" >/dev/null 2>&1
rt=$(xcrun simctl list runtimes -j | python3 -c 'import json,sys; r=[x for x in json.load(sys.stdin)["runtimes"] if x["platform"]=="iOS" and x["isAvailable"]]; print(r[-1]["identifier"])')
udid=$(xcrun simctl create rb830 "iPhone 17 Pro" "$rt" 2>/dev/null || xcrun simctl create rb830 com.apple.CoreSimulator.SimDeviceType.iPhone-16 "$rt")
# the simulator's launchd_sim with the logger too (simctl boot passes SIMCTL_CHILD_* into launchd_sim's environment): what it sends on a job's
# monitor port. MSGLOG_PROCS limits logging to launchd_sim; a job that inherits the insert only passes through. Without it if the boot fails.
LDLOG=$W/ld-msglog.txt; : > "$LDLOG"
# not used: inserted at boot it breaks spawning in the device (43605684078: launchctl killed, rc 137; 43608697346 with the inert logger: rc 127)
if [ -n "${RB830_LDSIM:-}" ]; then
SIMCTL_CHILD_DYLD_INSERT_LIBRARIES="$W/msglog830.dylib" SIMCTL_CHILD_MSGLOG_PATH="$LDLOG" SIMCTL_CHILD_MSGLOG_PROCS=launchd_sim SIMCTL_CHILD_MSGLOG_CAP=4096 \
  xcrun simctl boot "$udid"; brc=$?
else xcrun simctl boot "$udid"; brc=$?; fi
if ! timeout 600 xcrun simctl bootstatus "$udid" -b >/dev/null 2>&1; then
  echo "== launchd_sim logger: boot failed with it (rc $brc); booting without"; xcrun simctl shutdown "$udid" >/dev/null 2>&1; xcrun simctl boot "$udid"; xcrun simctl bootstatus "$udid" -b >/dev/null
fi
trap 'xcrun simctl shutdown "$udid" >/dev/null 2>&1; xcrun simctl delete "$udid" >/dev/null 2>&1' EXIT
sleep 10
S() { xcrun simctl spawn "$udid" "$@"; }
# the device must still work with launchd_sim's logger (run 43605684078: every launchctl call was killed, rc 137); else boot without it
lrc=0; timeout 60 xcrun simctl spawn "$udid" launchctl list >/dev/null 2>&1 || lrc=$?
if [ "$lrc" != 0 ]; then
  echo "== launchd_sim logger: launchctl list rc $lrc with it; $(wc -l < "$LDLOG") log lines; booting without it" > "$W/ldnote.txt"
  xcrun simctl shutdown "$udid" >/dev/null 2>&1; xcrun simctl boot "$udid"; xcrun simctl bootstatus "$udid" -b >/dev/null; sleep 10
else echo "== launchd_sim logger: in use, launchctl list rc 0" > "$W/ldnote.txt"; fi
LOG=$W/rb-msglog.txt; : > "$LOG"
echo "===== RB830 BEGIN ====="
echo "== runtime $rt"; sw_vers -productVersion | sed 's/^/macos /'
cat "$W/ldnote.txt"
pid0=$(S launchctl list | awk '$3 == "com.apple.runningboardd" {print $1}')
echo "== runningboardd before: pid $pid0"
# which of the logger's additions runningboardd survives (run 43608697346: with both it restarted 6 times in 8 s): one kickstart per variant,
# its runs before and after; the capture below uses the last variant that did not restart it (or neither addition)
rbruns() { S launchctl print user/501/com.apple.runningboardd 2>/dev/null | sed -n 's/^\truns = //p'; }
S launchctl setenv MSGLOG_PROCS runningboardd; S launchctl setenv MSGLOG_PATH "$W/variant.txt"
use="MSGLOG_NOPEEK MSGLOG_NODMSG"
for v in "MSGLOG_NOPEEK" "MSGLOG_NODMSG" ""; do
  for x in MSGLOG_NOPEEK MSGLOG_NODMSG; do S launchctl unsetenv $x; done
  for x in $v; do S launchctl setenv $x 1; done
  S launchctl setenv DYLD_INSERT_LIBRARIES "$W/msglog830.dylib"
  r0=$(rbruns); S launchctl kickstart -k user/501/com.apple.runningboardd >/dev/null 2>&1; sleep 8; S launchctl unsetenv DYLD_INSERT_LIBRARIES
  r1=$(rbruns); echo "== variant off=[${v:-none}]: runningboardd runs $r0 -> $r1 ($(( r1 - r0 - 1 )) extra restarts)"
  [ $(( r1 - r0 - 1 )) -le 0 ] && use=$v
done
for x in MSGLOG_NOPEEK MSGLOG_NODMSG; do S launchctl unsetenv $x; done
for x in $use; do S launchctl setenv $x 1; done
echo "== capture with off=[${use:-none}]"
echo "== setenv: $(S launchctl setenv MSGLOG_PROCS runningboardd 2>&1; echo rc $?) $(S launchctl setenv MSGLOG_PATH "$LOG" 2>&1; echo rc $?) $(S launchctl setenv MSGLOG_CAP 65536 2>&1; echo rc $?) $(S launchctl setenv DYLD_INSERT_LIBRARIES "$W/msglog830.dylib" 2>&1; echo rc $?)"
echo "== kickstart -k: $(S launchctl kickstart -k user/501/com.apple.runningboardd 2>&1; echo rc $?)"
sleep 8
echo "== unsetenv: $(S launchctl unsetenv DYLD_INSERT_LIBRARIES 2>&1; echo rc $?) $(S launchctl unsetenv MSGLOG_PATH; S launchctl unsetenv MSGLOG_CAP; echo done)"
pid1=$(S launchctl list | awk '$3 == "com.apple.runningboardd" {print $1}')
echo "== runningboardd after: pid $pid1"
S launchctl print user/501/com.apple.runningboardd 2>&1 | grep -E "^\s*(state|pid|runs|last exit code|last terminating signal|spawn type) =" | tr -d '\t'
echo "== log lines after restart: $(wc -l < "$LOG")"; head -3 "$LOG" | cut -c1-200
# runningboardd's work: probe daemons that start and exit (it looks them up by label), and an app launch
for v in mach many; do
  L=dev.inix.osprobe830.$v; P=$W/$L.plist
  python3 - "$P" "$L" "$W/osprobe" "$v" <<'EOF'
import plistlib, sys
p, l, prog, v = sys.argv[1:]
ms = {l: True}
if v == "many": ms.update({"%s.endpoint-with-a-name-as-long-as-springboards-%02d" % (l, i): True for i in range(1, 49)})
plistlib.dump({"Label": l, "ProgramArguments": [prog, "-o", p + ".out", "self=" + l], "RunAtLoad": True, "RootedSimulatorPath": True, "MachServices": ms}, open(p, "wb"))
EOF
  echo "== daemon $L: bootstrap rc $(S launchctl bootstrap user/501 "$P" >/dev/null 2>&1; echo $?)"
  for _ in $(seq 40); do grep -q '^osp: done' "$P.out" 2>/dev/null && break; sleep 1; done; sleep 5
  echo "probe: $(grep -c . "$P.out" 2>/dev/null) lines, $(grep -m1 'identity' "$P.out" 2>/dev/null)"
  S launchctl print "user/501/$L" 2>&1 | grep -E "^\s*(state|runs|last exit code) =" | tr -d '\t'
  echo "msglog: MARK $L exited ($(S launchctl print "user/501/$L" 2>&1 | sed -n 's/^\tstate = //p'))" >> "$LOG"
  sleep 20  # runningboardd's follow-up of the exited job (0x2cf by label, 0x3e9/0x3ee by handle)
done
A=$W/RBSProbe.app; mkdir -p "$A"
xcrun -sdk iphonesimulator clang -target arm64-apple-ios17.0-simulator -fobjc-arc -framework Foundation -o "$A/RBSProbe" "$HERE/fixtures/rbsprobe.m" && \
python3 - "$A/Info.plist" <<'EOF'
import plistlib, sys
plistlib.dump({"CFBundleExecutable": "RBSProbe", "CFBundleIdentifier": "uk.co.dynacom.inix.rbsprobe", "CFBundleName": "RBSProbe", "CFBundlePackageType": "APPL",
               "CFBundleShortVersionString": "1.0", "CFBundleVersion": "1", "CFBundleSupportedPlatforms": ["iPhoneSimulator"], "MinimumOSVersion": "17.0"},
              open(sys.argv[1], "wb"))
EOF
codesign -f -s - "$A" >/dev/null 2>&1
xcrun simctl install "$udid" "$A"
# the app's exit with code 0 (RBSProbe exits by itself after its wait): what launchd sends on its monitor port then
echo "msglog: MARK exit0 launch at $(python3 -c 'import time; print(time.clock_gettime_ns(time.CLOCK_UPTIME_RAW))') ns" >> "$LOG"
echo "== app launch (exits 0 after 3 s): $(xcrun simctl launch "$udid" uk.co.dynacom.inix.rbsprobe 3 2>&1)"
sleep 15
echo "msglog: MARK exit0 end at $(python3 -c 'import time; print(time.clock_gettime_ns(time.CLOCK_UPTIME_RAW))') ns" >> "$LOG"
echo "== app launch: $(xcrun simctl launch "$udid" uk.co.dynacom.inix.rbsprobe 120 2>&1)"
# the launched app's exit, as runningboardd learns it: kill it (SIGKILL) and mark the time on the logger's clock (CLOCK_UPTIME_RAW, ns)
sleep 8
ap=$(S launchctl list | awk '$3 ~ /rbsprobe/ && $1 ~ /^[0-9]+$/ {print $1; exit}')
echo "== app pid ${ap:-none}"
if [ -n "$ap" ]; then
  echo "msglog: MARK kill -9 app pid $ap at $(python3 -c 'import time; print(time.clock_gettime_ns(time.CLOCK_UPTIME_RAW))') ns" >> "$LOG"
  kill -9 "$ap"; echo "== kill rc $?"; sleep 10
  echo "msglog: MARK 10 s after the kill at $(python3 -c 'import time; print(time.clock_gettime_ns(time.CLOCK_UPTIME_RAW))') ns" >> "$LOG"
fi
sleep 15
pid2=$(S launchctl list | awk '$3 == "com.apple.runningboardd" {print $1}')
echo "== runningboardd at the end: pid $pid2 (after restart $pid1)"
echo "== log lines: $(wc -l < "$LOG")"
# the requests to launchd: xpc_pipe routines, Mach id 0x40000000 | routine (0x2c8, 0x2cf, 0x3e8, 0x3eb, 0x3ec, 0x3ed, 0x3f0, 0x3f1), and the
# message received after each; first a count of every 0x40xxxxxx id sent
python3 - "$LOG" <<'EOF'
import re, sys
ids = {0x2c8, 0x2cf, 0x3e8, 0x3eb, 0x3ec, 0x3ed, 0x3f0, 0x3f1}
import collections
c = collections.Counter()
for l in open(sys.argv[1], errors="replace"):
    m = re.match(r"^msglog: send\S* id (-?\d+)", l)
    if m and (int(m.group(1)) & 0xff000000) == 0x40000000: c[int(m.group(1)) & 0xffffff] += 1
print("== launchd routines sent: " + " ".join("0x%x:%d" % (k, v) for k, v in sorted(c.items())))
ls = open(sys.argv[1], errors="replace").read().splitlines()
# every launchd routine but the look-ups and check-ins (0x324, 0x325, 0xce, 0xcf) and 0; up to 8 of each. The reply is the next message
# received with id 0x20000000 on the request's reply port (libxpc first receives with a small buffer: MACH_RCV_TOO_LARGE, then again).
skip = {0x0, 0x324, 0x325, 0xce, 0xcf}
n = 0; per = collections.Counter()
for i, l in enumerate(ls):
    m = re.match(r"^msglog: send\S* id (-?\d+) .*?local (0x[0-9a-f]+)", l)
    if not m or (int(m.group(1)) & 0xff000000) != 0x40000000: continue
    rid = int(m.group(1)) & 0xffffff
    if rid in skip or (per[rid] >= 8 and rid != 0x2cf): continue  # every look-up by label: the exited probe daemons' among them
    per[rid] += 1; n += 1
    print("== REQ " + l[:20000] + (" " + ls[i + 1][:20000] if "(vector)" in l and i + 1 < len(ls) else ""))
    for k in ls[i + 1:i + 3000]:
        if k.startswith("msglog: recv") and " id 536870912 " in k and (" local %s " % m.group(2)) in k:
            print("== REPLY " + k[:70000]); break
    else:
        print("== NOREPLY")
print("== requests to launchd logged: %d" % n)
for l in ls:
    if l.startswith("msglog: MARK"): print("== " + l)
# 0x3e9 replies with their monitor port (descriptor names), then every notification request, dead name and mark in time order
for i, l in enumerate(ls):
    if l.startswith(("msglog: DEADNAME", "msglog: GONE", "msglog: MARK", "msglog: KQPROC", "msglog: RECVRIGHT")) or (l.startswith("msglog: NOTIFYREQ") and " id 72 " in l): print("== T " + l)
EOF
python3 - "$LOG" <<'EOF'
import re, sys
ls = open(sys.argv[1], errors="replace").read().splitlines()
for i, l in enumerate(ls):
    m = re.match(r"^msglog: send\S* id (-?\d+) .*?local (0x[0-9a-f]+)", l)
    if not m or (int(m.group(1)) & 0xffffff) != 0x3e9: continue
    for j in range(i + 1, min(i + 3000, len(ls))):
        k = ls[j]
        if k.startswith("msglog: recv") and " id 536870912 " in k and (" local %s " % m.group(2)) in k:
            ports = [d for d in ls[j + 1:j + 6] if d.startswith("msglog:   desc")]
            print("== MONITOR 0x3e9 reply ports: " + "; ".join(p.strip() for p in ports)); break
EOF
# the monitor port of 0x3e9's reply: what runningboardd does with it (mach_port_request_notification, MIG 3213, on its task port) and what
# arrives on it later (Mach notifications 64-72: dead name 72, port deleted 65, send-once 70, no senders 70/69; or launchd's own messages)
python3 - "$LOG" <<'EOF'
import re, sys
ls = open(sys.argv[1], errors="replace").read().splitlines()
n = {"req-notify": 0, "notify": 0}
for i, l in enumerate(ls):
    m = re.match(r"^msglog: (send2?|recv) id (\d+) ", l)
    if not m: continue
    mid = int(m.group(2))
    if m.group(1).startswith("send") and mid == 3213:
        n["req-notify"] += 1
        if n["req-notify"] <= 12: print("== NOTIFYREQ " + l[:400]); [print("== NOTIFYREQ " + k) for k in ls[i + 1:i + 4] if k.startswith("msglog:   desc")]
    elif m.group(1) == "recv" and 64 <= mid <= 72:
        n["notify"] += 1
        if n["notify"] <= 40: print("== NOTIFY " + l[:300])
print("== monitor: mach_port_request_notification sent %d, notifications received %d" % (n["req-notify"], n["notify"]))
EOF
# around the kill: what launchd_sim sent (every message, header and body), and what runningboardd peeked and handled (dmsg), -50 ms to +300 ms
echo "== launchd_sim logger: $(wc -l < "$LDLOG") lines, $(grep -c '^msglog: send' "$LDLOG") sends"
python3 - "$LDLOG" "$LOG" <<'EOF'
import re, sys
ld = open(sys.argv[1], errors="replace").read().splitlines(); rb = open(sys.argv[2], errors="replace").read().splitlines()
k = None
for l in rb:
    m = re.match(r"^msglog: MARK kill -9 app pid \d+ at (\d+) ns", l)
    if m: k = int(m.group(1))
if k is None: print("== no kill mark"); sys.exit()
def window(ls, tag, kinds):
    n = 0
    for i, l in enumerate(ls):
        m = re.search(r" t (\d+)(?: bytes|$)", l) or re.search(r" at (\d+) ns", l)
        if not m or not l.startswith(kinds): continue
        dt = (int(m.group(1)) - k) / 1e6
        if -50 <= dt <= 300:
            n += 1
            if n <= 60:
                print("== %s %+8.2f ms %s" % (tag, dt, l[:9000]))
                for d in ls[i + 1:i + 6]:
                    if d.startswith("msglog:   desc"): print("== %s            %s" % (tag, d))
                    else: break
    print("== %s: %d in the window" % (tag, n))
window(ld, "LD", ("msglog: send", "msglog: recv"))
window(rb, "RB", ("msglog: dmsg", "msglog: PEEK", "msglog: RECVRIGHT", "msglog: recv"))
# the exit with code 0: the messages runningboardd receives on a receive right it was handed (RECVRIGHT) between the launch and 15 s later
e0 = e1 = None
for l in rb:
    m = re.match(r"^msglog: MARK exit0 (launch|end) at (\d+) ns", l)
    if m and m.group(1) == "launch": e0 = int(m.group(2))
    if m and m.group(1) == "end": e1 = int(m.group(2))
if e0 and e1:
    rr = set(re.findall(r"^msglog: RECVRIGHT (0x[0-9a-f]+)", "\n".join(rb), re.M))
    n = 0
    for l in rb:
        m = re.search(r" t (\d+)(?: bytes|$)", l) or re.search(r" at (\d+) ns", l)
        if not m or not (e0 <= int(m.group(1)) <= e1): continue
        lp = re.search(r" local (0x[0-9a-f]+) ", l)
        if l.startswith("msglog: RECVRIGHT") or (l.startswith("msglog: recv id 536870912") and lp and lp.group(1) in rr):
            n += 1
            print("== EXIT0 %+9.2f ms %s" % ((int(m.group(1)) - e0) / 1e6, l[:9000]))
    print("== EXIT0: %d" % n)
else: print("== no exit0 marks")
EOF
echo "===== RB830 END ====="
