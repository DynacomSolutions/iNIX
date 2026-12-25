#!/bin/bash
# 14.INIX-814 Mac oracle: WebKit's helper processes, their launchd jobs, entitlements and sandbox, and the system JSC JIT.
# It is the record for wkprobe under dxrun.
# Usage: oracle814.sh   (no arguments; run from the repo root)
# Prints one "== name ==" block per step; never exits early. Changes only the ephemeral job VM.
W=$(mktemp -d)
step() { printf '\n== %s ==\n' "$1"; shift; "$@" 2>&1; echo "exit: $?"; }
limit() { perl -e 'alarm shift; exec @ARGV' "$@"; } # SECONDS CMD...: macOS has no timeout
SRC=docs/research/artifacts/inix-render-plan/wkprobe.m

step host sh -c 'sw_vers; uname -m; id -u'

step "build wkprobe" xcrun clang --target=arm64-apple-macos13.0 -fobjc-arc -framework WebKit -framework Foundation -o "$W/wkprobe" "$SRC"
# the held variant keeps the process alive for WK_HOLD seconds after the page script has run
sed 's/exit(0); }\];/if (getenv("WK_HOLD")) sleep(atoi(getenv("WK_HOLD"))); exit(0); }];/' "$SRC" |
  awk '{ print } !d && /^#import/ { print "#include <stdlib.h>"; print "#include <unistd.h>"; d = 1 }' > "$W/wkhold.m"
step "build wkhold" xcrun clang --target=arm64-apple-macos13.0 -fobjc-arc -framework WebKit -framework Foundation -o "$W/wkhold" "$W/wkhold.m"
step "build jit814" xcrun clang --target=arm64-apple-macos13.0 -fobjc-arc -framework JavaScriptCore -framework Foundation -o "$W/jit814" scripts/darwinuser/fixtures/jit814.m

step wkprobe limit 120 "$W/wkprobe"
step "jit default" "$W/jit814"
step "jit nojit" "$W/jit814" nojit

echo; echo "== held run =="
WK_HOLD=20 "$W/wkhold" > "$W/hold.out" 2>&1 &
P=$!
i=0
while [ "$i" -lt 60 ] && ! grep -q "wk: js" "$W/hold.out" 2>/dev/null; do sleep 0.5; i=$((i + 1)); done
echo "polls: $i"
step children sh -c "ps -axo pid,ppid,user,comm,args | grep -i -E 'webkit|wkhold' | grep -v grep"
step "launchctl print pid" sh -c "launchctl print pid/$P 2>&1 | head -n 200"
for H in $(ps -axo pid,comm,args | grep 'com.apple.WebKit' | grep -v grep | awk '{print $1}'); do
  step "launchctl procinfo $H" sh -c "launchctl procinfo $H 2>&1 | head -n 120"
  step "vmmap --summary $H" sh -c "vmmap --summary $H 2>&1 | head -n 80"
  step "vmmap jit $H" sh -c "vmmap $H 2>&1 | grep -i -E 'jit|JS JIT|MALLOC_LARGE' | head -n 20"
  step "ps $H" ps -o pid,ppid,flags,command -p "$H"
done
step "hold out" cat "$W/hold.out"
wait "$P"; echo "held run exit: $?"

xpc() { # DIR: Info.plist, executable, entitlements, file type and libraries
  X=$1
  echo "path: $X"; echo "realpath: $(realpath "$X")"
  plutil -p "$X/Contents/Info.plist" 2>&1
  E=$(plutil -extract CFBundleExecutable raw -o - "$X/Contents/Info.plist" 2>&1)
  echo "executable: $X/Contents/MacOS/$E"
  echo "-- entitlements"
  codesign -d --entitlements - --xml "$X/Contents/MacOS/$E" 2>&1 | plutil -p - 2>&1 | head -n 80
  echo "-- file"; file "$X/Contents/MacOS/$E"
  echo "-- otool"; otool -L "$X/Contents/MacOS/$E" 2>&1 | head -n 20
}
for X in /System/Library/Frameworks/WebKit.framework/Versions/A/XPCServices/*.xpc; do
  step "xpc service $(basename "$X")" xpc "$X"
done

step "log show" sh -c "log show --last 2m --style compact --predicate 'subsystem == \"com.apple.WebKit\" OR process CONTAINS \"com.apple.WebKit\" OR eventMessage CONTAINS[c] \"WebContent\"' 2>&1 | sed -E 's/^[0-9-]+ [0-9:.]+ +//' | cut -c1-260 | tail -n 150"
step "sandbox log" sh -c "log show --last 2m --style compact --predicate 'sender == \"Sandbox\" OR eventMessage CONTAINS[c] \"sandbox\"' 2>&1 | grep -i webkit | cut -c1-260 | tail -n 60"

rm -rf "$W"
echo "oracle814: done"
exit 0
