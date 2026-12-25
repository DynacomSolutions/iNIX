# Xcode 27.1 intake (stable lane)

Candidate image `27.1` sha256:2e0dce09b0e0f18a1666c399a9bd333dbab38fad3fd40dd280aaad4be925c9d7 ; baseline = the pinned release 27.0.

| Component | Result | Detail |
|---|---|---|
| Pin digest | same | registry sha256:2e0dce09b0e0 vs committed sha256:2e0dce09b0e0 |
| SDK headers | drift | 14 units, first: iPhoneOS.sdk: Frameworks/AVFoundation.framework; iPhoneOS.sdk: Frameworks/AVKit.framework; iPhoneOS.sdk: Frameworks/SwiftUICore.framework |
| SDK tbd | drift | 63 units, first: iPhoneOS.sdk: Frameworks/AVFoundation.framework; iPhoneOS.sdk: Frameworks/AVKit.framework; iPhoneOS.sdk: Frameworks/CoreMotion.framework |
| SDK swiftinterface | drift | 464 units, first: iPhoneOS.sdk: Frameworks/AVFAudio.framework; iPhoneOS.sdk: Frameworks/AVKit.framework; iPhoneOS.sdk: Frameworks/AVSystemRouting.framework |
| SDK settings | drift | 4 units, first: iPhoneOS.sdk: SDKSettings.json; iPhoneOS.sdk: SDKSettings.plist; iPhoneSimulator.sdk: SDKSettings.json |
| actool | drift | 17 of 17 files differ in bytes; no version number moved |
| ibtool | drift | 12 of 12 files differ in bytes; no version number moved |
| momc | drift | 3 of 3 files differ in bytes; no version number moved |
| mapc | drift | 1 of 1 files differ in bytes; no version number moved |
| coremlc | drift | 3 of 3 files differ in bytes; no version number moved |
| app-intents | drift | 6 of 6 files differ in bytes; no version number moved |
| signing | drift | 5 of 5 files differ in bytes; no version number moved |
| swift-build | drift | 9 of 9 files differ in bytes; version moved: A 25123 -> 25124 |
| llvm-lld | drift | 8 of 9 files differ in bytes; no version number moved |
| xcode | drift | 1 of 1 files differ in bytes; version moved: version.plist 25183.107.5 -> 25183.120.5 |
| Patches: swift-build | n/a | swift-6.4.1-RELEASE -> None; no newer tag in this lane |
| Patches: swiftpm | n/a | swift-6.4.1-RELEASE -> None; no newer tag in this lane |
| Patches: lld | same | llvmorg-23.1.3 -> llvmorg-23.1.4; 2 patches apply |
| Patches: clang-x1 | same | llvmorg-23.1.3 -> llvmorg-23.1.4; 1 patches apply |
| Patches: compiler-rt | n/a | swift-6.4.1-RELEASE -> None; no newer tag in this lane |
| Oracle: actool-all | pass | actool-oracle.yml success: 2075 s queued, 73 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40811832983; pool Xcode 27.0, not 27.1 |
| Oracle: actool-icon497 | pass | actool-oracle.yml success: 2285 s queued, 34 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40811845644; pool Xcode 27.0, not 27.1 |
| Oracle: actool-symbols122 | pass | actool-oracle.yml success: 3217 s queued, 76 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40811858248; pool Xcode 27.0, not 27.1 |
| Oracle: actool-payload234 | pass | actool-oracle.yml success: 3426 s queued, 30 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40811870539; pool Xcode 26.0/27.0, not 27.1 |
| Oracle: actool-texture460 | pass | actool-oracle.yml success: 4247 s queued, 46 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40811881706; pool Xcode 27.0, not 27.1 |
| Oracle: ibtool | pass | ib-oracle.yml success: 71 s queued, 420 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40811892486 (Xcode 26 pool: no Xcode 27 twin yet) |
| Oracle: appletools | pass | apple-tools-oracle.yml success: 970 s queued, 105 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40811903709 (Xcode 26 pool: no Xcode 27 twin yet) |
| Oracle: app-intents | pass | appshortcuts-ssu-oracle.yml success: 2645 s queued, 50 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40811914739; pool Xcode 26.0/27.0, not 27.1 |
| Oracle: signing-suite | pass | codesign-verify.yml success: 518 s queued, 29 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40811926434 (Xcode 26 pool: no Xcode 27 twin yet) |
| Oracle: signing-x1 | pass | codesign-verify.yml success: 1461 s queued, 26 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40811938207 |
| Oracle: gatekeeper | pass | gatekeeper.yml success: 1360 s queued, 46 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40811952113; pool Xcode 27.0, not 27.1 |
| Oracle: xcodebuild-settings | pass | xcodebuild-oracle.yml success: 573 s queued, 214 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40811963538 (Xcode 26 pool: no Xcode 27 twin yet) |
| Oracle: xcode-bundles | pass | xcode-bundles-oracle.yml success: 1079 s queued, 173 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40811974856 (Xcode 26 pool: no Xcode 27 twin yet) |
| Oracle: xctest | pass | xctest-oracle.yml success: 1546 s queued, 98 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40811986445; pool Xcode 27.0, not 27.1 |
| Oracle: runtime-sim | pass | runtime-sim.yml success: 3521 s queued, 223 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40811993244; pool Xcode 27.0, not 27.1 |

## Steps

| Step | Seconds |
|---|---|
| pin | 0.8 |
| oracles-dispatch | 111.1 |
| fetch | 11880.0 |
| drift | 6.1 |
| rebase-check | 214.1 |
| oracles-wait | 46.7 |

