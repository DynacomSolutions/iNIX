#!/bin/bash
# 10.INIX-526: verify and launch the Linux-built Mac Catalyst .app on the Mac VM. For each zip in examples/runtime-artefacts matching CatalystLab-*.zip: codesign verify, spctl assess, stapler validate,
# load commands and plists as the Mac sees them, then launch the executable for 8 s (direct, and in the logged-in user's Aqua session when INIX_526_AQUA=true) and report whether it is alive.
# The foreground/UI part is 10.INIX-507. Runs via workflow xctest-oracle.yml (script input) on Xcode 26 and 27. Always exits 0 so every step reports.
set +e
cd "$(dirname "$0")/../.." || exit 1
W="${RUNNER_TEMP:-/tmp}/inix526"; rm -rf "$W"; mkdir -p "$W"
echo "=== INIX-526 HOST"; sw_vers; uname -m; xcodebuild -version; spctl --status; echo "session: $(launchctl managername)"
AQ=""
if [ "$INIX_526_AQUA" = true ]; then U0=$(id -un); AQ="sudo -n launchctl asuser $(id -u) sudo -n -E -u $U0 -H"; $AQ true || { echo "aqua wrapper refused"; AQ=""; }; fi
echo "aqua wrapper: ${AQ:-none}"
for Z in examples/runtime-artefacts/CatalystLab-*.zip; do
  N=$(basename "$Z" .zip); D="$W/$N"; mkdir -p "$D"
  echo "=== INIX-526 APP $N"; shasum -a 256 "$Z"
  ditto -x -k "$Z" "$D"; APP="$D/IOSLab.app"; EXE="$APP/Contents/MacOS/IOSLab"
  echo "--- tree"; (cd "$APP" && find . | sort)
  echo "--- Info.plist"; plutil -p "$APP/Contents/Info.plist"
  echo "--- lipo / file"; lipo -archs "$EXE"; file "$EXE"
  for A in arm64; do echo "--- otool $A"; otool -arch $A -l "$EXE" | grep -A5 -E "LC_BUILD_VERSION|LC_RPATH"; otool -arch $A -hv "$EXE" | tail -2; done
  echo "--- otool -L (arm64)"; otool -arch arm64 -L "$EXE" | head -40
  echo "--- codesign -dvvv"; codesign -dvvv --entitlements - "$APP" 2>&1 | head -50
  echo "--- codesign --verify"; codesign --verify --deep --strict -vvv "$APP" 2>&1; echo "exit $?"
  echo "--- codesign -R (designated requirement)"; codesign -d -r- "$APP" 2>&1 | tail -3
  echo "--- spctl --assess --type execute"; spctl --assess --verbose=4 --type execute "$APP" 2>&1; echo "exit $?"
  echo "--- stapler validate"; xcrun stapler validate "$APP" 2>&1 | tail -3; echo "exit $?"
  echo "--- assetutil"; assetutil -I "$APP/Contents/Resources/Assets.car" 2>&1 | head -40
  echo "--- LaunchServices registration"; /System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$APP" 2>&1 | tail -2; mdls -name kMDItemCFBundleIdentifier -name kMDItemKind -name kMDItemVersion "$APP" 2>&1
  for MODE in direct aqua; do
    [ "$MODE" = aqua ] && [ -z "$AQ" ] && continue
    PFX=""; [ "$MODE" = aqua ] && PFX="$AQ"
    echo "--- launch ($MODE), alive check after 8 s"
    ( $PFX "$EXE" > "$D/$MODE.out" 2>&1 & P=$!; sleep 8
      if kill -0 $P 2>/dev/null; then echo "ALIVE after 8 s (pid $P)"; ps -o pid,state,command -p $P | tail -1; kill $P; sleep 1; kill -9 $P 2>/dev/null; else wait $P; echo "EXITED early with status $?"; fi )
    head -20 "$D/$MODE.out"
  done
  ls ~/Library/Logs/DiagnosticReports 2>/dev/null | grep -i IOSLab | head -3
  echo "--- open -g -j (LaunchServices, hidden), 6 s"
  open -g -j -n -a "$APP" 2>&1; echo "open exit $?"; sleep 6; pgrep -fl "IOSLab.app/Contents/MacOS/IOSLab" && echo "ALIVE via open"; pkill -f "IOSLab.app/Contents/MacOS/IOSLab"
done
echo "=== INIX-526 END"
