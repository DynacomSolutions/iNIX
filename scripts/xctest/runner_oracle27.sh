#!/bin/bash
# 10.INIX-495: the 2.INIX-186 UI-test runner assembled on Linux, for tvOS, watchOS and macOS, on the Xcode 27 runner (workflow runtime-sim.yml, xctest_runners input).
# Per target: print the XCTRunner template of the platform, assemble the layout with scripts/xctest/uitest_layout.py from examples/xctest-runner/inputs-<target>.tar.gz
# (host app and test bundles built on Linux and signed ad hoc there by scripts/xctest/linux_sign.py with rcodesign), then run `xcodebuild test-without-building -xctestrun`.
# Variant A: everything is re-signed with codesign (as runner_oracle.sh). Variant B: the Linux signatures on the host app and test bundle are kept; only the Apple files
# (runner, frameworks, dylib) are signed here. INIX_495_TARGETS and INIX_495_VARIANTS select a subset. Results print between markers; exits 1 if a VERDICT line is FAIL (2.INIX-539; variant C is a diagnostic and has none).
set +e
cd "$(dirname "$0")/../.." || exit 1
. scripts/xctest/verdict.sh
W="${RUNNER_TEMP:-/tmp}/inix495"; rm -rf "$W"; mkdir -p "$W"
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }   # to SECONDS CMD...
DEV="$(xcode-select -p)"
echo "=== INIX-495 HOST"; sw_vers; xcodebuild -version
for T in ${INIX_495_TARGETS:-tvos watchos macos}; do
  case $T in
    tvos) PF=AppleTVSimulator.platform; CF=Debug-appletvsimulator; PL=tvOS;;
    watchos) PF=WatchSimulator.platform; CF=Debug-watchsimulator; PL=watchOS;;
    macos) PF=MacOSX.platform; CF=Debug; PL=macOS;;
  esac
  echo "=== INIX-495 $T TEMPLATE"
  AG="$DEV/Platforms/$PF/Developer/Library/Xcode/Agents"; ls -la "$AG" 2>&1 | head -20
  TP="$AG/XCTRunner.app"; (cd "$TP" 2>/dev/null && find . | sort | head -40)
  if [ $T = macos ]; then TI="$TP/Contents/Info.plist"; TX="$TP/Contents/MacOS/XCTRunner"; else TI="$TP/Info.plist"; TX="$TP/XCTRunner"; fi
  plutil -p "$TI" 2>&1 | head -50; lipo -info "$TX" 2>&1
  otool -l "$TX" 2>&1 | grep -E -A3 'LC_RPATH|LC_BUILD_VERSION' | grep -E 'path|platform|minos|sdk'; otool -L "$TX" 2>&1 | sed 1d
  codesign -dvv "$TP" 2>&1 | grep -E 'Identifier|Signature|Authority|Format'
  mkdir -p "$W/$T/in"; tar -C "$W/$T/in" -xzf "examples/xctest-runner/inputs-$T.tar.gz"
  case $T in tvos) TAS=TVLab;; watchos) TAS=WatchLab;; macos) TAS="UIProbeHost MacLab";; esac   # the apps the UI test drives (INIX_TARGET_APP_ID in the .xctestrun)
  XH="$W/$T/in/UIProbe.app"; if [ $T = macos ]; then XT="$XH/Contents/PlugIns/LaunchUITests.xctest"; else XT="$XH/PlugIns/LaunchUITests.xctest"; fi
  echo "--- Linux (rcodesign) signatures, verified by codesign"
  codesign --verify --deep --strict "$XT" 2>&1 | tail -2; echo "xctest verify exit ${PIPESTATUS[0]}"
  codesign --verify --deep --strict "$H" 2>&1 | tail -2; echo "app verify exit ${PIPESTATUS[0]}"
  codesign -dvv "$XT" 2>&1 | grep -E 'Identifier|Signature|Format|CodeDirectory'
  AQUA=""
  if [ "$INIX_495_AQUA" = true ]; then
    AQUA="sudo -n launchctl asuser $(id -u) sudo -n -E -u $(id -un) -H"; $AQUA true || { echo "aqua wrapper refused; running in the runner session"; AQUA=""; }
    echo "session: $(launchctl managername); wrapped: $($AQUA launchctl managername)"
  fi
  if [ $T = macos ]; then
    echo "--- UI automation"; DevToolsSecurity -status 2>&1; sudo -n DevToolsSecurity -enable 2>&1 | tail -2
    sudo -n automationmodetool enable-automationmode-without-authentication 2>&1 | tail -3; automationmodetool 2>&1 | tail -4
  fi
  if [ $T = macos ]; then DEST="platform=macOS,arch=arm64"; U=""; else
    U=$(to 120 scripts/xctest/sim_create.sh inix-495-$T $PL); echo "udid $U"; DEST="id=$U"
    to 180 xcrun simctl boot "$U"; to 300 xcrun simctl bootstatus "$U" -b >/dev/null 2>&1; echo "bootstatus exit $?"
  fi
  for TA in $TAS; do H="$W/$T/in/$TA.app"
  echo "--- target $TA: Linux (rcodesign) signature"; codesign --verify --deep --strict --verbose=2 "$H" 2>&1 | tail -3; echo "target verify exit ${PIPESTATUS[0]}"
  for V in ${INIX_495_VARIANTS:-A B}; do
    echo "=== INIX-495 $T $TA VARIANT $V"
    P="$W/$T/p$V-$TA"; D="$P/$CF"; R="$D/LaunchUITests-Runner.app"; [ $T = macos ] && B="$R/Contents" || B="$R"
    KEEP=""; [ $V = B ] && KEEP="--keep-signatures"
    python3 -I scripts/xctest/uitest_layout.py --target $T $KEEP --host-app "$H" --xctest "$XT" --xcode "$DEV" --out "$P" 2>&1 | tail -8
    (cd "$P" && find . -not -path '*/Headers/*' -not -path '*/Modules/*' | sort | head -80)
    echo "--- sign"
    for f in "$B"/Frameworks/*.framework "$B"/Frameworks/*.dylib; do codesign --force --sign - --timestamp=none "$f" 2>&1 | tail -1; done
    if [ $V = A ]; then
      codesign --force --sign - --timestamp=none "$B/PlugIns/LaunchUITests.xctest" 2>&1 | tail -1
      codesign --force --sign - --timestamp=none "$R" 2>&1 | tail -1
      codesign --force --deep --sign - --timestamp=none "$D/$TA.app" 2>&1 | tail -1
    else
      codesign --force --sign - --timestamp=none "$R" 2>&1 | tail -1
    fi
    codesign --verify --deep --strict "$R" 2>&1 | tail -2; echo "runner verify exit ${PIPESTATUS[0]}"
    codesign --verify --deep --strict "$D/$TA.app" 2>&1 | tail -2; echo "app verify exit ${PIPESTATUS[0]}"
    if [ $T = macos ]; then
      echo "--- direct launch of the target executable"; E=$(ls "$D/$TA.app"/Contents/MacOS/* | head -1); (to 6 "$E" >/dev/null 2>&1; echo "direct exit $?")
    fi
    echo "--- xctestrun"; plutil -convert xml1 -o - "$P/LaunchUITests.xctestrun" | grep -E "TestHostPath|TestBundlePath|UITargetAppPath|DYLD_" | head
    echo "--- test"
    to 420 $AQUA xcodebuild test-without-building -xctestrun "$P/LaunchUITests.xctestrun" -destination "$DEST" >"$W/$T-$TA-$V.log" 2>&1; X=$?; echo "xcodebuild exit $X"; verdict "$T $TA variant $V" $X "$W/$T-$TA-$V.log"
    grep -v -E "^\s*$" "$W/$T-$TA-$V.log" | tail -45
  done
  done
  if [ $T = macos ]; then
    echo "=== INIX-495 macos VARIANT C (stock app, same runner: tells a VM limit from the lab app)"
    echo "console: $(stat -f %Su /dev/console)"; who 2>&1 | head -3; launchctl managername; pgrep -l -u "$(id -u)" 'Finder|Dock|WindowServer|loginwindow' | head
    P="$W/$T/pA-MacLab"; cp "$P/LaunchUITests.xctestrun" "$P/C.xctestrun"
    plutil -replace LaunchUITests.TestingEnvironmentVariables.INIX_TARGET_APP_ID -string com.apple.TextEdit "$P/C.xctestrun" 2>&1
    to 420 $AQUA xcodebuild test-without-building -xctestrun "$P/C.xctestrun" -destination "platform=macOS,arch=arm64" >"$W/macos-C.log" 2>&1; echo "xcodebuild exit $?"
    grep -v -E "^\s*$" "$W/macos-C.log" | tail -30
    to 20 $AQUA osascript -e 'tell application "System Events" to get name of every process whose background only is false' 2>&1 | head -3
  fi
  if [ -n "$U" ]; then to 120 xcrun simctl shutdown "$U"; to 120 xcrun simctl delete "$U"; fi
done
echo "=== INIX-495 END"
exit $V_FAIL
