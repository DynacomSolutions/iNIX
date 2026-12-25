# INIX-041: iOS/iPadOS and tvOS installation artefacts

Row 8.INIX-041. Date 2026-10-18. x86-64 Linux generates the packages; the macOS VM (`mac-vm-apple`, macOS 26.0, Xcode 26.0) installs the simulator ones. Verdict: **partial**. Eight IPAs are built and validated on Linux, 96 broken variants are each rejected for the expected reason, and the two simulator IPAs install, launch and uninstall on an iOS 26.0 and a tvOS 26.0 simulator. No device-signed IPA was installed on a real device (8.INIX-263), and Apple's own acceptance of the device-signed ones is open (8.INIX-264).

Files: `scripts/install/artefacts.py` (builder, validator, offline self-test, cell `install-artefacts-selftest`), `scripts/install/sim_install.py` (macOS side), `.github/workflows/install-sim.yml` (manual), `scripts/install/make_evidence_041.py`, results `docs/research/inix-041-results.json`, VM results `docs/research/artifacts/inix-041-sim-results.json`, evidence `docs/research/evidence/inix-041-evidence.json`, IPAs in `examples/install-artefacts/`.

## 1. What is built

Inputs: the iOS lab with six extensions (`IOSExt`, 6.INIX-030) and the tvOS lab with a Top Shelf extension (`TVLab`, 6.INIX-031), both device builds at minimum OS 27.0; a simulator app for each platform, both built on Linux (the 6.INIX-029 iOS app as patched for 10.INIX-053, and the 6.INIX-031 tvOS lab simulator build). The VM has 26.0 runtimes only, so `lower_min_os` sets `MinimumOSVersion` and the Mach-O `minos` of the simulator apps to 26.0 without recompiling. Signing uses `rcodesign` 0.29.0 and a `fake_apple.py` throwaway root, never a real Apple identity.

| Variant | Certificate | Profile | Use |
|---|---|---|---|
| `development` | Apple Development | development, device list, `get-task-allow` | install on a registered device and debug |
| `ad-hoc` | Apple Distribution | distribution with a device list, no `get-task-allow` | Xcode's `ad-hoc` export method |
| `adhoc-signature` | none | none | rcodesign ad hoc signature, no profile |
| `simulator` | none | none | simulator app, ad hoc |

`development` and `ad-hoc` exist for iOS and tvOS, `adhoc-signature` as well; `simulator` for iOS and tvOS. The profile is embedded in the app and in every extension before signing, so it is sealed in each `CodeResources`; each bundle is signed with `application-identifier` `TESTTEAM01.<its bundle id>`, `com.apple.developer.team-identifier` and, for development, `get-task-allow`. The IPA is written by the existing `assemble.make_ipa` (`Payload/` first, Unix entries, modes recorded, deflate, symlinks kept). SwiftSupport is exercised by a synthetic app in the self-test, because neither lab embeds a libswift dylib.

## 2. What is checked

Nothing here is a new checker; `artefacts.py` unpacks the IPA and calls the existing ones.

- `scripts/bundle/check.py` `check_ipa`: member names, top-level entries, one `Payload/<X>.app`, SwiftSupport shape and parity, Info.plist keys and platform values, Mach-O platform and minimum OS, extension placement.
- Zip attributes (added here, `zip_checks`): `Payload/` is the first entry, no duplicate names, every entry made on Unix with a mode, the main executable marked executable.
- `scripts/signing/adhoc.py` `verify`: CodeDirectory page hashes, Info and Resources slots, sealed resources, nested seals, with `want_adhoc` set per variant.
- `scripts/signing/suite.py` (8.INIX-040): exact CodeDirectory flags per target, and for identities the CMS signature with `openssl cms` against the throwaway root plus `rcodesign verify`.
- `scripts/signing/signlib.py`: for every app and extension, the embedded profile is CMS-verified against the root, its platform equals the target, the signing certificate (taken from the CMS blob) is in its `DeveloperCertificates`, the team, expiry, App ID wildcard against the bundle id and the device (`UDID` in `ProvisionedDevices`) hold, and the signed entitlements are covered by the profile. Development needs `get-task-allow`; ad hoc distribution needs a device list and no `get-task-allow`. The signed `application-identifier` must equal `TEAM.<bundle id>`.

## 3. Negative cases (96, all rejected, reason matched)

| Class | Cases (per platform and variant) |
|---|---|
| Archive | no `Payload/`, `..` in a member name, main executable not executable, SwiftSupport dylib not embedded |
| Platform | iOS IPA checked as tvOS and the reverse, profile for the other platform |
| Info.plist | no `MinimumOSVersion`, macOS `LSMinimumSystemVersion`, wrong `CFBundleSupportedPlatforms`, no `CFBundleExecutable`, wrong `UIDeviceFamily` |
| Profile and bundle id | App ID mismatch, expired, device not listed, signing certificate not listed, profile missing, distribution profile in a development app |
| Signature | extension without `_CodeSignature`, extension executable changed after signing |

The profile classes apply to the two profiled variants; per platform that is 19 cases for `development`, 18 for `ad-hoc` and 11 for `adhoc-signature` (archive, platform, Info.plist and signature classes only). Each result is in `docs/research/inix-041-results.json` with the rejection text.

## 4. Simulator install and launch

Workflow `install-sim.yml` is manual (`workflow_dispatch`) and prints results between `=====INIX-041-RESULTS-BEGIN=====` and `END` markers, because artifacts do not register on that runner. GitHub only dispatches a workflow file that exists on main, so the run used a temporary carrier branch that replaced an existing manual workflow file with this job; the branch was deleted afterwards (remote `git ls-remote --heads` shows no `tmp-` branch and the API returns 404 for it). Run [39091364003](https://github.com/DynacomSolutions/iNIX/actions/runs/39091364003): success.

| Case | `codesign --verify --deep --strict` | `simctl install` | Launch |
|---|---|---|---|
| iOS simulator IPA, iPhone 17, iOS 26.0 | valid on disk, satisfies its Designated Requirement | ok | pid 1752, alive after 3 s, uninstalled |
| tvOS simulator IPA, Apple TV 4K, tvOS 26.0 | valid on disk, satisfies its Designated Requirement | ok | pid 2259, not running 3 s later, uninstalled |
| iOS development IPA | `CSSMERR_TP_NOT_TRUSTED` (signature parsed, throwaway chain untrusted) | refused: "Requires a Newer Version of iOS ... iOS 27.0" | none |
| tvOS development IPA | `CSSMERR_TP_NOT_TRUSTED` | refused: "Requires a Newer Version of tvOS ... tvOS 27.0" | none |

The tvOS lab exited within 3 seconds of launch (it was built against the 27.0 SDK and runs on a 26.0 runtime, and nothing here asserts liveness), so "launch" for tvOS means `simctl launch` returned a process id. So Apple's `codesign` accepts the rcodesign ad hoc signature of both simulator apps and installd accepts and launches them. The two device IPAs were refused because they need OS 27.0 and the VM has 26.0, not because of their signature or platform; that refusal is real but does not test the signing policy. The device-signed apps were not repackaged for 26.0, so whether a simulator refuses a device-signed app for its platform remains untested (8.INIX-264).

## 5. Device installation: classified limitations

No physical device was available to this host or the VM, so no development or ad hoc IPA was installed on hardware. The causes are different and are recorded apart (row 8.INIX-263):

| Class | Observation |
|---|---|
| Cable | `lsusb` shows no Apple device; `usbmuxd` is installed but inactive and `/var/run/usbmuxd` does not exist; `idevice_id -l` fails with `ERROR: Unable to retrieve device list!` (exit 255) |
| Device service | lockdownd pairing, Developer Mode, the installation proxy and amfid profile evaluation were not reachable, because there is no device |
| Network | Wi-Fi pairing and over-the-air installation (`itms-services`, a manifest and trusted HTTPS) need a device and hosting: 8.INIX-265 |
| Account | a real Apple Development certificate and device registration are outside this row (dropped 8.INIX-143); a real device accepts only profiles that Apple signed |

## 6. Gaps

| Id | Owner | What |
|---|---|---|
| device-install | 8.INIX-263 | installd, amfid and launch of the development and ad hoc IPAs on a physical iPhone, iPad and Apple TV |
| apple-tooling-acceptance | 8.INIX-264 | Apple tooling on the device-signed IPAs beyond `codesign --verify` (it reports an untrusted chain); a device-signed app on a simulator at a matching OS; App Store Connect validation |
| ota-distribution | 8.INIX-265 | manifest.plist and `itms-services` ad hoc installation |

Also open: iOS 27 and tvOS 27 runtimes (the VM has 26.0; 10.INIX-258); the embedded profile is sealed and checked for the identity-signed bundles here, which covers the check part of 8.INIX-255 for iOS and tvOS but that row stays as filed. The signing certificate is read from the CMS signature of each executable and matched to the profile; the chain is a throwaway, so trust to Apple's real roots is not shown (8.INIX-143).

## 7. Reproduce

```
python3 -I scripts/install/artefacts.py --self-test
python3 -I scripts/install/artefacts.py run --rcodesign $RCODESIGN --labs $LABS --sim-ios $SIM_IOS_APP --sim-tvos $SIM_TVOS_APP --work $WORK --out $OUT
```
`$LABS` holds `ios/<X>.app` and `tvos/<X>.app` as for `scripts/signing/suite.py run`. On a macOS host: `python3 scripts/install/sim_install.py --case NAME:ios|tvos:IPA:install|refuse`.
