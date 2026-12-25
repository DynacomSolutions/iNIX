#!/bin/bash
# 2.INIX-506: (1) VoiceOver on 5 freshly booted simulators (moveForward attempts, moveIn/moveOut with AXSettings.voiceOverNavigationStyle values, audit variants);
# (2) the same audit against an Xcode-built UIProbe.app (examples/xctest-runner-ref), to tell a Linux-host problem from an environment one.
# Workflow xctest-oracle.yml job xctest-oracle27. Results print between markers; always exits 0.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }
W="${RUNNER_TEMP:-/tmp}/inix506c"; rm -rf "$W"; mkdir -p "$W/a"; tar -C "$W/a" -xzf examples/xctest-oracle/bundles-avail.tar.gz
H="$W/a/iossimulator/UIProbe.app"; DEV="$(xcode-select -p)"
echo "=== INIX-506C HOST"; xcodebuild -version
T=UITests; P="$W/p"; D="$P/Debug-iphonesimulator"; R="$D/$T-Runner.app"
python3 -I scripts/xctest/uitest_layout.py --host-app "$H" --xctest "$H/PlugIns/$T.xctest" --xcode "$DEV" --out "$P"
sign() { for f in "$R"/Frameworks/*.framework "$R"/Frameworks/*.dylib "$R/PlugIns/$T.xctest" "$R" "$D/UIProbe.app"; do codesign --force --sign - --timestamp=none "$f" 2>&1 | tail -1; done; }
sign
for i in 1 2 3 4 5; do
  echo "=== INIX-506C FRESH $i"
  U=$(to 120 scripts/xctest/sim_create.sh inix-506c-$i); to 180 xcrun simctl boot "$U"; to 300 xcrun simctl bootstatus "$U" -b >/dev/null 2>&1
  to 420 xcodebuild test-without-building -xctestrun "$P/$T.xctestrun" -destination "id=$U" >"$W/vo$i.log" 2>&1; echo "xcodebuild exit $?"
  grep -E "INIX506|Test Case.*(passed|failed)|TEST EXECUTE" "$W/vo$i.log" | cut -c1-330
  to 120 xcrun simctl shutdown "$U"; to 120 xcrun simctl delete "$U"
done
echo "=== INIX-506C XCODEAPP"
U=$(to 120 scripts/xctest/sim_create.sh inix-506c-x); to 180 xcrun simctl boot "$U"; to 300 xcrun simctl bootstatus "$U" -b >/dev/null 2>&1
to 900 xcodebuild build-for-testing -project examples/xctest-runner-ref/Ref.xcodeproj -scheme UIProbe -destination "id=$U" -derivedDataPath "$W/dd" ONLY_ACTIVE_ARCH=YES 2>&1 | tail -3
X="$W/dd/Build/Products/Debug-iphonesimulator/UIProbe.app"; ls "$X" | head
rm -rf "$D/UIProbe.app"; cp -R "$X" "$D/UIProbe.app"; sign
to 420 xcodebuild test-without-building -xctestrun "$P/$T.xctestrun" -destination "id=$U" -only-testing:UITests/testAuditDefault -only-testing:UITests/testAuditAfterSettle >"$W/x.log" 2>&1; echo "xcodebuild exit $?"
grep -E "INIX506|Test Case.*(passed|failed)|TEST EXECUTE|error" "$W/x.log" | cut -c1-330 | head -30
to 120 xcrun simctl shutdown "$U"; to 120 xcrun simctl delete "$U"
echo "=== INIX-506C END"
