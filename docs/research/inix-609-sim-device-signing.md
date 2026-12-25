# INIX-609: simulator signing as Xcode does it, and the device build against Xcode

Task: 3.INIX-609. Date 2026-10-31. Follows 3.INIX-571 (`inix-571-clang-pif-writers.md`, follow-up 1). No claim of complete Xcode compatibility is made here.

## 1. Gaps first

- **No Xcode-signed device oracle.** Xcode on the Mac needs the Dynacom Apple Distribution identity (the `.p12`) and the App Store profiles in its keychain to sign the fixture for a device. The only way to get them there is an Actions secret. Creating the secret (`gh secret set DYNACOM_INIX_DIST_SIGNING_609`) was refused by this session's permission check, and nothing was written. Moving the private key to a Mac runner needs the owner's permission. `oracle609.sh` has the signed device part (temporary keychain, profiles installed by UUID, team bundle IDs, removed afterwards). It runs only when `SIGNING_TGZ_BASE64` is set, and here it printed `no SIGNING_TGZ_BASE64: device part skipped`. So the device comparison in section 5 is: Xcode's unsigned device build (`CODE_SIGNING_ALLOWED=NO`) against the Linux device build, plus Apple's own verdict on the Linux-signed IPA, which passes `codesign --verify --deep --strict` and App Store validation on both Xcodes (section 7). The entitlements Xcode itself would put in a device signature are not observed.
- The device signature entitlements on Linux are the profile's entitlements as patch 0012 merges them (`application-identifier`, `beta-reports-active`, `com.apple.developer.team-identifier`, `get-task-allow` false, and the profile's `keychain-access-groups` `EXAMPLE001.*` and `com.apple.token`). Whether Xcode would narrow `keychain-access-groups` the same way is unknown until the gap above is closed.
- Only iOS was measured. The rule is in the console delegate for every simulator destination (`ENTITLEMENTS_DESTINATION = __entitlements`), so tvOS, watchOS and visionOS simulators also lose `get-task-allow`, without an oracle run of their own.
- The framework with `CODE_SIGN_ENTITLEMENTS` on a **device** build is not measured: patch 0019 signs a framework with the identity and no entitlements.
- The installed `toolchains/swift-build-patched/swbuild` was **not** replaced. It carries 3.INIX-574's patch 0017, which is on an unmerged branch, and this row's build (patches 0001, 0002, 0004 to 0016, 0018, 0019; `swbuild` sha256 `d959c823…`, build service `e2c6af4e…`, one build, `BUILDS=1`) does not. The rows that use the installed `swbuild` keep the old simulator signing until a build with every patch is installed (follow-up 1).
- The Xcode 26 device comparison differs by SDK only: the Linux build uses the iPhoneOS 27.0 SDK, Xcode 26 the 26.0 SDK (section 5).

## 2. Change

- `scripts/swiftbuild/patches/0018-SwiftBuild-ad-hoc-simulator-signing-as-Xcode.patch` (Swift Build 6.4.1, `SWBServiceConsoleBuildCommand.swift`, the console provisioning delegate, ad hoc identity `-`). It applies on the default patch list and on the list with 0011 and 0012.
  - Signed entitlements for a simulator destination are empty. The delegate no longer merges `get-task-allow: true` for an SDK whose name contains `simulator`. Swift Build then writes no `<product>.xcent` and passes no `--entitlements`, unless `CODE_SIGN_ENTITLEMENTS` is set. With it set, Swift Build writes an empty `.xcent` (`<dict/>`) and passes it, as Xcode does.
  - The simulated entitlements (the `__TEXT,__entitlements` and `__ents_der` sections) name the application identifier `FAKETEAMID.<bundle id>`, or `<DEVELOPMENT_TEAM>.<bundle id>` when a team is set. `$(AppIdentifierPrefix)` in the project entitlements is that prefix and a dot.
  - A framework, bundle or library on a simulator with `CODE_SIGN_ENTITLEMENTS` gets the project entitlements in its sections (no `application-identifier`) and an empty `.xcent`. Without it, 3.INIX-571's rule stands: no entitlements at all.
- `scripts/swiftbuild/patches/0019-SwiftBuild-provisioning-inputs-per-bundle-ID-for-a-r.patch` (on 0012). With `INIX_PROVISIONING_DIR`, the delegate reads `DIR/<bundle id>/inputs.json` when it exists, else `DIR/inputs.json`. So each signed target of a multi-target device build gets its own profile. A framework, bundle or library is signed with the identity alone, with no profile and no entitlements. `AppIdentifierPrefix` and `TeamIdentifierPrefix` now end with a dot, as in Xcode (0012 gave the bare team ID).
- `scripts/swiftbuild/standins/codesign.py`: for a Mach-O whose slices are all `MH_DYLIB` and an entitlements file that is an empty dictionary, no entitlements blob is written. Apple's `codesign` does this (section 3: `MultiKit` keeps 3 special slots while Xcode passes `--entitlements MultiKit.framework.xcent`). An executable keeps its empty blob, and a dylib with non-empty entitlements keeps them. Self-test `test_codesign_dylib_empty_entitlements`.
- `scripts/swiftbuild/standins/embeddedBinaryValidationUtility.py`: `-signing-cert` may be a certificate SHA-1 (40 hex digits) as well as `-`. With `INIX_RCODESIGN`, the CMS of the embedded binary must hold that certificate. Before this, a device build with a real identity stopped at `ValidateEmbeddedBinary` (`unsupported signing identity '49217F22…': only the ad hoc identity '-'`). Self-test lines in `test_embedded_binary_validation`.
- `scripts/swiftbuild/build_swbuild.sh`: default patches get 0018; the comment names 0019 and the list it goes with. `scripts/swiftbuild/README.md`: a section on 0018 and 0019.
- `scripts/xcodeproj-ingest/build_project.py`: `--setting KEY=VALUE` (repeatable) goes to `to_pif.py` as an override of every target, as `xcodebuild KEY=VALUE` does.
- New: `oracle609.sh` (Mac oracle, `xcodebuild-oracle` suite `sign609`, Xcode 26 and 27 jobs), `compare609.py` (signatures, sections and `.xcent` files against the oracle), `products609.py` (files, `Info.plist`, load commands against the oracle), `linux609.sh` (the four simulator cases on Linux), `device609.sh` (the device build signed with the Dynacom identity and per-bundle profiles). `compare609.py` and `products609.py` self-tests are runner cells.
- `.github/workflows/codesign-verify-inix-609.yml`: `vm_codesign_nested.sh` on Xcode 26 and Xcode 27 on the IPAs of the draft release `inix-609-oracle`.
- `examples/runtime-artefacts/MultiApp-iphonesimulator-arm64.zip` rebuilt with 0018 and re-pinned (`scripts/runner/manifest.json`, sha256 `5df2888a934c463ccf54a9ae598c9c29b3b5868a032d3beebe073e1341dba42d`). It also no longer has the `NSAccentColorName` key that 3.INIX-537 noted.
- 10.INIX-590's signing corpus froze Apple's verdicts on the MultiApp build before 0018, so that build is kept as `examples/runtime-artefacts/MultiApp-iphonesimulator-arm64-inix590.zip`. `scripts/signing-corpus/inputs.py` and `docs/research/signing-corpus/inputs.json` point at it, and `signing-corpus-reproduce` stays at 546 same, 24 expected, 0 DIFF.

## 3. Mac oracle (Xcode 26.0 17A324, Xcode 27.0 27A266a)

`examples/xcodeproj-multi`, `iphonesimulator`, Debug, `CODE_SIGN_IDENTITY=- CODE_SIGN_STYLE=Manual PROVISIONING_PROFILE_SPECIFIER= AD_HOC_CODE_SIGNING_ALLOWED=YES`. Runs 41158543951 (`sim`), 41159569458 (all four cases) and 41160151717 (the same, plus `Info.plist` and load commands). Xcode 26 and Xcode 27 wrote the same `.xcent` files with the same contents, and the same signature fields, in every case. Captures: `.data/DynacomSolutions/iNIX/inix-609/x26b`, `x27b`, `x26c`, `x27c`.

| Case | Settings | `.xcent` Xcode writes | CodeSign of app and appex |
|---|---|---|---|
| `sim` | `DEVELOPMENT_TEAM=` | `MultiApp.app-Simulated.xcent`, `MultiExt.appex-Simulated.xcent` | `codesign --force --sign - --timestamp=none --generate-entitlement-der` |
| `sim-team` | `DEVELOPMENT_TEAM=ABCDE12345` | the same two | the same |
| `sim-ents` | `CODE_SIGN_ENTITLEMENTS` (application group, `$(AppIdentifierPrefix)` keychain group, `aps-environment`) | `-Simulated.xcent` and an empty `<product>.xcent` for the app, appex **and framework** | `--entitlements <product>.xcent` added, framework too |
| `sim-ents-team` | both | the same | the same |

What the `-Simulated.xcent` holds (and therefore the `__entitlements` section):

- `application-identifier`: `FAKETEAMID.org.inix.multi.app` without a team, `ABCDE12345.org.inix.multi.app` with one; the appex likewise.
- With `CODE_SIGN_ENTITLEMENTS`: the project entitlements as well, with `keychain-access-groups` `FAKETEAMID.org.inix.multi.shared` or `ABCDE12345.org.inix.multi.shared`. The framework's has the project entitlements but no `application-identifier`.

Signatures (`codesign -dvvv`, Xcode 27; Xcode 26 the same):

| Case | Product | CodeDirectory size | hashes | signature entitlements | `__ents_der` bytes |
|---|---|---|---|---|---|
| `sim`, `sim-team` | MultiApp | 363 | 5+3 | none | 64 |
| | MultiExt | 367 | 5+3 | none | 68 |
| | MultiKit | 299 | 3+3 | none | no section |
| `sim-ents`, `sim-ents-team` | MultiApp | 491 | 5+7 | `<dict/>` | 225 |
| | MultiExt | 495 | 5+7 | `<dict/>` | 229 |
| | MultiKit | 299 | 3+3 | none (the empty `.xcent` is dropped) | 168 |

The team does not reach the signature (`TeamIdentifier=not set` in every case): an ad hoc signature has no team.

Before this row, Linux signed the `sim` case with `--entitlements <product>.xcent` holding `get-task-allow`. That gave 7 special slots (CodeDirectory 491 and 495), a `get-task-allow` entitlement, and a section `application-identifier = org.inix.multi.app` without a prefix (`__ents_der` 53 and 57 bytes).

## 4. Linux simulator builds against the oracle

`linux609.sh WORK ORACLE_DIR` builds each case with `build_project.py` (sandboxed `swbuild`, `--setting` for the case's overrides) and runs `compare609.py` on every Mach-O file: identifier, CodeDirectory version, flags and size, code and special slots, team, requirements, signature entitlements, `__entitlements` (as a property list) and `__ents_der` size, plus every `.xcent` file by name and contents. The `swbuild` is this row's build (section 1).

```
$ linux609.sh /var/tmp/inix-609/l609 .data/.../inix-609/x27b
sim: equal
sim-team: equal
sim-ents: equal
sim-ents-team: equal
```

The same Linux products against the Xcode 26 captures (`x26b`), `compare609.py ... --xcent ...`: `rc=0` in all four cases. The Linux `CodeSign` commands are Xcode's, the stand-in path aside: no `--entitlements` in `sim` and `sim-team`, `--entitlements <product>.xcent` for app, appex and framework in the `-ents` cases, and `--preserve-metadata=identifier,entitlements,flags` for the embedded framework. Results: `.data/DynacomSolutions/iNIX/inix-609/linux/*-final-x26b.json`, `*-final-x27b.json`.

`products609.py` on the `sim` case built with the Xcode 27.0 version plist (`downloads/xcode-27.0-cirrus/meta/version.plist`, as the oracle) against `x27c/sim`: the same files (apart from MultiPkgApp, which this build does not make), the same `Info.plist` keys and values except `BuildMachineOSBuild` (only a macOS host writes it), and the same load commands as a set (`linux/prod-sim270.json`, exit 0). The order of the load commands and of the dylibs differs and is listed apart (`order_only`). The dylib order sets the bind ordinals, so the binaries are not byte-equal; byte equality was not a goal of this row.

## 5. Device builds against the oracle

Xcode built the fixture for `iphoneos` with `CODE_SIGNING_ALLOWED=NO`, Debug and Release (`rc=0` on both Xcodes, no `.xcent`, no CodeSign task). Before, a signed Xcode device build stopped at rc 65 (`"MultiApp" requires a provisioning profile`, 3.INIX-571); signing it needs the identity on the Mac (section 1).

`products609.py` against Xcode 27 (`x27c`, `--ignore-info-key BuildMachineOSBuild DTXcode DTXcodeBuild`; the Linux builds used the 27.1 version plist):

| Linux build | files | `Info.plist` | load commands | result |
|---|---|---|---|---|
| `dev-Release` (ad hoc, the installed `swbuild`) | equal | equal | equal as a set | `linux/prod-dev-Release.json`, exit 0 |
| `dev-Debug` | equal | equal | equal as a set | `linux/prod-dev-Debug.json`, exit 0 |
| `dev-real` (Release, Dynacom identity, section 6), Xcode's bundle IDs mapped to the team's | equal | equal | equal as a set | `linux/prod-dev-real.json`, exit 0 |

`_CodeSignature/CodeResources` and `embedded.mobileprovision` are signing output and are listed apart: Xcode's unsigned build has none; `dev-real` has a `CodeResources` per bundle and an `embedded.mobileprovision` in the app and the appex, not in the framework.

Against Xcode 26 (`x26c`) only SDK values differ: `DTPlatformBuild`, `DTPlatformVersion`, `DTSDKBuild`, `DTSDKName` (27.0 against 26.0), `LC_BUILD_VERSION sdk 27.0` against `26.0`, and four weak Swift overlay dylibs (`libswiftCoreLocation`, `libswiftsimd`, `libswiftSpatial` in the app, `libswiftCoreAudio` in the appex) that only the Linux build links. The likely cause is the newer SDK's Swift modules; this was not checked. Xcode 26's `UILaunchScreen` is `{"UILaunchScreen": {}}`, Xcode 27's and Linux's `{}`.

## 6. Device build signed on Linux with the Dynacom identity

`device609.sh OUT Release` builds MultiApp for `iphoneos` with the team's existing bundle IDs (no new ID, no device): app `dev.inix.throwaway` (profile "Dynacom iNIX Throwaway App Store", `a0c43698-…`), widget extension `dev.inix.throwaway.widget` (profile "iNIX throwaway widget", `d1c184d4-…`), framework `dev.inix.throwaway.multikit` (no profile). The secrets are decoded under `.data/_secrets/DynacomSolutions/iNIX/inix-609` (mode 0700) and removed at the end; the folder was confirmed gone after each run. Build: 146 tasks `success`, `build rc=0`.

What the signatures hold (`rcodesign print-signature-info`):

| Bundle | identifier | team | certificate | entitlements | embedded profile |
|---|---|---|---|---|---|
| MultiApp | `dev.inix.throwaway` | EXAMPLE001 | Apple Distribution: Dynacom Solutions Ltd | `application-identifier EXAMPLE001.dev.inix.throwaway`, `beta-reports-active`, team identifier, `get-task-allow` false, `keychain-access-groups` | the app's, no devices |
| MultiExt | `dev.inix.throwaway.widget` | EXAMPLE001 | the same | the same keys for the widget ID | the widget's, no devices |
| MultiKit | `dev.inix.throwaway.multikit` | EXAMPLE001 | the same | none | none |

Apple's verdict: `codesign-verify-inix-609.yml`: see section 7. The IPAs (`MultiApp--ios.ipa`, `MultiAppStore--ios.ipa`) are assets of the draft release `inix-609-oracle`, never published and deleted after the runs.

## 7. Mac runs

- `codesign-verify-inix-609.yml`, run 41165812088, Xcode 26 job (`mac-vm-apple`, macOS 26.5 25F71), log `.data/DynacomSolutions/iNIX/inix-609/cv-x26.log`:
  - `codesign --verify --deep --strict --verbose=4 MultiApp.app`: `valid on disk`, `satisfies its Designated Requirement`, `rc=0`.
  - `codesign -d` of the app and the appex: the identifiers `dev.inix.throwaway` and `dev.inix.throwaway.widget`, `Authority=Apple Distribution: Dynacom Solutions Ltd (EXAMPLE001)` and its chain to Apple Root CA, `TeamIdentifier=EXAMPLE001`, the entitlements of section 6. `security cms -D` of each embedded profile: the app's and the widget's, `device list: none`.
  - `altool --validate-app -t ios` (validation only; nothing is uploaded, submitted or released) on the plain fixture: `VERIFY FAILED with 7 errors`. None is about the signature, the profiles or the entitlements. All seven are the fixture's content: no 120x120 and 152x152 app icons, no `CFBundleIconName`, no interface orientations for iPad multitasking, no `CFBundleDisplayName` in the appex, and no `CFBundleShortVersionString` and `CFBundleVersion` in `MultiKit.framework`. Xcode's unsigned device `Info.plist` files of the fixture equal the Linux ones (section 5), so an Xcode build should get the same seven; that was not run.
- Run 41173793151, Xcode 26 job, log `cv2-x26.log`, the same IPA and `MultiAppStore--ios.ipa` (`device609.sh OUT Release store`: the copy of the fixture also gets the icon set of `examples/swiftpm-resources`, the four orientations, `CFBundleDisplayName`, and the version settings on every target; the signing is unchanged):
  - `codesign --verify --deep --strict`: `valid on disk`, `satisfies its Designated Requirement`, `rc=0`.
  - `altool --validate-app -t ios`: **`VERIFY SUCCEEDED with no errors`**, `No errors validating archive at '…/MultiAppStore--ios.ipa'`.
  - The job is marked failed only because of the plain IPA's altool result, which `vm_codesign_nested.sh` counts. That asset was then removed from the draft release, so the Xcode 27 job checks the store IPA alone.
- Run 41173793151, Xcode 27 job (`[apple-builder, apple-xcode27]`), log `cv2-x27.log`, `MultiAppStore--ios.ipa`: `codesign --verify --deep --strict`: `valid on disk`, `satisfies its Designated Requirement`, `rc=0`. `altool --validate-app -t ios`: **`VERIFY SUCCEEDED with no errors`**, job `success`. Run 41165812088's Xcode 27 job (log `cv1-x27.log`) also started after the plain IPA was removed, and gave the same verdict.
- The draft release `inix-609-oracle` was deleted after these runs (`release not found`).
- `runtime-sim`, runner `xcode27`, `only=ios27-sim-multiapp-537`, run 41166201001: **pass** (`PASS ios27-sim-multiapp-537 (59042 ms)`). Record: `{"os_version": "iOS 27.0 27.0", "device_model": "iPhone 17 (simulator)", "artefact_sha256": "5df2888a934c463ccf54a9ae598c9c29b3b5868a032d3beebe073e1341dba42d", "asserts": {"lifecycle": "pass", "api": "pass"}}`. The app signed as Xcode signs it (no entitlements in the signature) launches with its embedded framework and app extension and is still running after 5 s. Log `.data/DynacomSolutions/iNIX/inix-609/runtime-sim-x27.log`.

## 8. Tests

- `compare609.py --self-test`: `compare609 self-test: Xcode capture parse and .xcent comparison ok`.
- `products609.py --self-test`: `products609 self-test ok`.
- `build_project.py --self-test`, `provisioning_inputs.py --self-test`: `self-test ok`. `intake/rebase.py --self-test`: `rebase self-test ok` (its guard now counts 17 Swift Build patches).
- `scripts/swiftbuild/standins/selftest.py`: `Ran 32 tests`, `OK (skipped=1)`, with `test_codesign_dylib_empty_entitlements` and the certificate SHA-1 lines of `test_embedded_binary_validation`.
- `matrix.py check`: `capability matrix matches evidence`.
- Patches: 0018 applies on the default list; 0018 and 0019 apply on the list with 0011 and 0012. The tested `swbuild` was built from one combined commit whose source tree equals 0018 plus 0019 (`git diff` empty). The split patch files themselves were checked with `git apply`, not built again.

## 9. Reproduce

```
# Mac: gh workflow run xcodebuild-oracle.yml --ref <branch> -f suite=sign609   (captures between =====BEGIN/END name===== markers)
SWB_PATCHES="0001 0002 0004 0005 0006 0007 0008 0009 0010 0011 0012 0013 0014 0015 0016 0018 0019" BUILDS=1 \
  systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M -p IOWeight=10 scripts/swiftbuild/build_swbuild.sh WORK OUT
SWBUILD=OUT/swbuild-1 (beside SWBBuildServiceBundle and the SwiftBuild_*.bundle folders) SDKS=… PKGS=… LLVM_BIN=… RO="…" \
  scripts/xcodeproj-ingest/linux609.sh WORK ORACLE_DIR
scripts/xcodeproj-ingest/products609.py --xcode ORACLE_DIR --tag device-unsigned-release --linux PRODUCTS --llvm-bin LLVM_BIN --ignore-info-key BuildMachineOSBuild
scripts/xcodeproj-ingest/device609.sh OUT Release     # needs ~/.secrets DYNACOM_INIX_* and an swbuild with 0012, 0018, 0019
```

## 10. Follow-ups

1. Install an `swbuild` with every patch (0001, 0002, 0004 to 0019) in `toolchains/swift-build-patched` once 3.INIX-574 (0017) is merged, with the README and backups, so the e2e rows sign simulator products as Xcode does.
2. The Xcode-signed device oracle: with the owner's permission, a short-lived Actions secret holding the Distribution `.p12` and the App Store profiles for the `sign609` suite (the job deletes its keychain and profiles), then compare the device signature entitlements with section 6.
3. Simulator oracles for tvOS, watchOS and visionOS signing, and a device build with `CODE_SIGN_ENTITLEMENTS` on the framework.
