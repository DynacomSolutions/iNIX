#!/bin/bash
# 2.INIX-506, probe: find the VoiceOver Navigation Style preference of the iOS 27.0 simulator runtime by searching the runtime's own files for the key and the error text.
# Workflow xctest-oracle.yml job xctest-oracle27. Results print between markers; always exits 0.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }
RT="/Volumes/Xcode/Runtimes/iOS 27.0.simruntime/Contents/Resources/RuntimeRoot"
echo "=== INIX-506 RUNTIME"; ls "$RT/System/Library/dyld" 2>&1 | head; ls "$RT/System/Library/AccessibilityBundles" 2>&1 | head -3
echo "=== INIX-506 STRINGS CACHE"
for c in "$RT"/System/Library/dyld/dyld_sim_shared_cache_arm64e "$RT"/System/Library/dyld/dyld_shared_cache_arm64e; do [ -f "$c" ] && { echo "cache $c"; to 600 strings -a "$c" | grep -E -i "NavigationStyle|requires VoiceOver Navigation|VoiceOverTouchNavigation|NavStyle|GroupNavigation|ScreenReaderNavigation" | sort -u | head -60; }; done
echo "=== INIX-506 STRINGS FILES"
to 600 grep -rl -a -i "NavigationStyle" "$RT/System/Library" "$RT/usr" "$RT/Developer" 2>/dev/null | head -30
echo "=== INIX-506 XCTEST FRAMEWORKS"
DEV="$(xcode-select -p)/Platforms/iPhoneSimulator.platform/Developer"
for f in "$DEV"/Library/Frameworks/XCUIAutomation.framework/XCUIAutomation "$DEV"/Library/PrivateFrameworks/XCTAutomationSupport.framework/XCTAutomationSupport "$DEV"/Library/PrivateFrameworks/XCTestSupport.framework/XCTestSupport; do echo "-- $f"; strings -a "$f" | grep -i -E "navigation ?style|groups" | sort -u | head -20; done
echo "=== INIX-506 END"
