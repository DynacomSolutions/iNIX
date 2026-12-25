#!/bin/bash
# 14.INIX-830 (for R3): fixtures/ulock830.c on the Mac (macOS host) and in the iOS simulator, the oracle for dxrun's __ulock_wait on an
# os_unfair_lock whose value names no thread (EOWNERDEAD). Dispatch:
#   gh workflow run xctest-oracle.yml -f ref=BRANCH -f runner=xcode27 -f script=scripts/darwinuser/ulock830_mac.sh
# Output between "===== UL830 BEGIN =====" and "===== UL830 END =====" (docs/research/artifacts/inix-830/mac-oracle-ul-RUN.txt).
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
W=${RUNNER_TEMP:-/tmp}/ul830; rm -rf "$W"; mkdir -p "$W"
echo "===== UL830 BEGIN ====="
sw_vers -productVersion | sed 's/^/== macos /'; uname -v | sed 's/^/== /'
xcrun clang -target arm64-apple-macos14.0 -O1 -o "$W/ulock830" "$HERE/fixtures/ulock830.c" && codesign -f -s - "$W/ulock830" >/dev/null 2>&1
echo "== macOS host:"; "$W/ulock830"; echo "== rc $?"
xcrun -sdk iphonesimulator clang -target arm64-apple-ios17.0-simulator -O1 -o "$W/ulock830-sim" "$HERE/fixtures/ulock830.c" && codesign -f -s - "$W/ulock830-sim" >/dev/null 2>&1
rt=$(xcrun simctl list runtimes -j | python3 -c 'import json,sys; r=[x for x in json.load(sys.stdin)["runtimes"] if x["platform"]=="iOS" and x["isAvailable"]]; print(r[-1]["identifier"])')
udid=$(xcrun simctl create ul830 "iPhone 17 Pro" "$rt" 2>/dev/null || xcrun simctl create ul830 com.apple.CoreSimulator.SimDeviceType.iPhone-16 "$rt")
trap 'xcrun simctl shutdown "$udid" >/dev/null 2>&1; xcrun simctl delete "$udid" >/dev/null 2>&1' EXIT
xcrun simctl boot "$udid"; timeout 600 xcrun simctl bootstatus "$udid" -b >/dev/null 2>&1
echo "== iOS simulator ($rt):"; xcrun simctl spawn "$udid" "$W/ulock830-sim"; echo "== rc $?"
echo "===== UL830 END ====="
