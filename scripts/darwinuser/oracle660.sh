#!/bin/bash
# 10.INIX-660: black-box capture of how CoreSimulator starts launchd_sim for a booted iOS 27 simulator, so that dxrun and machbroker
# can give launchd_sim the same start: the host launchd job that runs it (program, arguments, Mach services, environment), the process
# tree and environment of launchd_sim and its trampoline, their Mach port spaces and special ports (lsmp), the launchd_bootstrap.plist
# CoreSimulator writes, and launchd_sim's own log. Nothing is disassembled; only Apple's command-line tools are run.
# Workflow xctest-oracle.yml (runner xcode27), script scripts/darwinuser/oracle660.sh. Output is between "=== INIX-660" markers in the log.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }
S() { sudo -n "$@" 2>&1; }
echo "=== INIX-660 HOST"; sw_vers; xcodebuild -version; id
U=$(to 120 scripts/xctest/sim_create.sh inix-660 iOS); echo "udid $U"
to 180 xcrun simctl boot "$U"; to 300 xcrun simctl bootstatus "$U" -b >/dev/null 2>&1; echo "bootstatus exit $?"
N="com.apple.CoreSimulator.SimDevice.$U"
D="$HOME/Library/Developer/CoreSimulator/Devices/$U"
echo "=== INIX-660 PROCESSES"
ps -axww -o pid,ppid,uid,command | grep -E "launchd_sim|trampoline|CoreSimulatorService|launchd$" | grep -v grep
LS=$(pgrep -f "sbin/launchd_sim " | head -1); [ -n "$LS" ] || LS=$(pgrep launchd_sim | head -1)
echo "launchd_sim pid $LS"
for p in $LS $(ps -o ppid= -p "$LS" 2>/dev/null); do
  echo "--- pid $p"; ps -wwE -o pid,ppid,command -p "$p" | tr ' ' '\n' | grep -E "=|^/" | head -80
done
echo "=== INIX-660 HOST LAUNCHD JOB"
for dom in "gui/$(id -u)" "user/$(id -u)" "system"; do echo "--- $dom/$N"; to 30 launchctl print "$dom/$N" 2>&1 | head -150; done
launchctl list 2>/dev/null | grep -i -E "SimDevice|CoreSimulator" | head
echo "=== INIX-660 BOOTSTRAP PLIST"
find "$D" -maxdepth 4 -name "launchd_bootstrap.plist" 2>/dev/null | while read -r f; do echo "--- $f"; plutil -p "$f"; done
find /private/var/tmp /tmp "$TMPDIR" -maxdepth 2 -name "*$U*" 2>/dev/null | head
echo "=== INIX-660 LAUNCHD LOG"
for f in "/private/var/tmp/$N/launchd.log" $(find "$D/data/var" -maxdepth 3 -name "launchd*.log" 2>/dev/null); do [ -f "$f" ] && { echo "--- $f"; head -80 "$f"; echo ...; tail -40 "$f"; }; done
echo "=== INIX-660 MACH PORTS"
for p in $LS $(ps -o ppid= -p "$LS" 2>/dev/null); do echo "--- lsmp $p"; S to 60 lsmp -p "$p" | head -120; echo "--- procinfo $p"; S to 60 launchctl procinfo "$p" | head -120; done
echo "=== INIX-660 INSIDE"
to 60 xcrun simctl spawn "$U" launchctl print system 2>&1 | head -80
to 60 xcrun simctl spawn "$U" launchctl list 2>&1 | head -40
to 60 xcrun simctl spawn "$U" /usr/bin/env 2>&1 | head -60
echo "=== INIX-660 UNIFIED LOG"
to 120 log show --last 5m --style compact --predicate 'process == "launchd_sim" OR process == "launchd_sim_trampoline" OR (process == "CoreSimulatorService" AND eventMessage CONTAINS[c] "launchd")' 2>&1 | head -150
to 120 xcrun simctl shutdown "$U"; to 120 xcrun simctl delete "$U"
echo "=== INIX-660 END"
