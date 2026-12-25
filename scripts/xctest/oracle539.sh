#!/bin/bash
# 2.INIX-539: run the Linux-built UI test bundles (LaunchUITests, UITests) of examples/xctest-oracle/bundles-tvwatch.tar.gz on the tvOS and watchOS 27.0 simulators through
# `xcodebuild test-without-building -xctestrun`, with a runner laid out by scripts/xctest/uitest_layout.py from the Xcode 27 XCTRunner template (as 10.INIX-495 did for the lab apps),
# driving the Linux-built UIProbe host itself. Signed with codesign on the VM (variant A of runner_oracle27.sh). INIX_539_TARGETS selects tvos and/or watchos.
# Workflow xctest-oracle.yml job xctest-oracle27. Prints a VERDICT line per bundle and exits 1 if any is FAIL.
set +e
cd "$(dirname "$0")/../.." || exit 1
. scripts/xctest/verdict.sh
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }
W="${RUNNER_TEMP:-/tmp}/inix539"; rm -rf "$W"; mkdir -p "$W"; tar -C "$W" -xzf examples/xctest-oracle/bundles-tvwatch.tar.gz
DEV="$(xcode-select -p)"; echo "=== INIX-539 HOST"; xcodebuild -version
for T in ${INIX_539_TARGETS:-tvos watchos}; do
  case $T in tvos) PL=tvOS; D=tvsimulator; CF=Debug-appletvsimulator;; watchos) PL=watchOS; D=watchsimulator; CF=Debug-watchsimulator;; esac
  echo "=== INIX-539 $T"
  U=$(to 120 scripts/xctest/sim_create.sh inix-539-$T $PL); echo "udid $U"; to 180 xcrun simctl boot "$U"; to 300 xcrun simctl bootstatus "$U" -b >/dev/null 2>&1; echo "bootstatus exit $?"
  for B in LaunchUITests UITests; do
    echo "--- $T $B"
    H="$W/$D/UIProbe.app"; P="$W/$T-$B"; R="$P/$CF/$B-Runner.app"
    python3 -I scripts/xctest/uitest_layout.py --target $T --host-app "$H" --xctest "$H/PlugIns/$B.xctest" --xcode "$DEV" --out "$P" 2>&1 | tail -4
    for f in "$R"/Frameworks/*.framework "$R"/Frameworks/*.dylib "$R/PlugIns/$B.xctest" "$R"; do codesign --force --sign - --timestamp=none "$f" 2>&1 | tail -1; done
    codesign --force --deep --sign - --timestamp=none "$P/$CF/UIProbe.app" 2>&1 | tail -1
    to 600 xcodebuild test-without-building -xctestrun "$P/$B.xctestrun" -destination "id=$U" >"$W/$T-$B.log" 2>&1; X=$?; echo "xcodebuild exit $X"
    grep -E "INIX506|Test Case|Executed|TEST EXECUTE|error:|XCTAssert|Failed|failed|not supported|unavailable" "$W/$T-$B.log" | cut -c1-300 | tail -40
    verdict "$T $B" $X "$W/$T-$B.log"
  done
  to 120 xcrun simctl shutdown "$U"; to 120 xcrun simctl delete "$U"
done
echo "=== INIX-539 END"
exit $V_FAIL
