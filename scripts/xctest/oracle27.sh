#!/bin/bash
# 2.INIX-386: the 2.INIX-195 oracle (XCTest, Swift Testing, XCUITest bundles on macOS and a simulator) plus the 2.INIX-186 runner layout, on the Xcode 27 runner
# (workflow xctest-oracle.yml, runner=xcode27). The VoiceOver UI test (UITests.xctest, XCUIVoiceOverService) runs from a Linux-assembled runner on a 27.0 iOS simulator.
# Results print between markers; always exits 0 so every step reports.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }   # to SECONDS CMD...
echo "=== INIX-386 XCODE"; xcode-select -p; ls "$(xcode-select -p)/Platforms/iPhoneSimulator.platform/Developer/Library/Xcode/Agents" 2>&1
bash scripts/xctest/oracle_run.sh 2>&1
W="${RUNNER_TEMP:-/tmp}/inix386"; rm -rf "$W"; mkdir -p "$W/b"
tar -C "$W/b" -xzf examples/xctest-oracle/bundles.tar.gz; tar -C "$W" -xzf examples/xctest-runner/inputs.tar.gz
H="$W/b/iossimulator/UIProbe.app"
cp -R "$W/UIProbe.app/PlugIns/LaunchUITests.xctest" "$H/PlugIns/"
plutil -p "$H/PlugIns/UITests.xctest/Info.plist" | grep -i -E "XCTContainsUITests|CFBundleIdentifier"
plutil -replace XCTContainsUITests -bool true "$H/PlugIns/UITests.xctest/Info.plist"
U=$(to 120 scripts/xctest/sim_create.sh inix-386); echo "udid $U"
to 180 xcrun simctl boot "$U"; to 300 xcrun simctl bootstatus "$U" -b >/dev/null 2>&1; echo "bootstatus exit $?"
for T in UITests LaunchUITests; do
  echo "=== INIX-386 RUNNER $T"
  P="$W/p-$T"; D="$P/Debug-iphonesimulator"; R="$D/$T-Runner.app"
  python3 -I scripts/xctest/uitest_layout.py --host-app "$H" --xctest "$H/PlugIns/$T.xctest" --xcode "$(xcode-select -p)" --out "$P"
  for f in "$R"/Frameworks/*.framework "$R"/Frameworks/*.dylib "$R/PlugIns/$T.xctest" "$R" "$D/UIProbe.app"; do codesign --force --sign - --timestamp=none "$f" 2>&1 | tail -1; done
  codesign --verify --deep --strict "$R" 2>&1 | tail -2; echo "verify exit $?"
  to 900 xcodebuild test-without-building -xctestrun "$P/$T.xctestrun" -destination "id=$U" >"$W/$T.log" 2>&1; echo "xcodebuild exit $?"
  grep -v -E "^\s*$" "$W/$T.log" | tail -60
done
to 120 xcrun simctl shutdown "$U"; to 120 xcrun simctl delete "$U"
echo "=== INIX-386 END"
