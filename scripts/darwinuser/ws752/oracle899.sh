#!/bin/bash
# 10.INIX-899: Mac oracle for the WindowServer stand-in in an Aqua session (open point O2 of 10.INIX-752). oracle752.sh ran wsprobe with a plain
# `launchctl asuser`, which the runner refuses ("Could not switch to audit session"), so every capture so far is from the Background session. Here the
# probe runs in the logged-in user's Aqua session through `sudo -n launchctl asuser <uid> sudo -n -E -u <user> -H`, as runtime-sim.yml does (8.INIX-435).
# It builds wsprobe.m and msglog.c as oracle752.sh does and runs the default run (every phase, with the virtual display) in three ways: Aqua with msglog
# (the Mach messages), Aqua without msglog (what the client prints), and the Background session with msglog, as a control from the same boot.
# Workflow xctest-oracle.yml (runner xcode27), script scripts/darwinuser/ws752/oracle899.sh. Nothing Apple's is disassembled or changed.
set +e
cd "$(dirname "$0")/../../.." || exit 1
W=$(mktemp -d)
step() { local n=$1; shift; perl -e 'alarm shift; exec @ARGV' 300 "$@" >"$W/o" 2>&1; local rc=$?
  echo "--- $n"; cat "$W/o"; echo "--- $n exit $rc"; }
U=$(id -u); UN=$(id -un)
echo "=== WS899 HOST"; sw_vers; uname -a; sysctl -n kern.hv_vmm_present hw.model; echo "uid $U user $UN"; echo "session: $(launchctl managername)"
AQ="sudo -n launchctl asuser $U sudo -n -E -u $UN -H"
if $AQ true; then echo "aqua wrapper: works"; else echo "aqua wrapper: refused"; AQ=""; fi
echo "session in wrapper: $($AQ launchctl managername)"
step console-user stat -f '%Su' /dev/console
step who who
step gui-domain launchctl print "gui/$U"
step windowserver-processes sh -c 'ps -ax -o pid,user,comm | grep -i -E "WindowServer|loginwindow|Dock|Finder" | grep -v grep'
MAC=$(xcrun --sdk macosx --show-sdk-path)
step build-probe xcrun clang --target=arm64-apple-macos13.0 -isysroot "$MAC" -fobjc-arc -framework Foundation -framework CoreGraphics \
  -framework ApplicationServices -framework AppKit -o "$W/wsprobe" scripts/darwinuser/ws752/wsprobe.m
step build-msglog xcrun clang --target=arm64-apple-macos13.0 -isysroot "$MAC" -dynamiclib -o "$W/msglog.dylib" scripts/darwinuser/ws752/msglog.c
step sign codesign -s - -f "$W/wsprobe" "$W/msglog.dylib"
step profiler-before $AQ system_profiler SPDisplaysDataType
echo "=== WS899 RUN"
if [ -n "$AQ" ]; then
  step wsprobe-aqua-msglog $AQ env DYLD_INSERT_LIBRARIES="$W/msglog.dylib" "$W/wsprobe"
  step wsprobe-aqua-nolog $AQ "$W/wsprobe"
  # 10.INIX-899: why the default run does not see the display and `virtual-hold` does: leave out phases of the default run, and a single mode
  step sub-app $AQ env WS899_POLL=1 WS899_SKIP=child,sessrev,origin "$W/wsprobe"
  step sub-child $AQ env WS899_POLL=1 WS899_SKIP=app,sessrev,origin "$W/wsprobe"
  step sub-sessrev $AQ env WS899_POLL=1 WS899_SKIP=app,child,origin "$W/wsprobe"
  step sub-sessparent $AQ env WS899_POLL=1 WS899_SKIP=app,child,sessrev,origin WS899_SESSPARENT=1 "$W/wsprobe"
  step vops-joined $AQ env WS899_POLL=1 WS899_VOPS=1 WS899_SKIP=change,origin "$W/wsprobe"
  step vops-joined-msglog $AQ env WS899_VOPS=1 WS899_SKIP=change,origin DYLD_INSERT_LIBRARIES="$W/msglog.dylib" "$W/wsprobe"
  # the virtual display only (the phases `list` and `virtual-display` of the default run need the earlier phases for the same ID counting, so the default run above is the capture to use)
fi
step wsprobe-background-msglog env DYLD_INSERT_LIBRARIES="$W/msglog.dylib" "$W/wsprobe"
step wsprobe-background-nolog "$W/wsprobe"
echo "=== WS899 END"
rm -rf "$W"; exit 0
