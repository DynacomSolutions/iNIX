#!/bin/bash
# 3.INIX-078 end to end: build examples/swiftpm-resources with the patched Swift Build (3.INIX-077 patches plus 0004) for the iOS device and simulator,
# assert the bundle against the standalone tools, sign the executable ad hoc, then build four broken copies and require each explicit diagnostic.
# Env: S (scratch, default .data/.../scratch/inix-078), SWIFT_BUILD_BIN (patched swift-build), SWIFT_SDKS_PATH (make_swift_sdk.py output),
#      DEVELOPER_DIR (make_developer_dir.py --standins output), INIX_VIRAPTOR_ACTOOL, INIX_RCODESIGN. Results: $S/e2e-*.json, logs $S/logs.
set -u
D=${D:-${INIX_DATA:-$HOME/.inix}}; S=${S:-$D/scratch/inix-078}
H=$(cd "$(dirname "$0")" && pwd); R=$H/../../..
export PATH=$D/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin:$PATH
export DEVELOPER_DIR INIX_VIRAPTOR_ACTOOL INIX_RCODESIGN
mkdir -p "$S/logs"; rc=0
build() {  # NAME PKGDIR SDK
  echo "$SWIFT_BUILD_BIN --swift-sdk $3 --swift-sdks-path $SWIFT_SDKS_PATH --scratch-path $S/b-$1 --build-system swiftbuild -c debug -j 4 -v" > "$S/logs/$1.cmd"
  (cd "$2" && systemd-run --user --scope -q -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M timeout 900 nice -n19 \
    "$SWIFT_BUILD_BIN" --swift-sdk "$3" --swift-sdks-path "$SWIFT_SDKS_PATH" --scratch-path "$S/b-$1" --build-system swiftbuild -c debug -j 4 -v) > "$S/logs/$1.log" 2>&1
}
rm -rf "$S/pkg"; cp -r "$R/examples/swiftpm-resources" "$S/pkg"
while read -r n sdk dir; do
  rm -rf "$S/b-$n" "$S/assert-$n"; build "$n" "$S/pkg" "$sdk"; echo "$n build rc=$?"
  rm -f "$S/e2e-$n.json"
  if python3 -I "$H/e2e_assert.py" --log "$S/logs/$n.log" --bundle "$S/b-$n/out/Products/$dir/swiftpm-resources_ResApp.bundle" --dev "$DEVELOPER_DIR" \
      --work "$S/assert-$n" --json "$S/e2e-$n.json" > "$S/logs/assert-$n.log" 2>&1; then echo "$n assertions ok"; else echo "$n ASSERT FAILED"; tail -3 "$S/logs/assert-$n.log"; rc=1; fi
done <<'L'
ios arm64-apple-ios Debug-iphoneos
sim arm64-apple-ios-simulator Debug-iphonesimulator
L
# signing: the ad-hoc codesign stand-in on the linked executable, and a refusal of any other identity
EXE=$(find "$S/b-ios/out/Products/Debug-iphoneos" -maxdepth 1 -name ResApp -type f | head -1)
mkdir -p "$S/sign"; cp "$EXE" "$S/sign/ResApp"
{ echo "codesign --force --sign - --timestamp=none --generate-entitlement-der $S/sign/ResApp"; "$DEVELOPER_DIR/usr/bin/codesign" --force --sign - --timestamp=none --generate-entitlement-der "$S/sign/ResApp"; echo "rc=$?"
  "$INIX_RCODESIGN" print-signature-info "$S/sign/ResApp"; } > "$S/logs/sign.log" 2>&1
if grep -q "CodeSignatureFlags(ADHOC)" "$S/logs/sign.log"; then echo "sign ok"; else echo "sign FAILED"; rc=1; fi
"$DEVELOPER_DIR/usr/bin/codesign" --force --sign "Apple Development: Nobody" "$S/sign/ResApp" > "$S/logs/sign-neg.log" 2>&1; nrc=$?
if [ "$nrc" -ne 0 ] && grep -q "only the ad-hoc identity" "$S/logs/sign-neg.log"; then echo "sign-neg ok"; else echo "sign-neg FAILED"; rc=1; fi
# SwiftPM native backend, macOS target, debug: it spawns `codesign --force --sign - --entitlements PLIST BINARY` by name (BuildDescription/ProductBuildDescription.swift).
# With DEVELOPER_DIR/usr/bin on PATH the stand-in answers; without it the build fails.
native() {  # NAME PRODUCT SDK PATH
  rm -rf "$S/b-$1"; echo "swift build --build-system native --product $2 --swift-sdk $3 --scratch-path $S/b-$1 -c debug -j 4 -v" > "$S/logs/$1.cmd"
  (cd "$S/pkg" && PATH="$4" systemd-run --user --scope -q -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M timeout 900 nice -n19 \
    swift build --build-system native --product "$2" --swift-sdk "$3" --swift-sdks-path "$SWIFT_SDKS_PATH" --scratch-path "$S/b-$1" -c debug -j 4 -v) > "$S/logs/$1.log" 2>&1
}
native native-mac Plain arm64-apple-macosx "$DEVELOPER_DIR/usr/bin:$PATH"; nrc=$?
"$INIX_RCODESIGN" print-signature-info "$S/b-native-mac/arm64-apple-macosx/debug/Plain" > "$S/logs/native-mac-sig.log" 2>&1
if [ "$nrc" -eq 0 ] && grep -q "CodeSignatureFlags(ADHOC)" "$S/logs/native-mac-sig.log" && grep -q "get-task-allow" "$S/logs/native-mac-sig.log"; then echo "native-mac ok"; else echo "native-mac FAILED"; rc=1; fi
native native-mac-nocodesign Plain arm64-apple-macosx "$PATH"; nrc=$?
if [ "$nrc" -ne 0 ] && grep -q "unable to spawn" "$S/logs/native-mac-nocodesign.log"; then echo "native-mac-nocodesign ok"; else echo "native-mac-nocodesign FAILED"; rc=1; fi
# the native backend spawns none of the resource tools: raw copies, no generated symbols, so the fixture's symbol use does not compile there
native native-ios ResApp arm64-apple-ios "$PATH"; nrc=$?
if [ "$nrc" -ne 0 ] && grep -q "has no member 'localizable'" "$S/logs/native-ios.log"; then echo "native-ios ok"; else echo "native-ios FAILED"; rc=1; fi
# negatives: each must fail the build with the explicit diagnostic and leave no bundle output of the rejected kind
R_=Sources/ResApp/Resources; AF=$R/examples/asset-fixtures/ios.xcassets
neg() {  # NAME PATTERN SETUP...
  n=$1; pat=$2; shift 2; rm -rf "$S/pkg-$n" "$S/b-$n"; cp -r "$R/examples/swiftpm-resources" "$S/pkg-$n"; (cd "$S/pkg-$n" && "$@")
  build "$n" "$S/pkg-$n" arm64-apple-ios; nrc=$?; echo "$n build rc=$nrc"
  if [ "$nrc" -ne 0 ] && grep -q -- "$pat" "$S/logs/$n.log" && { [ -z "${CHECKCAR:-}" ] || [ -z "$(find "$S/b-$n" -name Assets.car 2>/dev/null)" ]; }; then echo "$n ok"; else echo "$n FAILED"; rc=1; fi
}
CHECKCAR=1 neg neg-dataset "error: unsupported asset type '.dataset'" cp -r "$AF/Data-JSON.dataset" $R_/Assets.xcassets/
CHECKCAR=1 neg neg-pdf "error: unsupported image set variant in Vector-PDF.imageset: image format" cp -r "$AF/Vector-PDF.imageset" $R_/Assets.xcassets/
neg neg-storyboard "storyboards (--compilation-directory, --link, .storyboard) are not supported" cp "$R/examples/ib-fixtures/ios/Main.storyboard" $R_/
neg neg-xcstrings "unsupported catalogue version" sed -i 's/"version": "1.0"/"version": "9.9"/' $R_/Localizable.xcstrings
exit $rc
