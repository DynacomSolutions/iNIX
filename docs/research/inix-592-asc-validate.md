# INIX-592: App Store Connect processing as the validate step

Row 10.INIX-592, part of the Mac retirement plan (9.INIX-583, `docs/research/inix-583-mac-retirement.md` on branch `inix-583`). Date 2026-10-31. Result: **done.** `altool --validate-app` ran on the Mac in three codesign-verify workflows (`codesign-verify-inix-220.yml`, `codesign-verify-inix-263.yml`, `codesign-verify-inix-286.yml`; one file per row since 13.INIX-637). Its job is now done from Linux by `scripts/asc-upload/validate.py`, which uploads each artefact to App Store Connect processing for the existing "iNIX" record and records Apple's verdict and error codes as evidence. Every platform reached **VALID**: iOS, tvOS, visionOS and macOS. Processing is stricter than altool: it refused a macOS package that altool had accepted, and the cause was a real defect in the Linux build. No Mac was used. Nothing was submitted for review, put in a TestFlight group or released. Results: `docs/research/inix-592-results.json`.

## 0. Gaps first

| # | Gap | Why | Follow-up |
|---|---|---|---|
| 1 | Each verdict uses a build number of the real "iNIX" record: this row made 9 uploads (8 in round 1, 1 in round 2). The 6 VALID ones are now processed builds of the record, and the 3 refused ones stop at the upload state. This cannot run in CI. It is an owner-approved run from Linux, like the INIX-273 uploads. | That is how Apple's server-side check is reached | none: approved scope |
| 2 | The codesign-verify altool jobs (`real-identity`, `nested-bundles`, `accept`) stay in the workflow. Removing them is part of switching the Mac runners off. | Workflow removal belongs to 9.INIX-595 | 9.INIX-595 |
| 3 | A watchOS-only IPA (Payload holds only the watch app) is refused at upload (90100, 90508, 90870). altool could not judge it either ("Cannot determine the platform"). The form App Store Connect accepts is the iPhone container with `ITSWatchOnlyContainer`, which passed (`watchonly-stub`). | Apple wants the container form | none: recorded |
| 4 | The 8.INIX-263 cases with a real certificate and **no** profile (`real-development`, `real-adhoc`) are not uploaded. altool refused them from the file alone ("Missing Provisioning Profile"). `validate.py` applies the same rule offline (`REFUSED_OFFLINE`) and sends nothing. | A rule that needs no server | none |
| 5 | Upload-state errors are what the API returns. Warnings came back empty on every build. Apple's later e-mail checks (for example ITMS-91053 privacy manifests) are not read. | Not exposed in the API | per demand |

## 1. Why processing and not a local tool

- `altool` exists only on macOS.
- Apple's Transporter for Linux uploads files, but it cannot analyse app binaries ("Unable to perform software analysis on Linux", fastlane issue 14349). So it is not a validate-only substitute. Nothing was downloaded to check this: the plan (9.INIX-583, section 3) records it from that public report.
- The App Store Connect API build upload flow is documented and works from Linux (8.INIX-273). It is Apple's own server-side validation, which is the verdict altool approximates locally.

## 2. The tool

`validate.py preflight` (read-only) lists the app records and confirms that exactly one has bundle ID `dev.inix.throwaway` and the name `iNIX`. `validate.py run --artefacts DIR... --evidence FILE` repeats that check before any write, then for each artefact:

1. Applies the offline rules altool decided from the file alone: one `.app` in `Payload`, an `embedded.mobileprovision` (8.INIX-263), every bundle ID under `dev.inix.throwaway`, and for a `.pkg` no payload file that only root can read (90255, learnt in this row). A failing artefact is `REFUSED_OFFLINE` and is not uploaded.
2. Uploads it with the `owner_upload.py` flow (`POST /buildUploads`, `POST /buildUploadFiles`, `PUT` to Apple's storage, `PATCH /buildUploadFiles/{id}`), then polls to `VALID`, `INVALID` or upload `FAILED`.
3. Records the verdict, Apple's errors as `{code, message}`, the warnings, and agreement with the committed altool verdict for the same shape.

A `Guard` wraps the client: any write other than those three is refused before it is sent. The self-test proves that a review submission, an App Store version submission, a beta review, a beta group, an app `PATCH`, a build `DELETE` and a release request are all refused. Only the Dynacom admin key (`DYNACOM_APPLE_ASC_*`) is used. Its key file is written 0600 under `.data/_secrets` and deleted after each run. Self-test: 11 scenarios (`asc-upload-selftest` cell, through `scripts/asc-upload/selftest.py`).

## 3. Results

Artefacts: `scripts/nested-store/build.py` (8.INIX-286), signed on Linux with the Dynacom Apple Distribution, Mac App Distribution and Mac Installer Distribution identities and the existing App Store profiles. The lab bundles came from earlier Linux builds. One variant per build number. Record listing before both runs: 5 records, "iNIX" (`dev.inix.throwaway`) confirmed.

| Artefact | Platform | Build | Processing verdict | altool before (8.INIX-286, 263) | Agrees |
|---|---|---|---|---|---|
| ios-ext (Share, Widget, NotificationService extensions, child profiles) | IOS | 436090 | **VALID** | VALID | yes |
| tvos (Top Shelf extension) | TV_OS | 436091 | **VALID** | VALID | yes |
| visionos | VISION_OS | 436094 | **VALID** | VALID | yes |
| companion (iPhone app with watch app, arm64 and arm64_32) | IOS | 436093 | **VALID** | VALID | yes |
| watchonly-stub (iPhone container, watch app with `WKWatchOnly`) | IOS | 436095 | **VALID** | VALID | yes |
| macos `.pkg` (XPC service, login item, helper), round 1 | MAC_OS | 436092 | **FAILED** 90255 | VALID | **no**: processing is stricter |
| macos `.pkg`, round 2 (profile mode fixed) | MAC_OS | 436101 | **VALID** | VALID | yes |
| ios-ext without child profiles (negative) | IOS | 436097 | **FAILED** 90164, three times (Share, NotificationService, Widget): `'EXAMPLE001.dev.inix.throwaway.share' for the key 'application-identifier'` is not allowed by the profile | refused, same text (8.INIX-286 round 2) | yes |
| watchonly (watchOS-only IPA) | IOS | 436096 | **FAILED** 90100 `UIDeviceFamily` [4] unsupported, 90508 `DTPlatformName` invalid, 90870 missing launch screen | none ("Cannot determine the platform") | n/a |

Per platform: iOS VALID, tvOS VALID, visionOS VALID, macOS VALID (after the fix).

### The macOS finding

Round 1 failed with `90255 The installer package includes files that are only readable by the root user`. The package payload held `MacLab.app/Contents/embedded.provisionprofile` at mode 0600. `build.py` wrote the root profile with the private-file helper after the modes were normalised. altool 26.0.18 accepted the same layout in 8.INIX-286, so altool never checked this. The fix: `build.py` sets every embedded profile to 0644. `validate.py` now refuses such a package offline, and its self-test builds one at 0644 and one at 0600. Round 2 (build 436101) was VALID.

## 4. Mapping of the altool scopes

| altool scope | What it validated | Now |
|---|---|---|
| `real-inix-220` | iOS IPA, real Apple Distribution identity and App Store profile | `validate.py` on the same build shape (ios-ext, VALID) |
| `accept-inix-263` | `real-store` VALID; `real-development` and `real-adhoc` refused for a missing profile | store shape: VALID by upload; no-profile shapes: offline rule, no upload |
| `nested-inix-286` | ios-ext, tvos, macos, companion, visionos, watchonly-stub VALID | the same six, by upload: all VALID (macOS after the fix) |

## 5. Files

`scripts/asc-upload/validate.py` (new), `scripts/asc-upload/owner_upload.py` (`error_list` and `warning_list` kept as structured data), `scripts/asc-upload/selftest.py` (runs the new self-test), `scripts/nested-store/build.py` (profile mode 0644), `docs/research/inix-592-results.json`.
