# mo-v3vqcw: what depends on the Apple root of inix-xcodebuild (inix_xcodebuild.py tools()): the Darwin Swift SDK bundle, its iNIX copy and the developer
# folder. They hold links and small generated files, no copy of an Apple library. Sourced by .github/actions/setup/setup.sh (CI, and an inix toolset pod)
# and by scripts/image/inix-xcodebuild (the public image, a root of `inix pull`). The caller sets REPO, the folder that holds scripts/.

# dr_link_downloads DL XCODE SWIFT_USR LLVM_BIN RCODESIGN: DL is a folder of links in the layout of the xcode-inputs bundle, so darwin_bundle.py reads
# separate folders as it reads the bundle. XCODE holds sdks, toolchain and meta. The caller adds DL/openapplemacros/OpenAppleMacrosServer.
dr_link_downloads() {
  rm -rf "$1"; mkdir -p "$1/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04" "$1/llvm-23.1.3/LLVM-23.1.3-Linux-X64" "$1/rcodesign-0.29.0" "$1/openapplemacros"
  ln -s "$2" "$1/xcode-27-cirrus"; ln -s "$3" "$1/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"
  ln -s "$4" "$1/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"; ln -s "$5" "$1/rcodesign-0.29.0/rcodesign"
}

# dr_sdk_bundle DL BUNDLE LLVM_BIN: the Darwin Swift SDK bundle, as xcode-inputs.sh pull assembles it.
# 10.INIX-938: the xcode-inputs key no longer hashes darwin_bundle.py or the trampoline, so a key change no longer rebuilds a folder of an earlier run. A stamp of
# the two files does: the bundle is laid out again (links and plists, cheap) when the checkout has other bytes than the ones that made it.
dr_sdk_bundle() {
  dr_stamp=$(cat "$REPO/scripts/ci/darwin_bundle.py" "$REPO/scripts/ci/darwin-ld64-trampoline.sh" | sha256sum | cut -c1-32)
  if [ ! -e "$2/swift-sdk.json" ] || [ "$(realpath "$2/OpenAppleMacrosServer")" != "$(realpath "$1/openapplemacros/OpenAppleMacrosServer")" ] || [ "$(cat "$2/.inix-bundle-src" 2>/dev/null)" != "$dr_stamp" ]; then
    rm -rf "$2"; mkdir -p "$2"; ln -s "$1/openapplemacros/OpenAppleMacrosServer" "$2/OpenAppleMacrosServer"
    python3 -I "$REPO/scripts/ci/darwin_bundle.py" --downloads "$1" --out "$2" >&2 || return 1
    echo "$dr_stamp" > "$2/.inix-bundle-src"
  fi
  # 10.INIX-798: SwiftPM gives a librarian whose path ends in libtool libtool's arguments (-static -o), as Xcode's SwiftPM does on the Mac, and ar's (crs) to any
  # other name, which llvm-libtool-darwin refuses. This runs every time, because a folder of an earlier run keeps its bundle. It is not in darwin_bundle.py,
  # because that file was part of the xcode-inputs key until 10.INIX-938.
  python3 -I "$REPO/.github/actions/setup/swift_librarian.py" "$2" "$3" >&2
}

# dr_xcodeproj BUNDLE XCODE SWIFT_BIN LLVM_BIN RCODESIGN VIRAPTOR SDKS_OUT DEVELOPER_OUT [SIM_DEVELOPER]: the SDK copy and the developer folder.
# 10.INIX-742: the iNIX copy of the SDK bundle (make_swift_sdk.py, as CI's xcodeproj lanes make it): its ld64.lld is ld64-relocatable.sh, which
# writes Swift Build's prelinked package objects (-r) and links them whole (-force_load, 4.INIX-608). With the bundle's own trampoline, a package
# product's dynamic framework (patch 0020) came out empty and the host app failed to link (undefined ConsumerKit symbols).
# DR_XCODE_SDKS (default XCODE/sdks) adds the tvOS, visionOS and watchOS platforms, which the two scripts want complete. Set but empty: without them.
dr_xcodeproj() {
  dr_extra=${DR_XCODE_SDKS-$2/sdks}
  rm -rf "$7" "$8"
  python3 -I "$REPO/scripts/swiftbuild/make_swift_sdk.py" --bundle "$1" --host-clang-resource-dir "$3/../lib/clang/21" ${dr_extra:+--xcode-sdks "$dr_extra"} \
    --out "$7/darwin.artifactbundle" > /dev/null || return 1
  python3 -I "$REPO/scripts/swiftbuild/make_developer_dir.py" --bundle "$7/darwin.artifactbundle" --out "$8" --standins --viraptor "$6" \
    --rcodesign "$5" --bitcode-strip "$4/llvm-bitcode-strip" ${dr_extra:+--xcode-sdks "$dr_extra"} --xcode-version-plist "$2/meta/version.plist" \
    ${9:+--platform-developer "iPhoneSimulator=$9"} >&2 || return 1
  # Swift Build runs `dsymutil` from PATH (GenerateDSYMFile of archive), whose first entry is the developer folder's usr/bin: the bundle's LLVM one,
  # not whatever the image has (the runner image has none)
  ln -sf "$4/dsymutil" "$8/usr/bin/dsymutil"
}
