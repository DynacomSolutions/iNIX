# INIX-273 and INIX-274: Linux-built builds through App Store Connect processing

Rows: 8.INIX-273 (iOS, visionOS, upload mechanism) and 8.INIX-274 (macOS App Store, tvOS). Date: 2026-10-18. Status: **all four platforms VALID**. Linux-built, Linux-signed artefacts passed App Store Connect processing: iOS `.ipa` (build 417760), tvOS and visionOS `.ipa` (build 417776) and the macOS App Store `.pkg` (build 417801). The macOS package was refused twice before it was rebuilt to match Apple's own productbuild output (section 6). Out of scope and not done: App Review, TestFlight installation, release. Stop line: processing only. No review submission, no TestFlight group or tester, no release, and nothing outside the throwaway app `dev.inix.throwaway` is touched.

## 1. Scripts (`scripts/asc-upload/`)

| Script | Account access | Purpose |
|---|---|---|
| `owner_prepare.py` | writes | Creates what the four platforms still need: Mac App Distribution and Mac Installer Distribution certificates (keys and CSRs made locally, deleted afterwards), one `TVOS_APP_STORE` and one `MAC_APP_STORE` profile. Stores p12 files, passwords, profiles and ids in `~/.secrets` as `INIX_THROWAWAY_*` after a backup. Idempotent: skips what exists. Reports the bundle ID platform and never changes it. |
| `build_artefacts.py` | none | Copies the lab bundles, strips nested bundles, re-identifies them as `dev.inix.throwaway`, adds the Info.plist keys App Store processing reads, embeds the profile, signs with rcodesign, packs `.ipa` (iOS, tvOS, visionOS) or a signed flat `.pkg` (macOS). Build number rises on every run. Writes `manifest.json`. |
| `owner_upload.py` | writes | App Store Connect build upload flow per artefact, then polls the build to `VALID` or `INVALID`, printing Apple's error text. Idempotent: an existing upload for the same version, build and platform is reused. |
| `selftest.py` | none | Runs the three `--self-test` modes (fake clients, no network). Runner cells `asc-upload-selftest` and `asc-upload-build-selftest`. |

The account-writing scripts are owner-approved and run outside the agent. Account writes in total: `POST /v1/certificates` (twice), `POST /v1/profiles` (twice), and per artefact `POST /v1/buildUploads`, `POST /v1/buildUploadFiles`, the `PUT` of each upload operation to Apple's storage, and `PATCH /v1/buildUploadFiles/{id}`.

## 2. Platform paths

| Platform | Profile type | Signing identity | Artefact | Build source |
|---|---|---|---|---|
| iOS | `IOS_APP_STORE` (created in 8.INIX-272) | existing Apple Distribution p12 | `.ipa` | iOS extensions lab, extensions stripped |
| tvOS | `TVOS_APP_STORE` | existing Apple Distribution p12 | `.ipa` | tvOS lab, Top Shelf stripped |
| visionOS | `IOS_APP_STORE` | existing Apple Distribution p12 | `.ipa` | visionOS lab |
| macOS | `MAC_APP_STORE` | Mac App Distribution (app), Mac Installer Distribution (package) | signed `.pkg` | macOS lab, nested bundles and helper stripped |

Method notes and open points:

- visionOS: the API's profile type list has no visionOS value, so the iOS profile is used. This is from Apple's documentation and is unverified here; a rejection will show in the processing result.
- The bundle ID reports platform UNIVERSAL (checked by `owner_prepare.py`), so the macOS profile could be created.
- Nested bundles are stripped because each extension, XPC service and login item needs its own bundle ID and profile. Store acceptance of nested code is therefore not covered (8.INIX-274 note).
- Info.plist keys added: bundle ID, version `1.0`, build number, display name, `ITSAppUsesNonExemptEncryption` false, `DTSDKBuild`, `DTPlatformBuild`, `DTXcode`, `DTXcodeBuild`, `DTCompiler`, `UIRequiredDeviceCapabilities` (iOS family), all four iPad orientations (iOS). The SDK build `27A266a` comes from the pinned Xcode 27.0 SDK; `DTXcode` and `DTXcodeBuild` are set to match and are not taken from a real Xcode.
- Entitlements are the identifiers the profile grants only (application identifier, team identifier), plus the sandbox and network client entitlements on macOS.
- Icons: the labs do not ship a full App Store icon set for each platform. Missing icons are expected to appear as Apple validation errors and are recorded, not worked around.
- Upload field names (`buildUploads`, `buildUploadFiles`, `uploadOperations`, UTI values `com.apple.ipa` and `com.apple.pkg`, `processingState`) follow Apple's API reference and were never exercised against Apple. A wrong name will come back as an HTTP error with Apple's text.
- Signing uses Apple's public timestamp service by default (`--timestamp-url`); `none` disables it.

## 3. Owner commands, in order

Run from a checkout of this branch, with the lab bundles at `LABS` (ios/, tvos/, visionos/, macos/ each holding the unsigned `.app`), `RC` the path to the pinned rcodesign 0.29.0 and `OUT` an empty directory under the scratch folder.

```
INIX_REAL_APPLE=1 python3 -I scripts/asc-upload/owner_prepare.py
python3 -I scripts/asc-upload/build_artefacts.py build --labs LABS --out OUT --rcodesign RC
python3 -I scripts/asc-upload/owner_upload.py --out OUT
```

`owner_prepare.py` and `owner_upload.py` set `INIX_REAL_APPLE` themselves; the variable is shown for clarity. A rerun of the last step reuses finished uploads; a rerun of the second step raises the build number, so run it again only for a new upload. Results land in `OUT/results.json`; copy the per-platform states into `docs/research/inix-273-results.json` and move rows 8.INIX-273 and 274 to `done`.

## 4. Round 1 result (build 417760, version 1.0)

| Platform | Result | Apple's reasons |
|---|---|---|
| iOS | upload COMPLETE, build **VALID** | none. A Linux-built, Linux-signed IPA passed processing. |
| tvOS | FAILED | 90513: Info.plist lacks `TVTopShelfImage.TVTopShelfPrimaryImageWide` and `CFBundleIcons.CFBundlePrimaryIcon` |
| visionOS | FAILED | 90970: Info.plist lacks `CFBundleIcons.CFBundlePrimaryIcon` for the visionOS App Icon |
| macOS | FAILED | 90236 no ICNS with a 512pt @2x image; 90230 product archive metadata `product-identifier` and `product-version` missing; 90264 product definition has no minimum system version (must equal `LSMinimumSystemVersion` 27.0); 90270 package not recognisably made by productbuild; 90255 files readable only by root |

The macOS profile and the account's Universal bundle ID did not block the upload. Whether visionOS accepts the iOS App Store profile is still open: its refusal came from the missing icon key, which Apple reports before anything else.

### Round 2 (build 417776)

| Platform | Result | Apple's reasons |
|---|---|---|
| tvOS | upload COMPLETE, build **VALID** | none |
| visionOS | upload COMPLETE, build **VALID** | none. It was built with the iOS App Store profile type, so that profile works for visionOS. |
| macOS | FAILED | 90229 invalid or missing PackageInfo; 90270 unsupported toolchain (not made by productbuild); 90264 product definition has minimum system version `none`, must equal `LSMinimumSystemVersion` 27.0 |

The icon errors (90236) and the file-mode error (90255) of round 1 are gone, so the icns and the modes were accepted.

### Round 3 (build 417801)

| Platform | Result | Apple's reasons |
|---|---|---|
| macOS | upload COMPLETE, build **VALID** | none. 90270 (unsupported toolchain), 90229 (PackageInfo) and 90264 (minimum system version) are resolved by the productbuild-shaped package of section 6. |

## 5. Round 2 changes (offline self-tested)

- tvOS: `build_artefacts.py` compiles the demo brand assets (layered app icon, App Store icon stack, Top Shelf and Top Shelf wide images) with the Linux writer `scripts/assets/tvcar.py`, places `Assets.car` and merges its partial Info.plist (`CFBundleIcons`, `TVTopShelfImage`).
- visionOS: same with `scripts/assets/visioncar.py` (solid image stack app icon, `CFBundleIcons`).
- `tvcar.py` and `visioncar.py` are verbatim copies from PR 167 (branch `inix-162-tvos-brand`) and PR 159 (branch `inix-149-visionos-icon`), taken so this branch builds before those merge; identical content merges cleanly and the copies disappear into theirs. Their own self-tests and oracle files stay with those PRs and are not run here.
- macOS icon: `AppIcon.icns` with every PNG element size (16 to 1024 px, including `ic10`, the 512 pt @2x image) and `CFBundleIconFile`. The picture is a generated placeholder gradient, not artwork.
- macOS package: `scripts/bundle/archive.py` `make_pkg` gains `min_os`, which adds the productbuild `<product id version>` and `<allowed-os-versions>` minimum (equal to `LSMinimumSystemVersion`) to the Distribution file and `auth="root"` to `PackageInfo`; output is unchanged without it. File modes in the app are normalised (directories 0755, files 0644 or 0755 when executable), owner root, so nothing is root-only readable.
- (Superseded by section 6) Unresolved risk: 90270 ("must look like productbuild") has no documented test. The package now carries the productbuild Distribution elements, but whether Apple accepts the rest of the xar layout can only be seen in round 2. If it still fails, the likely remaining difference is the xar table of contents or `PackageInfo` attributes.

## 6. Round 3: the macOS package from an Apple oracle

Guessing the format failed twice, so Apple's own tool was run. A temporary carrier branch replaced an existing manual workflow file (the 8.INIX-041 pattern), ran `productbuild --component App.app /Applications` on the `mac-vm-apple` runner on a small unsigned app, once plain and once with `--product` and a requirements plist (`os` 27.0), and printed `xar -tf`, the xar TOC, the Distribution file, the PackageInfo and the BOM between markers. The branch was deleted afterwards (the branch API returns 404 and `git ls-remote --heads` shows no `tmp-` branch). No signing, no Apple account.

What Apple writes, and what `archive.productbuild_pkg` now copies (committed, sanitised, in `docs/research/oracle/productbuild-component.txt`):

- The `--product` run was identical to the plain run: productbuild takes the minimum OS from the app's `LSMinimumSystemVersion` itself.
- xar members in order: directory `<id>.pkg` (mode 0700, root and wheel), then `Bom`, `Payload`, `PackageInfo` inside it, then `Distribution`. TOC checksum sha1. `Bom`, `PackageInfo` and `Distribution` are zlib-compressed (`application/x-gzip`), `Payload` is stored; `PackageInfo` and `Distribution` have no mode or owner elements in the TOC.
- The component directory is named after the bundle identifier, not the app title.
- Distribution: a `pkg-ref` with `bundle-version` first, `<product id version>` (short version), title, options, the OS requirement inside `<volume-check><allowed-os-versions><os-version min=...>` (round 2 had it at the top level, which is why Apple read `none`), choices, and a closing `pkg-ref` with a three-part version, `installKBytes` and `updateKBytes`. No trailing newline.
- PackageInfo: attributes `overwrite-permissions`, `relocatable`, `identifier`, `postinstall-action`, `version` (three parts), `format-version`, `generator-version`, `install-location`, `auth`, `preserve-xattr`, and children `payload` (counts files and directories), `bundle` (path, id, short version, build), `bundle-version`, `upgrade-bundle`, `update-bundle`, `atomic-update-bundle`, `strict-identifier`, `relocate`. Round 2 lacked several of these, which fits error 90229.
- Bom owners are root and wheel. Apple's BOM shows its root entry with mode 0; ours keeps 0755 (not copied, as a deliberate difference).

`scripts/bundle/pkg_oracle.py --self-test` (runner cell `pkg-oracle-selftest`) builds a throwaway app, packs it with `assemble.make_macos_pkg(min_os=...)` and checks that the member table, the xar listing, the Distribution and the PackageInfo equal the committed oracle (installKBytes masked). `generator-version` is copied from Apple's output as a literal.

Round 3 package (uploaded, VALID): build 417801, `dev.inix.throwaway-macos-1.0-417801.pkg`, 410301 bytes, sha256 `2ef2af87ef165dadae42037c93027d72af670e1d2b3fb6769d7f775814f74592`. After signing with the Mac Installer Distribution certificate the member table is unchanged, the payload is world-readable and the signature chain is the installer certificate under Apple's intermediate.

## 7. Gaps

| Gap | Row |
|---|---|
| Nested bundles (extensions, XPC service, login item, helper) were stripped from the throwaway builds, so Store acceptance of nested code is not proven for any platform | 8.INIX-286 |
| App Review, TestFlight installation and release | out of scope by owner decision; processing is the stop line |
| watchOS submission | 8.INIX-044 |

## 8. Verification so far

Rounds 1 to 3 ran for real (owner uploads); the offline checks are the three self-tests (fake clients, a recorded signer, real openssl, real zip, xar and cpio packing, the real icon writers) and the runner. Not run: any real signing or upload of the round 2 build.
