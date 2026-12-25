#!/bin/bash
# 2.INIX-186: assemble the UI-test runner app layout and .xctestrun with scripts/xctest/uitest_layout.py from the Linux-built host app and LaunchUITests.xctest
# (examples/xctest-runner/inputs.tar.gz, from scripts/xctest/run.py --only iossimulator), sign it ad hoc, and run it with `xcodebuild test-without-building -xctestrun`
# on an iOS simulator. Runs only on the macOS VM (workflow xctest-oracle.yml, input script); the runner executable and test frameworks come from the VM's Xcode.
# Results print between markers; always exits 0 so every step reports.
set +e
cd "$(dirname "$0")/../.." || exit 1
W="${RUNNER_TEMP:-/tmp}/inix186"; rm -rf "$W"; mkdir -p "$W"; tar -C "$W" -xzf examples/xctest-runner/inputs.tar.gz
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }   # to SECONDS CMD...
echo "=== INIX-186 HOST"; sw_vers; xcodebuild -version
echo "=== INIX-186 ASSEMBLE"
python3 -I scripts/xctest/uitest_layout.py --host-app "$W/UIProbe.app" --xctest "$W/UIProbe.app/PlugIns/LaunchUITests.xctest" --xcode "$(xcode-select -p)" --out "$W/products"
P="$W/products"; D="$P/Debug-iphonesimulator"; R="$D/LaunchUITests-Runner.app"
(cd "$P" && find . | sort)
echo "=== INIX-186 SIGN"
for f in "$R"/Frameworks/*.framework "$R"/Frameworks/*.dylib "$R/PlugIns/LaunchUITests.xctest" "$R" "$D/UIProbe.app"; do
  codesign --force --sign - --timestamp=none "$f" 2>&1 | tail -1
done
codesign --verify --deep --strict "$R" 2>&1 | tail -2; echo "verify exit $?"
echo "=== INIX-186 XCTESTRUN"; plutil -convert xml1 -o - "$P/LaunchUITests.xctestrun"
echo "=== INIX-186 TEST"
echo "--- devices before"; to 60 xcrun simctl list devices | head -30
U=$(to 120 scripts/xctest/sim_create.sh inix-186); echo "udid $U"
echo "--- boot"; to 180 xcrun simctl boot "$U"; echo "exit $?"; to 300 xcrun simctl bootstatus "$U" -b >/dev/null 2>&1; echo "bootstatus exit $?"
to 600 xcodebuild test-without-building -xctestrun "$P/LaunchUITests.xctestrun" -destination "id=$U" >"$W/test.log" 2>&1; echo "exit $?"; tail -40 "$W/test.log"
to 120 xcrun simctl shutdown "$U"; to 120 xcrun simctl delete "$U"
echo "=== INIX-186 END"
