#!/bin/bash
# 3.INIX-121 end to end: build the iOS app of examples/swiftbuild-app (device and simulator) with `swbuild build`, ad hoc identity, and require that Swift Build's
# CodeSign task ran through the DEVELOPER_DIR stand-in (CODESIGN setting, no /usr/bin/codesign) and left a valid ad hoc signature. Negatives: a DEVELOPER_DIR
# without the stand-in fails the CodeSign task clearly; tampered copies are rejected (e2e_sign_assert.py).
# 3.INIX-150: no cell sets DONT_RUN_SWIFT_STDLIB_TOOL any more; every cell asserts CopySwiftLibs succeeded, and the `bd` cell back-deploys
#   libswift_Concurrency.dylib and libswiftCompatibilitySpan.dylib (e2e_stdlib_assert.py).
# Env: S (scratch, default .data/.../scratch/inix-121), SWBUILD (swbuild built from the patched swift-build; SWBBuildServiceBundle next to it), BUNDLE (Darwin Swift SDK
#      bundle, read only), INIX_RCODESIGN, INIX_VIRAPTOR_ACTOOL, INIX_BITCODE_STRIP (llvm-bitcode-strip). Results: $S/e2e-sign-*.json, logs $S/logs.
set -u
D=${D:-${INIX_DATA:-$HOME/.inix}}; S=${S:-$D/scratch/inix-121}
export XCODE_VERSION_PLIST=${XCODE_VERSION_PLIST:-$D/downloads/xcode-27-cirrus/meta/version.plist}  # 3.INIX-388: DTXcode and DTXcodeBuild in Info.plist
H=$(cd "$(dirname "$0")" && pwd); R=$H/../../..
HOSTBIN=$D/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin
mkdir -p "$S/logs"; rc=0
mkdev() {  # NAME: a fresh standins DEVELOPER_DIR
  rm -rf "$S/$1"; python3 -I "$R/scripts/swiftbuild/make_developer_dir.py" --bundle "$BUNDLE" --out "$S/$1" --xcode-version-plist "$XCODE_VERSION_PLIST" --standins --viraptor "$INIX_VIRAPTOR_ACTOOL" --rcodesign "$INIX_RCODESIGN" --bitcode-strip "$INIX_BITCODE_STRIP" > /dev/null
}
build() {  # NAME DEV TRIPLE [--setting K=V ...]
  python3 -I "$H/app_pif.py" --main "$R/examples/swiftbuild-app/main.swift" --resources "$R/examples/swiftpm-resources/Sources/ResApp/Resources" \
    --sdk-manifest "$BUNDLE/swift-sdk.json" --triple "$3" --out "$S/p-$1" --host-swift-bin "$HOSTBIN" "${@:4}" || return 99
  rm -rf "$S/dd-$1"
  echo "swbuild build --target ResApp --buildParametersFile $S/p-$1/params.json --derivedDataPath $S/dd-$1 $S/p-$1/pif.json" > "$S/logs/app-$1.cmd"
  # XCODE_EXTRA_PLATFORM_FOLDERS: swbuild opens its session without a developer path, so the platforms of the synthetic DEVELOPER_DIR are added explicitly
  (cd "$S" && env XCODE_EXTRA_PLATFORM_FOLDERS="$2/Platforms" DEVELOPER_DIR="$2" PATH="$2/usr/bin:$HOSTBIN:$PATH" INIX_RCODESIGN="$INIX_RCODESIGN" INIX_BITCODE_STRIP="$INIX_BITCODE_STRIP" INIX_VIRAPTOR_ACTOOL="$INIX_VIRAPTOR_ACTOOL" \
    systemd-run --user --scope -q -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M timeout 900 nice -n19 \
    "$SWBUILD" build --target ResApp --buildParametersFile "$S/p-$1/params.json" --derivedDataPath "$S/dd-$1" "$S/p-$1/pif.json") > "$S/logs/app-$1.log" 2>&1
}
mkdev dev
while read -r n triple dir; do
  build "$n" "$S/dev" "$triple"; echo "$n build rc=$?"
  rm -f "$S/e2e-sign-$n.json"
  if python3 -I "$H/e2e_stdlib_assert.py" --log "$S/logs/app-$n.log" --app "$S/dd-$n/Products/$dir/ResApp.app" --rcodesign "$INIX_RCODESIGN" --json "$S/e2e-stdlib-$n.json" \
      > "$S/logs/assert-stdlib-$n.log" 2>&1; then echo "$n stdlib ok"; else echo "$n STDLIB ASSERT FAILED"; tail -3 "$S/logs/assert-stdlib-$n.log"; rc=1; fi
  if python3 -I "$H/e2e_sign_assert.py" --log "$S/logs/app-$n.log" --app "$S/dd-$n/Products/$dir/ResApp.app" --exe ResApp --dev "$S/dev" --rcodesign "$INIX_RCODESIGN" \
      --work "$S/assert-$n" --json "$S/e2e-sign-$n.json" > "$S/logs/assert-sign-$n.log" 2>&1; then echo "$n assertions ok"; else echo "$n ASSERT FAILED"; tail -3 "$S/logs/assert-sign-$n.log"; rc=1; fi
done <<'L'
ios arm64-apple-ios Debug-iphoneos
sim arm64-apple-ios-simulator Debug-iphonesimulator
L
# back-deployment: the app links libswift_Concurrency.dylib (top-level await) and is asked to embed both back-deployment libraries from the Xcode toolchain
# (only the first is linked and so embedded; its 7 MB of bitcode goes through the bitcode_strip stand-in). SWIFT_STDLIB_TOOL_TOOLCHAINS points at the synthetic DEVELOPER_DIR's toolchain, which
# Swift Build does not register as a toolchain (no Info.plist).
TC=$S/dev/Toolchains/XcodeDefault.xctoolchain
build bd "$S/dev" arm64-apple-ios --setting "OTHER_SWIFT_STDLIB_TOOL_FLAGS=--back-deploy-swift-concurrency --back-deploy-swift-span" --setting "SWIFT_STDLIB_TOOL_TOOLCHAINS=$TC"; echo "bd build rc=$?"
if python3 -I "$H/e2e_stdlib_assert.py" --log "$S/logs/app-bd.log" --app "$S/dd-bd/Products/Debug-iphoneos/ResApp.app" --rcodesign "$INIX_RCODESIGN" --json "$S/e2e-stdlib-bd.json" \
    --expect libswift_Concurrency.dylib --source-lib "$TC/usr/lib/swift-5.5/iphoneos/libswift_Concurrency.dylib" > "$S/logs/assert-stdlib-bd.log" 2>&1; then echo "bd stdlib ok"; else echo "bd STDLIB ASSERT FAILED"; tail -3 "$S/logs/assert-stdlib-bd.log"; rc=1; fi
if python3 -I "$H/e2e_sign_assert.py" --log "$S/logs/app-bd.log" --app "$S/dd-bd/Products/Debug-iphoneos/ResApp.app" --exe ResApp --dev "$S/dev" --rcodesign "$INIX_RCODESIGN" \
    --work "$S/assert-bd" --json "$S/e2e-sign-bd.json" > "$S/logs/assert-sign-bd.log" 2>&1; then echo "bd assertions ok"; else echo "bd ASSERT FAILED"; tail -3 "$S/logs/assert-sign-bd.log"; rc=1; fi
# negative: the stand-in is missing from DEVELOPER_DIR
mkdev dev-nocodesign; rm "$S/dev-nocodesign/usr/bin/codesign"
build nocodesign "$S/dev-nocodesign" arm64-apple-ios; nrc=$?; echo "nocodesign build rc=$nrc"
if [ "$nrc" -ne 0 ] && grep -q "unable to spawn process '$S/dev-nocodesign/usr/bin/codesign' (No such file or directory)" "$S/logs/app-nocodesign.log"; then echo "nocodesign ok"; else echo "nocodesign FAILED"; rc=1; fi
exit $rc
