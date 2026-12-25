#!/bin/bash
# 3.INIX-151 end to end: examples/xcodeproj-ios-app/App.xcodeproj -> to_pif.py -> `swbuild build` (iOS device and simulator) and require, with the
# 3.INIX-121 and 3.INIX-150 assertions, that Swift Build's CodeSign task signed the `.app` ad hoc through the DEVELOPER_DIR stand-in. No hand-written PIF.
# Env: S (scratch, default .data/.../scratch/inix-151), SWBUILD (patched swbuild, SWBBuildServiceBundle beside it), BUNDLE (Darwin Swift SDK bundle, read only),
#      INIX_RCODESIGN, INIX_VIRAPTOR_ACTOOL, INIX_BITCODE_STRIP. Results: $S/e2e-pif-*.json, logs $S/logs.
set -u
D=${D:-${INIX_DATA:-$HOME/.inix}}; S=${S:-$D/scratch/inix-151}
export XCODE_VERSION_PLIST=${XCODE_VERSION_PLIST:-$D/downloads/xcode-27-cirrus/meta/version.plist}  # 3.INIX-388: DTXcode and DTXcodeBuild in Info.plist
H=$(cd "$(dirname "$0")" && pwd); R=$H/../..; ST=$R/scripts/swiftbuild/standins
ENS=swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr; [ -f "$XCODE_VERSION_PLIST" ] || ENS="$ENS xcode-27-cirrus/meta/version.plist"   # a plist that XCODE_VERSION_PLIST names is used as it is
python3 -I "$R/scripts/lib/downloads.py" ensure --root "$D/downloads" $ENS || exit 1   # 10.INIX-946: fetch any missing entry from INIX_DOWNLOADS_HOST
HOSTBIN=$D/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin
mkdir -p "$S/logs"; rc=0
rm -rf "$S/dev"; python3 -I "$R/scripts/swiftbuild/make_developer_dir.py" --bundle "$BUNDLE" --out "$S/dev" --xcode-version-plist "$XCODE_VERSION_PLIST" --standins --viraptor "$INIX_VIRAPTOR_ACTOOL" --rcodesign "$INIX_RCODESIGN" --bitcode-strip "$INIX_BITCODE_STRIP" > /dev/null || exit 99
while read -r n triple dir; do
  python3 -I "$H/to_pif.py" --project "$R/examples/xcodeproj-ios-app/App.xcodeproj" --target ResApp --config Debug --sdk-manifest "$BUNDLE/swift-sdk.json" --triple "$triple" \
    --host-swift-bin "$HOSTBIN" --out "$S/p-$n" || { echo "$n to_pif FAILED"; rc=1; continue; }
  rm -rf "$S/dd-$n"
  (cd "$S" && env XCODE_EXTRA_PLATFORM_FOLDERS="$S/dev/Platforms" DEVELOPER_DIR="$S/dev" PATH="$S/dev/usr/bin:$HOSTBIN:$PATH" INIX_RCODESIGN="$INIX_RCODESIGN" INIX_BITCODE_STRIP="$INIX_BITCODE_STRIP" INIX_VIRAPTOR_ACTOOL="$INIX_VIRAPTOR_ACTOOL" \
    systemd-run --user --scope -q -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M timeout 900 nice -n19 \
    "$SWBUILD" build --target ResApp --buildParametersFile "$S/p-$n/params.json" --derivedDataPath "$S/dd-$n" "$S/p-$n/pif.json") > "$S/logs/app-$n.log" 2>&1; echo "$n build rc=$?"
  app=$S/dd-$n/Products/$dir/ResApp.app
  if python3 -I "$ST/e2e_stdlib_assert.py" --log "$S/logs/app-$n.log" --app "$app" --rcodesign "$INIX_RCODESIGN" --json "$S/e2e-stdlib-$n.json" > "$S/logs/assert-stdlib-$n.log" 2>&1; then echo "$n stdlib ok"; else echo "$n STDLIB ASSERT FAILED"; tail -3 "$S/logs/assert-stdlib-$n.log"; rc=1; fi
  if python3 -I "$ST/e2e_sign_assert.py" --log "$S/logs/app-$n.log" --app "$app" --exe ResApp --dev "$S/dev" --rcodesign "$INIX_RCODESIGN" --work "$S/assert-$n" --json "$S/e2e-pif-$n.json" > "$S/logs/assert-sign-$n.log" 2>&1; then echo "$n assertions ok"; else echo "$n ASSERT FAILED"; tail -3 "$S/logs/assert-sign-$n.log"; rc=1; fi
done <<'L'
ios arm64-apple-ios Debug-iphoneos
sim arm64-apple-ios-simulator Debug-iphonesimulator
L
exit $rc
