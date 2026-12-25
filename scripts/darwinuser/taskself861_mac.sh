#!/bin/bash
# 10.INIX-861: the Mac record of examples/consumer-ci/c/taskself861.c: a task port sent to another process of a simulator device. Built for
# arm64-apple-ios16.0-simulator, run with `simctl spawn` in a new iPhone 17 Pro device of the newest iOS runtime, then packed as an app and run
# with `simctl launch --console-pty` (sim-launch's path on Linux), and built for macOS and run directly. Each run prints the fixture's line
# between "===== TASKSELF861 BEGIN =====" and "===== TASKSELF861 END =====". Dispatch:
#   gh workflow run xctest-oracle.yml -f ref=<full sha> -f script=scripts/darwinuser/taskself861_mac.sh -f runner=xcode27
set -u
here=$(cd "$(dirname "$0")" && pwd); src=$here/../../examples/consumer-ci/c/taskself861.c
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }
d=$(mktemp -d)
sw_vers -productVersion; xcodebuild -version | head -1
xcrun --sdk iphonesimulator clang -target arm64-apple-ios16.0-simulator -O1 -o "$d/taskself861" "$src" || exit 1
codesign -s - -f "$d/taskself861" 2>/dev/null
xcrun clang -O1 -o "$d/taskself861-macos" "$src" || exit 1
codesign -s - -f "$d/taskself861-macos" 2>/dev/null
rt=$(to 60 xcrun simctl list runtimes -j | python3 -c 'import json,sys; r=[x for x in json.load(sys.stdin)["runtimes"] if x["platform"]=="iOS" and x["isAvailable"]]; print(r[-1]["identifier"])')
udid=$(to 60 xcrun simctl create "taskself861-${GITHUB_RUN_ID:-local}-$$" "iPhone 17 Pro" "$rt") || exit 1
trap 'to 60 xcrun simctl shutdown "$udid" >/dev/null 2>&1 || true; to 60 xcrun simctl delete "$udid" || true; rm -rf "$d"' EXIT
{ to 180 xcrun simctl boot "$udid" && to 180 xcrun simctl bootstatus "$udid" -b >/dev/null; } || { echo "SIMULATOR BOOT FAILED: $udid ($rt)"; exit 3; }
A=$d/TaskSelf861.app; mkdir -p "$A"; cp "$d/taskself861" "$A/"
sed -e 's#<string>ConsumerApp</string>#<string>taskself861</string>#' -e 's#uk\.co\.dynacom\.inix\.consumerapp#uk.co.dynacom.inix.taskself861#' \
  "$here/../../examples/consumer-ci/app/Info.plist" > "$A/Info.plist"
codesign -s - -f "$A" 2>/dev/null
to 120 xcrun simctl install "$udid" "$A" || echo "install failed"
echo "===== TASKSELF861 BEGIN ====="
echo "runtime $rt"
rc=0; to 300 xcrun simctl spawn "$udid" "$d/taskself861" > "$d/spawn.out" 2>&1 || rc=$?
echo "spawn: $(grep '^taskself861 ' "$d/spawn.out") rc $rc"
echo "launch: $(to 300 xcrun simctl launch --console-pty "$udid" uk.co.dynacom.inix.taskself861 2>&1 | tr -d '\r' | grep '^taskself861 ')"
echo "macos: $(to 300 "$d/taskself861-macos" 2>&1 | grep '^taskself861 ')"
echo "===== TASKSELF861 END ====="
