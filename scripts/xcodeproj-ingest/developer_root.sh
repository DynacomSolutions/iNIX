# mo-v3vqcw: what depends on the Apple root of inix-xcodebuild (inix_xcodebuild.py tools()): the Darwin Swift SDK bundle, its iNIX copy and the developer
# folder. They hold links and small generated files, no copy of an Apple library. Sourced by .github/actions/setup/setup.sh (CI, and an inix toolset pod)
# and by scripts/image/inix-xcodebuild (the public image, a root of `inix pull`). The caller sets REPO, the folder that holds scripts/.

# dr_link_downloads DL XCODE SWIFT_USR LLVM_BIN RCODESIGN: DL is a folder of links in the layout of the xcode-inputs bundle, so darwin_bundle.py reads
# separate folders as it reads the bundle. XCODE holds sdks, toolchain and meta. The caller adds DL/openapplemacros/OpenAppleMacrosServer.
dr_link_downloads() {
  . "$REPO/scripts/ci/linux-host.sh"
  rm -rf "$1"; mkdir -p "$1/swift-6.4.1/$swift_tree" "$1/llvm-23.1.3/$llvm_tree" "$1/rcodesign-0.29.0" "$1/openapplemacros"
  ln -s "$2" "$1/xcode-27-cirrus"; ln -s "$3" "$1/swift-6.4.1/$swift_tree/usr"
  ln -s "$4" "$1/llvm-23.1.3/$llvm_tree/bin"; ln -s "$5" "$1/rcodesign-0.29.0/rcodesign"
  linux_download_links "$1"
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

# Xcode's platform Developer folder supplies the test frameworks and Swift overlays missing from the SDK.
# Keep the path in the guest for dyld and the path on the host for Swift Build.
dr_mac_tests() {
  dr_app=$(sed -n 's/^app //p' "$1/.inix-dxroot")
  case "$dr_app" in ""|*/*|.|..) echo "inix: invalid Xcode app in $1/.inix-dxroot" >&2; return 1 ;; esac
  dr_xctest="/Applications/$dr_app/Contents/Developer/usr/bin/xctest"
  dr_mac="$1${dr_xctest%/usr/bin/xctest}/Platforms/MacOSX.platform/Developer"
}

dr_has_testing() {
  for interface in "$1"/Library/Frameworks/Testing.framework/Modules/Testing.swiftmodule/arm64*-apple-macos*.swiftinterface; do
    [ ! -f "$interface" ] || return 0
  done
  return 1
}

# dr_xcodeproj BUNDLE XCODE SWIFT_BIN LLVM_BIN RCODESIGN VIRAPTOR SDKS_OUT DEVELOPER_OUT [SIM_DEVELOPER] [MAC_DEVELOPER]: the SDK copy and developer folder.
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
    ${9:+--platform-developer "iPhoneSimulator=$9"} ${10:+--platform-developer "MacOSX=${10}"} >&2 || return 1
  # Swift Build runs `dsymutil` from PATH (GenerateDSYMFile of archive), whose first entry is the developer folder's usr/bin: the bundle's LLVM one,
  # not whatever the image has (the runner image has none)
  ln -sf "$4/dsymutil" "$8/usr/bin/dsymutil"
}

# The action and the public image compile these helpers from the same sources,
# against the installed SDKs. Arguments are output directory, SDKs, LLVM bin
# and (for the simulator) rcodesign. BIN and LIB live below the output directory.
dr_sim_tools() {
  cp "$REPO/scripts/darwinuser/simrun.sh" "$1/bin/sim-run"; cp "$REPO/scripts/darwinuser/simxctest.sh" "$1/bin/sim-xctest"
  chmod +x "$1/bin/sim-run" "$1/bin/sim-xctest"
  # 10.INIX-778: sim-launch (scripts/darwinuser/simlaunch.py) installs and launches an iOS simulator app with the runtime's backboardd, as
  # 10.INIX-770: machbroker from the dxqemu artefact, the bootstrap stand-in fixtures/lshost.c built here for the simulator
  # (coresim_catalogue.json simTarget) and the catalogue's job set (launchDaemons backboardd, launchOnDemand gamecontrollerd)
  cp "$REPO/scripts/darwinuser/simlaunch.py" "$1/bin/sim-launch"; chmod +x "$1/bin/sim-launch"
  cp "$REPO/scripts/darwinuser/dxengine.py" "$1/bin/dxengine.py"
  # 14.INIX-810: sim-launch --screenshot imports these modules from its own folder.
  cp "$REPO/scripts/darwinuser/sfbraw2png.py" "$1/bin/sfbraw2png.py"
  cp "$REPO/scripts/darwinuser/iosnap.py" "$1/bin/iosnap.py"
  cp "$REPO/scripts/darwinuser/coresim_catalogue.json" "$1/lib/coresim_catalogue.json"
  # 14.INIX-811, 14.INIX-812: sim-ui, the idb-shaped commands for the device sim-launch started: describe-all and describe-point (sim_ui.py), tap, swipe, key and text (sim_input.py, beside it)
  cp "$REPO/scripts/darwinuser/sim_ui.py" "$1/bin/sim-ui"; cp "$REPO/scripts/darwinuser/sim_input.py" "$1/bin/sim_input.py"; cp "$REPO/scripts/darwinuser/sim_axt.py" "$1/bin/sim_axt.py"; chmod +x "$1/bin/sim-ui"
  # 10.INIX-754: the device types' capabilities.plist as the Mac captured them; sim-launch reads them beside the catalogue
  rm -rf "$1/lib/devicetypes"; cp -R "$REPO/scripts/darwinuser/devicetypes" "$1/lib/devicetypes"
  "$3/clang" --target=arm64-apple-ios18.0-simulator -isysroot "$2/iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk" -fuse-ld=lld -O1 \
    -o "$1/lib/lshost-iphoneos" "$REPO/scripts/darwinuser/fixtures/lshost.c" >&2
  # 14.INIX-809 A2: the notifyd stand-in for the simulator, which has no Darwin notify server; sim-launch starts it as the first service
  "$3/clang" --target=arm64-apple-ios18.0-simulator -isysroot "$2/iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk" -fuse-ld=lld -O1 \
    -o "$1/lib/notifyhost-iphoneos" "$REPO/scripts/darwinuser/fixtures/notifyhost.c" >&2
  # 14.INIX-865: the CoreSimulatorBridge stand-in (scripts/darwinuser/simbridge); sim-launch --springboard runs it to install and open the app
  INIX_CLANG="$3/clang" INIX_SDK_IPHONESIMULATOR="$2/iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk" \
    bash "$REPO/scripts/darwinuser/simbridge/build.sh" "$1/lib/simbridge" >&2
  # 14.INIX-807: the iNIX SimFramebuffer stand-in (backboardd's display) and IOSurface stand-in (inserted into the jobs and the app), built here
  # for the simulator; sim-launch uses them through INIX_SIM_FRAMEBUFFER and INIX_IOSURFACE
  mkdir -p "$1/lib/SimFramebuffer.framework"
  INIX_CLANG="$3/clang" INIX_SDK_IPHONESIMULATOR="$2/iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk" \
    sh "$REPO/scripts/darwinuser/simfb/build.sh" "$1/lib/SimFramebuffer.framework/SimFramebuffer" >&2
  INIX_CLANG="$3/clang" INIX_SDK_IPHONESIMULATOR="$2/iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk" \
    sh "$REPO/scripts/darwinuser/iosurf/build.sh" "$1/lib/libinix_iosurface.dylib" >&2
  INIX_CLANG="$3/clang" INIX_SDK_IPHONESIMULATOR="$2/iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk" \
    sh "$REPO/scripts/darwinuser/softmtl/build.sh" --sim "$1/lib/libinix_softmtl.dylib" >&2
  # mo-86of8b: SpringBoard BKHIDUISensorService guard dylib; sim-launch --springboard loads it from INIX_SPRINGBOARD_GUARD or ../lib/springboard.dylib
  "$3/clang" --target=arm64-apple-ios17.0-simulator -isysroot "$2/iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk" \
    -O1 -fobjc-arc -dynamiclib -fuse-ld=lld -mlinker-version=1000 \
    -framework Foundation -install_name @rpath/springboard.dylib \
    -o "$1/lib/springboard.dylib" "$REPO/scripts/darwinuser/xcuitest787_springboard.m" >&2
  "$4" sign "$1/lib/springboard.dylib" >&2
}

dr_mac_tools() {
  "$3/clang" --target=arm64-apple-macos15.0 -isysroot "$2/MacOSX.platform/Developer/SDKs/MacOSX.sdk" -fuse-ld=lld -O1 \
    -o "$1/lib/lshost-macos" "$REPO/scripts/darwinuser/fixtures/lshost.c" >&2
  # 10.INIX-804: WindowServer protocol stand-in (scripts/darwinuser/ws752/wshost.c) for darwin-run's macOS session
  "$3/clang" --target=arm64-apple-macos15.0 -isysroot "$2/MacOSX.platform/Developer/SDKs/MacOSX.sdk" -fuse-ld=lld -O1 \
    -o "$1/lib/wshost-macos" "$REPO/scripts/darwinuser/ws752/wshost.c" >&2
}

dr_sim_xcconfig() {
  "$3/clang" --target=arm64-apple-ios18.0-simulator -isysroot "$2/iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk" -fuse-ld=lld -O1 \
    -framework Foundation -lobjc -o "$1/lib/xcconfig" "$REPO/scripts/darwinuser/fixtures/xcconfig.m" >&2
}

dr_mac_test_tools() {
  "$3/clang" --target=arm64-apple-macos14 -isysroot "$2/MacOSX.platform/Developer/SDKs/MacOSX.sdk" -fuse-ld=lld -O1 -fobjc-arc \
    -framework Foundation -o "$1/lib/xcconfig-macos" "$REPO/scripts/darwinuser/fixtures/xcconfig.m" >&2
  "$3/clang" --target=arm64-apple-macos14 -isysroot "$2/MacOSX.platform/Developer/SDKs/MacOSX.sdk" -fuse-ld=lld -O1 -fobjc-arc \
    -dynamiclib -framework Foundation -framework AppKit -o "$1/lib/AppKitAgent.dylib" "$REPO/scripts/darwinuser/macui/AppKitAgent.m" >&2
}
