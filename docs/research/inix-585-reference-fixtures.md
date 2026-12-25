# 9.INIX-585: reference oracles as committed fixtures, checked in CI with no Mac

Task: 9.INIX-585, the first row on the Mac switch-off path of 9.INIX-583 (`inix-583-mac-retirement.md`). Dates: 2026-10-30 to 2026-10-31. Part 1 is PR #610. Part 2 (branch `inix-585b`) re-captures every scope on both Xcodes, adds the missing Xcode 27 twins, inspects the remaining scopes of the 583 table, and runs the WatchKit cell in CI.

Goal: every reference comparer runs in CI from committed Apple output, with the Mac runners offline. The Mac was used only to capture Apple's output. Every check below ran on Linux with no Mac access. Texture is left to INIX-584.

Mac builds: Xcode 26.0 (17A324) on `mac-vm-apple`, and Xcode 27.0 (27A266a) on `[apple-builder, apple-xcode27]`. The Xcode version of every fixture below was read from its own job log: `xcodebuild -version` where the job prints it, otherwise the version string actool writes into its cars (radiosity239, tvos240), `DTXcodeBuild` in the built app (export-344), or the runner name (mapclab, whose job now prints the version too).

## 1. What is Mac-free

| Scope | Committed Apple side | Runs (Xcode 26.0 / Xcode 27.0) | Runner cell | Result on Linux |
|---|---|---|---|---|
| tvOS payload (7.INIX-240) | committed actool cars (`make_oracle_240.py`) | existing | `assets-compare240` (offline) | `renditions byte-equal / total: 473 / 475; undecoded, differing, missing or extra: 0`. `--min-bytes 473` fails on any regression. |
| generated symbols (INIX-497) | committed | existing | `assets-symbols497` (offline) | `'diff': (0, [])`. The script exits 1 on a difference or a missing symbol. |
| CoreUI input cars (234, 237, 238, 239, 240, 311) | `docs/research/artifacts/inix-{234,237,238,239,240,311}`, renewed on main by 4.INIX-650 (#655) | written on Linux | `assets-coreui-cars-check` (offline, main) | See section 2. |
| CoreUI over Linux cars (INIX-234) | `examples/coreui-oracle/payload234-xcode{26,27}.log.gz`, as on main (4.INIX-650) | see `examples/coreui-oracle/README.md` | `assets-coreui234-xcode26`, `-xcode27` (offline) | Unchanged from main. |
| visionOS texture items (INIX-237) | same logs | same | `assets-coreui237-xcode26`, `-xcode27` (offline) | `6 of 6 texture renditions read by CoreUI, 0 errors` for both cars, `assetutil texture items equal to the actool car: True`. Output equal on both Xcodes. |
| tvOS radiosity (INIX-239) | `examples/coreui-oracle/radiosity239-*.log.gz`, as on main (4.INIX-650) | see `examples/coreui-oracle/README.md` | `assets-coreui239-*` (offline) | Unchanged from main. |
| tvOS cars (INIX-240): actool output | `examples/asset-oracle/tvos-valid`, `examples/asset-oracle-xcode27/tvos-valid` | 41118710694 (26.0 17A324, from the cars) / 41126033251 (27.0 27A266a) | `assets-compare240` (offline) | The fresh actool cars are byte-equal to the committed ones: 28 of 28 on each Xcode. |
| Xcode-built bundles (INIX-123, 247) | `examples/xcode-bundles-oracle/bundles-xcode{26,27}.tar.xz` | 41118818434 (26.0 17A324) / 41118823151 (27.0 27A266a) | `bundle-xcode-oracle` (offline) | `24 Xcode bundles, check.py ok, roundtrip: 0 mismatches` on each. Both fresh runs pack to files byte-identical to the committed ones, so the Xcode 27 file of run 40850686583 stays. |
| Debug debug-dylib stub (4.INIX-343) | `examples/debug-dylib-oracle/bundles-xcode{26,27}.tar.xz` | 41118827174 (26.0 17A324) / 41118831183 (27.0 27A266a) | `bundle-xcode-oracle` | `12 Xcode bundles, check.py ok, roundtrip: 0 mismatches` on each. |
| App Intents extension (5.INIX-252) | `scripts/appintents/fixtures/ext/xcode-*.actionsdata` (Xcode 26), `fixtures/ext/xcode27/` (Xcode 27) | 41118835592 (26.0 17A324) / 41118840013 (27.0 27A266a) | `appintents-ext-selftest` (offline) | `appintents ext self-test: ok`: the 14 Linux stand-in outputs differ from Xcode 26 only at the paths of `known-diffs.json` and equal Xcode 27 exactly. The App Intents discovery half of the job is a runtime check (rows 596, 597); `docs/research/inix-252-discovery.json` stays. |
| macOS DT keys (3.INIX-390) | `examples/xcode-dt-oracle/xcode-{26.0,27.0}-dt-keys.json` | 41099888268 / 41099898550 | `swiftbuild-dt-assert-selftest` | `dt_assert.py` compares every key of the platform with the committed file for that Xcode. |
| App Shortcuts training (INIX-203, 340) | `examples/appintents-ssu-oracle/xcode{26,27}/SSUProbe.app` | 41118720960 (26.0 17A324) / 41118725885 (27.0 27A266a) | `appintents-ssu-oracle` (shared, `xcode-inputs`) | `SAME` for `root.ssu.yaml`, `nlu/nlu.lzfse` and the version file on both, using the Cirrus image's Xcode 27.1 resources. |
| UIKit/AppKit `#Preview` (3.INIX-556) | `examples/previews-kit` expected text | existing | `apple-macros-expand556` (shared, `xcode-inputs`) | 8 of 8 iOS and macOS files equal on both lanes. tvOS differs, an exception `expand556.sh` already allows. |
| corpus settings (INIX-520, 538, 550, 561) | `examples/xcodeproj-corpus/oracle-xcode{26,27}.tar.xz` and `sdkdata/` | 41035330242 (26.0 17A324) / 41035334691 (27.0 27A266a), from 4.INIX-575 (#591) | `xcodeproj-corpus-compare` (shared, `xcode-inputs`) | The committed tars are main's (4.INIX-575: ReactiveSwift with its submodules, 3206 captures); this branch took them in the main merge. This row's own fresh captures (runs 41118681973 and 41118686745) differed from the old ones only in `TARGET_DEVICE_IDENTIFIER` (44 lines in 36 files per Xcode) and the timestamps of the `.err` files. `ci_corpus.py` on them: `90722 comparisons ... 0 differences; destination choice 170/170 agree, destination refusals 786/786 agree` per lane, built-ins `0 differ 0 missing` (262 refused on Xcode 26, 662 on Xcode 27, each with its stated reason), `rc=0`. |
| WatchKit stub (3.INIX-553) | `examples/xcodeproj-watch/oracle553-xcode{26,27}.log` | 41118691657 (26.0 17A324) / 41118696837 (27.0 27A266a) | `xcodeproj-watch553-compare` (shared, `xcode-inputs,xcode-lanes-inputs`) | `gate: pass` on both lanes (section 3). |
| apple-tools tools: Metal, momc, mapc, coremlc (4.INIX-021, 127) | `docs/research/artifacts/inix-127/oracle` (Xcode 26), `inix-519/oracle-xcode27` (Xcode 27) | 41118867319 (26.0 17A324) / 41118872572 (27.0 27A266a) | `appletools-selftest`, `appletools-xcode27-compare` (offline, new) | `Ran 95 tests ... OK (skipped=3)` with the fresh Xcode 26 oracle. Of the 207 files of the fresh Xcode 27 run, 198 are byte-equal to the committed 4.INIX-519 ones (all 108 Metal files, 74 Core ML files, the `.mom` files and the mapc output). The other 9 are the 8 `xcmapping.xml` inputs (new UUIDs and the current mapping fixtures) and `Structure 2.omo` in a third reference order, which is kept in `momc-order`. Both comparers accept any Apple order of that file and no other difference. `xcode27_compare.py` on the replaced oracle: `wide: 91 of 91`, `vinfo: 356 of 356`, `omo3: 135 of 135`, `mapc: 14 of 14`, `mom4: 24 of 24`, `mom5: 22 of 22`, `mom6: 28 of 28`, rc 0. |
| apple-tools coredata (4.INIX-391, 519) | `docs/research/artifacts/inix-519/oracle-xcode27/logs/hashlab.txt` (the hashes), `inix-585-oracles/coredata-methods-xcode{26,27}.txt.gz` (new) | 41118877093 / 41118881512 | `appletools-selftest` | Mode `coredata` prints the Core Data method table and then disassembles the hash methods with lldb. Both fresh runs list the same 344 methods and 70 instance variables at the same offsets, apart from the framework's load address. On both runners lldb stops with `cannot get permission to debug processes` (a non-interactive session), so no new disassembly came. That is not a gap in the check: `property_hash` and `entity_hash` are compared in `appletools-selftest` with the 111 property hashes and the entity hashes Xcode printed (`hashlab.txt`). Core Data is part of macOS, not Xcode; running it on Linux is 596. |
| apple-tools mapclab (4.INIX-392) | `docs/research/artifacts/inix-392/oracle` | 41118885480 (26.0 17A324) / 41118889530 (27.0 27A266a) | `appletools-selftest` | The 14 `.cdm` files of the fresh Xcode 26 run and of the Xcode 27 run are byte-equal to the committed ones. The mapclab job printed no `xcodebuild -version`; its runners (`mac-vm-apple-runner-5zj44`, `mac-vm-apple-xcode27-runner-5qmqc`) name the Xcode, and the job now prints the version for the next capture. |
| xcodebuild settings (INIX-100) | `examples/xcodeproj-fixtures/xcodebuild/expected.json`, `expected-xcode27.json` | 41118894064 (26.0 17A324) / 41118898182 (27.0 27A266a) | `xcodeproj-ingest-compare_xcodebuild-selftest` (offline) | `compare_xcodebuild.py --capture ... --record` on the fresh Xcode 26 run writes the committed file unchanged: `370 comparisons in 24 cells, 0 differences`. The Xcode 27 run is committed as `expected-xcode27.json`; offline mode checks both: `370 comparisons in 24 cells, 0 differences` for each Xcode (382 since 3.INIX-639 added `GENERATE_INFOPLIST_FILE`). |
| run path (4.INIX-561) | `docs/research/evidence/inix-561/runpath-xcode{26,27}.json` | 41118902625 (26.0 17A324) / 41118907784 (27.0 27A266a) | `xcodeproj-ingest-runpath_check-selftest` (offline) | The fresh Xcode 26 run gives the same `LC_RPATH` and link `-rpath` lists. So does the fresh Xcode 27 run. `runpath_check: ... 2 variants, 0 differences` on each. |
| fixtures555, multi537, link557 (3.INIX-555, 537, 557) | `docs/research/artifacts/inix-585-oracles/{fixtures555-xcode26,fixtures555-xcode27,multi537-xcode27,link557-xcode26,link557-xcode27}.txt.gz` | fixtures555 41118913317 (26.0 17A324) / 41118917634 (27.0 27A266a); multi537 41118922187 (27.0 27A266a); link557 41118927752 (both) | `xcodeproj-fixture-oracles` (shared, `xcode-inputs,xcode-lanes-inputs`), `-selftest` (offline) | Section 4. |
| repro-218, arm64e-x1-235, x1-419 | `artifacts/inix-218-repro.json`, `artifacts/inix-235`, `artifacts/inix-419/xcode27-results.txt.gz` | 39715531475, 39778795705 / 40652091839 | `signing-apple-views`, `-selftest` (offline) | Section 5. |
| compare-268 (8.INIX-268), Xcode side | `docs/research/artifacts/inix-585-oracles/compare268-xcode{26,27}.json.gz` | 41123470808 (26.0 17A324) / 41123475891 (27.0 27A266a) | none in CI yet | Section 6. |

## 2. Findings

- **The CoreUI input cars have drifted from their writers.** The CoreUI comparers read Linux-written cars in `docs/research/artifacts/inix-{234,237,238,239,240,311}`, and the Mac captures record what CoreUI made of exactly those bytes. The cars were committed on 2026-10-22, and many writer commits have changed the output since. This branch first renewed the cars and took the six CoreUI captures again (runs 41125950890, 41125966765, 41125983165, 41126001168, 41126017577, 41126033251). After the merge of main, the writers had changed again: 7 of the 24 renewed cars no longer matched (inix-234 ios-single-icon-images, tvos-image-colour, visionos-icon-layers-fse; inix-237 visionos-lab-textures; inix-240 t240_I_grey, t240_L_mixed; inix-311 visionos-atlas). Main's `carread.py` (4.INIX-589/604) also checks the cars against `docs/research/artifacts/inix-589/coreui27-hashes.json`, taken from Mac run 40692491429 over the old cars. The renewal is therefore dropped from this branch: the cars, the payload234 and radiosity239 captures and `coreui27-hashes.json` stay as on main, and `make_coreui_cars.py`, `compare_coreui_240.py` and the cells `assets-coreui-cars-check`, `assets-coreui239-xcode27` and `assets-coreui240` are removed. 4.INIX-650 (#655) has since renewed the cars, the six captures, the coreui27 hashes and the carread totals together on main, and this branch takes main's copies.
- **Payload cars do not regenerate byte-equal.** The CoreUI comparers read the committed cars in `docs/research/artifacts/inix-{234,237,238,311}`. Running `make_payload_cars_234.py`, `make_payload_cars_237.py` and `make_oracle_311.py` today gives different bytes for all 13 cars. The fixtures are therefore tied to the committed cars, which stay. **Update (4.INIX-650):** all 24 CoreUI input cars (`inix-{234,237,238,239,240,311}`) were renewed with main's writers and the six CoreUI captures taken again over them (runs 41453745383, 41453751673, 41453758204, 41453765308, 41453772055, 41453779669; see `examples/coreui-oracle/README.md`). `make_coreui_cars.py check` (cell `assets-coreui-cars-check`) now keeps the cars and their writers together.
- **Apple's momc does not write `Structure 2.omo` in one order.** Runs 39693175501 and 41118867319 (both Xcode 26.0 17A324) and the Xcode 27.0 capture of 4.INIX-519 differ in two pairs of object references (bytes 6455/6471 and 7855/7863). Run 41118872572 (Xcode 27.0) adds a third order of the same references. Their `.mom` files are byte-equal. The self-test now keeps every capture (`docs/research/artifacts/inix-585-oracles/momc-order`) and requires the Linux output to equal one of them, and the captures to differ only at those bytes.
- **Xcode 27 changes the slice order of watchOS executables.** Xcode 27 writes arm64 first and arm64_32 second. Xcode 26 wrote arm64_32 first. ld raises the arm64 slice's `minos` to 26.0, the first watchOS release on arm64. The arm64_32 slice keeps the `MinimumOSVersion` from Info.plist (10.0). `check.py` now reads the lowest `minos` across slices.
- **`LINK_OBJC_RUNTIME` depends on a file in the SDK.** swift-build sets it to YES when `usr/lib/libobjc.tbd` exists in the SDK. With only `SDKSettings.json` committed, 42 built-in cells per lane differed. An empty marker per SDK closes them.
- **The Cirrus image's Xcode 27.1 SSU resources reproduce Xcode 26.0 and 27.0 training byte for byte**, including `nlu.lzfse`.
- **Xcode 26 and Xcode 27 link our fixture with different spellings.** Xcode 26 puts each target's `-add_ast_path` list into `TARGET-linker-args.resp`, passes `-dead_strip` to clang itself, and adds no `@loader_path` rpath for a target with package products. Xcode 27 does all three as Linux does. The Linux link command equals Xcode 27's argument for argument (section 4).

## 3. WatchKit 553 in CI

`scripts/xcodeproj-ingest/ci553.sh WORK DOWNLOADS` builds the WatchKit fixture once per lane with that Xcode's own SDKs and runs `watch553.py compare` against both committed Xcode logs.

- The lanes come from a new registry-cached recipe, `scripts/ci/xcode-lanes-inputs.sh`. It reads the six platforms `make_developer_dir.py --xcode-sdks` needs (AppleTVOS, AppleTVSimulator, XROS, XRSimulator, WatchOS, WatchSimulator) and `version.plist` from the pinned public Cirrus images: Xcode 26.0 (`ghcr.io/cirruslabs/macos-tahoe-xcode:26`, `sha256:49c83cf0...`, the pin of 3.INIX-568) and Xcode 27.0 (`xcode-27-cirrus`). It uses `scripts/sdk/lazy_lanes.py` with the lazy layer reader of `lazy_sdks.py`, with no Apple login and no disk reassembly. `lazy_lanes.py` is a separate file because `lazy_xcode.py` and `xcode_images.py` are hashed into the `xcode-inputs` key, whose cold build takes hours. The recipe also pulls the pinned `swift-build-relocatable` and `viraptor-actool` from the toolchains lock. Its build step fetches the pinned pip zipapp through `get` with its SHA-256, as 13.INIX-638 requires of every download (`ci-fetch-retry-selftest`).
- A CI pod has no user namespaces (`inix-525-metal-xcode27-container.md`), so bubblewrap cannot start. `ci553.sh` probes bubblewrap first. When the probe fails it sets `INIX_SANDBOX_NONE=own-fixture`, and `sandbox.sh` then runs the command with an empty `HOME` and `TMPDIR` under the work directory. Only our own fixtures are built this way. The pod is then the boundary. The corpus cells, which build untrusted projects, never set this value. Later CI pods could start bubblewrap but had a release older than 0.10, without overlays, and every build failed with `bwrap: Unknown option --overlay-src` (run 41458968985). The probe of `ci553.sh` and `ci_fixture_oracles.py` therefore tries the overlay options `sandbox.sh` uses, and such a bwrap also takes the own-fixture path. On the pod the pinned `swbuild`, `SWBBuildServiceBundle` and `swift-build` then failed to start (`libswiftCore.so: cannot open shared object file`, rc 127, run 41473482085): their RUNPATH names the Swift 6.4.1 runtime of the host that built them. A first workaround put a directory of links to the Swift 6.4.1 runtime on `LD_LIBRARY_PATH`; it had to leave out `libncurses` and `libtinfo`, because with them the pod's `libncursesw` failed with `undefined symbol: _nc_safe_fopen` (run 41490853399). INIX-658 replaces it: both scripts now run `swift-build-relocatable`, whose RUNPATH is `$ORIGIN`-relative (`docs/research/inix-653-relocatable-runpath.md`, section 7), with no `LD_LIBRARY_PATH` at all.
- Local runs, both with `gate: pass` and these lines on each lane:

```
Xcode 26 watchsimulator-adhoc: equal (stub byte-equal, 6 other files differ, paths equal)
Xcode 26 watchsimulator-unsigned: equal (stub byte-equal, 3 other files differ, paths equal)
Xcode 26 watchos-adhoc: Xcode refused (error: "WatchApp" has entitlements that require signing with a development certificate. ...): reason recorded
Xcode 26 watchos-unsigned: equal (stub byte-equal, 3 other files differ, paths equal)
Xcode 27 ... (the same four lines)
gate: pass
```

  The first run used bubblewrap and the full lane trees. The second used pod mode (`INIX_SANDBOX_NONE=own-fixture`) and trees that hold only the six platforms and `meta/version.plist`, the layout the recipe writes. The third ran `xcode-lanes-inputs.sh build` itself (`build_rc=0`): lane 26 45981 files from 4.1 GB read and lane 27 45496 files from 18.6 GB read, 26.0 17A324 and 27.0 27A266a in their `version.plist`, about two hours in total. `ci553.sh` in pod mode on those lanes gave `gate: pass`, `rc=0`. The fresh captures of runs 41118691657 and 41118696837 give `gate: pass` too.

## 4. fixtures555, multi537 and link557

`scripts/xcodeproj-ingest/ci_fixture_oracles.py WORK DOWNLOADS` builds MultiApp, MultiPkgApp, ResApp, UIProbe and the workspace fixture once on Linux with `build_project.py` (the `inix build` recipe: simulator, arm64, Debug). It then compares the builds with the committed Xcode captures.

- fixtures555: bundle paths and Info.plist, per Xcode. The SDK and Xcode version keys are out of scope, because CI builds with the stable SDK; `swiftbuild-dt-assert-selftest` compares those keys per Xcode. The workspace fixture used to fail on both sides for the same cause, a target without an Info.plist. Since 3.INIX-656 its Core framework sets `GENERATE_INFOPLIST_FILE = YES`, so it is now compared with the 3.INIX-656 oracles (`docs/research/evidence/inix-656/oracle-xcode{26,27}.json`, cell `iphonesimulator-Debug`): the App.app paths and Info.plist, the Core.framework paths and Info.plist, and the embedded Core Info.plist, which must equal the framework's own on both sides. It builds with `CODE_SIGNING_ALLOWED=NO` and `PBXCP_STRIP_UNSIGNED_BINARIES=NO`, as 3.INIX-656 does, because the Linux `strip` rejects `-no_atom_info` (3.INIX-655). With signing off, the ad hoc signature check of `build_project.py` then stops at its `sign` stage after the product is written; the comparison accepts that stage when the product exists.
- A Debug build runs `dsymutil`. A CI pod has no `/usr/bin/dsymutil` (`unable to spawn process 'dsymutil'`, run 41523604963), so `ci_fixture_oracles.py` links LLVM 23.1.3's into `DEVELOPER_DIR/usr/bin`, where Swift Build looks first.
- multi537: the same comparison against the Xcode 27 run, plus Xcode's `otool -L` against the load commands of our binaries.
- link557: the ordered clang link command of every product, with machine paths replaced. Against Xcode 27 the only allowed differences are `-reproducible` and `-no_warn_duplicate_libraries` (ld-prime options, Xcode only), and `-fuse-ld=lld`, `--ld-path` and `-resource-dir` (the Linux toolset). Against Xcode 26 the three spellings of section 2 are named too. The Xcode 26 package prelink (`Greeter.o`) is not compared, because Linux writes Xcode 27's prelink.

Result, local, with the captures in this branch:

```
fixtures555 Xcode 26 multiapp: 18 paths equal, Info.plist equal
fixtures555 Xcode 27 multiapp: 18 paths equal, Info.plist equal
fixtures555 Xcode 26 multipkgapp: 6 paths equal, Info.plist equal
fixtures555 Xcode 27 multipkgapp: 6 paths equal, Info.plist equal
fixtures555 Xcode 26 resapp: 22 paths equal, Info.plist equal
fixtures555 Xcode 27 resapp: 22 paths equal, Info.plist equal
fixtures555 Xcode 26 uiprobe: 6 paths equal, Info.plist equal
fixtures555 Xcode 27 uiprobe: 6 paths equal, Info.plist equal
fixture-ws Xcode 26 App.app: 11 paths equal, Info.plist equal
fixture-ws Xcode 26 Core.framework: 12 paths equal, Info.plist equal
fixture-ws Xcode 27 App.app: 11 paths equal, Info.plist equal
fixture-ws Xcode 27 Core.framework: 12 paths equal, Info.plist equal
multi537 Xcode 27 MultiApp: 18 paths equal, Info.plist equal, otool -L 20 names equal
multi537 Xcode 27 MultiPkgApp: 6 paths equal, Info.plist equal, otool -L 10 names equal
link557 Xcode 26 MultiApp: 3 clang links equal, 0 named, 0 differ
link557 Xcode 26 MultiPkgApp: 1 clang links equal, 1 named, 0 differ
link557 Xcode 27 MultiApp: 3 clang links equal, 0 named, 0 differ
link557 Xcode 27 MultiPkgApp: 2 clang links equal, 0 named, 0 differ
fixture oracles: every Linux build equals Xcode 26 and Xcode 27, apart from the differences named in ci_fixture_oracles.py
rcfix=0
```

## 5. repro-218, arm64e-x1-235 and x1-419

These three scopes already had Apple's output committed. `scripts/signing/apple_views_check.py` is their comparer:

- 8.INIX-218: `compare.verdict_apple` on Apple's own two builds (passes natural and pinned).
- 7.INIX-235 and 7.INIX-419: every fact Apple's lipo, otool, vtool, codesign and dyld_info printed about the two committed Linux-built images is read again from the committed bytes and must be equal. That covers the header words, the architecture name, the `otool -hv` line, `LC_BUILD_VERSION`, Identifier, the CodeDirectory line, the Info.plist entry count and the section sizes. Xcode 26.0's tools have no name for the arm64e.x1 subtype (12) and print `cputype 16777228 cpusubtype 12` and `12 0x80` instead, and the reader spells it per Xcode.

```
verdict: ok (natural: 7 identical, 8 differ; pinned: 11 identical, 4 differ)
7.INIX-235 Xcode 26.0 tools, arm64e: 5 facts compared, equal
7.INIX-235 Xcode 26.0 tools, arm64e-x1: 5 facts compared, equal
7.INIX-419 Xcode 27.0 tools, arm64e.x1 image: 5 facts compared, equal
apple views: 218 verdict holds; 235 and 419 Apple tool output equals the committed images
```

## 6. compare-268

`scripts/watch-vision-dist/vm_compare.py` writes one record per run, and `compare.py` reads that record. Both runs ran with no Linux IPAs given, so each record holds the Xcode side only: all 8 products (WatchOnly, WatchIndependent, WatchCompanion and VisionProbe, device and simulator) with `build_exit` 0. The record's own `xcode` field says `Xcode 26.0 Build version 17A324` and `Xcode 27.0 Build version 27A266a`. A device product is signed with `codesign` after an unsigned build, because a signed device build needs a team, which is what the record's `signed_by` says. The two records are committed as the Apple side.

The comparison cannot run in CI yet. `compare.py` compares that record with the Linux IPAs in its `linux_signed` section, and those come from `watch-vision-dist-run`, a toolchain cell with `INIX_COMPANION_WORK` and `INIX_VISION_WORK`, which no CI recipe provides. The missing part is a recipe that builds the companion and visionOS fixtures in CI and a step that feeds the IPAs to `compare.py` next to the committed record. Apple's `codesign` over the same bytes (`apple_resign`) is the only part that needs Apple code, and it runs under INIX-596. That work needs a new row; it is not in 586 or 590.

## 7. What has no comparer yet, and which row replaces the Mac

No scope is left needing a Mac. Each one below names the row that removes the Mac for it.

| Scope | Why | Row |
|---|---|---|
| reality-oracle | There is no Linux realitytool. Apple's own realitytool runs on Linux under INIX-596. | 596 |
| export-344 | Replaced on Linux by `scripts/bundle/export_archive.py` (9.INIX-681, `inix-681-linux-export-archive.md`), which reproduces the refusals below from the committed transcripts in `examples/export-681/`. The fresh runs 41118844166 (Xcode 26.0, `DTXcodeBuild` 17A324 in the archived app) and 41118850969 (Xcode 27.0, 27A266a) give the same three refusals as before: `No Team Found in Archive`, `No signing certificate "iOS Distribution" found` and `No profiles for 'dev.inix.throwaway' were found`. | 596 |
| icon509/527/542 (RenderBox) | Needs IconRendering introspection on the GPU path. | 563 |
| CoreUI checks themselves (payload234, radiosity239, tvos240) | The captures are committed and checked, but each new car needs CoreUI to read it. A Linux CSI and car reader replays them. | 589 |
| tvos240 CoreUI on a tvOS simulator, ib nib-load, other runtime scopes | Runtime: needs Darwin userland and a simulator. | 596, 597, 598 |
| compare-268, Linux side in CI | Section 6. The Xcode side is committed. | New row needed (CI recipe for the companion and visionOS fixtures); `apple_resign` is 596. |
| Future Xcode releases | Each new Xcode needs one capture until the batch becomes tool-hash gating from the Cirrus image. | 586 |

## 8. Mac use in this task

- Batch 1 (2026-10-30, branch `inix-585`, runs 41099833915 to 41105212886) gave the part 1 fixtures. I cancelled its queued remainder to save queue time. That was wrong: there is no cap on Mac runs. Everything it covered is captured again here.
- Batch 2 (branch `inix-585b`, both Xcodes wherever a twin exists): corpus, radiosity, tvos240, SSU, WatchKit, bundles, debugdylib, appintents-ext, export-344, compare-268, apple-tools tools, coredata and mapclab, xcodebuild settings, run-path, fixtures555, multi537 and link557. Run IDs are in section 1.
- I cancelled six CoreUI runs of my own right after dispatch (41122467147, 41122472339, 41122477451, 41122482491, 41122492065, 41122497805), because their input cars were only partly renewed. They were dispatched again over the renewed cars: 41125950890, 41125966765, 41125983165, 41126001168, 41126017577 and 41126033251. No other branch's runs were touched. Those six captures are not committed: the renewal they belonged to was dropped (section 2).

## 9. The full offline set

The whole cell list ran on Linux at 3eab8ec5, in a detached worktree that nobody merges into, under a 3.5 hour bound: `181 pass, 0 fail, 0 skipped`, `rc=0`. An earlier run at the same commit, while the host load average was near 300, timed out four cells: `appletools-selftest`, `runner-selftest` and `runtime-class-selftest` at 1200 s, and `runner-perf-selftest`. Each passed alone at the same commit. The later merge of origin/main (#595) changes only `rbcpu.py`, `probe_542.py` and `stages.json`, and the cells that read them (`capability-matrix-selftest`, `capability-matrix-check`, `assets-icon503-selftest`, `assets-icon503-selftest-xcode27`) were run again after it, at 64ecea73: `4 pass, 0 fail, 0 skipped`.

## 10. Reproduce

```
python3 -I scripts/runner/run.py run --mode offline --out RES.json
python3 -I scripts/signing/apple_views_check.py
INIX_XCODE_LANES=LANES bash scripts/xcodeproj-ingest/ci553.sh WORK DOWNLOADS
INIX_XCODE_LANES=LANES python3 -I scripts/xcodeproj-ingest/ci_fixture_oracles.py WORK DOWNLOADS
python3 -I scripts/appintents/ssu_fixture.py check DOWNLOADS/xcode-27-cirrus/ssu-resources
bash scripts/apple-macros/ci556.sh WORK DOWNLOADS
python3 -I scripts/xcodeproj-ingest/ci_corpus.py WORK
```

`LANES` is the tree `scripts/ci/xcode-lanes-inputs.sh build` writes (`$INIX_XCODE_LANES_ROOT/lanes`).
