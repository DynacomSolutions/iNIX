#!/bin/bash
# 10.INIX-694 Mac oracle, second run (xctest-oracle.yml, runner=xcode27, script=scripts/darwinuser/oracle694.sh):
#  1. lsd's file-system calls on a new watchOS device's first boot (fs_usage, filesys and pathname classes) up to the store write,
#     to compare call by call with dxrun's trace (DXRUN_TRACE=1) of the same lsd. Under dxrun lsd never writes the first store.
#  2. lsd's own log at info and debug level around "GCing and writing store".
#  3. how CoreSimulator starts the runtime's launchd_sim (arguments, environment, open files), and its job for
#     com.apple.MobileInstallationHelperService, for running launchd_sim under dxrun as a black box.
# Output between "=== INIX-694b" markers. Observation only: no Apple binary is changed.
to() { local s=$1; shift; perl -e 'alarm shift; exec @ARGV' "$s" "$@"; }
step() { local n=$1 s=$2; shift 2; echo "--- $n"; to "$s" "$@" 2>&1; echo "--- $n exit $?"; }
echo "=== INIX-694b watchos lsd fs_usage"
sw_vers; xcrun simctl list runtimes | grep -i watchos
U=$(xcrun simctl create inix-694b com.apple.CoreSimulator.SimDeviceType.Apple-Watch-Series-11-46mm com.apple.CoreSimulator.SimRuntime.watchOS-27-0)
D=~/Library/Developer/CoreSimulator/Devices/$U/data; W=$(mktemp -d); echo "device $U"
step sudo 10 sudo -n true
# fs_usage takes a command name; lsd of the host is excluded below by its path (the device's lsd runs from the runtime)
sudo -n fs_usage -w -f filesys -f pathname lsd > "$W/fs.txt" 2>&1 & FS=$!
sleep 2
T0=$(date +%s)
step boot 600 xcrun simctl bootstatus "$U" -b
step lsd-store-wait 300 sh -c "until ls '$D/var/db/lsd/'*.csstore >/dev/null 2>&1; do sleep 1; done; echo csstore after \$(( \$(date +%s) - $T0 )) s"
sleep 5; sudo -n kill -INT $FS 2>/dev/null; sleep 2; sudo -n kill -9 $FS 2>/dev/null
# fs_usage -w ends each line with "command.thread": the device's lsd threads are those that touch the device or the runtime root
# (the host's lsd touches neither); keep every line of those threads, with the long prefixes shortened
awk -v u="$U" 'NR==FNR { if (index($0, "Devices/" u) || index($0, "RuntimeRoot")) t[$NF]=1; next } ($NF in t)' "$W/fs.txt" "$W/fs.txt" |
  sed "s#/Users/[^ ]*/Devices/$U/data#DATA#g; s#/Volumes/Xcode/Runtimes/watchOS 27.0.simruntime/Contents/Resources/RuntimeRoot#RR#g" > "$W/dev.txt"
step fs-count 60 sh -c "wc -l < '$W/fs.txt'; wc -l < '$W/dev.txt'; awk '{print \$2}' '$W/dev.txt' | sort | uniq -c | sort -rn | head -40"
step fs-lsd-db 120 sh -c "grep -n -E 'DATA/var/db/lsd|DATA/tmp/ls-' '$W/dev.txt' | head -300"
# run 42116990730: after the first tmp/ls-* store is unlinked, lsd unlinks the recovery file com.apple.LaunchServices.error (13.43 s),
# and later writes "...-v2(XXXXXXXX~).csstore" and renames it. Under dxrun neither happens. Every call of those two stretches:
step fs-after-first-store 120 sh -c "a=\$(grep -n 'unlink.*DATA/tmp/ls-' '$W/dev.txt' | head -1 | cut -d: -f1); b=\$(grep -n 'unlink.*LaunchServices.error' '$W/dev.txt' | head -1 | cut -d: -f1); echo window \$a \$b; [ -n \"\$a\" ] && sed -n \"\${a},\${b:-\$((a+1500))}p\" '$W/dev.txt' | head -2500"
step fs-before-rename 120 sh -c "b=\$(grep -n 'rename.*csstore' '$W/dev.txt' | head -1 | cut -d: -f1); a=\$(grep -n 'unlink.*DATA/tmp/ls-' '$W/dev.txt' | awk -F: -v b=\"\$b\" '\$1<b' | tail -1 | cut -d: -f1); echo window \$a \$b; [ -n \"\$b\" ] && sed -n \"\${a:-\$((b-2000))},\$((b+20))p\" '$W/dev.txt' | head -2500"
step fs-lsd-errors 60 sh -c "grep -E '\\[ *[0-9]+\\]' '$W/dev.txt' | awk '{print \$2, \$3, \$4, \$5}' | sort | uniq -c | sort -rn | head -80"
# the system content scan (installd's gatherer inside lsd): under dxrun it logs "Info.plist missing" for MobileSMS.app's
# NanoMessagesOfferWidgetExtension.appex and "Failed to get app extension bundles", then the database is started again
RR="/Volumes/Xcode/Runtimes/watchOS 27.0.simruntime/Contents/Resources/RuntimeRoot"; [ -d "$RR" ] || RR=$(ls -d /Library/Developer/CoreSimulator/Volumes/watchOS*/Library/Developer/CoreSimulator/Profiles/Runtimes/*.simruntime/Contents/Resources/RuntimeRoot 2>/dev/null | head -1)
step rr-bundles 60 sh -c "echo \"$RR\"; ls \"$RR/Applications/MobileSMS.app/PlugIns/NanoMessagesOfferWidgetExtension.appex\" | grep -v lproj; ls \"$RR/Applications/NanoTimer.app\" | grep -v lproj"
step lsd-log-scan 300 sh -c "xcrun simctl spawn '$U' log show --last 15m --info --debug --predicate 'process == \"lsd\" OR process == \"installd\"' --style compact | grep -E 'Failed to get|Info.plist missing|MobileSMS|NanoMessagesOffer|enumerat|sanitize|Gatherer|system content|Seeding|recovery|syncInterrupted' | grep -v TransactionLog | head -120"
step lsd-log-debug-skip 5 true || step lsd-log-debug 300 sh -c "xcrun simctl spawn '$U' log show --last 15m --info --debug --predicate 'process == \"lsd\"' --style compact | grep -v 'Unable to create bundleRef\\|binding map' | head -400"
step lsd-log-gc 300 sh -c "xcrun simctl spawn '$U' log show --last 15m --info --debug --predicate 'process == \"lsd\"' --style compact | grep -n -B30 -A30 'GCing and writing' | grep -v 'Unable to create bundleRef\\|binding map' | head -200"
# launchd_sim: how CoreSimulator starts it and what it holds
L=$(ps -axo pid=,command= | awk '$2=="launchd_sim" {print $1; exit}'); echo "launchd_sim pid $L"
step launchd-sim-args 60 sh -c "ps -o pid,ppid,uid,command -ww -p $L | sed 's#/Users/[^ ]*/Devices#~/Devices#g'"
step launchd-sim-env 60 sh -c "ps eww -o command -p $L | tr ' ' '\\n' | grep '=' | sed 's#/Users/[^ ]*/Devices#~/Devices#g' | head -80"
step launchd-sim-parent 60 sh -c "ps -o pid,command -ww -p \$(ps -o ppid= -p $L) | sed 's#/Users/[^ ]*/Devices#~/Devices#g'"
step launchd-sim-files 60 sh -c "lsof -nP -p $L 2>/dev/null | sed 's#/Users/[^ ]*/Devices#~/Devices#g' | head -80"
step launchd-sim-children 60 sh -c "ps -axo pid,ppid,command -ww | awk -v p=$L '\$2==p' | sed 's#/Users/[^ ]*/Devices#~/Devices#g; s#/Volumes/Xcode/Runtimes/watchOS 27.0.simruntime/Contents/Resources/RuntimeRoot#RR#g' | head -120"
step launchd-sim-log 120 sh -c "ls -la ~/Library/Logs/CoreSimulator/$U/ 2>&1; head -60 ~/Library/Logs/CoreSimulator/$U/launchd_sim.log ~/Library/Logs/CoreSimulator/$U/system.log 2>/dev/null"
step helper-print 120 sh -c "xcrun simctl spawn '$U' launchctl print system/com.apple.MobileInstallationHelperService 2>&1 | grep -v '=>' | head -60"
step helper-procinfo 60 sh -c "xcrun simctl spawn '$U' launchctl procinfo \$(pgrep -f MobileInstallationHelperService.xpc | head -1) 2>&1 | grep -v '=>' | head -60"
step installd-print 120 sh -c "xcrun simctl spawn '$U' launchctl print system/com.apple.mobile.installd 2>&1 | grep -v '=>' | head -60"
step shutdown 300 xcrun simctl shutdown "$U"
step delete 300 xcrun simctl delete "$U"
rm -rf "$W"
echo "=== INIX-694b end"
exit 0
