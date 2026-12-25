#!/bin/bash
# 10.INIX-843: fixtures/tstate843.c on the Mac (macOS host) and in the iOS simulator, the oracle for dxrun's thread_suspend, thread_get_state
# and thread_resume (ARM_THREAD_STATE64 and nearby flavours, counts, errors). Dispatch:
#   gh workflow run xctest-oracle.yml -f ref=BRANCH -f runner=xcode27 -f script=scripts/darwinuser/tstate843_mac.sh
# Output between "===== TS843 BEGIN =====" and "===== TS843 END =====" (docs/research/artifacts/inix-843/mac-oracle-ts-RUN.txt).
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
W=${RUNNER_TEMP:-/tmp}/ts843; rm -rf "$W"; mkdir -p "$W"
echo "===== TS843 BEGIN ====="
sw_vers -productVersion | sed 's/^/== macos /'; uname -v | sed 's/^/== /'
xcrun clang -target arm64-apple-macos14.0 -O1 -o "$W/tstate843" "$HERE/fixtures/tstate843.c" && codesign -f -s - "$W/tstate843" >/dev/null 2>&1
echo "== macOS host:"; perl -e 'alarm 120; exec @ARGV' "$W/tstate843"; echo "== rc $?"
xcrun -sdk iphonesimulator clang -target arm64-apple-ios17.0-simulator -O1 -o "$W/tstate843-sim" "$HERE/fixtures/tstate843.c" && codesign -f -s - "$W/tstate843-sim" >/dev/null 2>&1
rt=$(xcrun simctl list runtimes -j | python3 -c 'import json,sys; r=[x for x in json.load(sys.stdin)["runtimes"] if x["platform"]=="iOS" and x["isAvailable"]]; print(r[-1]["identifier"])')
udid=$(xcrun simctl create ts843 "iPhone 17 Pro" "$rt" 2>/dev/null || xcrun simctl create ts843 com.apple.CoreSimulator.SimDeviceType.iPhone-16 "$rt")
trap 'xcrun simctl shutdown "$udid" >/dev/null 2>&1; xcrun simctl delete "$udid" >/dev/null 2>&1' EXIT
xcrun simctl boot "$udid"; xcrun simctl bootstatus "$udid" -b >/dev/null 2>&1
echo "== iOS simulator ($rt):"; perl -e 'alarm 120; exec @ARGV' xcrun simctl spawn "$udid" "$W/tstate843-sim"; echo "== rc $?"
echo "===== TS843 END ====="
