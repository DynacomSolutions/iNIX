#!/bin/bash
# 2.INIX-386, second run: (1) Swift Testing through xctest's testing-library switch (the first run loaded SwiftTests.xctest but `xctest` ran 0 XCTest tests);
# (2) the VoiceOver UI test from bundles built with the availability shim answering 1 (run.py --shim-yes), so it gets past its #available(27.0) guard on the iOS 27.0 simulator.
# Workflow xctest-oracle.yml, runner=xcode27. Results print between markers; always exits 0.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }
W="${RUNNER_TEMP:-/tmp}/inix386b"; rm -rf "$W"; mkdir -p "$W/a" "$W/b"
tar -C "$W/b" -xzf examples/xctest-oracle/bundles.tar.gz; tar -C "$W/a" -xzf examples/xctest-oracle/bundles-avail.tar.gz; tar -C "$W" -xzf examples/xctest-runner/inputs.tar.gz
echo "=== INIX-386B XCTEST HELP"; xcrun xctest -h 2>&1 | head -30
M="$W/b/macos/UIProbe.app/Contents/PlugIns/SwiftTests.xctest"
codesign --force -s - "$M" 2>&1 | tail -1
echo "=== INIX-386B SWIFTTESTING MACOS"
for args in "--testing-library swift-testing" "-XCTest None --testing-library swift-testing" "--testing-library swift-testing -XCTest None"; do
  echo "--- xctest $args"; to 120 xcrun xctest $args "$M" 2>&1 | tail -30; echo "exit ${PIPESTATUS[0]}"
done
echo "--- swift-testing via swiftpm-testing-helper / swift test absent; nm of the test discovery section"
otool -l "$M/Contents/MacOS/SwiftTests" | grep -E "sectname __swift5_tests|swift5_tests|sectname __swift5_" | head
echo "=== INIX-386B SIM"
U=$(to 120 scripts/xctest/sim_create.sh inix-386b); echo "udid $U"
to 180 xcrun simctl boot "$U"; to 300 xcrun simctl bootstatus "$U" -b >/dev/null 2>&1; echo "bootstatus exit $?"
S="$W/b/iossimulator/UIProbe.app"; DEV="$(xcode-select -p)"; SIMP="$DEV/Platforms/iPhoneSimulator.platform/Developer"; XCT="$SIMP/Library/Xcode/Agents/xctest"
for f in "$S"/PlugIns/*.xctest "$S"; do codesign --force -s - "$f" 2>&1 | tail -1; done
to 120 xcrun simctl install "$U" "$S"
APPC=$(xcrun simctl get_app_container "$U" uk.co.dynacom.inix.uiprobe app)
echo "--- SwiftTests: simctl spawn xctest --testing-library swift-testing"
SIMCTL_CHILD_DYLD_FRAMEWORK_PATH="$SIMP/Library/Frameworks:$SIMP/Library/PrivateFrameworks" SIMCTL_CHILD_DYLD_LIBRARY_PATH="$SIMP/usr/lib" \
  to 180 xcrun simctl spawn "$U" "$XCT" --testing-library swift-testing "$APPC/PlugIns/SwiftTests.xctest" 2>&1 | tail -30; echo "exit ${PIPESTATUS[0]}"
echo "=== INIX-386B VOICEOVER"
H="$W/a/iossimulator/UIProbe.app"; T=UITests
P="$W/p"; D="$P/Debug-iphonesimulator"; R="$D/$T-Runner.app"
python3 -I scripts/xctest/uitest_layout.py --host-app "$H" --xctest "$H/PlugIns/$T.xctest" --xcode "$DEV" --out "$P"
for f in "$R"/Frameworks/*.framework "$R"/Frameworks/*.dylib "$R/PlugIns/$T.xctest" "$R" "$D/UIProbe.app"; do codesign --force --sign - --timestamp=none "$f" 2>&1 | tail -1; done
to 900 xcodebuild test-without-building -xctestrun "$P/$T.xctestrun" -destination "id=$U" >"$W/vo.log" 2>&1; echo "xcodebuild exit $?"
grep -v -E "^\s*$" "$W/vo.log" | tail -80
to 120 xcrun simctl shutdown "$U"; to 120 xcrun simctl delete "$U"
echo "=== INIX-386B END"
