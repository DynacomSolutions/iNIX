#!/bin/bash
# 3.INIX-229 end to end: embed Mach-O fixtures built with the LLVM tools (macho_fixtures.py: thin, 32-bit, fat, fat64, hidden arm64 fat entry, big-endian, objcopy-edited, no Swift,
# ABI mismatch) in the Frameworks folder of the iOS app of examples/swiftbuild-macho, build it with `swbuild build` and assert what CopySwiftLibs (the builtin swift-stdlib-tool,
# patch 0006) copied (e2e_macho_assert.py). One build per fixture, so a fixture the reader cannot parse is not masked by another that names the same library.
# Env: D (the iNIX .data folder), S (scratch, default $D/scratch/inix-229), SWBUILD, BUNDLE (Darwin Swift SDK bundle, read only), INIX_RCODESIGN, INIX_VIRAPTOR_ACTOOL, INIX_BITCODE_STRIP,
#      LLVM (LLVM bin dir), CCTOOLS (cctools-port install prefix, 3.INIX-356). ONLY="thin fat" runs a subset. Results: $S/e2e-macho-*.json, logs $S/logs.
set -u
D=${D:?set D to the iNIX .data folder}; S=${S:-$D/scratch/inix-229}
export XCODE_VERSION_PLIST=${XCODE_VERSION_PLIST:-$D/downloads/xcode-27-cirrus/meta/version.plist}  # 3.INIX-388: DTXcode and DTXcodeBuild in Info.plist
H=$(cd "$(dirname "$0")" && pwd); R=$H/../../..
HOSTBIN=$D/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin
mkdir -p "$S/logs" "$S/empty"; rc=0
python3 -I "$H/macho_fixtures.py" build --llvm "$LLVM" --cctools "$CCTOOLS" --out "$S/fx" > /dev/null || exit 1
rm -rf "$S/dev"; python3 -I "$R/scripts/swiftbuild/make_developer_dir.py" --bundle "$BUNDLE" --out "$S/dev" --xcode-version-plist "$XCODE_VERSION_PLIST" --standins --viraptor "$INIX_VIRAPTOR_ACTOOL" --rcodesign "$INIX_RCODESIGN" --bitcode-strip "$INIX_BITCODE_STRIP" > /dev/null
TC=$S/dev/Toolchains/XcodeDefault.xctoolchain
for n in $(python3 -I -c 'import json,sys; print(*[t["name"] for t in json.load(open(sys.argv[1]))])' "$S/fx/fixtures.json"); do
  case " ${ONLY:-$n} " in *" $n "*) ;; *) continue;; esac
  python3 -I "$H/app_pif.py" --main "$R/examples/swiftbuild-macho/main.swift" --resources "$S/empty" --sdk-manifest "$BUNDLE/swift-sdk.json" --triple arm64-apple-ios --out "$S/p-$n" \
    --host-swift-bin "$HOSTBIN" --embed "$S/fx/$n.dylib" --setting "COPY_PHASE_STRIP=NO" --setting "STRIP_BITCODE_FROM_COPIED_FILES=NO" \
    --setting "OTHER_SWIFT_STDLIB_TOOL_FLAGS=--back-deploy-swift-concurrency --back-deploy-swift-span" --setting "SWIFT_STDLIB_TOOL_TOOLCHAINS=$TC" || { rc=1; continue; }
  rm -rf "$S/dd-$n"
  (cd "$S" && env XCODE_EXTRA_PLATFORM_FOLDERS="$S/dev/Platforms" DEVELOPER_DIR="$S/dev" PATH="$S/dev/usr/bin:$HOSTBIN:$PATH" INIX_RCODESIGN="$INIX_RCODESIGN" INIX_BITCODE_STRIP="$INIX_BITCODE_STRIP" INIX_VIRAPTOR_ACTOOL="$INIX_VIRAPTOR_ACTOOL" \
    systemd-run --user --scope -q -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M -p IOWeight=10 timeout 900 nice -n19 \
    "$SWBUILD" build --target ResApp --buildParametersFile "$S/p-$n/params.json" --derivedDataPath "$S/dd-$n" "$S/p-$n/pif.json") > "$S/logs/macho-$n.log" 2>&1; echo "$n build rc=$?"
  rm -f "$S/e2e-macho-$n.json"
  if python3 -I "$H/e2e_macho_assert.py" --cell "$n" --table "$S/fx/fixtures.json" --log "$S/logs/macho-$n.log" --app "$S/dd-$n/Products/Debug-iphoneos/ResApp.app" --toolchain "$TC" \
      --json "$S/e2e-macho-$n.json" > "$S/logs/assert-macho-$n.log" 2>&1; then echo "$n assertions ok"; else echo "$n ASSERT FAILED"; tail -5 "$S/logs/assert-macho-$n.log"; rc=1; fi
done
exit $rc
