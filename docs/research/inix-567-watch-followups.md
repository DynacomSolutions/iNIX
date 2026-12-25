# INIX-567: watchOS follow-ups (device families, ad hoc refusal, lipo order, watchOS template catalogues)

Task: 3.INIX-567. Date 2026-10-30. Follows 3.INIX-553 (`inix-553-watchkit-stub.md`, #570), whose follow-ups 1 to 3 this row takes up. This note makes no claim of complete Xcode compatibility.

## 1. Gaps first

- **Xcode refuses every ad hoc (`CODE_SIGN_IDENTITY=-`) device build of an app outside macOS.** This covers iOS, tvOS, visionOS and watchOS, in Debug and Release, with or without `CODE_SIGN_INJECT_BASE_ENTITLEMENTS`. Linux now refuses only the watchOS ones, with Xcode's message. iOS, tvOS and visionOS device builds are still signed ad hoc on Linux.
  - `e2e_pif.sh` and `corpus.py` (3.INIX-520 records iOS device PIFs with identity `-`) depend on that.
  - Refusing those too is a policy change for the owner: follow-up 1. In `watch567.py`, the 12 such cells per lane carry this reason (`ADHOC_GAPS`). They are not counted as equal.
- **WatchKit storyboards are refused, not compiled.** This affects `examples/xcodeproj-watch-ib`, the shape of Kingfisher-watchOS-Demo's `Interface.storyboard`.
  - Xcode's ibtool writes `Base.lproj/Interface.plist`, a binary plist with these keys:
    - `controllers`: identifier to `controllerClass` (the mangled Swift class) and `items`.
    - `root`: the `nextPage` order.
  - The compile and link steps write the same dictionary with different key orders (sha `1b137062…` against `9ab5a261…`, 617 bytes each), so byte equality needs Core Foundation's dictionary order. Section E of `oracle567.sh` records both files on both Xcodes.
  - This is the ibtool stand-in's area (4.INIX-551, #574): follow-up 2. Kingfisher-watchOS-Demo stops there.
- **The rule for the ad hoc message is inferred from two fixtures.**
  - The watch fixture has no `CODE_SIGN_STYLE`, so it is Automatic. Xcode says `has entitlements that require signing with a development certificate`.
  - DevFam sets `Manual`. Xcode says `requires a provisioning profile`.
  - to_pif.py chooses the message by the target's own `CODE_SIGN_STYLE`. A setting that comes only from an xcconfig file is not read (Automatic is assumed).
- **The lipo stand-in is fitted to the probes measured.** Xcode 26's order is cctools' `cmp_qsort`, and Xcode 27's differs only in counting arm64_32 as arm64. These forms were not measured and are refused:
  - For Xcode 27: x86 next to a slice outside the arm64 family at the same alignment.
  - For Xcode 27: two x86 slices whose input order is not cputype order.
  - For Xcode 27: arm64 slices out of subtype order next to arm64_32.
  - In `-create`: archives of 32-bit objects, archive members that are not object files, and cputypes other than x86 and arm64 on Xcode 27.
  - The `-create` alignment rules are fitted to 15 probes per Xcode: executables, dylibs, objects, archives, a header-only i386 file, and segments at address 0 and 0x1000. Other shapes follow the same rules unmeasured.
  - Every operation other than `-create`, `-thin`, `-extract`, `-info` and `-archs`.
- **The macOS lab cells pass with the swbuild of main's patches, not with the shared install as it stands.** The two cells are `macos-lab-run` and `macos-lab-swbuild-sign`.
  - `toolchains/swift-build-patched` now carries 3.INIX-571's unmerged patch 0016: a bundle signed ad hoc gets no entitlements.
  - With that install, `macos-lab-swbuild-sign` fails with `LabPlugIn.bundle: --entitlements [] is not one existing file`, on main too.
  - That expectation belongs to 3.INIX-571.
- **Kept from 3.INIX-553:**
  - The extension binary differs (Linux swiftc and ld64.lld).
  - Xcode alone writes `BuildMachineOSBuild`.
  - On Xcode 27 SDKs, Alamofire's watchOS app stops at deployment target 6.0, below the SDK range. Xcode 27 also stops there.
- **The actool dependency file's version record follows `INIX_ACTOOL_XCODE` (4.INIX-552).** `make_developer_dir.py` does not bake it into the launcher, as it does `INIX_XCODE_VERSION` for lipo. A lane-27 Linux build therefore records `actool-24127`.
  - The dependency file is not in the bundle.
  - The byte comparison in section 4 sets the variable.
  - 4.INIX-569 (branch `inix-569`) bakes it into the launcher, so it is not a follow-up of this row.

## 2. What changed

- **`scripts/swiftbuild/patches/0015-SWBCore-give-synthesized-Apple-Swift-SDKs-the-SDK-s-.patch`.**
  - `SDKRegistry.synthesizedSDK` gives an Apple Swift SDK's synthesized SDK the `SupportedTargets.<platform>.DeviceFamilies` of the `SDKSettings.plist` at its SDK root. The helper is `appleDeviceFamilies`.
  - `mergeUIDeviceFamilyContent` then writes `UIDeviceFamily` for device builds, as it already did for simulator builds, whose SDK comes from the developer directory.
  - Test: `synthesizedAppleSDKDeviceFamilies` in `SDKRegistryTests`.
  - `build_swbuild.sh` applies 0001, 0002, 0004 to 0010, 0013, 0014 and 0015. Two builds were identical:
    - `swbuild` `15fb0927f41b5704aa4ca3cc04138708b3c9217a9a9c673f72e1a70be14215c1`
    - `SWBBuildServiceBundle` `4542c9407b1e424a0faf17e01bc67ba15ef8fd25c68c00793c2bf3e6c03417ad`
  - Both are installed in `toolchains/swift-build-patched`. The 3.INIX-553 binaries are kept as `.prev-*`, and `SHA256SUMS` and `README.md` are updated.
  - The resource bundles and the `swift-build` driver are unchanged.
- **`scripts/xcodeproj-ingest/to_pif.py`:**
  - `adhoc_device_refusal`: an ad hoc watchOS device build of an app or app extension is refused with Xcode's message per target. Builds with `CODE_SIGNING_ALLOWED=NO` and simulator builds are not refused.
  - `--workspace`: the other projects of an `.xcworkspace` join the PIF, and a `BUILT_PRODUCTS_DIR` reference that names exactly one workspace target's product depends on that target. This is Xcode's implicit dependency, which Kingfisher-Demo needs for `Kingfisher.framework`.
  - The default `MODULE_VERIFIER_KIND` is `builtin`. Swift Build's default calls Xcode's `modules-verifier`, which Linux lacks.
  - `corpus_build.py` passes `--workspace` when a workspace beside or above the project lists it.
- **`scripts/swiftbuild/standins/lipo.py`** (with the INIX-553 regression fix, also in its own PR #592):
  - New: `-create IN ... -output OUT` (Swift Build's CreateUniversalBinary, which the macOS lab runs) and `-thin ARCH`.
  - Slice order:
    - Xcode 26 sorts as cctools' `cmp_qsort`: one cputype by subtype, arm64 after every other cputype, the rest by alignment, ties in input order.
    - Xcode 27 is the same, except that arm64_32 counts as arm64.
    - The old rule (input order) failed 4 of the 9 `-extract` probes on each Xcode.
  - `-create` alignment on Xcode 26:
    - An object file gets 2^14.
    - Another file gets the smallest of its segment addresses' lowest set bit (2^15 for address 0 or no segment).
  - `-create` alignment on Xcode 27:
    - An object file gets 2^3, with sections of 2^2 or 2^4 alike.
    - i386 and x86_64 get 2^12; arm64 and arm64_32 get 2^14.
  - A static archive (BSD `ar`, as libtool writes it) gets 2^3 on both Xcodes.
  - Any other operation exits with a message that names the supported forms.
- **`scripts/swiftbuild/standins/actool.py`** (on top of 4.INIX-552's `empty_car`, #575, merged into this branch):
  - An image-free `.complicationset` of image-free `.imageset`s, selected with `--complication`, joins the image-free kinds on watchsimulator.
  - `watchos` accepts only `.appiconset` and `.complicationset`, the two kinds measured there.
  - Such catalogues write no car, the empty partial plist, the dependency file and, for GenerateAssetSymbols, the empty symbol files.
- **Fixtures:**
  - `examples/xcodeproj-devfam`: one app target, all nine SDKs, generated Info.plist.
  - `examples/xcodeproj-watch-assets`: the watch fixture with Xcode's watchOS template catalogues, the shapes of Alamofire's watchOS Example.
  - `examples/xcodeproj-watch-ib`: the watch fixture with a five-page WatchKit storyboard.
- **Probes and comparison:**
  - `scripts/xcodeproj-ingest/probes567.py`: lipo inputs, probe list and catalogue shapes, written the same way on the Mac and on Linux.
  - `scripts/xcodeproj-ingest/oracle567.sh`: the Mac side, suite `watch567` in `xcodebuild-oracle.yml`.
  - `scripts/xcodeproj-ingest/watch567.py`: Linux build in `sandbox.sh`, then comparison.
- **`watch553.py`:**
  - The `UIDeviceFamily` allowance is gone.
  - An Xcode-refused cell now passes only when Linux refuses it with Xcode's messages.

## 3. Mac oracle runs

`xcodebuild-oracle.yml`, suite `watch567`, Xcode 26.0 (17A324) on `mac-vm-apple`:

- Run 41010549765.
- Earlier attempts:
  - 41007288763 failed on a script bug: an empty bash 3.2 array under `set -u`.
  - 41004401958 was cancelled while queued; it had no section E.

Xcode 27.0 (27A266a) on `[apple-builder, apple-xcode27]`:

- Run 41010552789.
- Earlier attempts:
  - 41007292336 failed (same script bug).
  - 41004404954 was cancelled.

Later rounds on the same two runners. Each round runs the whole suite; the comparison uses the newest round that has a section:

| round | Xcode 26 | Xcode 27 | adds |
|---|---|---|---|
| 2 | 41019774109 | 41019778898 | section F, Xcode version settings and deployment targets (its `Info.json` step had a variable bug) |
| 3 | 41042644393 | 41042648264, cancelled while queued (superseded) | section F fix |
| 4 | 41048370225 | 41048373965, cancelled while queued (superseded) | section G, `lipo -create` and `-thin` |
| 5 | 41049105476 | 41049109974 | section G archives and alignment probes |
| 6 | 41066324918 | 41066329951 | section G, 2^4 sections in an object and an archive |

Only our fixtures, the Alamofire-shaped catalogues and the lipo inputs (all generated by `probes567.py` from SDK files) ran on the Mac. No corpus code ran there.

## 4. Results

`python3 -I scripts/xcodeproj-ingest/watch567.py compare ...` against round 6 (sections A to G), evidence `evidence/inix-567/compare.json`, gate **pass** on both Xcodes. The Linux side was rebuilt after the merge of origin/main:

| | Xcode 26 | Xcode 27 |
|---|---|---|
| `UIDeviceFamily`, 9 SDKs × default and `1,2,3,4,6,7` | 18/18 equal | 18/18 equal |
| ad hoc device builds: macOS built, watchOS refused with Xcode's messages | 12/12 equal | 12/12 equal |
| ad hoc iOS, tvOS, visionOS device builds (Xcode refuses, Linux builds) | 12 gaps, follow-up 1 | 12 gaps, follow-up 1 |
| `lipo -extract` probes (inputs equal on both sides) | 9/9 byte-equal | 9/9 byte-equal |
| `lipo -create` probes (section G, inputs equal) | 15/15 byte-equal | 15/15 byte-equal |
| `lipo -thin` probes | 5/5 byte-equal | 5/5 byte-equal |
| `XCODE_VERSION_MAJOR`, `_MINOR`, `_ACTUAL`, `XCODE_PRODUCT_BUILD_VERSION` (section F) | equal | equal |
| deployment target below the SDK range (`dt-low`): Xcode 26 warns and builds, Xcode 27 stops | equal | equal |
| `WATCHOS_DEPLOYMENT_TARGET` from `$(XCODE_VERSION_MAJOR)` (`dt-xcode`) | equal | equal |
| actool with Alamofire's command lines (symbols, thinned) | 2/2 byte-equal | 2/2 byte-equal |
| `assets-watchsimulator`, `assets-watchos` bundles | equal | equal |
| `ib-watchsimulator`, `ib-watchos` | refused, follow-up 2 | refused, follow-up 2 |

- **UIDeviceFamily** with the default device family / with `1,2,3,4,6,7`, on Xcode and Linux alike:

  | SDKs | default | `1,2,3,4,6,7` |
  |---|---|---|
  | iphoneos, iphonesimulator | `[1]` | `[1, 2]` |
  | appletvos, appletvsimulator | `[3]` | `[3]` |
  | watchos, watchsimulator | `[4]` | `[4]` |
  | xros, xrsimulator | `[7]` | `[7]` |
  | macosx | no key | no key |

  Before patch 0015, the four device SDKs had no key on Linux.
- **Equal bundles:** same paths (10). The stub and the main executable are byte-equal. The only differences are the reasons above (`BuildMachineOSBuild`, the extension binary). No `Assets.car` is written, as with Xcode.
- **3.INIX-553 fixture** (`watch553.py compare` against runs 40972375390 and 40972385450, `evidence/inix-567/compare-553-fixture.json`): gate **pass** on both Xcodes.
  - All cells are equal, and all 6 of its lipo probes per Xcode are byte-equal, with the new orders too.
  - The `watchos-adhoc` cell is now refused on both sides with the same messages.
  - Linux `UIDeviceFamily` of the device cells is `[4]`, as Xcode's.
- **macOS lab (INIX-553 regression).** Run with `scripts/runner/run.py run --mode all --strict --only <cell>` on this branch, with the Xcode 27.1 inputs and the swbuild that main's patches build (`d9d8604f`/`b93ae991`):
  - `PASS macos-lab-swbuild-sign (184501 ms)`.
  - `PASS macos-lab-run (504423 ms)`.
  - Before the fix, Swift Build's CreateUniversalBinary stopped at the stand-in's `only -extract, -info and -archs`.
- **`rebase.py check`** (`evidence/inix-567/rebase-*.json`): 0015 applies on stable (`swift-6.4.2-RELEASE`) and on beta. On beta, 0007 still fails (3.INIX-531, known).

## 5. Corpus watchOS bundles, Xcode 26 SDKs

Built only in `sandbox.sh` (bubblewrap, no network), with `corpus_build.py`:

| | before (main ce01b5cf) | after |
|---|---|---|
| Alamofire `watchOS Example WatchKit App` | failed: `unsupported asset symbol generation for watchOS (INIX-141 stand-in)` | failed at its WatchKit storyboard: `only iOS and tvOS storyboards are supported` |
| Kingfisher `Kingfisher-watchOS-Demo` | failed: same | failed at its WatchKit storyboard: same |
| bundles built | 0 of 2 | 0 of 2 |

Both apps now get through the catalogues, which the actool stand-in handles on the path that section 4 shows byte-equal with Alamofire's own command lines. Both stop at the next step, the WatchKit storyboard (follow-up 2):

- Alamofire's is one SwiftUI `hostingController`.
- Kingfisher's is five image controllers chained by `nextPage`; `examples/xcodeproj-watch-ib` copies its shape.

No corpus watchOS bundle was finished, so none was compared.

Three more Linux differences from Xcode showed up on the way. All three are fixed:

- **Implicit workspace dependency.** Kingfisher-Demo links `Kingfisher.framework` through Xcode's implicit workspace dependency. `to_pif.py --workspace`, passed by `corpus_build.py`, now models it.
- **Same product name on several platforms.** Alamofire's iOS, macOS, tvOS, watchOS and visionOS framework targets all make `Alamofire.framework`. The implicit dependency now takes the one that builds for the active SDK. Before, it took none: `unable to resolve module dependency: 'Alamofire'`.
- **Xcode version settings.** Swift Build on Linux has no Xcode developer path, so it used Xcode 99.99.99, and `XCODE_VERSION_MAJOR` was `9900`. Alamofire sets `WATCHOS_DEPLOYMENT_TARGET = $(WATCHOS_DEPLOYMENT_TARGET_XCODE_$(XCODE_VERSION_MAJOR))`, with 3.0 for `2600`. That came out empty, so the framework was built for watchOS 26.0, and the app (6.0) could not import it.
  - `to_pif.py` now sets `XCODE_VERSION_MAJOR`, `_MINOR`, `_ACTUAL` and `XCODE_PRODUCT_BUILD_VERSION` from `$XCODE_VERSION_PLIST`. They are equal to Xcode's `-showBuildSettings` on both Xcodes (section F).
  - `make_developer_dir.py --xcode-version-plist` also writes them into each platform's defaults.
  - The framework then resolves to 3.0, which is below the watchOS 26 SDK's range (4.0).
  - Section F measured that Xcode 26.0 only warns about such a deployment target and builds (`... is 4.0 to 26.0.99.`). Xcode 27.0 stops (`... is 9.0 to 27.0.x.`, as 3.INIX-537 found). For an Xcode 26 version plist, `to_pif.py` therefore sets `__DIAGNOSE_INVALID_DEPLOYMENT_TARGET_AS_ERROR = NO`. The Linux warning still reads `26.0.x` where Xcode 26 writes `26.0.99`.

The Kingfisher-Demo iOS, tvOS and macOS targets also still stop in the ibtool stand-in. They are outside this row.

## 6. Follow-ups

1. Owner decision: refuse ad hoc iOS, tvOS and visionOS device builds too, as Xcode does. If so, `e2e_pif.sh` and `corpus.py` need an unsigned or development-signed form.
2. A WatchKit storyboard writer for the ibtool stand-in (4.INIX-551's area), from the section E data: controllers, image items, outlets and `nextPage` order, and the Core Foundation key order of both steps.
3. 3.INIX-571: the shared `toolchains/swift-build-patched` install now carries its patch 0016 (no entitlements for ad hoc bundles). Until 3.INIX-571 updates the expectation in `scripts/macos-lab/swbuild_sign.py`, `macos-lab-swbuild-sign` fails with that install on `LabPlugIn.bundle: --entitlements [] is not one existing file`, on main as well.
