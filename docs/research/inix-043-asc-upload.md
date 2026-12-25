# INIX-043: App Store Connect upload and processing

Task: 8.INIX-043 in `TASKS.md`. Date: 2026-10-18. Verdict: **partial (blocked before upload)**. The upload and processing check did not run, because the team has no App Store Connect app record that is safe to use. Nothing was uploaded. The agent made only read calls; the two writes listed below were owner-approved and run outside the agent.

## 1. Account actions taken

Owner approval (2026-10-18): upload one throwaway iNIX build to App Store Connect processing only; never submit for review, release, add TestFlight testers, or touch real apps, builds or metadata.

| Action | Kind | Result |
|---|---|---|
| `GET /v1/apps` | read-only | 4 app records, all real products of other projects |
| `GET /v1/bundleIds` | read-only | 6 bundle IDs, none a throwaway iNIX one |
| `GET /v1/profiles` | read-only | 6 App Store profiles (iOS 5, tvOS 1), all for existing apps |

That is 3 API calls, all GET, with the INIX-132 client (`scripts/signing/real_apple.py`, gated by `INIX_REAL_APPLE=1`). The API key was decoded to a 0600 file in the secrets directory and deleted afterwards. The agent made no write call, no upload, no workflow run and no temporary branch.

### Owner-approved writes, run outside the agent (2026-10-18)

After the stop, an owner-approved script, run outside the agent, registered the throwaway bundle ID and profile. It first checks that a distribution certificate matches the distribution p12 by public key and aborts before any write otherwise, skips each resource that already exists, then backs up `~/.secrets` and stores the profile and resource ids there as `INIX_THROWAWAY_*`. Its output reported success for every step. The two API writes were:

| Write | Result |
|---|---|
| `POST /v1/bundleIds`: `dev.inix.throwaway`, platform IOS, name "iNIX throwaway" | HTTP 201 |
| `POST /v1/profiles`: one `IOS_APP_STORE` profile "iNIX throwaway App Store" with the existing distribution certificate | HTTP 201 |

No capability, other profile, certificate or device was touched. Resource ids are not recorded in the repository. The app record in the App Store Connect web UI is the only step left (8.INIX-272).

## 2. Why it stopped

1. INIX-132 never created its throwaway App ID (no development certificate or device existed), so the "throwaway bundle ID from INIX-132" does not exist.
2. Every existing app record belongs to a real product. Uploading an iNIX build to one would add a build to someone's real app, which the approval forbids.
3. The App Store Connect API cannot create app records (`POST /v1/apps` is not offered). Only the web UI creates them.
4. An App Store profile for a new bundle ID would need a new bundle ID and a new profile. Both change the account, so they were not created.

## 3. What the owner must provide

- Create the App Store Connect app record in the web UI for `dev.inix.throwaway` (platform iOS, any name and SKU, never submitted). The bundle ID and the App Store profile now exist (see above). Tracked in 8.INIX-272.
- The account holds no Mac App Distribution or Mac Installer Distribution certificate (only an iOS distribution, a distribution and Developer ID application certificates), so macOS App Store upload also needs those. Tracked in 8.INIX-274.

## 4. Planned upload and processing flow (not run)

1. Build and sign the IPA on Linux with the distribution p12 and the App Store profile (INIX-040 signing, INIX-124 IPA layout).
2. Upload with the App Store Connect API build upload flow (create `buildUploads` and `buildUploadFiles`, send the file chunks, commit) from Linux, or `xcrun altool --upload-app` on the `mac-vm-apple` runner through `workflow_dispatch` only. Both need the same API key. The API flow is Linux-only and is preferred.
3. Poll the build until `processingState` is `VALID` or `INVALID`, recording Apple's validation errors. Do not add testers or submit. Tracked in 8.INIX-273.

The exact `buildUploads` endpoint and field names were not exercised against Apple here; check them against the current API reference before coding.

## 5. iOS/tvOS App Store, macOS App Store and Developer ID

These come from Apple documentation and the INIX-124 and INIX-132 work; none was verified by an upload.

| Aspect | iOS, iPadOS, tvOS App Store | macOS App Store | macOS Developer ID |
|---|---|---|---|
| Signing certificate | Apple Distribution (iOS distribution) | Apple Distribution (app) plus Mac Installer Distribution (package) | Developer ID Application (app), Developer ID Installer (package) |
| Profile | App Store profile (`IOS_APP_STORE`, `TVOS_APP_STORE`) embedded as `embedded.mobileprovision` | Mac App Store profile (`MAC_APP_STORE`) embedded as `Contents/embedded.provisionprofile` | None needed for most apps |
| Container | `.ipa` | signed `.pkg` | `.dmg`, `.pkg` or `.zip` |
| Sandbox | Platform sandbox, nothing to opt into | App Sandbox entitlement is mandatory | Optional; hardened runtime is mandatory for notarisation |
| Store check | App Store Connect processing (validation, encryption declaration, icons, privacy manifests, SDK minimum) | Same processing plus sandbox and entitlement validation | None; Apple notarisation service scans instead |
| Notarisation | Not used | Not used | Required for Gatekeeper without a warning; ticket stapled |
| Upload | API build upload flow, `altool` or Transporter | Same tools, package upload | `notarytool` submit, then staple; no Store upload |
| App record | Required in App Store Connect first | Required | Not needed |
| Release gating | App Review, then release | App Review, then release | Distributed by the developer |

Signing or notarisation alone does not prove Store acceptance: only a `VALID` processing state does, and even that is not App Review.

## 6. Gaps

| Gap | Row |
|---|---|
| Throwaway bundle ID, app record and App Store profile | 8.INIX-272 |
| Linux IPA upload, processing poll and result | 8.INIX-273 |
| macOS App Store and tvOS upload (needs Mac certificates and records) | 8.INIX-274 |
