#!/bin/bash
# 10.INIX-674: Mac oracle for the watchOS and visionOS simulator lane (scripts/darwinuser/wv674.sh on both platforms).
# Workflow xctest-oracle.yml (runner xcode27), script scripts/darwinuser/oracle674.sh. Output is between "=== INIX-674" markers.
# Only Apple's command-line tools are run; nothing is disassembled.
cd "$(dirname "$0")/../.." || exit 1
xcrun simctl list runtimes
# 10.INIX-694: what the watchOS runtime's lsd does on a new device's first boot (Error -50 on MobileCoreTypes.bundle and no csstore under
# dxrun), and how installd reaches com.apple.MobileInstallationHelperService. Output between "=== INIX-694" markers; it runs before the
# 674 lanes, on a device of its own.
to() { local s=$1; shift; perl -e 'alarm shift; exec @ARGV' "$s" "$@"; }
step() { local n=$1 s=$2; shift 2; echo "--- $n"; to "$s" "$@" 2>&1; echo "--- $n exit $?"; }
echo "=== INIX-694 watchos LSD"
U=$(xcrun simctl create inix-694 com.apple.CoreSimulator.SimDeviceType.Apple-Watch-Series-11-46mm com.apple.CoreSimulator.SimRuntime.watchOS-27-0)
D=~/Library/Developer/CoreSimulator/Devices/$U/data; T0=$(date +%s)
step boot 600 xcrun simctl bootstatus "$U" -b
step lsd-store-wait 300 sh -c "until ls '$D/var/db/lsd/'*.csstore >/dev/null 2>&1; do sleep 1; done; echo csstore after \$(( \$(date +%s) - $T0 )) s"
step lsd-store 60 sh -c "ls -la '$D/var/db/lsd'"
step lsd-log 300 sh -c "xcrun simctl spawn '$U' log show --last 15m --predicate 'process == \"lsd\"' --style compact | grep -E 'Error -50|registering|Secured device|_LSDatabaseCreate|_CSStoreCreate|LSStringLocalizer|seed|Seed|save|Save' | head -80"
step lsd-log-all 300 sh -c "xcrun simctl spawn '$U' log show --last 15m --predicate 'process == \"lsd\"' --style compact | head -150"
step installd-log 300 sh -c "xcrun simctl spawn '$U' log show --last 15m --predicate 'process == \"installd\" OR process CONTAINS \"MobileInstallationHelperService\"' --style compact | grep -iE 'helper|proxy|staging|LaunchServices|rebuild' | head -60"
step helper-jobs 120 sh -c "xcrun simctl spawn '$U' launchctl list | grep -iE 'MobileInstallation|installd|lsd|containermanager'"
step helper-print 120 sh -c "xcrun simctl spawn '$U' launchctl print system/com.apple.MobileInstallationHelperService 2>&1 | head -60; xcrun simctl spawn '$U' launchctl print system 2>&1 | grep -iE 'MobileInstallation' | head"
step helper-procs 60 sh -c "ps -axo pid,command | grep -E '[M]obileInstallationHelperService|[l]ibexec/installd|[l]ibexec/lsd' | sed 's#/Users/[^ ]*/Library#~/Library#'"
step lsd-files 60 sh -c "ls -la '$D/Library/MobileInstallation' '$D/var/db/lsd' 2>&1 | head -40"
step shutdown 300 xcrun simctl shutdown "$U"
step delete 300 xcrun simctl delete "$U"
echo "=== INIX-694 end"
for p in watchos xros; do bash scripts/darwinuser/wv674.sh $p; done
exit 0
