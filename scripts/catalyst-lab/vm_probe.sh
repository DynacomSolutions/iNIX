#!/bin/bash
# 10.INIX-544: Xcode's actool and metal as the oracle for the Linux Catalyst writers. Runs via xctest-oracle.yml (script input) on Xcode 26 and 27; always exits 0.
#  1. actool on every probe catalogue (scripts/catalyst-lab/probes.py) with the command line Xcode uses for Mac Catalyst: --platform macosx --ui-framework-family uikit --target-device ipad,
#     at deployment 26.0 (and 27.0 on Xcode 27); prints Assets.car, AppIcon.icns and the partial Info.plist of each, base64 between markers.
#  2. the Metal Toolchain (xcodebuild -downloadComponent MetalToolchain, a public download) and the two metal commands Swift Build runs, for the macabi target; metallib and air as base64.
set +e
cd "$(dirname "$0")/../.." || exit 1
R="$PWD"; W="${RUNNER_TEMP:-/tmp}/inix544"; rm -rf "$W"; mkdir -p "$W/in" "$W/out"
echo "=== INIX-544 HOST"; sw_vers; uname -m; xcodebuild -version
XV=$(xcodebuild -version | sed -n 's/^Xcode \([0-9]*\).*/\1/p')
MDTS="26.0"; [ "$XV" = 27 ] && MDTS="26.0 27.0"
python3 -I scripts/catalyst-lab/probes.py "$W/in" || exit 0
emit() { # NAME FILE: base64 of one file between markers
  echo "=====BEGIN-FILE $1 $(shasum -a 256 "$2" | cut -c1-64) $(stat -f %z "$2")====="; base64 -b 100 < "$2"; echo "=====END-FILE $1====="
}
for M in $MDTS; do
  for P in "$W"/in/*.xcassets; do
    N=$(basename "$P" .xcassets); O="$W/out/$N-$M"; mkdir -p "$O"
    echo "=== INIX-544 ACTOOL $N $M"
    xcrun actool "$P" --compile "$O" --platform macosx --ui-framework-family uikit --target-device ipad --minimum-deployment-target "$M" --app-icon AppIcon --output-partial-info-plist "$O/partial.plist" \
      --output-format human-readable-text --notices --warnings --errors > "$O/stdout.txt" 2>&1; echo "exit $?"
    head -c 1500 "$O/stdout.txt"
    ls -l "$O" | awk '{print $5, $9}'
    for F in Assets.car AppIcon.icns partial.plist; do [ -f "$O/$F" ] && emit "$N-$M-$F" "$O/$F"; done
  done
done
echo "=== INIX-544 METAL"
if ! xcrun metal --version >/dev/null 2>&1; then echo "--- downloading the Metal Toolchain"; xcodebuild -downloadComponent MetalToolchain 2>&1 | tail -15; fi
xcrun metal --version 2>&1 | head -3; xcrun --find metal
for M in $MDTS; do
  A="$W/out/lab-$M.air"; L="$W/out/lab-$M.metallib"
  xcrun metal -c -target air64-apple-ios$M-macabi -fmetal-math-mode=fast -fmetal-math-fp32-functions=fast -o "$A" -MMD -MT dependencies -MF "$W/out/lab-$M.dat" "$R/examples/ios-ipados-lab/Resources/Lab.metal"; echo "metal -c exit $?"
  xcrun metal -target air64-apple-ios$M-macabi -o "$L" "$A"; echo "metal link exit $?"
  [ -f "$A" ] && emit "lab-$M.air" "$A"; [ -f "$L" ] && emit "lab-$M.metallib" "$L"
  # the `metallib` tool on the same air (4.INIX-532's recipe): no reflection section, what the native writer of 4.INIX-534 produces
  xcrun metallib "$A" -o "$W/out/lab-$M-tool.metallib"; echo "metallib exit $?"; [ -f "$W/out/lab-$M-tool.metallib" ] && emit "lab-$M-tool.metallib" "$W/out/lab-$M-tool.metallib"
  # the same two commands for iOS and macOS, so that the Linux routes are also compared with the platforms they are known for
  for T in "ios$M" "macos$M"; do
    xcrun metal -c -target air64-apple-$T -fmetal-math-mode=fast -fmetal-math-fp32-functions=fast -o "$W/out/$T.air" "$R/examples/ios-ipados-lab/Resources/Lab.metal" && xcrun metal -target air64-apple-$T -o "$W/out/$T.metallib" "$W/out/$T.air" && emit "lab-$T.metallib" "$W/out/$T.metallib"
    xcrun metallib "$W/out/$T.air" -o "$W/out/$T-tool.metallib" && emit "lab-$T-tool.metallib" "$W/out/$T-tool.metallib"
  done
done
echo "=== INIX-544 END"
