#!/bin/bash
# 4.INIX-169 end to end: build the Metal app of examples/metal-pipeline (iOS, iOS simulator, macOS, and with 4.INIX-199 tvOS and visionOS) with `swbuild build`; Swift Build's CompileMetalFile and MetalLink tasks run
# the native DEVELOPER_DIR `metal` stand-in (scripts/appletools/msl.py). Assert default.metallib in the bundle (function list, target, hashes). Negative: a shader syntax error fails cleanly.
# Env: S (scratch, default .data/.../scratch/inix-169), SWBUILD (swbuild from the patched swift-build), BUNDLE (Darwin Swift SDK bundle, read only),
#      XCODE_SDKS (Xcode 27 SDK extraction for the tvOS and visionOS platforms; BUNDLE must come from make_swift_sdk.py --xcode-sdks), INIX_RCODESIGN, INIX_VIRAPTOR_ACTOOL, SWIFT_BUILD_BIN and SWIFT_SDKS_PATH (as e2e.sh; the SwiftPM leg). Results: $S/logs.
set -u
D=${D:-${INIX_DATA:-$HOME/.inix}}; S=${S:-$D/scratch/inix-169}
H=$(cd "$(dirname "$0")" && pwd); R=$H/../../..; X=$R/examples/metal-pipeline
HOSTBIN=$D/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin
FN=scale_add:kernel,tri_vertex:vertex,tri_fragment:fragment
XCODE_SDKS=${XCODE_SDKS:-$D/downloads/xcode-27-cirrus/sdks}
export XCODE_VERSION_PLIST=${XCODE_VERSION_PLIST:-$D/downloads/xcode-27-cirrus/meta/version.plist}  # 3.INIX-390: DTXcode and DTXcodeBuild in Info.plist (as 3.INIX-388)
mkdir -p "$S/logs"; rc=0
mkdev() {  # NAME [EXTRA make_developer_dir ARGS]: a fresh standins DEVELOPER_DIR
  local n=$1; shift; rm -rf "$S/$n"
  python3 -I "$R/scripts/swiftbuild/make_developer_dir.py" --bundle "$BUNDLE" --out "$S/$n" --standins --viraptor "$INIX_VIRAPTOR_ACTOOL" --rcodesign "$INIX_RCODESIGN" --xcode-sdks "$XCODE_SDKS" --xcode-version-plist "$XCODE_VERSION_PLIST" "$@" > /dev/null
}
build() {  # NAME DEV PLATFORM DEPLOYMENT METALFILE...
  local n=$1 dev=$2 plat=$3 dep=$4 tr m=(); shift 4; for f in "$@"; do m+=(--metal "$f"); done
  case $plat in macos) tr=arm64-apple-macosx;; iossimulator) tr=arm64-apple-ios-simulator;; tvos) tr=arm64-apple-tvos;; visionos) tr=arm64-apple-xros;; *) tr=arm64-apple-ios;; esac
  python3 -I "$H/metal_pif.py" --main "$X/main.swift" "${m[@]}" --platform "$plat" --deployment "$dep" --sdk-manifest "$BUNDLE/swift-sdk.json" --out "$S/p-$n" --host-swift-bin "$HOSTBIN" || return 99
  rm -rf "$S/dd-$n"
  echo "swbuild build --target MetalApp --buildParametersFile $S/p-$n/params.json --derivedDataPath $S/dd-$n $S/p-$n/pif.json" > "$S/logs/$n.cmd"
  (cd "$S" && XCODE_EXTRA_PLATFORM_FOLDERS="$dev/Platforms" DEVELOPER_DIR="$dev" PATH="$dev/usr/bin:$HOSTBIN:$PATH" \
    systemd-run --user --scope -q -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M timeout 1500 nice -n19 \
    "$SWBUILD" build --target MetalApp --buildParametersFile "$S/p-$n/params.json" --derivedDataPath "$S/dd-$n" "$S/p-$n/pif.json") > "$S/logs/$n.log" 2>&1
}
mkdev dev
while read -r n plat dep os dir lib; do
  build "$n" "$S/dev" "$plat" "$dep" "$X/Shaders.metal"; brc=$?; echo "$n build rc=$brc"
  [ "$brc" -ne 0 ] && { echo "$n BUILD FAILED (no assertions: a failed build can leave a valid metallib, 2.INIX-425)"; rc=1; continue; }  # the macOS lsregister stop (4.INIX-198) is fixed by patch 0008 and the lsregister stand-in
  if python3 -I "$R/scripts/metal-wine/pipeline_assert.py" "$S/dd-$n/Products/$dir/MetalApp.app/$lib" --os "$os" --version "$dep" --functions "$FN" --exact > "$S/logs/assert-$n.log" 2>&1; then echo "$n assertions ok"; else echo "$n ASSERT FAILED"; tail -3 "$S/logs/assert-$n.log"; rc=1; fi
  if python3 -I "$H/dt_assert.py" --app "$S/dd-$n/Products/$dir/MetalApp.app" > "$S/logs/dt-$n.log" 2>&1; then echo "$n dt keys ok"; else echo "$n DT KEYS FAILED"; tail -3 "$S/logs/dt-$n.log"; rc=1; fi  # 3.INIX-390
  if grep -q "CompileMetalFile" "$S/logs/$n.log" && grep -q "MetalLink" "$S/logs/$n.log"; then echo "$n tasks ran"; else echo "$n TASKS MISSING"; rc=1; fi
done <<'L'
ios ios 17.0 ios Debug-iphoneos default.metallib
sim iossimulator 17.0 ios-simulator Debug-iphonesimulator default.metallib
mac macos 14.0 macosx Debug Contents/Resources/default.metallib
tv tvos 17.0 tvos Debug-appletvos default.metallib
vision visionos 26.0 xros Debug-xros default.metallib
L
# 4.INIX-200: a target with eight shaders (24 functions) compiles its files in parallel, since the stand-in no longer serialises the Wine runs per prefix
mkdir -p "$S/many"; MF=(); FNM=""
for i in 1 2 3 4 5 6 7 8; do sed "s/scale_add/scale_add$i/;s/tri_vertex/tri_vertex$i/;s/tri_fragment/tri_fragment$i/" "$X/Shaders.metal" > "$S/many/S$i.metal"; MF+=("$S/many/S$i.metal"); FNM+="${FNM:+,}scale_add$i:kernel,tri_vertex$i:vertex,tri_fragment$i:fragment"; done
t0=$(date +%s.%N); build many "$S/dev" ios 17.0 "${MF[@]}"; brc=$?; echo "many build rc=$brc in $(echo "$(date +%s.%N) - $t0" | bc | cut -c1-5) s"
if [ "$brc" -ne 0 ]; then echo "many BUILD FAILED (no assertions, 2.INIX-425)"; rc=1; fi
if [ "$brc" -ne 0 ]; then :; elif python3 -I "$R/scripts/metal-wine/pipeline_assert.py" "$S/dd-many/Products/Debug-iphoneos/MetalApp.app/default.metallib" --os ios --version 17.0 --functions "$FNM" --exact > "$S/logs/assert-many.log" 2>&1; then echo "many assertions ok"; else echo "many ASSERT FAILED"; tail -3 "$S/logs/assert-many.log"; rc=1; fi
# negative: a shader syntax error fails the app build and leaves no metallib
build neg-syntax "$S/dev" ios 17.0 "$X/Shaders.metal" "$X/Broken.metal"; nrc=$?; echo "neg-syntax build rc=$nrc"
if [ "$nrc" -ne 0 ] && [ -z "$(find "$S/dd-neg-syntax" -name default.metallib 2>/dev/null)" ]; then echo "neg-syntax ok"; else echo "neg-syntax FAILED"; rc=1; fi
# direct route (the harnesses): scripts/appletools/msl.py compiles natively for all five platforms
while read -r os msl_plat ver aos; do
  mkdir -p "$S/direct-$os"
  python3 -I "$R/scripts/appletools/msl.py" compile "$X/Shaders.metal" "$S/direct-$os/default.metallib" "$msl_plat" --os-version "$ver" > "$S/logs/direct-$os.log" 2>&1; echo "direct-$os build rc=$?"
  if python3 -I "$R/scripts/metal-wine/pipeline_assert.py" "$S/direct-$os/default.metallib" --os "$aos" --version "$ver" --functions "$FN" --exact > "$S/logs/assert-direct-$os.log" 2>&1; then echo "direct-$os assertions ok"; else echo "direct-$os ASSERT FAILED"; tail -3 "$S/logs/assert-direct-$os.log"; rc=1; fi
done <<'L'
ios iphoneos27 17.0 ios
iossimulator iphonesimulator27 17.0 ios-simulator
macos macosx27 14.0 macosx
tvos appletvos27 17.0 tvos
visionos xros27 26.0 xros
L
mkdir -p "$S/direct-neg"
python3 -I "$R/scripts/appletools/msl.py" compile "$X/Broken.metal" "$S/direct-neg/default.metallib" appletvos27 --os-version 17.0 > "$S/logs/direct-neg.log" 2>&1; nrc=$?
if [ "$nrc" -ne 0 ] && [ ! -e "$S/direct-neg/default.metallib" ]; then echo "direct-neg ok"; else echo "direct-neg FAILED"; rc=1; fi
[ -x "${SWIFT_BUILD_BIN:-}" ] || { echo "spm legs SKIPPED (SWIFT_BUILD_BIN not set or not executable)"; exit $rc; }
# SwiftPM (Swift Build backend, as e2e.sh): a .metal file among the processed resources of examples/swiftpm-resources becomes default.metallib in the resource bundle
spm() {  # NAME DEVELOPER_DIR [METALFILE...]: build a fresh copy of the package with the given extra Metal files
  local n=$1 dev=$2; shift 2; rm -rf "$S/pkg-$n" "$S/b-$n"; cp -r "$R/examples/swiftpm-resources" "$S/pkg-$n"; for f in "$@"; do cp "$f" "$S/pkg-$n/Sources/ResApp/Resources/"; done
  echo "$SWIFT_BUILD_BIN --swift-sdk arm64-apple-ios --swift-sdks-path $SWIFT_SDKS_PATH --scratch-path $S/b-$n --build-system swiftbuild -c debug -j 4 -v" > "$S/logs/$n.cmd"
  (cd "$S/pkg-$n" && DEVELOPER_DIR="$dev" \
    systemd-run --user --scope -q -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M timeout 1500 nice -n19 \
    "$SWIFT_BUILD_BIN" --swift-sdk arm64-apple-ios --swift-sdks-path "$SWIFT_SDKS_PATH" --scratch-path "$S/b-$n" --build-system swiftbuild -c debug -j 4 -v) > "$S/logs/$n.log" 2>&1
}
export PATH="$HOSTBIN:$PATH"
spm spm "$S/dev" "$X/Shaders.metal"; sbrc=$?; echo "spm build rc=$sbrc"
if [ "$sbrc" -ne 0 ]; then echo "spm BUILD FAILED (no assertions, 2.INIX-425)"; rc=1; elif python3 -I "$R/scripts/metal-wine/pipeline_assert.py" "$S/b-spm/out/Products/Debug-iphoneos/swiftpm-resources_ResApp.bundle/default.metallib" --os ios --version 17.0 --functions "$FN" --exact > "$S/logs/assert-spm.log" 2>&1; then echo "spm assertions ok"; else echo "spm ASSERT FAILED"; tail -3 "$S/logs/assert-spm.log"; rc=1; fi
spm spm-neg "$S/dev" "$X/Broken.metal"; nrc=$?; echo "spm-neg build rc=$nrc"
if [ "$nrc" -ne 0 ]; then echo "spm-neg ok"; else echo "spm-neg FAILED"; rc=1; fi
mkdev dev-nometal; rm "$S/dev-nometal/usr/bin/metal" "$S/dev-nometal/usr/bin/metallib"
spm spm-nostandin "$S/dev-nometal" "$X/Shaders.metal"; nrc=$?; echo "spm-nostandin build rc=$nrc"
if [ "$nrc" -ne 0 ] && grep -q "unable to spawn process 'metal' (No such file or directory)" "$S/logs/spm-nostandin.log" && [ -z "$(find "$S/b-spm-nostandin" -name default.metallib 2>/dev/null)" ]; then echo "spm-nostandin ok"; else echo "spm-nostandin FAILED"; rc=1; fi
exit $rc
