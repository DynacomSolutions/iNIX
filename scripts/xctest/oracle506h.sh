#!/bin/bash
# 2.INIX-506: final VoiceOver run. 4 fresh simulators; each runs the whole UITests class (the setUp writes AXSVoiceOverNavigationStyle=1): moveForward attempts for the
# default, settle-8-seconds and enable-first variants, moveIn/moveOut, and the audit. Workflow xctest-oracle.yml job xctest-oracle27. Always exits 0.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }
W="${RUNNER_TEMP:-/tmp}/inix506h"; rm -rf "$W"; mkdir -p "$W/a"; tar -C "$W/a" -xzf examples/xctest-oracle/bundles-avail.tar.gz
H="$W/a/iossimulator/UIProbe.app"; DEV="$(xcode-select -p)"
T=UITests; P="$W/p"; D="$P/Debug-iphonesimulator"; R="$D/$T-Runner.app"
python3 -I scripts/xctest/uitest_layout.py --host-app "$H" --xctest "$H/PlugIns/$T.xctest" --xcode "$DEV" --out "$P"
for f in "$R"/Frameworks/*.framework "$R"/Frameworks/*.dylib "$R/PlugIns/$T.xctest" "$R" "$D/UIProbe.app"; do codesign --force --sign - --timestamp=none "$f" 2>&1 | tail -1; done
echo "=== INIX-506H HOST"; xcodebuild -version
for i in 1 2 3; do
  echo "=== INIX-506H FRESH $i"
  U=$(to 120 scripts/xctest/sim_create.sh inix-506h-$i); to 180 xcrun simctl boot "$U"; to 300 xcrun simctl bootstatus "$U" -b >/dev/null 2>&1
  scripts/xctest/sim_voiceover_groups.sh "$U"
  to 900 xcodebuild test-without-building -xctestrun "$P/$T.xctestrun" -destination "id=$U" >"$W/h$i.log" 2>&1; echo "xcodebuild exit $?"
  grep -E "INIX506 (enable|moveForward|variant|moveIn|moveOut|currentSpeech|audit)|Test Case.*(passed|failed|skipped)|TEST EXECUTE" "$W/h$i.log" | cut -c1-300
  to 120 xcrun simctl shutdown "$U"; to 120 xcrun simctl delete "$U"
done
echo "=== INIX-506H END"
