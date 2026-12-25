#!/bin/bash
# 10.INIX-683: actool's icns for the make_oracle_683.py probe sets (macOS app icons scaled from grey, grey-alpha, palette, 16-bit and gAMA 1.0 sources, 1024-pixel chains and border stripes) plus the same sources scaled by the
# public Core Image filter CILanczosScaleTransform (ci_scale_669.swift). Black box only: runs actool and prints its outputs. Runs via
# xctest-oracle.yml on Xcode 26 and 27; always exits 0.
set +e
cd "$(dirname "$0")/../.." || exit 1
W="${RUNNER_TEMP:-/tmp}/inix683"; rm -rf "$W"; mkdir -p "$W/out"
echo "=== INIX-544 HOST"; sw_vers; xcodebuild -version
python3 -I scripts/assets/make_oracle_683.py "$W/in" || exit 0
pf() { echo "=====BEGIN-FILE $2 $(shasum -a 256 "$1" | cut -c1-64) $(stat -f %z "$1")====="; base64 -b 100 < "$1"; echo "=====END-FILE $2====="; }
for N in $(cat "$W/in/cases.txt"); do
  O="$W/out/$N"; mkdir -p "$O"
  xcrun actool "$W/in/$N/Assets.xcassets" --compile "$O" --output-partial-info-plist "$O/partial.plist" --app-icon AppIcon --enable-on-demand-resources NO \
    --development-region en --target-device mac --minimum-deployment-target 12.0 --platform macosx --output-format human-readable-text --notices --warnings --errors > "$O/stdout.txt" 2>&1 || echo "actool $N exit $?"
  echo "--- $N: $(head -c 600 "$O/stdout.txt" | tr '\n' ' ')"
  [ -f "$O/AppIcon.icns" ] && pf "$O/AppIcon.icns" "$N.icns"
done
cd "$W/in" && mkdir -p ci && xcrun swiftc -O -o "$W/ci_scale" "$OLDPWD/scripts/assets/ci_scale_669.swift" && "$W/ci_scale" ci_jobs.tsv
# one printed file per output, gzipped: one large ci.tgz lost log lines on Xcode 26 (round 6, run 41925248077)
for F in ci/*; do gzip -9c "$F" > "$W/one.gz" && pf "$W/one.gz" "$(basename "$F").gz"; done
echo "=== INIX-544 END"
