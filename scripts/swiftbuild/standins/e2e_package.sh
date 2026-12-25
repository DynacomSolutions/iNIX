#!/bin/bash
# 3.INIX-219 end to end: examples/swiftpm-resources (a Swift package) -> `swift package dump-package` -> package_pif.py -> `swbuild build` (iOS device and
# simulator) and require, with the 3.INIX-121 and 3.INIX-150 assertions, that Swift Build's CodeSign task signed the `.app` ad hoc through the DEVELOPER_DIR
# stand-in and that the app carries the compiled package resources. No hand-written PIF. Same shape as scripts/xcodeproj-ingest/e2e_pif.sh (3.INIX-151).
# Env: S (scratch, default .data/.../inix-219), SWBUILD (patched swbuild, SWBBuildServiceBundle beside it), BUNDLE (Darwin Swift SDK bundle, read only),
#      INIX_RCODESIGN, INIX_VIRAPTOR_ACTOOL, INIX_BITCODE_STRIP. Results: $S/e2e-package-*.json, logs $S/logs.
set -u
D=${D:-${INIX_DATA:-$HOME/.inix}}; S=${S:-$D/inix-219}
export XCODE_VERSION_PLIST=${XCODE_VERSION_PLIST:-$D/downloads/xcode-27-cirrus/meta/version.plist}  # 3.INIX-388: DTXcode and DTXcodeBuild in Info.plist
H=$(cd "$(dirname "$0")" && pwd); R=$H/../../..; ST=$H
HOSTBIN=$D/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin
mkdir -p "$S/logs"; rc=0
rm -rf "$S/dev"; python3 -I "$R/scripts/swiftbuild/make_developer_dir.py" --bundle "$BUNDLE" --out "$S/dev" --xcode-version-plist "$XCODE_VERSION_PLIST" --standins --viraptor "$INIX_VIRAPTOR_ACTOOL" --rcodesign "$INIX_RCODESIGN" --bitcode-strip "$INIX_BITCODE_STRIP" > /dev/null || exit 99
while read -r n triple dir; do
  PATH="$HOSTBIN:$PATH" python3 -I "$H/package_pif.py" --package "$R/examples/swiftpm-resources" --product ResApp --sdk-manifest "$BUNDLE/swift-sdk.json" --triple "$triple" \
    --host-swift-bin "$HOSTBIN" --out "$S/p-$n" || { echo "$n package_pif FAILED"; rc=1; continue; }
  rm -rf "$S/dd-$n"
  (cd "$S" && env XCODE_EXTRA_PLATFORM_FOLDERS="$S/dev/Platforms" DEVELOPER_DIR="$S/dev" PATH="$S/dev/usr/bin:$HOSTBIN:$PATH" INIX_RCODESIGN="$INIX_RCODESIGN" INIX_BITCODE_STRIP="$INIX_BITCODE_STRIP" INIX_VIRAPTOR_ACTOOL="$INIX_VIRAPTOR_ACTOOL" \
    systemd-run --user --scope -q -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M timeout 900 nice -n19 \
    "$SWBUILD" build --target ResApp --buildParametersFile "$S/p-$n/params.json" --derivedDataPath "$S/dd-$n" "$S/p-$n/pif.json") > "$S/logs/app-$n.log" 2>&1; echo "$n build rc=$?"
  app=$S/dd-$n/Products/$dir/ResApp.app
  # the package's three resources compiled into the app (e2e_sign_assert.py also seals and tampers Assets.car and the strings); the bundle id comes from the package name
  if [ -e "$app/Assets.car" ] && [ -e "$app/en.lproj/Localizable.strings" ] && [ -e "$app/BadgeView.nib" ] && grep -q 'org.inix.resapp' "$app/Info.plist"; then echo "$n resources ok"; else echo "$n RESOURCES MISSING"; ls "$app"; rc=1; fi
  if python3 -I "$ST/e2e_stdlib_assert.py" --log "$S/logs/app-$n.log" --app "$app" --rcodesign "$INIX_RCODESIGN" --json "$S/e2e-stdlib-$n.json" > "$S/logs/assert-stdlib-$n.log" 2>&1; then echo "$n stdlib ok"; else echo "$n STDLIB ASSERT FAILED"; tail -3 "$S/logs/assert-stdlib-$n.log"; rc=1; fi
  if python3 -I "$ST/e2e_sign_assert.py" --log "$S/logs/app-$n.log" --app "$app" --exe ResApp --dev "$S/dev" --rcodesign "$INIX_RCODESIGN" --work "$S/assert-$n" --json "$S/e2e-package-$n.json" > "$S/logs/assert-sign-$n.log" 2>&1; then echo "$n assertions ok"; else echo "$n ASSERT FAILED"; tail -3 "$S/logs/assert-sign-$n.log"; rc=1; fi
done <<'L'
ios arm64-apple-ios Debug-iphoneos
sim arm64-apple-ios-simulator Debug-iphonesimulator
L
exit $rc
