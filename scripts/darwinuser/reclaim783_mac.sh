#!/bin/bash
# 10.INIX-783: fixtures/reclaim783.c on the Mac, the oracle for dxrun's mach_vm deferred reclamation ring (MIG 4822-4830, the accounting
# trap): the macOS host as the user (its own task), as root with a child spawned suspended (a task with no ring yet), and the iOS simulator
# (its own task); and a plain malloc program on a terminal (script(1)), which prints no xzm notice on a Mac. Dispatch:
#   gh workflow run xctest-oracle.yml -f ref=BRANCH -f runner=xcode27 -f script=scripts/darwinuser/reclaim783_mac.sh
# Output between "===== RC783 BEGIN =====" and "===== RC783 END =====" (docs/research/artifacts/inix-783/mac-oracle-rc-RUN.txt).
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
W=${RUNNER_TEMP:-/tmp}/rc783; rm -rf "$W"; mkdir -p "$W"
lim() { perl -e 'alarm shift; exec @ARGV' "$@"; }
echo "===== RC783 BEGIN ====="
sw_vers -productVersion | sed 's/^/== macos /'; uname -v | sed 's/^/== /'
xcrun clang -target arm64-apple-macos14.0 -O1 -o "$W/reclaim783" "$HERE/fixtures/reclaim783.c" && codesign -f -s - "$W/reclaim783" >/dev/null 2>&1
printf '#include <stdio.h>\n#include <stdlib.h>\nint main(void){void*p=malloc(100);free(p);puts("hi");return 0;}\n' > "$W/hi.c"
xcrun clang -target arm64-apple-macos14.0 -o "$W/hi" "$W/hi.c" && codesign -f -s - "$W/hi" >/dev/null 2>&1
echo "== macOS host, user:"; lim 120 "$W/reclaim783"; echo "== rc $?"
echo "== macOS host, user, direct:"; lim 120 "$W/reclaim783" direct; echo "== rc $?"
echo "== macOS host, root, child:"; sudo -n perl -e 'alarm 120; exec @ARGV' "$W/reclaim783" child; echo "== rc $?"
echo "== macOS host, malloc program on a terminal:"; lim 60 script -q /dev/null "$W/hi" | tr -d '\r' | sed 's/^/hi-tty: /'; echo "== rc $?"
xcrun -sdk iphonesimulator clang -target arm64-apple-ios17.0-simulator -O1 -o "$W/reclaim783-sim" "$HERE/fixtures/reclaim783.c" && codesign -f -s - "$W/reclaim783-sim" >/dev/null 2>&1
rt=$(xcrun simctl list runtimes -j | python3 -c 'import json,sys; r=[x for x in json.load(sys.stdin)["runtimes"] if x["platform"]=="iOS" and x["isAvailable"]]; print(r[-1]["identifier"])')
udid=$(xcrun simctl create rc783 "iPhone 17 Pro" "$rt" 2>/dev/null || xcrun simctl create rc783 com.apple.CoreSimulator.SimDeviceType.iPhone-16 "$rt")
trap 'xcrun simctl shutdown "$udid" >/dev/null 2>&1; xcrun simctl delete "$udid" >/dev/null 2>&1' EXIT
xcrun simctl boot "$udid"; lim 600 xcrun simctl bootstatus "$udid" -b >/dev/null 2>&1
echo "== iOS simulator ($rt):"; lim 120 xcrun simctl spawn "$udid" "$W/reclaim783-sim"; echo "== rc $?"
echo "== iOS simulator ($rt), direct:"; lim 120 xcrun simctl spawn "$udid" "$W/reclaim783-sim" direct; echo "== rc $?"
echo "===== RC783 END ====="
