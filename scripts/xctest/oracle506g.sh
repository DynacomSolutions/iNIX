#!/bin/bash
# 2.INIX-506: write com.apple.VoiceOverTouch AXSVoiceOverNavigationStyle (integer) into the simulator before the app launches, for each value, then run the VoiceOver test.
# Workflow xctest-oracle.yml job xctest-oracle27. Always exits 0.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }
W="${RUNNER_TEMP:-/tmp}/inix506g"; rm -rf "$W"; mkdir -p "$W/a"; tar -C "$W/a" -xzf examples/xctest-oracle/bundles-avail.tar.gz
H="$W/a/iossimulator/UIProbe.app"; DEV="$(xcode-select -p)"
T=UITests; P="$W/p"; D="$P/Debug-iphonesimulator"; R="$D/$T-Runner.app"
python3 -I scripts/xctest/uitest_layout.py --host-app "$H" --xctest "$H/PlugIns/$T.xctest" --xcode "$DEV" --out "$P"
for f in "$R"/Frameworks/*.framework "$R"/Frameworks/*.dylib "$R/PlugIns/$T.xctest" "$R" "$D/UIProbe.app"; do codesign --force --sign - --timestamp=none "$f" 2>&1 | tail -1; done
for v in 1 2 3; do
  echo "=== INIX-506G STYLE $v"
  U=$(to 120 scripts/xctest/sim_create.sh inix-506g-$v); to 180 xcrun simctl boot "$U"; to 300 xcrun simctl bootstatus "$U" -b >/dev/null 2>&1
  to 60 xcrun simctl spawn "$U" defaults write com.apple.VoiceOverTouch AXSVoiceOverNavigationStyle -int $v
  to 60 xcrun simctl spawn "$U" defaults read com.apple.VoiceOverTouch AXSVoiceOverNavigationStyle
  to 420 xcodebuild test-without-building -xctestrun "$P/$T.xctestrun" -destination "id=$U" -only-testing:UITests/UITests/testVoiceOverNavigation >"$W/g$v.log" 2>&1; echo "xcodebuild exit $?"
  grep -E "INIX506 (enable|moveForward attempts|moveIn|moveOut|currentSpeech|moveBackward)|Test Case.*(passed|failed)" "$W/g$v.log" | grep -v "style [0-9A-Za-z]* \|with style" | cut -c1-300 | head -12
  to 120 xcrun simctl shutdown "$U"; to 120 xcrun simctl delete "$U"
done
echo "=== INIX-506G END"
