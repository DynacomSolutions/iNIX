#!/bin/bash
# 10.INIX-870: the Mac record of consumer check's French system string: ConsumerHost (examples/consumer-ci) `locale Redo Undo -AppleLanguages (fr)`,
# the string "Redo" of Foundation's table Undo for French. Built for arm64-apple-ios16.0-simulator and run with `simctl spawn` (what sim-run is on
# Linux: a bare executable, no bundle of its own) in a new iPhone 17 Pro device of the newest iOS runtime (the full runtime, fr.lproj present), then
# packed as an app (Info.plist only, no .lproj) and run with `simctl launch --console-pty`, and built for macOS and run directly. Each line is
# the JSON ConsumerHost prints, between "===== LOCALE870 BEGIN =====" and "===== LOCALE870 END =====". Dispatch:
#   gh workflow run xctest-oracle.yml -f ref=<full sha> -f script=scripts/darwinuser/locale870_mac.sh -f runner=xcode27
set -u
here=$(cd "$(dirname "$0")" && pwd); cc=$here/../../examples/consumer-ci
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }
d=$(mktemp -d)
sw_vers -productVersion; xcodebuild -version | head -1
sed '/^import ConsumerKit$/d' "$cc/Sources/ConsumerHost/main.swift" > "$d/main.swift"
src=("$d/main.swift" "$cc"/Sources/ConsumerKit/*.swift)
xcrun --sdk iphonesimulator swiftc -target arm64-apple-ios16.0-simulator -O -o "$d/ConsumerHost" "${src[@]}" || exit 1
xcrun --sdk macosx swiftc -O -o "$d/ConsumerHost-macos" "${src[@]}" || exit 1
codesign -s - -f "$d/ConsumerHost" "$d/ConsumerHost-macos" 2>/dev/null
rt=$(to 60 xcrun simctl list runtimes -j | python3 -c 'import json,sys; r=[x for x in json.load(sys.stdin)["runtimes"] if x["platform"]=="iOS" and x["isAvailable"]]; print(r[-1]["identifier"])')
udid=$(to 60 xcrun simctl create "locale870-${GITHUB_RUN_ID:-local}-$$" "iPhone 17 Pro" "$rt") || exit 1
trap 'to 60 xcrun simctl shutdown "$udid" >/dev/null 2>&1 || true; to 60 xcrun simctl delete "$udid" || true; rm -rf "$d"' EXIT
{ to 180 xcrun simctl boot "$udid" && to 180 xcrun simctl bootstatus "$udid" -b >/dev/null; } || { echo "SIMULATOR BOOT FAILED: $udid ($rt)"; exit 3; }
A=$d/Locale870.app; mkdir -p "$A"; cp "$d/ConsumerHost" "$A/ConsumerHost"
sed -e 's#<string>ConsumerApp</string>#<string>ConsumerHost</string>#' -e 's#uk\.co\.dynacom\.inix\.consumerapp#uk.co.dynacom.inix.locale870#' "$cc/app/Info.plist" > "$A/Info.plist"
codesign -s - -f "$A" 2>/dev/null
to 120 xcrun simctl install "$udid" "$A" || echo "install failed"
fw=$(xcrun simctl getenv "$udid" SIMULATOR_ROOT 2>/dev/null)/System/Library/Frameworks/Foundation.framework
echo "===== LOCALE870 BEGIN ====="
echo "runtime $rt; fr.lproj $([ -d "$fw/fr.lproj" ] && echo present || echo absent)"
echo "spawn: $(to 300 xcrun simctl spawn "$udid" "$d/ConsumerHost" locale Redo Undo -AppleLanguages '(fr)' 2>&1 | grep '"value"')"
echo "launch: $(to 300 xcrun simctl launch --console-pty "$udid" uk.co.dynacom.inix.locale870 locale Redo Undo -AppleLanguages '(fr)' 2>&1 | tr -d '\r' | grep '"value"')"
echo "macos: $(to 300 "$d/ConsumerHost-macos" locale Redo Undo -AppleLanguages '(fr)' 2>&1 | grep '"value"')"
echo "===== LOCALE870 END ====="
