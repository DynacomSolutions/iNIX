# 5.INIX-335: judging the 27.1 and 27.2 inventory rows against a 27.1 SDK

## SDK source and pin

- Image `ghcr.io/cirruslabs/macos-tahoe-xcode:27.1`, manifest sha256 `2e0dce09b0e0f18a1666c399a9bd333dbab38fad3fd40dd280aaad4be925c9d7` (uploaded 2026-10-21; 158 distinct disk layers, 34 shared with the 27.0 image). Third-party repackaging; trust rests on the digest, as in `inix-006-sdk-extraction.md` section 7.
- Pulled with `scripts/sdk/lazy_sdks.py extract --pin xcode-27.1-cirrus --platforms iPhoneOS,MacOSX --app Xcode_27.1.app` (new `--pin`, `--platforms` and `--app` flags). Every layer is checked against its blob and uncompressed digest. Only the iPhoneOS and MacOSX SDK subtrees were extracted.
- Found: `iPhoneOS.sdk` Version 27.1, CanonicalName `iphoneos27.1`. The `MacOSX.sdk` in the same image is still Version 27.0 (`MacOSX27.0.sdk`), so macOS is judged by a 27.0 tree.
- The pin `xcode-27.1-cirrus` in `scripts/sdk/xcode_images.py` is inventory-only. The toolchain pin `xcode-27-cirrus` (27.0) is unchanged.
- `sdk_reconcile.py` reads the secondary pin through `--also 27.1=DIR` for spec rows that carry `"sdk": "27.1"`. Without `--also`, `verify` skips those rows and compares the committed snapshot for them, so the existing `inventory-sdk-verify` runner cell is unchanged and still passes.

## Verdicts

| Row | Verdict | Evidence |
|---|---|---|
| `uikit-layout-margins-271` | Mapped to `m:layoutMargins@UIView.h`, judged on iOS, macOS and Mac Catalyst against 27.1. The symbol exists and is unchanged: iOS 8.0, Catalyst 13.1 (inferred), macOS not declared. The CSV cells did not change. The row is a default-value behaviour change, which no header declares, so the SDK confirms availability but cannot confirm the zero-margin default. That needs a runtime check on an iOS 27.1 simulator. | `UIView.h` in 27.1 differs from 27.0 only by a moved `layoutIfNeeded` line; `layoutMargins` stays `API_AVAILABLE(ios(8.0))` with no 27.1 note. tvOS, watchOS and visionOS stay unjudged (those SDKs are not 27.1 here). |
| `att-expanded` | Still pending. 27.1 does not contain the symbol, as expected for a 27.2 beta parameter. It stays in `unmapped` with the evidence as its reason; the follow-up is 5.INIX-453, to pin a 27.2 SDK. | `ATTrackingManager.h` declares only `requestTrackingAuthorizationWithCompletionHandler:`. The header and the `.tbd` hold no expanded or `preferExpandedInterface` spelling, and the SDK ships no AppTrackingTransparency swiftinterface. |

## Other cells unchanged

Compared against the committed files before the change: `inix-201-sdk-availability.json` differs only by the new `uikit-layout-margins-271` entry (the other rows compare equal, none removed); `inix-003-api-inventory.csv` has no diff; `inix-038-capability-matrix.json` changes only its `inix-201-sdk-availability.json` input hash. `matrix.py check` and `sdk_reconcile.py check` and `verify` pass.

## 5.INIX-453: no Xcode 27.2 image yet (checked 2026-10-25 07:54 UTC)

`GET https://ghcr.io/v2/cirruslabs/macos-tahoe-xcode/tags/list?n=1000` (anonymous pull token) returned 26 tags:
`26, 26-beta-2, 26-beta-7, 26.0.1, 26.1, 26.1-beta, 26.1-beta-2, 26.1-beta-3, 26.1-rc, 26.1.1, 26.2, 26.2-beta, 26.2-beta-2, 26.2-rc, 26.3, 26.3-rc, 26.4, 26.4-rc, 26.4.1, 26.5, 26.5-beta, 27, 27-beta-4, 27-beta-6, 27.1, latest`.
No `27.2` or `27.2-beta*` tag, so no `xcode-27.2-cirrus` pin was added and `att-expanded` stays unmapped (27.1 ATTrackingManager.h is unchanged). Re-check the tag list; when a 27.2 tag appears, pin it, extract the iPhoneOS SDK and rerun `sdk_reconcile.py generate --also 27.2=DIR`.

## 5.INIX-334: Media Sharing Extensions are the MediaDevice framework

- The iOS & iPadOS 27 release notes (developer.apple.com/documentation/ios-ipados-release-notes/ios-ipados-27-release-notes) have a "Media Sharing Extensions" section: "New frameworks allow you to add media sharing protocols through extension at the system level and enable media apps to use these extensions through a common API framework." (168722808). A resolved issue names the `MediaDeviceExtension` framework.
- DocC: `/documentation/MediaDevice` (iOS, iPadOS, macCatalyst 27.0 listed) and entitlement `com.apple.developer.media-device-extension`. The companion route API is `AVSystemRouting`.
- SDK: `MediaDevice.framework` (MediaDevice.h, swiftinterface) exists in the iPhoneOS 27.0 and 27.1 SDKs and in no other platform SDK; the swiftinterface marks macCatalyst and visionOS unavailable. The "no MediaSharing framework" finding was a name mismatch.
- Mapped `mediasharing-ext` to `swift:MediaDeviceExtension` (framework MediaDevice). Result: iOS 27.0 available; macOS, tvOS, watchOS, visionOS, macCatalyst unavailable. Only that row's cells changed in the CSV and snapshot.
