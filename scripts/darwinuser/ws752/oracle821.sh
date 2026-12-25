#!/bin/bash
# 14.INIX-821 (windows slice of 10.INIX-752): Mac oracle for the window routines. Builds winprobe.m and msglog.c as oracle899.sh builds wsprobe, and runs winprobe with msglog.dylib
# inserted (the Mach messages our own probe sends to the WindowServer and the replies), in the Aqua session and in the Background session, plain and with a WKWebView (`webview`).
# The first unknown routine of the stand-in is 30263 (CGSNewWindowWithOpaqueShape): the replies of these runs give wshost the bytes for step 2. Nothing Apple's is disassembled or changed.
# Workflow xctest-oracle.yml (runner xcode27), script scripts/darwinuser/ws752/oracle821.sh.
set +e
cd "$(dirname "$0")/../../.." || exit 1
W=$(mktemp -d)
step() { local n=$1; shift; perl -e 'alarm shift; exec @ARGV' 120 "$@" >"$W/o" 2>&1; local rc=$?
  echo "--- $n"; cat "$W/o"; echo "--- $n exit $rc"; }
U=$(id -u); UN=$(id -un)
echo "=== WS821 HOST"; sw_vers; uname -a; sysctl -n kern.hv_vmm_present hw.model; echo "uid $U user $UN"; echo "session: $(launchctl managername)"
AQ="sudo -n launchctl asuser $U sudo -n -E -u $UN -H"
if $AQ true; then echo "aqua wrapper: works"; else echo "aqua wrapper: refused"; AQ=""; fi
MAC=$(xcrun --sdk macosx --show-sdk-path)
step build-probe xcrun clang --target=arm64-apple-macos13.0 -isysroot "$MAC" -fobjc-arc -framework AppKit -framework WebKit -framework Foundation -o "$W/winprobe" scripts/darwinuser/ws752/winprobe.m
step build-msglog xcrun clang --target=arm64-apple-macos13.0 -isysroot "$MAC" -dynamiclib -o "$W/msglog.dylib" scripts/darwinuser/ws752/msglog.c
step sign codesign -s - -f "$W/winprobe" "$W/msglog.dylib"
echo "=== WS821 RUN"
if [ -n "$AQ" ]; then
  step winprobe-aqua-msglog $AQ env WS752_FULL=1 DYLD_INSERT_LIBRARIES="$W/msglog.dylib" "$W/winprobe"
  step winprobe-aqua-nolog $AQ "$W/winprobe"
  step winprobe-aqua-webview-msglog $AQ env DYLD_INSERT_LIBRARIES="$W/msglog.dylib" "$W/winprobe" webview
fi
step winprobe-background-msglog env WS752_FULL=1 DYLD_INSERT_LIBRARIES="$W/msglog.dylib" "$W/winprobe"
step winprobe-background-nolog "$W/winprobe"
echo "=== WS821 END"
rm -rf "$HOME"/Library/Caches/winprobe* "$HOME"/Library/WebKit/winprobe* "$HOME"/Library/HTTPStorages/winprobe*   # the probe has no bundle id: the caches take its process name
rm -rf "$W"; exit 0
