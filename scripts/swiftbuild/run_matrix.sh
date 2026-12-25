#!/bin/bash
# Build the control package (mini1) and examples/swiftpm-sample for macOS arm64, iOS device and iOS simulator with
# the patched Swift Build, then assert Mach-O fields. SKIP_BUILD=1 only verifies existing products.
# Needs: S (scratch), SWIFT_BUILD_BIN (patched swift-build), SWIFT_SDKS_PATH (make_swift_sdk.py output),
# DEVELOPER_DIR (make_developer_dir.py --stubs output), packages at $S/mini1 and $S/sample.
set -u
D=${D:-${INIX_DATA:-$HOME/.inix}}; S=${S:-$D/scratch/inix-077}
H=$(cd "$(dirname "$0")" && pwd)
export PATH=$D/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin:$PATH
export SWIFT_BUILD_BIN SWIFT_SDKS_PATH
rc=0
while read -r n pkg sdk cfg dir platform minos exe; do
  [ -n "${SKIP_BUILD:-}" ] || "$H/cell.sh" "$n" "$S/$pkg" "$sdk" "$cfg" DEVELOPER_DIR="$DEVELOPER_DIR"
  echo "== $n ($sdk $cfg)"
  python3 -I "$H/verify_macho.py" "$S/b-$n/out/Products/$dir/$exe" --objdump llvm-objdump --platform "$platform" --minos "$minos" | sed "s#$S#\$S#" || rc=1
  echo "SwiftAutolinkExtract tasks in log: $(grep -c SwiftAutolinkExtract "$S/logs/$n.log")"
done <<'L'
f-mini-mac mini1 arm64-apple-macosx debug Debug macos 12.0 App
f-mini-ios mini1 arm64-apple-ios debug Debug-iphoneos ios 15.0 App
f-mini-sim mini1 arm64-apple-ios-simulator debug Debug-iphonesimulator iossimulator 15.0 App
f-sample-mac sample arm64-apple-macosx debug Debug macos 14.0 SampleCLI
f-sample-ios sample arm64-apple-ios debug Debug-iphoneos ios 17.0 SampleCLI
f-sample-sim sample arm64-apple-ios-simulator debug Debug-iphonesimulator iossimulator 17.0 SampleCLI
f-sample-mac-rel sample arm64-apple-macosx release Release macos 14.0 SampleCLI
f-sample-ios-rel sample arm64-apple-ios release Release-iphoneos ios 17.0 SampleCLI
f-sample-sim-rel sample arm64-apple-ios-simulator release Release-iphonesimulator iossimulator 17.0 SampleCLI
L
exit $rc
