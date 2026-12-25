fetch {"app": "Xcode_27.app", "sdk_files": 99081, "bytes_downloaded": 0, "layer_loads": 5010, "seconds_listing": 5417.8, "seconds_sdk_written": 6949.3, "seconds_total": 7057.9, "peak_rss_kb": 4974476}
bootstrapped <worktree-root>/inix-521/iNIX/scripts/intake/baselines/xcode-27.0-tools.json
# Xcode 27.0 intake (stable lane)

Candidate image `27` sha256:71d9dc1d6c4614b7ecbb328753124912b43425fc8cf1c4085d7f352026df6601 (None: no image step in this run); baseline = the pinned release 27.0.

| Component | Result | Detail |
|---|---|---|
| Pin digest | same | registry sha256:71d9dc1d6c46 vs committed sha256:71d9dc1d6c46 |
| SDK headers | same |  |
| SDK tbd | same |  |
| SDK swiftinterface | same |  |
| SDK settings | same |  |
| actool | same | 17 files compared |
| ibtool | same | 12 files compared |
| momc | same | 3 files compared |
| mapc | same | 1 files compared |
| coremlc | same | 3 files compared |
| app-intents | same | 6 files compared |
| signing | same | 5 files compared |
| swift-build | same | 9 files compared |
| llvm-lld | same | 9 files compared |
| xcode | same | 1 files compared |
| Patches: swift-build | n/a | swift-6.4.1-RELEASE -> None; no newer tag in this lane |
| Patches: swiftpm | n/a | swift-6.4.1-RELEASE -> None; no newer tag in this lane |
| Patches: lld | same | llvmorg-23.1.3 -> llvmorg-23.1.4; 2 patches apply |
| Patches: clang-x1 | same | llvmorg-23.1.3 -> llvmorg-23.1.4; 1 patches apply |
| Patches: compiler-rt | n/a | swift-6.4.1-RELEASE -> None; no newer tag in this lane |
| Rebuild: lld | same | 62.5 s on llvmorg-23.1.4 (7a941dfb2877) |
| Rebuild: clang-x1 | same | 200.0 s on llvmorg-23.1.4 (7a941dfb2877) |
| Rebuild: compiler-rt | skipped | compiler-rt: no newer tag |
| Rebuild: swift-build | skipped | swift-build: no newer tag |
| Oracle: actool-all | same | actool-oracle.yml success in 2426 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40805753537 |
| Oracle: actool-icon497 | same | actool-oracle.yml success in 2955 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40805766816 |
| Oracle: actool-symbols122 | same | actool-oracle.yml success in 3811 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40805779269 |
| Oracle: actool-payload234 | same | actool-oracle.yml success in 8241 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40805790950 |
| Oracle: actool-texture460 | same | actool-oracle.yml success in 5667 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40805802985 |
| Oracle: ibtool | same | ib-oracle.yml success in 511 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40805814574 (Xcode 26 pool: no Xcode 27 twin yet) |
| Oracle: appletools | same | apple-tools-oracle.yml success in 711 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40805826549 (Xcode 26 pool: no Xcode 27 twin yet) |
| Oracle: app-intents | same | appshortcuts-ssu-oracle.yml success in 3289 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40805838355 |
| Oracle: signing-suite | same | codesign-verify.yml success in 570 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40805850136 (Xcode 26 pool: no Xcode 27 twin yet) |
| Oracle: signing-x1 | same | codesign-verify.yml success in 762 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40805862327 |
| Oracle: gatekeeper | same | gatekeeper.yml success in 1223 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40805874394 |
| Oracle: xcodebuild-settings | same | xcodebuild-oracle.yml success in 1081 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40805886594 (Xcode 26 pool: no Xcode 27 twin yet) |
| Oracle: xcode-bundles | same | xcode-bundles-oracle.yml success in 1409 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40805898025 (Xcode 26 pool: no Xcode 27 twin yet) |
| Oracle: xctest | same | xctest-oracle.yml success in 948 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40805910262 |
| Oracle: runtime-sim | same | runtime-sim.yml success in 1708 s, https://github.com/DynacomSolutions/iNIX/actions/runs/40805922764 |

## Steps

| Step | Seconds |
|---|---|
| pin | 1.2 |
| oracles-dispatch | 109.2 |
| fetch | 7058.5 |
| drift | 33.1 |
| rebase-check | 202.7 |
| rebuild | 263.9 |
| oracles-wait | 93.8 |

systemd-run --user --scope -p IOWeight=10 --setenv=INIX_PYDEPS=$INIX_PYDEPS    8835.64s user 2587.94s system 149% cpu 2:07:32.09 total
