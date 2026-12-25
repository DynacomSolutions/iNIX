# Xcode 27.0 intake (stable lane)

Candidate image `27` sha256:71d9dc1d6c4614b7ecbb328753124912b43425fc8cf1c4085d7f352026df6601 ; baseline = the pinned release 27.0.

| Component | Result | Detail |
|---|---|---|
| Pin digest | same | registry sha256:71d9dc1d6c46 vs committed sha256:71d9dc1d6c46 |
| SDK headers | same |  |
| SDK tbd | same |  |
| SDK swiftinterface | same |  |
| SDK settings | same |  |
| actool | same | 0 of 17 files differ in bytes; no version number moved |
| ibtool | same | 0 of 12 files differ in bytes; no version number moved |
| momc | same | 0 of 3 files differ in bytes; no version number moved |
| mapc | same | 0 of 1 files differ in bytes; no version number moved |
| coremlc | same | 0 of 3 files differ in bytes; no version number moved |
| app-intents | same | 0 of 6 files differ in bytes; no version number moved |
| signing | same | 0 of 5 files differ in bytes; no version number moved |
| swift-build | same | 0 of 9 files differ in bytes; no version number moved |
| llvm-lld | same | 0 of 9 files differ in bytes; no version number moved |
| xcode | same | 0 of 1 files differ in bytes; no version number moved |
| Patches: swift-build | n/a | swift-6.4.1-RELEASE -> None; no newer tag in this lane |
| Patches: swiftpm | n/a | swift-6.4.1-RELEASE -> None; no newer tag in this lane |
| Patches: lld | same | llvmorg-23.1.3 -> llvmorg-23.1.4; 2 patches apply |
| Patches: clang-x1 | same | llvmorg-23.1.3 -> llvmorg-23.1.4; 1 patches apply |
| Patches: compiler-rt | n/a | swift-6.4.1-RELEASE -> None; no newer tag in this lane |
| Rebuild: lld | same | 47.2 s on llvmorg-23.1.4 (7a941dfb2877) |
| Rebuild: clang-x1 | same | 15.3 s on llvmorg-23.1.4 (7a941dfb2877) |
| Rebuild: compiler-rt | skipped | compiler-rt: no newer tag |
| Rebuild: swift-build | skipped | swift-build: no newer tag |
| Oracle: actool-all | pass | actool-oracle.yml success: 2354 s queued, 72 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40805753537 |
| Oracle: actool-icon497 | pass | actool-oracle.yml success: 2920 s queued, 34 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40805766816 |
| Oracle: actool-symbols122 | pass | actool-oracle.yml success: 3736 s queued, 74 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40805779269 |
| Oracle: actool-payload234 | pass | actool-oracle.yml success: 8210 s queued, 30 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40805790950 |
| Oracle: actool-texture460 | pass | actool-oracle.yml success: 5619 s queued, 48 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40805802985 |
| Oracle: ibtool | pass | ib-oracle.yml success: 112 s queued, 398 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40805814574 (Xcode 26 pool: no Xcode 27 twin yet) |
| Oracle: appletools | pass | apple-tools-oracle.yml success: 631 s queued, 79 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40805826549 (Xcode 26 pool: no Xcode 27 twin yet) |
| Oracle: app-intents | pass | appshortcuts-ssu-oracle.yml success: 3233 s queued, 55 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40805838355 |
| Oracle: signing-suite | pass | codesign-verify.yml success: 540 s queued, 29 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40805850136 (Xcode 26 pool: no Xcode 27 twin yet) |
| Oracle: signing-x1 | pass | codesign-verify.yml success: 737 s queued, 25 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40805862327 |
| Oracle: gatekeeper | pass | gatekeeper.yml success: 1177 s queued, 46 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40805874394 |
| Oracle: xcodebuild-settings | pass | xcodebuild-oracle.yml success: 1012 s queued, 68 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40805886594 (Xcode 26 pool: no Xcode 27 twin yet) |
| Oracle: xcode-bundles | pass | xcode-bundles-oracle.yml success: 1254 s queued, 154 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40805898025 (Xcode 26 pool: no Xcode 27 twin yet) |
| Oracle: xctest | pass | xctest-oracle.yml success: 828 s queued, 120 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40805910262 |
| Oracle: runtime-sim | pass | runtime-sim.yml success: 1485 s queued, 223 s longest job, https://github.com/DynacomSolutions/iNIX/actions/runs/40805922764 |

## Steps

| Step | Seconds |
|---|---|
| pin | 1.2 |
| oracles-dispatch | 109.2 |
| fetch | 7058.5 |
| drift | 65.9 |
| rebase-check | 196.6 |
| rebuild | 63.4 |
| oracles-wait | 55.2 |

