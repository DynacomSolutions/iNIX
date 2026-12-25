#!/bin/bash
# 10.INIX-752: Mac oracle for the WindowServer protocol stand-in. Builds scripts/darwinuser/ws752/wsprobe.m and msglog.c with Xcode's clang and
# runs wsprobe in the runner's GUI session (launchctl asuser, as a consumer's spike-macos-modes does), with msglog.dylib inserted into wsprobe
# only: the Mach messages the unchanged SkyLight/CoreGraphics client sends and the replies it gets, per labelled phase. Also: launchctl print of
# the WindowServer and VirtualDisplay services, and the display facts from system_profiler. Nothing Apple's is disassembled or changed.
# Workflow xctest-oracle.yml (runner xcode27), script scripts/darwinuser/ws752/oracle752.sh.
set +e
cd "$(dirname "$0")/../../.." || exit 1
W=$(mktemp -d)
step() { local n=$1; shift; perl -e 'alarm shift; exec @ARGV' 300 "$@" >"$W/o" 2>&1; local rc=$?
  echo "--- $n"; cat "$W/o"; echo "--- $n exit $rc"; }
echo "=== WS752 HOST"; sw_vers; uname -a; sysctl -n kern.hv_vmm_present hw.model; id -u; launchctl managername
MAC=$(xcrun --sdk macosx --show-sdk-path)
step build-probe xcrun clang --target=arm64-apple-macos13.0 -isysroot "$MAC" -fobjc-arc -framework Foundation -framework CoreGraphics \
  -framework ApplicationServices -framework AppKit -o "$W/wsprobe" scripts/darwinuser/ws752/wsprobe.m
step build-msglog xcrun clang --target=arm64-apple-macos13.0 -isysroot "$MAC" -dynamiclib -o "$W/msglog.dylib" scripts/darwinuser/ws752/msglog.c
step sign codesign -s - -f "$W/wsprobe" "$W/msglog.dylib"
step profiler system_profiler SPDisplaysDataType
U=$(id -u)
step services launchctl print "gui/$U" 
echo "=== WS752 RUN"
# in the GUI session (Aqua): as the spike does; fall back to a direct run
step wsprobe-gui launchctl asuser "$U" env DYLD_INSERT_LIBRARIES="$W/msglog.dylib" "$W/wsprobe"
step wsprobe-plain env DYLD_INSERT_LIBRARIES="$W/msglog.dylib" "$W/wsprobe"
step wsprobe-nolog "$W/wsprobe"
# 14.INIX-820 (W4): the 30283 question. WS752_FULL=1 makes msglog write every message of every port in full (the LaunchServices and CoreServices check-in
# included, and the body of each mach_msg2_internal vector send). events-full: a process that makes only the events phase, from its start.
# display-events-full: the same with the earlier phases first, as the default run has them. Look in these two steps' output (see docs W4 results).
step wsprobe-events-full env WS752_FULL=1 DYLD_INSERT_LIBRARIES="$W/msglog.dylib" "$W/wsprobe" events
step wsprobe-display-events-full env WS752_FULL=1 DYLD_INSERT_LIBRARIES="$W/msglog.dylib" "$W/wsprobe" display-events
# 14.INIX-892: the memory of 32039. WS752_SHMEM=1 makes msglog map each memory entry of the reply 32139 once (read-only, in the probe's own address space) and log its size and
# its non-zero bytes ("msglog:   shmem N size S non-zero bytes B", then one line per run of non-zero 16-byte blocks). Three separate processes in a row (same boot), to see which words
# of the page change from process to process: each step is delimited "--- wsprobe-shmem N" and "--- wsprobe-shmem N exit X". Look for the "shmem" lines in their output.
for n in 1 2 3; do step "wsprobe-shmem $n" env WS752_SHMEM=1 DYLD_INSERT_LIBRARIES="$W/msglog.dylib" "$W/wsprobe" events; done
echo "=== WS752 END"
rm -rf "$W"; exit 0
