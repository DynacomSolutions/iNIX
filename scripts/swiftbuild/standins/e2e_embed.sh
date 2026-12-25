#!/bin/bash
# 3.INIX-190 end to end: build examples/swiftbuild-embed (iOS app + embedded Swift framework Fw + app extension Ext) with `swbuild build`, ad hoc identity, the
# DEVELOPER_DIR stand-ins and the patched Swift Build of 3.INIX-150, then assert with e2e_embed_assert.py (CopySwiftLibs scan, one copy of each back-deployed library,
# nested signing order, adhoc.py verification and tamper negatives). Cells (which targets use Swift concurrency): none, fw, ext, all (iphoneos) and sim (all, iphonesimulator). ONLY="fw all" runs a subset.
# Env: D (the iNIX .data folder, for the host Swift), S (scratch, default $D/scratch/inix-190), SWBUILD, BUNDLE (Darwin Swift SDK bundle, read only), INIX_RCODESIGN, INIX_VIRAPTOR_ACTOOL, INIX_BITCODE_STRIP.
# Results: $S/e2e-embed-*.json, logs $S/logs.
set -u
D=${D:?set D to the iNIX .data folder}; S=${S:-$D/scratch/inix-190}
export XCODE_VERSION_PLIST=${XCODE_VERSION_PLIST:-$D/downloads/xcode-27-cirrus/meta/version.plist}  # 3.INIX-388: DTXcode and DTXcodeBuild in Info.plist
H=$(cd "$(dirname "$0")" && pwd); R=$H/../../..
HOSTBIN=$D/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin
mkdir -p "$S/logs"; rc=0
rm -rf "$S/dev"; python3 -I "$R/scripts/swiftbuild/make_developer_dir.py" --bundle "$BUNDLE" --out "$S/dev" --xcode-version-plist "$XCODE_VERSION_PLIST" --standins --viraptor "$INIX_VIRAPTOR_ACTOOL" --rcodesign "$INIX_RCODESIGN" --bitcode-strip "$INIX_BITCODE_STRIP" > /dev/null
TC=$S/dev/Toolchains/XcodeDefault.xctoolchain
while read -r n triple dir async; do
  case " ${ONLY:-$n} " in *" $n "*) ;; *) continue;; esac
  python3 -I "$H/embed_pif.py" --src "$R/examples/swiftbuild-embed" --sdk-manifest "$BUNDLE/swift-sdk.json" --triple "$triple" --out "$S/p-$n" --host-swift-bin "$HOSTBIN" --async "${async#-}" \
    --setting "OTHER_SWIFT_STDLIB_TOOL_FLAGS=--back-deploy-swift-concurrency --back-deploy-swift-span" --setting "SWIFT_STDLIB_TOOL_TOOLCHAINS=$TC" || { rc=1; continue; }
  rm -rf "$S/dd-$n"
  (cd "$S" && env XCODE_EXTRA_PLATFORM_FOLDERS="$S/dev/Platforms" DEVELOPER_DIR="$S/dev" PATH="$S/dev/usr/bin:$HOSTBIN:$PATH" INIX_RCODESIGN="$INIX_RCODESIGN" INIX_BITCODE_STRIP="$INIX_BITCODE_STRIP" INIX_VIRAPTOR_ACTOOL="$INIX_VIRAPTOR_ACTOOL" \
    systemd-run --user --scope -q -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M timeout 900 nice -n19 \
    "$SWBUILD" build --target EmbedApp --buildParametersFile "$S/p-$n/params.json" --derivedDataPath "$S/dd-$n" "$S/p-$n/pif.json") > "$S/logs/embed-$n.log" 2>&1; echo "$n build rc=$?"
  rm -f "$S/e2e-embed-$n.json"
  if python3 -I "$H/e2e_embed_assert.py" --log "$S/logs/embed-$n.log" --products "$S/dd-$n/Products/$dir" --dev "$S/dev" --rcodesign "$INIX_RCODESIGN" --toolchain "$TC" --async "${async#-}" \
      --work "$S/assert-$n" --json "$S/e2e-embed-$n.json" > "$S/logs/assert-embed-$n.log" 2>&1; then echo "$n assertions ok"; else echo "$n ASSERT FAILED"; tail -5 "$S/logs/assert-embed-$n.log"; rc=1; fi
done <<'L'
none arm64-apple-ios Debug-iphoneos -
fw arm64-apple-ios Debug-iphoneos fw
ext arm64-apple-ios Debug-iphoneos ext
all arm64-apple-ios Debug-iphoneos app,fw,ext
sim arm64-apple-ios-simulator Debug-iphonesimulator app,fw,ext
L
exit $rc
