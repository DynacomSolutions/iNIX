#!/bin/bash
# 10.INIX-661: black-box capture of how NSLog / os_log behave for a trivial process in a booted iOS 27
# simulator, so dxrun + machbroker + logd_sim can be compared against it. Nothing is disassembled; only
# Apple's command-line tools are run (clang, simctl, log, and, where SIP permits, dtruss/ktrace).
#
# Captured: the host/Xcode versions; the compiled test's stdout/stderr under `simctl spawn` with and
# without the simulator os_activity debug modes (does NSLog print to the spawn stderr?); the logd_sim /
# diagnosticd processes in the booted device; the unified-log entries the two lines produce (which proves
# the message reached logd); and, best effort, the syscall + mach-trap pattern of the process (the csops
# ops it issues and where its os_log mach_msg goes). Output is between "=== INIX-661" markers in the log.
# Workflow xctest-oracle.yml, runner xcode27, script scripts/darwinuser/oracle661.sh.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }
S() { sudo -n "$@" 2>&1; }

echo "=== INIX-661 HOST"; sw_vers; xcodebuild -version; id

SDK=$(xcrun --sdk iphonesimulator --show-sdk-path)
echo "sdk $SDK"; xcrun --sdk iphonesimulator --show-sdk-version
SRC=scripts/darwinuser/fixtures/nslog661.m
BIN=/tmp/nslog661
W=$(mktemp -d /tmp/inix661.XXXXXX)
to 120 xcrun --sdk iphonesimulator clang -target arm64-apple-ios18.0-simulator -isysroot "$SDK" -framework Foundation -O1 -o "$BIN" "$SRC"
echo "build exit $? -> $BIN"; file "$BIN"
echo "--- entitlements/signature of the test binary (what csops op 7/16 would return)"
codesign -d --entitlements :- "$BIN" 2>&1 | head -40
codesign -dvvv "$BIN" 2>&1 | head -20

U=$(to 120 scripts/xctest/sim_create.sh inix-661 iOS); echo "udid $U"
to 180 xcrun simctl boot "$U"; to 300 xcrun simctl bootstatus "$U" -b >/dev/null 2>&1; echo "bootstatus exit $?"

echo "=== INIX-661 SPAWN DEFAULT (does NSLog reach the spawn stderr?)"
to 60 xcrun simctl spawn "$U" "$BIN"; echo "spawn exit $?"
echo "=== INIX-661 SPAWN OS_ACTIVITY_DT_MODE=1"
to 60 env SIMCTL_CHILD_OS_ACTIVITY_DT_MODE=1 xcrun simctl spawn "$U" "$BIN"; echo "spawn exit $?"
echo "=== INIX-661 SPAWN OS_ACTIVITY_MODE=disable"
to 60 env SIMCTL_CHILD_OS_ACTIVITY_MODE=disable xcrun simctl spawn "$U" "$BIN"; echo "spawn exit $?"
# Who writes the DT-mode lines: the process itself, or a relay (simctl / diagnosticd stream)? Split the spawn's
# stdout and stderr on the host, then run the program inside the simulator with its own stderr sent to a file:
# only lines the process writes to fd 2 itself land in that file.
for m in default dt; do
  e=; [ $m = dt ] && e=SIMCTL_CHILD_OS_ACTIVITY_DT_MODE=1
  to 60 env $e xcrun simctl spawn "$U" "$BIN" >"$W/$m.out" 2>"$W/$m.err"; echo "=== INIX-661 SPLIT $m exit $?"
  echo "--- stdout"; cat "$W/$m.out"; echo "--- stderr"; cat "$W/$m.err"
done
for m in default dt; do
  e=; [ $m = dt ] && e="OS_ACTIVITY_DT_MODE=1"
  rm -f "$W/in-$m.err"
  to 60 xcrun simctl spawn "$U" /bin/sh -c "env $e '$BIN' 2>'$W/in-$m.err'" >/dev/null 2>&1; echo "=== INIX-661 IN-SIM STDERR FILE $m exit $?"
  cat "$W/in-$m.err" 2>&1
done

echo "=== INIX-661 LOGD PROCESSES"
to 30 xcrun simctl spawn "$U" launchctl list 2>&1 | grep -iE "logd|diagnosticd|notifyd" | head
ps -axww -o pid,ppid,command | grep -E "logd|diagnosticd" | grep -iE "sim|CoreSimulator|Devices/$U" | grep -v grep | head

echo "=== INIX-661 UNIFIED LOG (did the two lines land in logd?)"
# the spawns above already ran; query the simulator's own unified log, then the host's, for the two lines
to 60 xcrun simctl spawn "$U" log show --last 5m --style compact --predicate 'eventMessage CONTAINS "nslog-661" OR eventMessage CONTAINS "oslog-661"' 2>&1 | head -40
echo "--- host log"
to 60 log show --last 5m --style compact --predicate 'eventMessage CONTAINS "nslog-661" OR eventMessage CONTAINS "oslog-661"' 2>&1 | head -20

echo "=== INIX-661 SYSCALL/MACH PATTERN (best effort; needs SIP-relaxed runner)"
# dtruss traces BSD syscalls and mach traps; on a locked-down runner this prints a dtrace error, which is fine.
S to 40 dtruss -f xcrun simctl spawn "$U" "$BIN" 2>&1 | grep -iE "csops|mach_msg|bootstrap|look_up|logd|_kernelrpc" | head -60
echo "--- ktrace fallback"
S to 40 ktrace trace -S -f C1 -c xcrun simctl spawn "$U" "$BIN" 2>&1 | grep -iE "csops|mach_msg|logd" | head -40

echo "=== INIX-661 LOGD SERVICE NAME (what os_log connects to)"
to 30 xcrun simctl spawn "$U" launchctl print system 2>&1 | grep -iE "logd|com.apple.log" | head -20

to 120 xcrun simctl shutdown "$U"; to 120 xcrun simctl delete "$U"
echo "=== INIX-661 END"
