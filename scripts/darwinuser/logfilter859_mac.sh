#!/bin/bash
# 10.INIX-859: the Mac record of examples/consumer-ci/c/logfilter859.c: built for arm64-apple-ios16.0-simulator, packed as an app and run with
# `simctl launch --console-pty` (sim-launch's path on Linux) in a new iPhone 17 Pro device of the newest iOS runtime after boot ("booted"), then
# again with the device's Logging/com.apple.diagnosticd.filter.plist removed and nothing restarted ("removed": the control, what libtrace does
# without the file), then after `launchctl kickstart -k system/com.apple.diagnosticd` ("restarted"). Lines between
# "===== LOGFILTER859 BEGIN =====" and "===== LOGFILTER859 END =====". Dispatch:
#   gh workflow run xctest-oracle.yml -f ref=<full sha> -f script=scripts/darwinuser/logfilter859_mac.sh -f runner=xcode27
set -u
here=$(cd "$(dirname "$0")" && pwd); cc=$here/../../examples/consumer-ci
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }
d=$(mktemp -d)
sw_vers -productVersion; xcodebuild -version | head -1
xcrun --sdk iphonesimulator clang -target arm64-apple-ios16.0-simulator -O1 -o "$d/logfilter859" "$cc/c/logfilter859.c" || exit 1
rt=$(to 60 xcrun simctl list runtimes -j | python3 -c 'import json,sys; r=[x for x in json.load(sys.stdin)["runtimes"] if x["platform"]=="iOS" and x["isAvailable"]]; print(r[-1]["identifier"])')
U=$(to 60 xcrun simctl create "logfilter859-${GITHUB_RUN_ID:-local}-$$" "iPhone 17 Pro" "$rt") || exit 1
trap 'to 60 xcrun simctl shutdown "$U" >/dev/null 2>&1 || true; to 60 xcrun simctl delete "$U" || true; rm -rf "$d"' EXIT
{ to 180 xcrun simctl boot "$U" && to 240 xcrun simctl bootstatus "$U" -b >/dev/null; } || { echo "SIMULATOR BOOT FAILED: $U ($rt)"; exit 3; }
A=$d/LogFilter859.app; mkdir -p "$A"; cp "$d/logfilter859" "$A/"
sed -e 's#<string>ConsumerApp</string>#<string>logfilter859</string>#' -e 's#uk\.co\.dynacom\.inix\.consumerapp#uk.co.dynacom.inix.logfilter859#' "$cc/app/Info.plist" > "$A/Info.plist"
codesign -s - -f "$A" 2>/dev/null
to 120 xcrun simctl install "$U" "$A" || echo "install failed"
F="$HOME/Library/Developer/CoreSimulator/Devices/$U/data/Library/Preferences/Logging/com.apple.diagnosticd.filter.plist"
run() { to 300 xcrun simctl launch --console-pty "$U" uk.co.dynacom.inix.logfilter859 2>&1 | tr -d '\r' | grep '^logfilter859 '; }
echo "===== LOGFILTER859 BEGIN ====="
echo "runtime $rt"
echo "booted: $(run)"
rm -f "$F"; echo "removed: $(run)"
to 60 xcrun simctl spawn "$U" launchctl kickstart -k system/com.apple.diagnosticd; sleep 10
echo "restarted: $(run)"
echo "===== LOGFILTER859 END ====="
