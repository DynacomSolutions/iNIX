#!/bin/bash
# 10.INIX-871: the Mac record of a localised app's French system string. ConsumerHost (examples/consumer-ci) `locale Redo Undo -AppleLanguages (fr)`
# (the string "Redo" of Foundation's table Undo for French) built for arm64-apple-ios16.0-simulator, packed as three apps and run with
# `simctl launch --console-pty` in a new iPhone 17 Pro device of the newest iOS runtime (the full runtime, fr.lproj present):
#   lproj  the app has en.lproj and fr.lproj of its own (Localizable.strings with one key each), as a localised app ships
#   mixed  no .lproj, CFBundleAllowMixedLocalizations true in Info.plist
#   enonly en.lproj only (the control: an app not localised into French)
# Each line is the JSON ConsumerHost prints, between "===== LOCALE871 BEGIN =====" and "===== LOCALE871 END =====". Dispatch:
#   gh workflow run xctest-oracle.yml -f ref=<full sha> -f script=scripts/darwinuser/locale871_mac.sh -f runner=xcode27
set -u
here=$(cd "$(dirname "$0")" && pwd); cc=$here/../../examples/consumer-ci
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }
d=$(mktemp -d)
sw_vers -productVersion; xcodebuild -version | head -1
sed '/^import ConsumerKit$/d' "$cc/Sources/ConsumerHost/main.swift" > "$d/main.swift"
xcrun --sdk iphonesimulator swiftc -target arm64-apple-ios16.0-simulator -O -o "$d/ConsumerHost" "$d/main.swift" "$cc"/Sources/ConsumerKit/*.swift || exit 1
rt=$(to 60 xcrun simctl list runtimes -j | python3 -c 'import json,sys; r=[x for x in json.load(sys.stdin)["runtimes"] if x["platform"]=="iOS" and x["isAvailable"]]; print(r[-1]["identifier"])')
udid=$(to 60 xcrun simctl create "locale871-${GITHUB_RUN_ID:-local}-$$" "iPhone 17 Pro" "$rt") || exit 1
trap 'to 60 xcrun simctl shutdown "$udid" >/dev/null 2>&1 || true; to 60 xcrun simctl delete "$udid" || true; rm -rf "$d"' EXIT
{ to 180 xcrun simctl boot "$udid" && to 180 xcrun simctl bootstatus "$udid" -b >/dev/null; } || { echo "SIMULATOR BOOT FAILED: $udid ($rt)"; exit 3; }
mkapp() { # NAME: Locale871NAME.app, bundle id uk.co.dynacom.inix.locale871.NAME
  local A=$d/Locale871$1.app; mkdir -p "$A"; cp "$d/ConsumerHost" "$A/ConsumerHost"
  sed -e 's#<string>ConsumerApp</string>#<string>ConsumerHost</string>#' -e "s#uk\.co\.dynacom\.inix\.consumerapp#uk.co.dynacom.inix.locale871.$1#" "$cc/app/Info.plist" > "$A/Info.plist"
  case $1 in
    lproj) for l in en fr; do mkdir -p "$A/$l.lproj"; printf '"Greeting" = "%s";\n' "$l" > "$A/$l.lproj/Localizable.strings"; done ;;
    mixed) plutil -insert CFBundleAllowMixedLocalizations -bool YES "$A/Info.plist" ;;
    enonly) mkdir -p "$A/en.lproj"; printf '"Greeting" = "en";\n' > "$A/en.lproj/Localizable.strings" ;;
  esac
  codesign -s - -f "$A" 2>/dev/null; to 120 xcrun simctl install "$udid" "$A" || echo "install $1 failed"
}
for v in lproj mixed enonly; do mkapp $v; done
fw=$(xcrun simctl getenv "$udid" SIMULATOR_ROOT 2>/dev/null)/System/Library/Frameworks/Foundation.framework
echo "===== LOCALE871 BEGIN ====="
echo "runtime $rt; fr.lproj $([ -d "$fw/fr.lproj" ] && echo present || echo absent)"
for v in lproj mixed enonly; do
  echo "$v: $(to 300 xcrun simctl launch --console-pty "$udid" uk.co.dynacom.inix.locale871.$v locale Redo Undo -AppleLanguages '(fr)' 2>&1 | tr -d '\r' | grep '"value"')"
done
echo "===== LOCALE871 END ====="
