#!/bin/bash
# 2.INIX-186: build the examples/xctest-runner-ref project with Xcode (build-for-testing), print the UI-test runner app layout, Info.plists, .xctestrun and the
# runner's Mach-O load commands between markers, then run the .xctestrun with test-without-building on an iOS simulator. Runs only on the macOS VM
# (workflow xctest-oracle.yml, input script). Always exits 0 so every step reports.
set +e
cd "$(dirname "$0")/../.." || exit 1
W="${RUNNER_TEMP:-/tmp}/inix186ref"; rm -rf "$W"; mkdir -p "$W"
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }   # to SECONDS CMD...
echo "=== INIX-186 HOST"; sw_vers; xcodebuild -version
U=$(scripts/xctest/sim_create.sh inix-186-ref); echo "udid $U"
xcrun simctl boot "$U" && xcrun simctl bootstatus "$U" -b >/dev/null 2>&1
echo "=== INIX-186 BUILD"
to 900 xcodebuild build-for-testing -project examples/xctest-runner-ref/Ref.xcodeproj -scheme UIProbe -destination "id=$U" -derivedDataPath "$W/dd" ONLY_ACTIVE_ARCH=YES 2>&1 | tail -25
P="$W/dd/Build/Products"
echo "=== INIX-186 LAYOUT"; (cd "$P" && find . -not -path '*/Modules/*' -not -path '*/.DS_Store' | sort | head -150)
R="$P/Debug-iphonesimulator/LaunchUITests-Runner.app"
echo "=== INIX-186 RUNNER-INFO"; plutil -convert xml1 -o - "$R/Info.plist"
echo "=== INIX-186 XCTEST-INFO"; plutil -convert xml1 -o - "$R/PlugIns/LaunchUITests.xctest/Info.plist"
echo "=== INIX-186 APP-INFO"; plutil -convert xml1 -o - "$P/Debug-iphonesimulator/UIProbe.app/Info.plist"
echo "=== INIX-186 XCTESTRUN"; for f in "$P"/*.xctestrun; do echo "file $(basename "$f")"; plutil -convert xml1 -o - "$f"; done
echo "=== INIX-186 MACHO"
for x in "$R/LaunchUITests-Runner" "$R/PlugIns/LaunchUITests.xctest/LaunchUITests"; do
  echo "--- $x"; lipo -info "$x"; otool -l "$x" | grep -E -A3 'LC_RPATH|LC_BUILD_VERSION' | grep -E 'path|platform|minos|sdk'; otool -L "$x" | sed 1d
  codesign -dvv --entitlements - "$x" 2>&1 | grep -E 'Identifier|Signature|Authority|TeamIdentifier|get-task-allow|Format'
done
echo "--- runner dir"; ls -la "$R"; ls -la "$R/Frameworks" 2>&1 | head -30; ls -la "$R/PlugIns/LaunchUITests.xctest" "$R/PlugIns/LaunchUITests.xctest/Frameworks" 2>&1 | head -30
echo "=== INIX-186 TEST"
for f in "$P"/*.xctestrun; do to 600 xcodebuild test-without-building -xctestrun "$f" -destination "id=$U" 2>&1 | tail -30; echo "exit ${PIPESTATUS[0]}"; done
xcrun simctl shutdown "$U"; xcrun simctl delete "$U"
echo "=== INIX-186 END"
