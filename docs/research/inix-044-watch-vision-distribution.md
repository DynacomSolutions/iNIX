# INIX-044: watchOS and visionOS distribution paths on Linux

- Board row: 8.INIX-044. Verdict: **partial**. Packaging, Info.plist shape, nested signing with throwaway identities and the profile rules are checked on Linux for four variants. Nothing was uploaded, installed or run; no Apple account, Apple Watch or Apple Vision Pro was used.
- Results: `docs/research/inix-044-results.json` (written by `scripts/watch-vision-dist/run.py`). Offline checks: `scripts/watch-vision-dist/selftest.py` (runner cell `watch-vision-dist-selftest`). The toolchain cell `watch-vision-dist-run` needs `INIX_RCODESIGN`, `INIX_COMPANION_WORK` (the 7.INIX-036 work directory) and `INIX_VISION_WORK` (the 7.INIX-037 work directory).
- Inputs are the real Xcode 27.0 SDK builds of 7.INIX-036 (`examples/watch-companion`) and 7.INIX-037 (`examples/visionos-lab`), packaged with `scripts/bundle/assemble.py` and signed with `rcodesign` 0.29.0 through `scripts/signing/suite.py` (8.INIX-040). Identities and profiles are `fake_apple.py` material from a throwaway CA, generated per run.

## 1. Variants and rules (`scripts/watch-vision-dist/rules.py`)

| Variant | Package | Info.plist rules checked |
|---|---|---|
| phone | iPhone app with one watch app in `Watch/` | `UIDeviceFamily` holds 1; no `WK*` key on the phone app |
| watch-companion | watch app in `Watch/` | `WKApplication` true; `WKCompanionAppBundleIdentifier` equals the phone app's id; id under the phone id; no `WKWatchOnly`; `WKRunsIndependentlyOfCompanionApp` absent; `UIDeviceFamily` [4]; watch platform |
| watch-independent | as above | as above, except `WKRunsIndependentlyOfCompanionApp` true and the companion id still equals the phone id |
| watch-standalone | watchOS-only app, no iPhone app | `WKApplication` true; no companion id; `WKRunsIndependentlyOfCompanionApp` or `WKWatchOnly` true; `UIDeviceFamily` [4]; no nested app |
| vision | visionOS app | `UIDeviceFamily` [7]; `xros` platform name; no `WK*` key; `UIRequiredDeviceCapabilities`, when present, is a list of names; no nested app |

All variants also need `MinimumOSVersion`. IPA layout: exactly one `.app` in `Payload/`; a watch app only below `Payload/X.app/Watch/`.

The key names come from Apple documentation and the INIX-022 platform table. They were not compared with App Store Connect (8.INIX-266) or with an Xcode-built watch-only or visionOS package (8.INIX-268). A pass means "fits these rules".

## 2. Shared-checker gap from 7.INIX-036 (fixed)

`scripts/bundle/check.py` accepted any `WKCompanionAppBundleIdentifier` when `WKRunsIndependentlyOfCompanionApp` was true. It now requires the host's id whenever the key is present, and accepts an absent key only for an independent watch app. Negatives in `scripts/bundle/selftest.py`: an independent watch app naming `com.other`, and a watch app whose companion id is removed without the independent flag.

## 3. Profiles (`rules.profile_errors`, reusing `scripts/signing/signlib.py`)

Each signed bundle needs its own profile whose App ID covers its bundle id: the watch app (`<phone id>.watchkitapp`) cannot ride on the phone app's exact-id profile. A wildcard profile that covers both is fine. All profiles in one package come from one team. A submission (distribution) profile has no device list, no `get-task-allow` and a distribution certificate; a development profile must list devices.

Negatives, all rejected: watch app covered only by the phone's exact profile, watch profile from another team, certificate and profile team mismatch across bundles, development profile submitted, distribution profile for a device install, `get-task-allow` in a distribution profile, development certificate for submission, expired watch profile, certificate missing from the profile, entitlement not granted. The profile `Platform` of Apple's own profiles reads `['iOS', 'xrOS', 'visionOS']` for the watch app and the visionOS app (8.INIX-268); `rules.platform_errors` asserts it.

## 4. Signing results (rcodesign 0.29.0, throwaway distribution identity)

| Variant | Control | Tamper cases rejected |
|---|---|---|
| companion (phone + watch) | suite structural verification and CMS verification pass | 17 |
| independent companion | same | 17 |
| visionOS | same | 10 |
| watchOS-only | CMS and `rcodesign verify` pass; suite structural verification not run | 1 (executable byte) |

Nested signing order: the watch app is signed first and the phone app last. Two orders are rejected by the suite checks: the phone app signed over an unsigned watch app (`watch-app-left-unsigned`), and the watch app signed again after the phone app (`watch-app-resigned-after-phone-app`, because a new CMS signing time changes the executable the phone app's seal covers).

Finding: `rcodesign` 0.29.0 gives every watchOS executable a SHA-1 primary and a SHA-256 alternate CodeDirectory, including arm64 with minos 26.0, and ignores `--digest sha256` for them. `suite.py` accepts SHA-256 only, so the watchOS-only app could not use its structural verifier. Update 8.INIX-268: Apple's own `codesign` writes the same SHA-1 primary plus SHA-256 alternate for watchOS device code up to minimum OS 11.0 and SHA-256 alone from 12.0; `adhoc.py` now accepts Apple's form and `run.py` runs the full suite on the watchOS-only app (see `inix-268-watch-vision-compare.md`).

## 5. Gaps (also in the results file)

| Gap | Row |
|---|---|
| App Store Connect or TestFlight validation of the companion IPA, the watchOS-only app and the visionOS IPA (needs the owner's account and upload credentials) | 8.INIX-266 |
| Installation on a paired iPhone and Apple Watch, an Apple Watch alone, an Apple Vision Pro, and the simulators (no device available) | 8.INIX-267 |
| Apple-issued profiles for watch and visionOS apps, an Xcode-built watch-only and visionOS package to compare Info.plist keys and CodeDirectory digests with | done in 8.INIX-268 except the device list of development profiles (needs a registered device) |
| Apple's `codesign --verify --deep --strict` on the nested signatures | 8.INIX-253 |
| `embedded.mobileprovision` sealed into the signed bundles, signed entitlements compared with the profile | 8.INIX-255 |
| Companion messaging and lifecycle between paired devices | 7.INIX-178, 7.INIX-180 |

## 6. Not claimed

No end-to-end support is claimed for any variant: nothing was submitted, installed or executed. Whether WatchKit companion installation depends on `WKCompanionAppBundleIdentifier` or `WKRunsIndependentlyOfCompanionApp` on a real device stays with 7.INIX-179.
