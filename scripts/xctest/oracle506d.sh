#!/bin/bash
# 2.INIX-506: navigation style set before VoiceOver is enabled, plus the settings strings that name the styles. Workflow xctest-oracle.yml job xctest-oracle27. Always exits 0.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }
W="${RUNNER_TEMP:-/tmp}/inix506d"; rm -rf "$W"; mkdir -p "$W/a"; tar -C "$W/a" -xzf examples/xctest-oracle/bundles-avail.tar.gz
H="$W/a/iossimulator/UIProbe.app"; DEV="$(xcode-select -p)"
RT="/Volumes/Xcode/Runtimes/iOS 27.0.simruntime/Contents/Resources/RuntimeRoot"
echo "=== INIX-506D STRINGS"; plutil -p "$RT/System/Library/PreferenceBundles/AccessibilitySettings.bundle/en.lproj/VoiceOverSettings.strings" 2>/dev/null | grep -i -E "NAVIGATION_STYLE|Groups|Flat" | head -20
for f in "$RT/System/Library/CoreServices/VoiceOverTouch.app/vot"; do to 120 strings -a "$f" | grep -i -E "^NAVIGATION_STYLE|honorsGroups|isGroupNav" | sort -u | head; done
T=UITests; P="$W/p"; D="$P/Debug-iphonesimulator"; R="$D/$T-Runner.app"
python3 -I scripts/xctest/uitest_layout.py --host-app "$H" --xctest "$H/PlugIns/$T.xctest" --xcode "$DEV" --out "$P"
for f in "$R"/Frameworks/*.framework "$R"/Frameworks/*.dylib "$R/PlugIns/$T.xctest" "$R" "$D/UIProbe.app"; do codesign --force --sign - --timestamp=none "$f" 2>&1 | tail -1; done
U=$(to 120 scripts/xctest/sim_create.sh inix-506d); to 180 xcrun simctl boot "$U"; to 300 xcrun simctl bootstatus "$U" -b >/dev/null 2>&1
echo "=== INIX-506D PREENABLE"
to 600 xcodebuild test-without-building -xctestrun "$P/$T.xctestrun" -destination "id=$U" -only-testing:UITests/UITests/testDumpStyleKey >"$W/p.log" 2>&1; echo "xcodebuild exit $?"
grep -E "INIX506|Test Case.*(passed|failed)|TEST EXECUTE|error:" "$W/p.log" | cut -c1-330 | head -30
echo "--- sim prefs"; to 60 xcrun simctl spawn "$U" defaults read com.apple.Accessibility 2>&1 | head -40
to 120 xcrun simctl shutdown "$U"; to 120 xcrun simctl delete "$U"
echo "=== INIX-506D END"
