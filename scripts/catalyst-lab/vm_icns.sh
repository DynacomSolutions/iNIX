#!/bin/bash
# 10.INIX-544: Xcode's actool icns for the template probes only (grey and single-channel ramps, source mapping), icns and no car in the log. Runs via xctest-oracle.yml on Xcode 26 and 27; always exits 0.
set +e
cd "$(dirname "$0")/../.." || exit 1
R="$PWD"; W="${RUNNER_TEMP:-/tmp}/inix544i"; rm -rf "$W"; mkdir -p "$W/in" "$W/out"
echo "=== INIX-544 HOST"; sw_vers; xcodebuild -version
python3 -I scripts/catalyst-lab/probes.py "$W/in" --only ${INIX_ICNS_ONLY:-r,a} || exit 0
for P in "$W"/in/*.xcassets; do
  N=$(basename "$P" .xcassets); O="$W/out/$N"; mkdir -p "$O"
  xcrun actool "$P" --compile "$O" --platform macosx --ui-framework-family uikit --target-device ipad --minimum-deployment-target 26.0 --app-icon AppIcon --output-partial-info-plist "$O/partial.plist" \
    --output-format human-readable-text --notices --warnings --errors > "$O/stdout.txt" 2>&1 || echo "actool $N exit $?"
  echo "--- $N: $(head -c 400 "$O/stdout.txt" | tr '\n' ' ')"
  [ -f "$O/AppIcon.icns" ] && { echo "=====BEGIN-FILE $N-AppIcon.icns $(shasum -a 256 "$O/AppIcon.icns" | cut -c1-64) $(stat -f %z "$O/AppIcon.icns")====="; base64 -b 100 < "$O/AppIcon.icns"; echo "=====END-FILE $N-AppIcon.icns====="; }
done
echo "=== INIX-544 END"
