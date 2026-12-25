#!/bin/bash
# 2.INIX-506, probe 2: the strings of the simulator's VoiceOver app (vot) and settings bundle around the navigation style key, and of the sim dyld cache.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }
RT="/Volumes/Xcode/Runtimes/iOS 27.0.simruntime/Contents/Resources/RuntimeRoot"
echo "=== INIX-506B VOT"; to 120 strings -a "$RT/System/Library/CoreServices/VoiceOverTouch.app/vot" | grep -i -E "navigation ?style|NavStyle|groups|requires VoiceOver" | sort -u | head -60
echo "=== INIX-506B SETTINGS"; grep -a -i -B1 -A2 "navigationstyle\|Navigation Style" "$RT/System/Library/PreferenceBundles/AccessibilitySettings.bundle/en.lproj/VoiceOverSettings.strings" | head -40
to 120 strings -a "$RT/System/Library/PreferenceBundles/AccessibilitySettings.bundle/AccessibilitySettings" | grep -i -E "navigationstyle|NavStyle|VoiceOverTouch.*Style" | sort -u | head -30
echo "=== INIX-506B CACHE"
for c in "$RT"/System/Library/Caches/com.apple.dyld/dyld_sim_shared_cache_arm64*; do case "$c" in *.map|*.atlas) continue;; esac; echo "cache $c"; to 900 strings -a "$c" | grep -E -i "NavigationStyle|requires VoiceOver Navigation|NavStyle|VoiceOverTouchNavigation" | sort -u | head -60; done
echo "=== INIX-506B END"
