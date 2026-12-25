# INIX-268: watch and visionOS packages and profiles against Apple-issued and Xcode-built ones

Row 8.INIX-268 (follows 8.INIX-044, 8.INIX-266, 8.INIX-286, 8.INIX-424). Date 2026-10-23. Linux packages and signs with the real Dynacom Apple Distribution identity and the App Store profiles of `dev.inix.throwaway` and its existing child `dev.inix.throwaway.watchkitapp`; the `mac-vm-apple` runner (macOS 26.0, Xcode 26.0 17A324) builds the Xcode side and runs Apple's `codesign`. No ID, profile or app record was created, nothing was uploaded. Results: `docs/research/inix-268-results.json`; the full runner record is in the workflow logs (runs 39911934513 for the comparison, 39913505663, 39916691614 and 39917638183 for the CodeDirectory probe).

## 1. Verdict

| Question | Answer |
|---|---|
| Info.plist keys of a watch-only app, a companion pair and a visionOS app, Linux against Xcode | The keys that decide platform and install path are equal: `WKApplication`, `WKWatchOnly`, `UIDeviceFamily` ([4], [1, 2], [7]), `DTPlatformName`, `CFBundleSupportedPlatforms`, `UIRequiredDeviceCapabilities` of the iPhone app. Differences are listed in section 2 and none changes where an app installs. |
| SHA-1 primary CodeDirectory on watchOS device executables | **Apple writes it too, up to minimum OS 11.0; from 12.0 Apple writes SHA-256 alone.** rcodesign 0.29.0 writes the SHA-1 primary plus SHA-256 alternate at every minimum OS. Ours equals Apple's for the packages built so far (minos 10.0) and differs for watchOS 12 and later. The codesign stand-in now drops the SHA-1 CodeDirectory there; `adhoc.py` accepts Apple's dual form. |
| Profile `Platform` of Apple-issued profiles | `['iOS', 'xrOS', 'visionOS']` for the iPhone app, the visionOS app and the watch app. There is no watchOS profile type or value. |
| Device list shape | App Store profiles have no `ProvisionedDevices`. The shape of a development or ad hoc profile for an Apple Watch or a Vision Pro was not seen: the account has no registered device, and registering one is a new object. |

## 2. Xcode against Linux

`scripts/watch-vision-dist/vm_compare.py` (workflow `xcode-bundles-oracle.yml`, scope `compare-inix-268`) builds `WatchOnly` (new project in `scripts/bundle/xcode_projects.py`, `WKWatchOnly`), `WatchIndependent`, `WatchCompanion` and `VisionProbe` with `xcodebuild` for the device and the simulator SDK, and dumps Info.plist, architectures, build versions and the code signature of every Mach-O (`scripts/signing/sig_dump.py`, now also reading 32-bit `arm64_32` slices). `scripts/watch-vision-dist/compare.py` reads the record offline.

**Xcode refuses the ad hoc device build for these SDKs**: `error: Ad Hoc code signing is not allowed with SDK 'watchOS 26.0'` (and `visionOS 26.0`) with `CODE_SIGN_IDENTITY=-`. The device products were therefore built unsigned and signed with Apple's `codesign -s -`, nested code first. The simulator products were signed by Xcode itself.

Info.plist, Linux (real identity, App Store profiles) against Xcode:

| Package | Equal | Only in the Linux plist | Only in the Xcode plist | Different value |
|---|---|---|---|---|
| watch-only app | `WKApplication` true, `WKWatchOnly` true, `UIDeviceFamily` [4], `DTPlatformName` watchos, `CFBundleSupportedPlatforms` | `CFBundleDisplayName`, `CFBundleIcons`, `ITSAppUsesNonExemptEncryption` (App Store processing) | `BuildMachineOSBuild`, `MinimumOSVersion~ipad` (9.0, the Xcode quirk of 8.INIX-123) | `MinimumOSVersion` 26.0 (Linux plist) against 10.0; the Linux executable's `minos` is 10.0 too, so the plist is higher than the binary |
| companion pair, iPhone app | `UIDeviceFamily` [1, 2], `UIRequiredDeviceCapabilities` [arm64], `MinimumOSVersion` 17.0, platform keys | display name, icons (also `~ipad`), `ITSAppUsesNonExemptEncryption`, `UILaunchScreen`, `UISupportedInterfaceOrientations` (both idioms) | `BuildMachineOSBuild`, `LSRequiresIPhoneOS` | none |
| companion pair, watch app | `WKApplication` true, `UIDeviceFamily` [4], platform keys; no `WKWatchOnly`, no `WKRunsIndependentlyOfCompanionApp` | display name, icons | `BuildMachineOSBuild`, `MinimumOSVersion~ipad` | `WKCompanionAppBundleIdentifier` is the Linux iPhone app's id against the Xcode project's own; `MinimumOSVersion` as above |
| visionOS app | `UIDeviceFamily` [7], `DTPlatformName` xros, platform keys | display name, icons, `ITSAppUsesNonExemptEncryption`, the privacy usage strings and scene manifest of the lab, `UIRequiredDeviceCapabilities` [arm64] (Apple's validator asked for it on nested bundles, 8.INIX-286; Xcode's plain app has none) | `BuildMachineOSBuild` | `MinimumOSVersion` 27.0 against Xcode's 1.0 (the lab targets 27.0) |

So `WKWatchOnly`, `UIDeviceFamily` and the platform keys agree with Xcode for the watch-only, companion and visionOS forms; `UIRequiredDeviceCapabilities` is the one key the Linux visionOS app carries and Xcode's does not, and altool accepted both forms (8.INIX-266).

## 3. CodeDirectory digests

All values measured with Apple's `codesign` on macOS 26.0. Page size is 16 KiB (`pageSize_log2` 14) for Apple everywhere.

| Code | Apple (Xcode project signed with `codesign -s -`, and Apple's `codesign` over the Linux bytes) | rcodesign 0.29.0 |
|---|---|---|
| iPhone, visionOS app, arm64 | one SHA-256 CodeDirectory (v0x20400) | the same, 4 KiB pages unless the stand-in repages |
| watchOS device app, `arm64` and `arm64_32`, minos 10.0 (what the Linux packages carry) | SHA-1 primary (slot 0) plus SHA-256 alternate (slot 0x1000), same flags, identifier and special slots | the same two CodeDirectories, 4 KiB pages |
| watchOS device, minos 12.0 to 27.0 | **SHA-256 only** | SHA-1 primary plus SHA-256 alternate |
| simulator code (all platforms) | SHA-256 only | SHA-256 only |

The probe (`vm_compare.py minos_probe`) rewrites `LC_BUILD_VERSION` with `vtool` and signs the same thin slice with `codesign -s -`. watchOS device, each slice alone: both CodeDirectories at minimum OS 7.0, 10.0 and 11.0; SHA-256 alone at 12.0, 13.0, 14.0, 16.0, 18.0, 20.0, 22.0, 24.0, 25.0, 26.0 and 27.0 (`arm64` and `arm64_32` agree). iOS for comparison: both at 10.0, SHA-256 alone from 11.0. Only the whole major versions listed were run.

Why rcodesign writes SHA-1 on watchOS: its log says `activating SHA-1 digests because minimum OS target 26.0.0 is not >9999`, a threshold that no real version reaches. `--digest sha256`, `--digest sha1 --digest sha256` and `--digest none --digest sha256` changed nothing (checked on a watchOS device slice at 26.0).

**Fix.** `scripts/swiftbuild/standins/cdflags.py` `drop_sha1()`, called by the codesign stand-in after the 16 KiB repaging: per watchOS device slice with minimum OS 12 or later, the SHA-256 alternate becomes the primary and the SHA-1 one goes (the SuperBlob shrinks inside the space the signature already has). Below 12 both stay, as Apple. An identity signature keeps both: its CMS signature covers the SHA-1 CodeDirectory and cannot be redone here, so the stand-in warns and keeps rcodesign's output. Self-tests (with `INIX_RCODESIGN`, in `selftest166.py`): minos 26 and 12 give one SHA-256 CodeDirectory whose page hashes match the file and that rcodesign reads; minos 11 and 10 keep the pair.

**Checker.** `scripts/signing/adhoc.py` rejected any SHA-1 CodeDirectory, which kept `suite.py` from verifying the watchOS-only app (8.INIX-044) and the nested-store seal check (8.INIX-286) from running. `check_dual()` now accepts Apple's form on a watchOS device slice that holds slot 0 (SHA-1) and slot 0x1000 (SHA-256): same flags, code limit, page size and identifier; every page digest of both; the Info, Resources, RequirementSet, Entitlements and DER Entitlements slots against the files and the embedded blobs. Hand-built negatives in `adhoc.py --self-test`: an identity signature where ad hoc was expected, a changed executable page, a SHA-1 alternate, a changed requirements blob, differing flags. `scripts/watch-vision-dist/run.py` (results regenerated into `inix-044-results.json`) now runs the full suite on the watchOS-only app, 16 tamper cases rejected; `scripts/nested-store/verify.py` runs its seal check on the real-identity watch-only and companion IPAs (`seal ok`, 2 negatives on the companion).

## 4. Profiles

Read-only calls with the Dynacom App Store Connect API key and the stored profiles (no value printed):

- The App Store profiles of `dev.inix.throwaway` (iPhone app, and the visionOS app, 8.INIX-266) and of `dev.inix.throwaway.watchkitapp` read `Platform: ['iOS', 'xrOS', 'visionOS']`, `application-identifier` `TEAM.<bundle id>`, `get-task-allow` false, no `ProvisionedDevices`, and the API lists their `platform` as `IOS`, profile type `IOS_APP_STORE`. The tvOS profile reads `['tvOS']`, the Mac one is `MAC_OS` / `MAC_APP_STORE`. The account holds 15 `IOS_APP_STORE`, 4 `TVOS_APP_STORE` and 1 `MAC_APP_STORE` profiles and no watchOS or visionOS profile type: a watch app and a visionOS app are covered by an iOS profile.
- `rules.py` now says so: `PROFILE_PLATFORM` per variant and `platform_errors()` (a tvOS or macOS profile on a watch or visionOS bundle is rejected, an iOS-only profile on a visionOS bundle too); `suite.py` makes its throwaway watch profiles `iOS`. Negatives in `watch-vision-dist/selftest.py`.
- **Not seen**: the device list of a development or ad hoc profile for an Apple Watch or a Vision Pro. The account has no registered device (`devices` empty), registering one and creating a development profile are new objects, which the owner did not approve. The row's "device list shape" is therefore recorded for App Store profiles only (no list).

## 5. Gaps

1. Device list shape of development and ad hoc profiles for watchOS and visionOS devices (needs a registered device, new objects).
2. The SHA-1 drop is measured for whole minimum-OS majors 7 to 27 on `arm64` and `arm64_32` with an ad hoc `codesign`; an Apple identity signature of the same code was not run (the real-identity package is minos 10.0, where both agree).
3. Identity signatures of watchOS 12 and later code keep the SHA-1 primary (CMS limit above). The packages here are minos 10.0, so this does not bite yet.
4. The Linux watch app's `MinimumOSVersion` (26.0) is higher than its executable's `minos` (10.0); Apple accepted it (8.INIX-266) and Xcode keeps both equal. Not changed.

## 6. Reproduce

`python3 -I scripts/nested-store/build.py build --work W --out OUT --rcodesign BIN --llvm-lipo BIN --variants companion,watchonly,visionos` (reads the profiles from `~/.secrets`), upload the three IPAs as assets named `companion.ipa`, `watchonly.ipa` and `visionos.ipa` to a draft release `inix-268-oracle`, dispatch `xcode-bundles-oracle.yml` with `scope=compare-inix-268`, decode the gzip and base64 block between the `INIX-268-JSON` markers (the CodeDirectory probe is also an annotation of the job), read it with `scripts/watch-vision-dist/compare.py`, delete the draft release. Offline checks: `scripts/watch-vision-dist/compare.py --self-test`, `scripts/watch-vision-dist/selftest.py`, `scripts/signing/adhoc.py --self-test`, `scripts/signing/sig_dump.py --self-test`, and `selftest166.py` with `INIX_RCODESIGN` set for the stand-in.

## 10.INIX-576: every differing field has a class

`scripts/watch-vision-dist/field_diff.py JSON [--against apple_resign|apple_matched]` names each field in which a Linux-signed bundle differs from Apple's codesign result and refuses a field that falls in no class. `vm_compare.py` now also writes `apple_matched`: Apple's `codesign --force --sign - --preserve-metadata=identifier,entitlements,flags` over the Linux-signed bundle, so the identifier, flags and entitlement blobs of the Linux signature are kept and only what Apple decides is left.

Counts, runs 41048371601 (Xcode 27.0, 27A266a) and 41048383182 (Xcode 26.0, 17A324), the same on both Xcodes:

| Bundle | Differing fields before (earlier tally 75, 53, 23; raw count with the same rule 90, 63, 27) | path | page | identity | digest | unexplained |
|---|---|---|---|---|---|---|
| companion (iPhone app and its watch app, 3 signatures) | 90 | 3 | 50 | 22 | 15 | 0 |
| watchonly | 63 | 2 | 35 | 16 | 10 | 0 |
| visionos | 27 | 2 | 15 | 6 | 4 | 0 |
| `apple_matched`: companion / watchonly / visionos | 91 / 66 / 25 | 3 / 2 / 2 | 55 / 40 / 15 | 16 / 12 / 4 | 17 / 12 / 4 | 0 / 0 / 0 |

Classes:
- **path** (noise): the temporary directory in `codesign -dvv` and verify output.
- **page**: Linux signs with 4 KiB code pages (rcodesign; 10.INIX-564 keeps them for identity signatures because rewriting to 16 KiB invalidates the CMS), Apple with 16 KiB. The code-slot count, hash offset, blob offsets and lengths, SuperBlob length, padding, `LC_CODE_SIGNATURE` and `__LINKEDIT` sizes follow from it. It is the largest class (55 of 91 fields). Not ported: it needs the CMS signed attributes rebuilt after the CodeDirectory is repaged, which is a follow-up (a CMS re-signer in `codesign.py`).
- **identity**: the real Dynacom identity is in the Linux signature (team identifier, CMS blob and its length, the requirements blob, the `adhoc` flag) and not in Apple's ad hoc one, because the runner has no identity. Not portable: it is the difference between the two signatures by design.
- **digest**: SHA-256 and special-slot digests that follow from the two classes above, and Apple's re-sealed `CodeResources` over the nested watch app's different signature.

`apple_matched` shows that keeping the metadata does not shrink the page class: the identifier, flags, entitlements and DER entitlements are already equal in the plain re-sign. Identifier, entitlement and DER blobs are not among the differing fields in either run. So the remaining differences are exactly the four classes; no field is unexplained on either Xcode.

## 10.INIX-578: the page class ported

Identity-signed code is now hashed in 16 KiB pages like Apple's, with the CMS rebuilt afterwards.
- `scripts/swiftbuild/standins/codesign.py`: with an identity (`INIX_CODESIGN_P12`) the stand-in runs `cdflags.repage` as it does for ad hoc code, then `cmsresign.resign_file` over the new CodeDirectories.
- `cmsresign.py` (from 11.INIX-573, #594; merged into this branch until it lands) gained two things: **32-bit Mach-O slices** (arm64_32 has a 28 byte header and was skipped, so its CMS was neither redone nor verified), and **a SHA-1 primary with a SHA-256 alternate CodeDirectory** (every watchOS device slice): the signed attributes then hold the SHA-256 of the primary as messageDigest, the SHA-1 of the primary and the SHA-256 of the alternate in attribute 9.2, and their first 20 bytes in the cdhash plist. Unit test in `cmsresign.py --self-test`; on a real arm64 plus arm64_32 CompanionWatch, `cmsresign.verify_file` is clean after signing.
- `scripts/nested-store/build.py`: `INIX_REPAGE16K=1` makes each bundle's signature repaged and its CMS redone, deepest first (so a parent's CodeResources seals the final bytes), and signs without a timestamp: a timestamp token covers the CMS signature and cannot survive the rebuild. Default behaviour (Apple timestamp, 4 KiB) is unchanged.

Result, `compare-inix-268` on Xcode 27.0 (run 41082958654) and Xcode 26.0 (41082969689), identical on both. `field_diff.py` now separates **page** (the page size differs) from **layout** (page size equal, offsets and lengths differ because of the identity blobs):

| Bundle | page before | page now | layout | identity | digest | path |
|---|---|---|---|---|---|---|
| companion | 50 | **0** | 44 | 22 | 15 | 3 |
| watchonly | 35 | **0** | 31 | 16 | 10 | 2 |
| visionos | 15 | **0** | 14 | 6 | 4 | 2 |

Unexplained: 0. `pageSize_log2`, `nCodeSlots` and `codeLimit` are equal to Apple's. Total differing fields fell from 90, 63, 27 to 84, 59, 26; what remains is the real identity (team, CMS, requirements, adhoc bit) and what follows from it. Validation (no upload): `codesign --verify --deep --strict` exit 0 for the three Linux-signed bundles on both Xcodes (`linux_signed`), and the `nested-inix-286` job on Xcode 26 (run 41082976324) validates `companion -t ios` and `visionos -t visionos` with `altool --validate-app`: VERIFY SUCCEEDED with no errors, as before the change. The `watchonly*` and `macos` rows of that job are the old assets and refused as before.

Not changed: an identity signature with the Apple timestamp stays 4 KiB (the timestamp cannot be redone offline).

### 10.INIX-578 (a): why the Xcode 27 nested run exits 1, and the Xcode 27 altool verdicts

Run 41082964570 (Xcode 27.0, `nested-inix-286`, the IPAs of this row) fails only because the job exits 1 on its refused rows; every other step passed. Xcode 27 `altool --validate-app` verdicts, the same as Xcode 26 (run 41082976324):

| Artefact | Xcode 27 | Xcode 26 | Reason |
|---|---|---|---|
| companion (`-t ios`) | VALID | VALID | VERIFY SUCCEEDED with no errors |
| visionos | VALID | VALID | same |
| ios-ext, tvos | VALID | VALID | same |
| macos pkg | REFUSED | REFUSED | server error 90255: the installer package includes files that are only readable by the root user (the Linux-built pkg) |
| watchonly, watchonly-plain, watchonly-indep (`-t watchos` and `-t ios`) | REFUSED | REFUSED | client side: "Unable to detect platform from Info.plist. Valid platforms are: appletvos, ios, osx, xros" (Xcode 26: "Cannot determine the platform; please specify --platform"). altool has no watchOS platform. |

The rebuilt `watchonly` variant (16 KiB identity signature, CMS redone) is in the same row as before: refused for the platform, not for the signature. `companion` carries the rebuilt watch app and validates on both.
