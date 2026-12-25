pin xcode-27.1-cirrus sha256:2e0dce09b0e0f18a1666c399a9bd333dbab38fad3fd40dd280aaad4be925c9d7 layers=261 matches_committed=True
dispatched 15 oracle runs: actool-all=40811832983, actool-icon497=40811845644, actool-symbols122=40811858248, actool-payload234=40811870539, actool-texture460=40811881706, ibtool=40811892486, appletools=40811903709, app-intents=40811914739, signing-suite=40811926434, signing-x1=40811938207, gatekeeper=40811952113, xcodebuild-settings=40811963538, xcode-bundles=40811974856, xctest=40811986445, runtime-sim=40811993244
fetch {"app": "Xcode_27.1.app", "sdk_files": 99095, "bytes_downloaded": 28768076328, "layer_loads": 6266, "seconds_listing": 10186.9, "seconds_sdk_written": 11806.2, "seconds_total": 11879.4, "peak_rss_kb": 4973680}
# Xcode 27.1 intake (stable lane)

Candidate image `27.1` sha256:2e0dce09b0e0f18a1666c399a9bd333dbab38fad3fd40dd280aaad4be925c9d7 (None: no image step in this run); baseline = the pinned release 27.0.

| Component | Result | Detail |
|---|---|---|
| Pin digest | same | registry sha256:2e0dce09b0e0 vs committed sha256:2e0dce09b0e0 |
| SDK headers | drift | 14 units, first: iPhoneOS.sdk: Frameworks/AVFoundation.framework; iPhoneOS.sdk: Frameworks/AVKit.framework; iPhoneOS.sdk: Frameworks/SwiftUICore.framework |
| SDK tbd | drift | 63 units, first: iPhoneOS.sdk: Frameworks/AVFoundation.framework; iPhoneOS.sdk: Frameworks/AVKit.framework; iPhoneOS.sdk: Frameworks/CoreMotion.framework |
| SDK swiftinterface | drift | 464 units, first: iPhoneOS.sdk: Frameworks/AVFAudio.framework; iPhoneOS.sdk: Frameworks/AVKit.framework; iPhoneOS.sdk: Frameworks/AVSystemRouting.framework |
| SDK settings | drift | 4 units, first: iPhoneOS.sdk: SDKSettings.json; iPhoneOS.sdk: SDKSettings.plist; iPhoneSimulator.sdk: SDKSettings.json |
| actool | drift | 17 files compared; bytes changed: actool, AssetCatalogAppleTVFoundation, Info.plist, AssetCatalogAppleWatchFoundation, Info.plist, AssetCatalogCocoaTouchFoundation; Info.plist {"CFBundleIdentifier": "com.apple.dt.AssetCatalogAppleTVFoun; Info.plist {"CFBundleIdentifier": "com.apple.dt.AssetCatalogAppleWatchF |
| ibtool | drift | 12 files compared; bytes changed: ibtool, ibtoold, IBAutolayoutFoundation, Info.plist, IBCocoaTouchToolFoundation, Info.plist; Info.plist {"CFBundleIdentifier": "com.apple.dt.IBAutolayoutFoundation"; Info.plist {"CFBundleIdentifier": "com.apple.IBCocoaTouchToolFoundation |
| momc | drift | 3 files compared; bytes changed: momc, IDEModelFoundation, Info.plist; Info.plist {"CFBundleIdentifier": "com.apple.dt.IDE.IDEModelFoundation" |
| mapc | drift | 1 files compared; bytes changed: mapc |
| coremlc | drift | 3 files compared; bytes changed: coremlc, IDEMLCompilerCore, Info.plist; Info.plist {"CFBundleIdentifier": "com.apple.IDEMLCompilerCore", "CFBun |
| app-intents | drift | 6 files compared; bytes changed: appintentsmetadataprocessor, appintentsnltrainingprocessor, intentbuilderc, ssu-cli, Info.plist, IDEIntentBuilderCore; Info.plist {"CFBundleIdentifier": "com.apple.dt.IDE.IDEIntentBuilderCor |
| signing | drift | 5 files compared; bytes changed: codesign_allocate, notarytool, stapler, xarsigner, xcsigningtool |
| swift-build | drift | 9 files compared; bytes changed: xcodebuild, IDEXCBuildSupportCore, Info.plist, Info.plist, SwiftBuild, Info.plist; Info.plist {"CFBundleIdentifier": "com.apple.dt.IDEXCBuildSupportCore",; Info.plist {"CFBundleIdentifier": "com.apple.dt.SwiftBuild", "CFBundleS |
| llvm-lld | drift | 9 files compared; bytes changed: clang, dsymutil, dyld_info, ld, libtool, lipo |
| xcode | drift | 1 files compared; bytes changed: version.plist; version.plist {"CFBundleShortVersionString": "27.1", "CFBundleVersion": "2 |
| Patches: swift-build | n/a | swift-6.4.1-RELEASE -> None; no newer tag in this lane |
| Patches: swiftpm | n/a | swift-6.4.1-RELEASE -> None; no newer tag in this lane |
| Patches: lld | same | llvmorg-23.1.3 -> llvmorg-23.1.4; 2 patches apply |
| Patches: clang-x1 | same | llvmorg-23.1.3 -> llvmorg-23.1.4; 1 patches apply |
| Patches: compiler-rt | n/a | swift-6.4.1-RELEASE -> None; no newer tag in this lane |
| Oracle: actool-all | same | actool-oracle.yml success in 2149 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40811832983 |
| Oracle: actool-icon497 | same | actool-oracle.yml success in 2319 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40811845644 |
| Oracle: actool-symbols122 | same | actool-oracle.yml success in 3294 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40811858248 |
| Oracle: actool-payload234 | same | actool-oracle.yml success in 3457 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40811870539 |
| Oracle: actool-texture460 | same | actool-oracle.yml success in 4294 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40811881706 |
| Oracle: ibtool | same | ib-oracle.yml success in 492 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40811892486 (Xcode 26 pool: no Xcode 27 twin yet) |
| Oracle: appletools | same | apple-tools-oracle.yml success in 1075 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40811903709 (Xcode 26 pool: no Xcode 27 twin yet) |
| Oracle: app-intents | same | appshortcuts-ssu-oracle.yml success in 2696 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40811914739 |
| Oracle: signing-suite | same | codesign-verify.yml success in 547 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40811926434 (Xcode 26 pool: no Xcode 27 twin yet) |
| Oracle: signing-x1 | same | codesign-verify.yml success in 1487 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40811938207 |
| Oracle: gatekeeper | same | gatekeeper.yml success in 1406 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40811952113 |
| Oracle: xcodebuild-settings | same | xcodebuild-oracle.yml success in 788 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40811963538 (Xcode 26 pool: no Xcode 27 twin yet) |
| Oracle: xcode-bundles | same | xcode-bundles-oracle.yml success in 1253 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40811974856 (Xcode 26 pool: no Xcode 27 twin yet) |
| Oracle: xctest | same | xctest-oracle.yml success in 1645 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40811986445 |
| Oracle: runtime-sim | same | runtime-sim.yml success in 3745 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40811993244 |

## Steps

| Step | Seconds |
|---|---|
| pin | 0.8 |
| oracles-dispatch | 111.1 |
| fetch | 11880.0 |
| drift | 6.5 |
| rebase-check | 199.4 |
| oracles-wait | 89.4 |

systemd-run --user --scope -p IOWeight=10 --setenv=INIX_PYDEPS=$INIX_PYDEPS    5625.93s user 2787.91s system 68% cpu 3:24:47.43 total
