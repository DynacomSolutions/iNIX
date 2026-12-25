#!/bin/bash
# 2.INIX-506: strings around the "requires VoiceOver Navigation Style" message in the simulator dyld cache, to see which module and preference it uses. Always exits 0.
set +e
RT="/Volumes/Xcode/Runtimes/iOS 27.0.simruntime/Contents/Resources/RuntimeRoot"
echo "=== INIX-506F CONTEXT"
for c in "$RT"/System/Library/Caches/com.apple.dyld/dyld_sim_shared_cache_arm64 "$RT"/System/Library/Caches/com.apple.dyld/dyld_sim_shared_cache_arm64.01; do
  perl -e 'alarm 900; exec @ARGV' strings -a -t d "$c" > "${RUNNER_TEMP:-/tmp}/s.txt"
  n=$(grep -n "requires VoiceOver Navigation Style" "${RUNNER_TEMP:-/tmp}/s.txt" | head -1 | cut -d: -f1)
  [ -n "$n" ] && { echo "cache $c line $n"; sed -n "$((n-60)),$((n+60))p" "${RUNNER_TEMP:-/tmp}/s.txt" | cut -c1-200; }
done
echo "=== INIX-506F END"
