#!/bin/bash
# 14.INIX-830 for R3 (14.INIX-809): runningboardd's own debug log (subsystem com.apple.runningboard, level debug) from just before the
# bridge (com.apple.CoreSimulator.bridge) starts to the app open that makes SpringBoard ask for osservice<com.apple.CoreSimulator.bridge>,
# on the Mac only: when runningboardd first makes a process or job entry for that identity, from which message, and the identity values
# it logs ("Full encoding handle ... with data ..."). No logger inserted: log stream only.
# Dispatch: gh workflow run xctest-oracle.yml -f ref=BRANCH -f runner=xcode27 -f script=scripts/darwinuser/osservice830_dbg.sh
# Output between "===== DB830 BEGIN =====" and "===== DB830 END =====" (docs/research/artifacts/inix-830/mac-oracle-db-RUN.txt).
set -uo pipefail
W=${RUNNER_TEMP:-/tmp}/db830; rm -rf "$W"; mkdir -p "$W"
rt=$(xcrun simctl list runtimes -j | python3 -c 'import json,sys; r=[x for x in json.load(sys.stdin)["runtimes"] if x["platform"]=="iOS" and x["isAvailable"]]; print(r[-1]["identifier"])')
udid=$(xcrun simctl create db830 "iPhone 17 Pro" "$rt" 2>/dev/null || xcrun simctl create db830 com.apple.CoreSimulator.SimDeviceType.iPhone-16 "$rt")
xcrun simctl boot "$udid"; timeout 600 xcrun simctl bootstatus "$udid" -b >/dev/null 2>&1
trap 'kill "$lp" 2>/dev/null; xcrun simctl shutdown "$udid" >/dev/null 2>&1; xcrun simctl delete "$udid" >/dev/null 2>&1' EXIT
sleep 10
S() { xcrun simctl spawn "$udid" "$@"; }
echo "===== DB830 BEGIN ====="
echo "== runtime $rt"; sw_vers -productVersion | sed 's/^/macos /'
BL=$(S launchctl list | awk '$3 ~ /CoreSimulator\.bridge/ {print $3; exit}'); BL=${BL:-com.apple.CoreSimulator.bridge}
# debug level for runningboard in the device, then a stream of runningboardd's messages
S log config --subsystem com.apple.runningboard --mode "level:debug" 2>&1 | sed 's/^/== log config: /'
S log stream --level debug --style compact --predicate 'process == "runningboardd"' > "$W/stream.txt" 2>&1 & lp=$!
sleep 5
echo "== $(date +%H:%M:%S.%N | cut -c1-12) kickstart -k $BL: $(S launchctl kickstart -k "user/501/$BL" 2>&1; echo rc $?)"
sleep 15
bp=$(S launchctl list | awk -v l="$BL" '$3 == l {print $1}'); echo "== bridge pid $bp"
echo "== $(date +%H:%M:%S.%N | cut -c1-12) open: $(xcrun simctl launch "$udid" com.apple.Preferences 2>&1)"
sleep 15
kill "$lp" 2>/dev/null; wait "$lp" 2>/dev/null
echo "== stream lines $(wc -l < "$W/stream.txt")"
# every line naming the bridge (label or new pid), with the 3 lines before each first mention of the new pid
python3 - "$W/stream.txt" "$bp" "$BL" <<'EOF'
import sys
ls = open(sys.argv[1], errors="replace").read().splitlines(); bp, bl = sys.argv[2], sys.argv[3]
keys = [bl] + ([":%s]" % bp, "pid %s" % bp, " %s " % bp] if bp else [])
first = None
for i, l in enumerate(ls):
    if any(k in l for k in keys):
        if first is None:
            first = i
            for p in ls[max(0, i - 3):i]: print("== BEFORE " + p[:700])
        print("== " + l[:700])
print("== %s lines name the bridge" % sum(1 for l in ls if any(k in l for k in keys)))
EOF
S log config --subsystem com.apple.runningboard --reset 2>&1 | sed 's/^/== log config reset: /'
echo "===== DB830 END ====="
