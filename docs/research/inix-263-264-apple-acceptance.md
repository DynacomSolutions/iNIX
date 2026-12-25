# INIX-263 and INIX-264: Apple tool acceptance of the development and ad hoc IPAs, and the simulator builds

Rows 8.INIX-263 and 8.INIX-264. Date 2026-10-23. Linux x86-64 builds and signs; the `mac-vm-apple` runner (macOS 26.0, Xcode 26.0 build 17A324, altool 26.0.18) judges. Under the owner rule (2026-10-21) the proof is Apple tool acceptance, not device behaviour: **simulators, not devices**. Only the existing "iNIX" record (`dev.inix.throwaway`) and the existing certificates were used. No device was registered, no ID or app record was created, nothing was uploaded, submitted or released. Run: `codesign-verify-inix-263.yml`, run 39903758141 (the first run, 39899863968, printed nothing before its job timeout and is not evidence; `vm_accept.py` now bounds every call). Results: `inix-263-264-results.json`, profile probe: `inix-263-asc-probe.json`.

## 1. Verdict

**Pass for what the team can make; partial for the rest, with the cause recorded.**

- Development and ad hoc profiles cannot be made: the team has 0 registered devices and Apple answers `ENTITY_ERROR.RELATIONSHIP.REQUIRED ... relationship 'devices' is required` for `IOS_APP_DEVELOPMENT`, `IOS_APP_ADHOC`, `TVOS_APP_DEVELOPMENT` and `TVOS_APP_ADHOC` (sent with an empty device list; `asc_profile_probe.py`; the profile set before and after is identical, nothing was created). The only profile types the team holds are App Store ones (iOS, tvOS, Mac).
- So the development and ad hoc IPAs are validated in the two forms that exist: the throwaway chain with device-list profiles (the 8.INIX-041 builds, repackaged for 26.0), and the real Dynacom chain with the matching entitlements and **no** profile (`real-development`: Apple Development certificate, `get-task-allow`; `real-adhoc`: Apple Distribution certificate, no `get-task-allow`). The App Store build with its profile (`real-store`) is the control.

## 2. Simulator builds (8.INIX-263): iPhone, iPad, Apple TV

| IPA | `codesign --verify --deep --strict` | signed entitlements | simulator | `simctl install` | `simctl launch` | removed |
|---|---|---|---|---|---|---|
| IOSLab-iphonesimulator | valid, satisfies its Designated Requirement | none | iPhone 17, iOS 26.0 | ok | pid 3118 | yes |
| IOSLab-iphonesimulator | same | none | iPad Pro (12.9-inch) (3rd generation), iOS 26.0 | ok | pid 3891 | yes |
| TVLab-appletvsimulator | valid, satisfies its Designated Requirement | none | Apple TV 4K (3rd generation), tvOS 26.0 | ok | pid 4408 | yes |

The binaries carry no signature entitlements (8.INIX-424). iPhone and iPad run the same universal app.

## 3. Device-signed IPAs (8.INIX-264), at minimum OS 26.0

| IPA | `codesign --verify` | `simctl install` | `simctl launch` | `altool --validate-app` |
|---|---|---|---|---|
| iphoneos-fake-development, fake-adhoc (throwaway chain, device-list profile, six extensions) | `CSSMERR_TP_NOT_TRUSTED` | refused on iPhone and iPad: `Share.appex ... does not have a CFBundleDisplayName` (the lab extension, not the signature) | none | not run (fake chain) |
| appletvos-fake-development, fake-adhoc | `CSSMERR_TP_NOT_TRUSTED` | ok | not launched (see section 5) | not run |
| iphoneos-real-development (Apple Development, `get-task-allow`, no profile) | valid, Designated Requirement satisfied; authorities Apple Development, WWDR, Apple Root CA | ok (iPhone, iPad) | `denied by service delegate (SBMainWorkspace)` | **refused**: `Missing Provisioning Profile - Apps must contain a provisioning profile in a file named embedded.mobileprovision.` |
| iphoneos-real-adhoc (Apple Distribution, no profile) | valid | ok | same denial | refused, same text |
| iphoneos-real-store (Apple Distribution + App Store profile) | valid | ok | same denial | **VERIFY SUCCEEDED with no errors** |
| appletvos-real-development, real-adhoc | valid | ok | not launched | refused, same text |
| appletvos-real-store | valid | ok | not launched | **VERIFY SUCCEEDED with no errors** |

What this shows:

1. The 8.INIX-041 refusal "Requires a Newer Version of iOS ... 27.0" was only the OS gate. At a matching OS a simulator **installs** a device-signed app and does not judge the signature: installd checks the Info.plist (here the extension's missing display name, in one case) and the platform, not the chain. A launch is refused or fails, because the executable is built for the device platform.
2. `CSSMERR_TP_NOT_TRUSTED` is only the throwaway chain. With the real chain, Apple's `codesign` accepts a development-signed and a distribution-signed app (valid on disk, Designated Requirement satisfied).
3. App Store Connect validation accepts exactly the build that has a profile Apple signed. Without a profile it refuses with one error, the missing profile, and nothing about the signature, certificate or entitlements. That is the same answer for the development and the ad hoc form, so those would need a device profile (section 1) to be validated.
4. Embedded profiles (`security cms -D`, names only): `iNIX throwaway tvOS App Store (Dynacom cert)` and `Dynacom iNIX Throwaway App Store`, 0 devices, `get-task-allow` false, application identifier `EXAMPLE001.dev.inix.throwaway`, expiry 2027-10-22. The throwaway profiles list 1 device (`get-task-allow` true for development).

## 4. What is built

- `scripts/install/accept_build.py` (self-test, runner cell `accept-build-selftest`): the ten IPAs above from `examples/install-artefacts` and `~/.secrets`, never printing a value.
- `scripts/install/asc_profile_probe.py` (self-test, cell `asc-profile-probe-selftest`): the profile-type probe; deletes any profile Apple does accept (none was).
- `scripts/install/vm_accept.py` and the job `accept` of `codesign-verify-inix-263.yml` (split from `codesign-verify.yml` by 13.INIX-637): signature, entitlements, profile, simulator install and launch, altool validation only. The device-signed IPAs are assets of a draft release (`inix-263-oracle`, deleted after the run); the key is written to `~/private_keys` and removed in an `always()` step.
- Row 8.INIX-434 added: the owner-iPhone step.

## 5. Gaps

1. Development and ad hoc profiles: not creatable without a registered device (accepted by the owner; do not register one). Their App Store Connect validation is therefore unproven; the Apple answer is the missing profile only.
2. Launch of the device-signed tvOS apps on the Apple TV simulator failed (exit 1); the captured tail is a launchd transaction dump and its head was cut at 300 characters, so the exact reason is not recorded. The iOS ones are denied by SpringBoard. A device-platform executable is not expected to run on a simulator.
3. The iOS fake-chain IPAs stopped at the extension's missing `CFBundleDisplayName`, so the signature path of installd for them is not shown (the real-chain apps have no extensions and install).
4. installd, amfid, Developer Mode and launch on hardware, and OTA: not provable on a simulator (8.INIX-434; OTA stays dropped, 8.INIX-265).
