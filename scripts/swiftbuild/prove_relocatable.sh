#!/bin/bash
# INIX-653: proves the relocatable swbuild (toolchains/swift-build-relocatable, made by relocate_runpath.py) on a machine where the host RUNPATH of the
# pinned binaries is absent. Inside bubblewrap: the data folder D is an empty tmpfs; downloads come back read only at /opt/data/downloads and at their own
# path (some hold absolute symlinks), with the old RUNPATH folder (downloads/swift-6.4.1/.../usr/lib/swift/linux) masked by an empty tmpfs; only
# swift-build-relocatable and viraptor-actool are bound, at /opt/data/toolchains. The original swift-build-patched is not there at all. It then builds the
# iOS device app of standins/e2e_sign.sh with that swbuild and runs e2e_stdlib_assert.py and e2e_sign_assert.py.
#   prove_relocatable.sh OUT          (OUT: run.log, logs/, stdlib.json, sign.json; D defaults to this host's data folder)
# Exit 0 only when the build and both asserts pass.
set -u
D=${D:-${INIX_DATA:-$HOME/.inix}}; OUT=$(realpath -m -- "$1"); R=$(cd "$(dirname "$0")/../.." && pwd)
OLD=$D/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/lib/swift/linux
if [ "${1:-}" != --inside ]; then
  mkdir -p "$OUT"
  timeout 1100 bwrap --unshare-all --die-with-parent --ro-bind / / --tmpfs /opt --ro-bind "$D/downloads" /opt/data/downloads \
    --ro-bind "$D/toolchains/swift-build-relocatable" /opt/data/toolchains/swift-build-relocatable --ro-bind "$D/toolchains/viraptor-actool" /opt/data/toolchains/viraptor-actool \
    --tmpfs "$D" --ro-bind "$D/downloads" "$D/downloads" --tmpfs "$OLD" --dev /dev --proc /proc --tmpfs /tmp --bind "$OUT" /opt/out \
    env D="$D" bash "$R/scripts/swiftbuild/prove_relocatable.sh" --inside > "$OUT/run.log" 2>&1
  rc=$?; cat "$OUT/run.log"; exit $rc
fi
S=/tmp/s; H=$R/scripts/swiftbuild/standins; P=/opt/data; mkdir -p $S/logs
echo "old RUNPATH folder entries: $(ls -A "$OLD" | wc -l); swift-build-patched present: $(test -e "$D/toolchains/swift-build-patched" && echo yes || echo no)"
SWBUILD=$P/toolchains/swift-build-relocatable/swbuild BUNDLE=$HOME/.swiftpm/swift-sdks/darwin.artifactbundle HOSTBIN=$P/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin
export XCODE_VERSION_PLIST=$P/downloads/xcode-27-cirrus/meta/version.plist INIX_VIRAPTOR_ACTOOL=$P/toolchains/viraptor-actool/actool
export INIX_RCODESIGN=$(ls $P/downloads/rcodesign-0.29.0/*/rcodesign $P/downloads/rcodesign-0.29.0/rcodesign 2>/dev/null | head -n1) INIX_BITCODE_STRIP=$(ls $P/downloads/llvm-23.1.3/*/bin/llvm-bitcode-strip | head -n1)
echo "swbuild RUNPATH: $(python3 -I "$R/scripts/swiftbuild/relocate_runpath.py" runpath "$SWBUILD")"
python3 -I "$R/scripts/swiftbuild/make_developer_dir.py" --bundle "$BUNDLE" --out $S/dev --xcode-version-plist "$XCODE_VERSION_PLIST" --standins --viraptor "$INIX_VIRAPTOR_ACTOOL" \
  --rcodesign "$INIX_RCODESIGN" --bitcode-strip "$INIX_BITCODE_STRIP" > /dev/null || { echo "make_developer_dir failed"; exit 2; }
python3 -I "$H/app_pif.py" --main "$R/examples/swiftbuild-app/main.swift" --resources "$R/examples/swiftpm-resources/Sources/ResApp/Resources" --sdk-manifest "$BUNDLE/swift-sdk.json" \
  --triple arm64-apple-ios --out $S/p-ios --host-swift-bin "$HOSTBIN" || { echo "app_pif failed"; exit 2; }
(cd $S && env XCODE_EXTRA_PLATFORM_FOLDERS=$S/dev/Platforms DEVELOPER_DIR=$S/dev PATH="$S/dev/usr/bin:$HOSTBIN:$PATH" timeout 900 "$SWBUILD" build --target ResApp \
  --buildParametersFile $S/p-ios/params.json --derivedDataPath $S/dd-ios $S/p-ios/pif.json) > $S/logs/app-ios.log 2>&1
b=$?; echo "swbuild build rc=$b"; tail -1 $S/logs/app-ios.log
grep -c 'error while loading shared libraries' $S/logs/app-ios.log | sed 's/^/loader errors in the build log: /'
python3 -I "$H/e2e_stdlib_assert.py" --log $S/logs/app-ios.log --app $S/dd-ios/Products/Debug-iphoneos/ResApp.app --rcodesign "$INIX_RCODESIGN" --json $S/stdlib.json > $S/logs/stdlib.log 2>&1; s=$?
python3 -I "$H/e2e_sign_assert.py" --log $S/logs/app-ios.log --app $S/dd-ios/Products/Debug-iphoneos/ResApp.app --exe ResApp --dev $S/dev --rcodesign "$INIX_RCODESIGN" \
  --work $S/assert --json $S/sign.json > $S/logs/sign.log 2>&1; g=$?
echo "stdlib assert rc=$s; sign assert rc=$g"
cp -r $S/logs $S/stdlib.json $S/sign.json /opt/out/ 2>/dev/null
[ $b = 0 ] && [ $s = 0 ] && [ $g = 0 ]
