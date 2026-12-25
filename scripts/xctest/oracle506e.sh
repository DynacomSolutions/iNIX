#!/bin/bash
# 2.INIX-506: names of the C functions and preference keys behind AXSettings.voiceOverNavigationStyle in the simulator's dyld cache. Always exits 0.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }
RT="/Volumes/Xcode/Runtimes/iOS 27.0.simruntime/Contents/Resources/RuntimeRoot"
echo "=== INIX-506E STRINGS"
for c in "$RT"/System/Library/Caches/com.apple.dyld/dyld_sim_shared_cache_arm64 "$RT"/System/Library/Caches/com.apple.dyld/dyld_sim_shared_cache_arm64.01; do
  to 900 strings -a "$c" | grep -E "AXS[A-Za-z]*(Navigation|Groups|NavStyle)|VoiceOver[A-Za-z]*(Navigation|Groups)[A-Za-z]*$|NavigationStyle(Groups|Flat)|NavigationStyleHonors|style.*[Gg]roups|^[Gg]roups$|^[Ff]lat$|voiceOverNavigationStyle|VoiceOverNavigationStyle|AXSVoiceOverTouchNavigation" | sort -u | head -80
done
echo "=== INIX-506E AXRUNTIME"
for f in "$RT/System/Library/PrivateFrameworks/AccessibilityUtilities.framework/AccessibilityUtilities" "$RT/usr/lib/libAccessibility.dylib" "$RT/System/Library/PrivateFrameworks/AXRuntime.framework/AXRuntime"; do [ -f "$f" ] && { echo "-- $f"; nm -gU "$f" 2>/dev/null | grep -i -E "navigation|groups" | head -20; }; done
echo "=== INIX-506E END"
