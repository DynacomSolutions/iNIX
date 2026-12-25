# INIX-286, INIX-266 and INIX-179: nested bundles, the companion pair, watchOS-only and visionOS with the real Dynacom identity

Rows: 8.INIX-286 (extensions, XPC service, login item, helper), 8.INIX-266 (companion iPhone and Watch, watchOS-only, visionOS), 8.INIX-179 (embedded watch app, paired simulators). Date 2026-10-22. Linux x86-64 builds and signs; the `mac-vm-apple` runner (macOS 26.0, Xcode 26.0, altool 26.0.18) validates. Owner rules: the only app record is "iNIX" (`dev.inix.throwaway`, team EXAMPLE001), no app record was created, validation only (nothing uploaded, submitted or released), no devices (simulators). Builds on 8.INIX-220 (real Apple Distribution certificate, `mint_identity.py`).

## 1. Verdict

**Pass for 286, partial for 266 and 179.**

| Artefact | Nested bundles | `codesign --verify --deep --strict` | `altool --validate-app` |
|---|---|---|---|
| iOS app | Share, Widget and NotificationService extensions | valid | **VALID** |
| tvOS app | Top Shelf extension | valid | **VALID** |
| macOS App Store `.pkg` | XPC service, login item, helper tool | valid | **VALID** |
| iPhone app with watch app (companion) | watch app, `arm64` and `arm64_32` | valid | **VALID** |
| visionOS app | none | valid | **VALID** |
| iPhone placeholder with a watch-only watch app (legacy container) | watch app with `WKWatchOnly` | valid | **VALID** |
| watchOS-only IPA (Payload holds the watchOS app), with and without `WKWatchOnly` | none | valid | **not validated**: altool answers "Cannot determine the platform; please specify --platform" for `-t watchos` and `-t ios`; its platform list is macos, ios, appletvos, visionos |

Log: `docs/research/inix-286-mac.log` (rounds 1 and 2 as key lines, the final run in full). Results: `docs/research/inix-286-results.json`. The workflows are `codesign-verify-inix-286.yml` and `codesign-verify-inix-179.yml`; the artefacts travelled as assets of a draft release (tag `inix-286-oracle`), now deleted.

## 2. Bundle IDs and profiles created (all under `dev.inix.throwaway`, all used)

| Bundle ID | App Store profile | Needed by |
|---|---|---|
| `dev.inix.throwaway.share`, `.widget`, `.notifsvc` | `iNIX throwaway share` / `widget` / `notifsvc` (IOS_APP_STORE) | iOS extensions |
| `dev.inix.throwaway.topshelf` | `iNIX throwaway topshelf` (TVOS_APP_STORE) | tvOS Top Shelf |
| `dev.inix.throwaway.watchkitapp` | `iNIX throwaway watchkitapp` (IOS_APP_STORE) | watch app |
| `dev.inix.throwaway` (existing) | `iNIX throwaway tvOS App Store (Dynacom cert)` (TVOS_APP_STORE) | the tvOS parent: the 8.INIX-274 tvOS profile belongs to another distribution certificate |

The existing Apple Distribution certificate signs everything but the Mac package. Not needed, therefore not registered: any ID for the macOS XPC service, login item or helper (they validate with only the sandbox entitlements and no profile), or for visionOS. Every ID is `UNIVERSAL` platform, like `dev.inix.throwaway`. Secrets are in `~/.secrets` as `DYNACOM_INIX_NESTED_<NAME>_BUNDLE_ID_RES`, `_PROFILE_ID`, `_PROFILE_BASE64` and `DYNACOM_INIX_THROWAWAY_TVOS_STORE_PROFILE_*` (backed up before each edit, mode 0600, never printed). `scripts/nested-store/register.py delete NAME...` removes a profile, its ID and its keys.

## 3. What Apple said, in order (286, 266)

Round 1 (nested items carry only the new ID and version, no entitlements, no child profile):

- every nested iOS or tvOS bundle: `Missing Code Signing Entitlements. No entitlements found in bundle ...`;
- extensions: `Invalid Bundle ... 64-bit architecture slice ... "arm64" value for UIRequiredDeviceCapabilities`, and `Missing Info.plist value ... CFBundleDisplayName`;
- watch app: `Missing architecture ... arm64_32 ... required for watchOS apps`;
- **macOS: VALID in round 1** with the sandbox entitlements on each nested bundle and the helper (`inherit`), no child ID and no profile.

Round 2 (entitlements `application-identifier` and team added, still the parent profile only): `Invalid Code Signing Entitlements ... the bundle contains a key value that is not allowed: 'EXAMPLE001.dev.inix.throwaway.share' for the key 'application-identifier'`. An exact-ID parent profile does not cover a child, so each iOS-family child needs its own ID and profile. That is the reason for section 2.

Round 3 (child profiles embedded, display name, `UIRequiredDeviceCapabilities`, arm64+arm64_32 watch executable): VALID for iOS, tvOS, macOS, companion, visionOS. A watch-only watch app inside the iPhone placeholder failed once more with `The root bundle must have both the 'LSApplicationLaunchProhibited' and 'ITSWatchOnlyContainer' Info.plist keys set to 'true' if the watch app ... has the 'WKWatchOnly' key set`, then passed with the two keys.

visionOS validated with the iOS App Store profile, as in 8.INIX-273.

## 4. Linux checks

`scripts/nested-store/verify.py` (no Apple tool) on the signed IPAs: every bundle ID is under `dev.inix.throwaway` and every version equals the root's; the signed `application-identifier` equals the embedded profile's and is `TEAM.bundle-id`; the profile is an App Store profile (no device list); the parent's `CodeResources` seals the nested bundle's files; and two negatives per nested bundle are rejected (its executable changed after signing, its seal rewritten after the parent was signed): 6 for the extensions app, 2 each for companion, tvOS and the watch-only container. Signing order is deepest first, one `rcodesign sign` call per bundle (`build.py`, `signing_order` in the manifest). `scripts/nested-store/build.py --self-test` and `register.py --self-test` are runner cells.

Limit: `rcodesign` 0.29.0 writes a SHA-1 primary CodeDirectory for watchOS executables, which `adhoc.py` refuses, so the seal check of the watch-only (watchOS-only) IPAs did not run on Linux (fixed in 8.INIX-268: Apple writes the same pair, `adhoc.py` accepts it); Apple's `codesign --verify --deep --strict` accepts them.

## 5. 8.INIX-179: the pair on paired simulators

`scripts/install/sim_pair.py` (macOS runner): iPhone 17 Pro (iOS 26.0) paired with Apple Watch Series 11 46mm (watchOS 26.0), both booted. Simulators, not devices. Results: `docs/research/inix-179-pair-results.json`. The simulator builds are the 7.INIX-036 simulator bundles with matching IDs (`dev.inix.throwaway`, `dev.inix.throwaway.watchkitapp`), minimum OS lowered to 26.0 where it was higher, as in 8.INIX-041.

| Case | Result |
|---|---|
| companion (`WKCompanionAppBundleIdentifier` = the iPhone ID) and independent (`WKRunsIndependentlyOfCompanionApp` true) | `simctl install` of the iPhone app with the embedded watch app: ok for both. After 45 s the watch simulator does not list the watch app; installing it on the watch simulator directly works for both. So the two keys change nothing on install. |
| companion ID wrong (`dev.inix.throwaway.other`) | the iPhone install is refused: `Invalid value of WKCompanionAppBundleIdentifier key in WatchKit 2.0 app's Info.plist: dev.inix.throwaway.other (expected dev.inix.throwaway)` |
| `WKWatchOnly` watch app inside a normal iPhone app | refused: `Watch-only apps cannot be contained in companion apps installed on the companion` |
| Apple's `codesign --verify --deep --strict` on the iPhone and watch app of each | valid on disk |

Signing and provisioning of the pair (the row text): watch app signed first with its own profile (`dev.inix.throwaway.watchkitapp`, application identifier `EXAMPLE001.dev.inix.throwaway.watchkitapp`), then the iPhone app; `altool` accepts the pair (section 1). The simulator runs used the same bundles signed ad hoc, as Xcode does for a simulator build, because a simulator has no use for a distribution profile.

**Gap, launch.** Launching either app on its simulator fails (`simctl launch`: `The request was denied by service delegate`; `simctl spawn`: `Process spawn via launchd failed ... Codesigning issue`, code 162), for every signature tried: the real identity, ad hoc, ad hoc with `get-task-allow`. The 8.INIX-041 simulator IPA launched in the same run on the same iPhone simulator (control, pid returned), and the very same bundle signed again with Apple's `codesign --force --deep --sign -` on the VM launches (pid returned). So the binaries are fine and the Linux signature of these two apps is refused at spawn although Apple's `codesign` calls it valid; the cause is not found (row INIX-424). Install is shown, launch and WatchConnectivity traffic are not (8.INIX-178).

## 6. Gaps

1. A standalone watchOS-only IPA cannot be validated with altool 26.0 (no watchOS platform; the legacy placeholder form validates). Whether App Store Connect accepts the standalone form needs Transporter or the upload API, which are uploads and out of scope here (INIX-424).
2. Launch of the Linux-signed pair on the simulators (section 5; INIX-424).
3. The macOS bundles were validated, not installed or run; the macOS App Store `.pkg` is the same shape as 8.INIX-274 with the nested bundles added.
4. No timestamp on the watch-only comparison builds: they use Apple's public timestamp service like 8.INIX-273.

## 7. Reproduce

`python3 -I scripts/nested-store/build.py build --work INIX182_WORK --out OUT --rcodesign BIN --llvm-lipo BIN` (reads the profiles from `~/.secrets`), `python3 -I scripts/nested-store/verify.py --rcodesign BIN --work W --out R.json IPA...`, then upload the files as assets named `NAME--ALTOOL_TYPE.ext` to a draft release `inix-286-oracle` and dispatch `codesign-verify-inix-286.yml` (or `pair-inix-179` for assets named `pair-*.ipa`). The workflow needs `DYNACOM_APPLE_ASC_*` secrets, used by altool only. Delete the draft release afterwards.
