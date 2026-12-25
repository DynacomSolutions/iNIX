# INIX-027: system capabilities and service integrations

Task: 5.INIX-027 in `TASKS.md`. Date: 2026-10-17/18. Everything ran on x86-64 Linux; nothing ran on a device or simulator, nothing is signed or provisioned, and no Apple service or account was contacted. Evidence: `docs/research/evidence/inix-027-evidence.json` (`evidence-v1`, written by `scripts/system-caps/run.py` from a clean committed HEAD, validated against the schema).

Verdict: **partial**. The seven capabilities the row names cross-compile, link and bundle (unsigned, with `.appex` extensions on iOS, iOS simulator and macOS) on all six platform variants against the Xcode 27.0 SDKs, and every static requirement the checker knows is met. Entitlement provisioning, every service round trip and all runtime behaviour need an Apple account or device and are recorded as not run.

## 1. What was built

`examples/system-caps/` (Swift 6 language mode, one module `SysCaps`, one executable per platform):

| Capability | Inventory row | Probe | Needs beyond Linux |
|---|---|---|---|
| Notifications and APNs | `usernotifications` | `Notifications.swift` (UserNotifications), `Push.swift` (`registerForRemoteNotifications` per platform), notification service `.appex` | APNs key, device token, a real push |
| Background work | `backgroundtasks` | `Background.swift` (BGAppRefresh and BGProcessing requests); iOS, tvOS, visionOS only | a device (the system schedules) |
| Deep and universal links | `universal-links` | `Links.swift` (custom scheme `inixcaps` and `https://caps.inix.example`, `NSUserActivity`) | AASA file hosted over HTTPS, a device |
| App Intents | `appintents` | `Intents.swift` (`AppIntent`, `AppShortcutsProvider`) | `Metadata.appintents` (Apple tool), Shortcuts or Siri |
| StoreKit | `storekit` | `Store.swift` (StoreKit 2 products, purchase, current entitlements) | StoreKit test session or sandbox account |
| CloudKit | `cloudkit` | `Cloud.swift` (private database save, account status) | iCloud account, provisioned container |
| App groups | `app-groups` | `Groups.swift` (container URL, shared `UserDefaults`), widget `.appex` | group in the provisioning profile |

`Location.swift` (CoreLocation) is not one of the seven. It exists so the usage-string and privacy checks have a protected API to act on; the location inventory row belongs to 5.INIX-026 and no coverage is claimed for it.

Extensions: `NotificationService` (`UNNotificationServiceExtension`, point `com.apple.usernotifications.service`) and `Widget` (WidgetKit bundle with a SwiftUI body, point `com.apple.widgetkit-extension`), each linked as an executable with `-fapplication-extension` and entry `_NSExtensionMain`, then embedded in `PlugIns/` by the 022 assembler. Built on iOS, iOS simulator and macOS. tvOS, watchOS and visionOS carry the app only.

Fixtures (`examples/system-caps/`): `config/info.json` (usage string, URL scheme, background modes and task identifiers, extension dictionaries), `config/ios.entitlements`, `config/macos.entitlements`, `config/extension*.entitlements`, `config/PrivacyInfo.xcprivacy` (UserDefaults, reason `1C8F.1`), `fixtures/apple-app-site-association`, `fixtures/Products.storekit`, `fixtures/accounts.md` (what each capability needs from an account; no credentials, no mocks standing in for a service). `coverage.json` is the manifest (section 4).

## 2. Checker

`scripts/system-caps/caps.py BUNDLE.app --entitlements FILE [--ext-entitlements NAME=FILE] [--aasa FILE] [--storekit FILE]` runs the 022 bundle checks and then these. Capabilities are read from the executable: linked frameworks (`LC_LOAD_DYLIB`) and string literals (`registerForRemoteNotifications`, `group.*`, `iCloud.*`, the associated host, the URL scheme, task identifiers). The author cannot declare a capability away. String-level detection is shallow: a literal in dead code counts, a computed identifier is missed.

| Rule | Source |
|---|---|
| Every entitlement key is in the capability map or is a macOS `com.apple.security.*` sandbox switch | `ENTITLEMENT_MAP`, compared with `scripts/signing/signlib.py` (INIX-039) in `selftest.py`: 10 shared keys agree |
| A linked framework must be available on the platform | inventory row cell (`unavailable`), `docs/research/inix-003-api-inventory.csv` |
| Remote registration needs `aps-environment` (`com.apple.developer.aps-environment` on macOS), value `development` or `production` | entitlement docs, listed in the signing map |
| BackgroundTasks needs `UIBackgroundModes` with `fetch` and `processing`, a non-empty `BGTaskSchedulerPermittedIdentifiers`, each identifier a literal in the executable | Apple background tasks documentation, not re-read in this run |
| CloudKit needs `icloud-services` containing `CloudKit` and every container literal in `icloud-container-identifiers` | entitlement docs |
| Every `group.*` literal is in `application-groups`; extension groups are a subset of the host's | entitlement docs |
| CoreLocation needs a non-blank `NSLocationWhenInUseUsageDescription` | 020 `USAGE_APIS` (`l10n.py usage` also scans the sources) |
| A scheme or associated domain needs the other half: an `applinks:` entitlement whose host the code uses, a declared scheme the code uses; the AASA `appIDs` end in the bundle identifier | AASA format, Apple associated-domains documentation |
| App group use needs a valid privacy manifest declaring the UserDefaults required-reason category | 020 `validate_privacy` |
| An `.appex` sits in `PlugIns/`, has a known extension point built for this platform, links the matching framework, extends the host's bundle id, and a service extension names a principal class | 022 layout rules plus `EXT_POINTS` |

## 3. Results

| Platform | Compile | Link | Bundle (022 assembler) | Capability checks | Extensions embedded |
|---|---|---|---|---|---|
| iOS (`iphoneos`, `arm64-apple-ios17.0`) | pass | pass | pass (102 checks) | pass | NotificationService, Widget |
| iOS simulator | pass | pass | pass (102) | pass | NotificationService, Widget |
| macOS (`arm64-apple-macos14.0`) | pass | pass | pass (104) | pass | NotificationService, Widget |
| tvOS | pass | pass | pass (48) | pass | none |
| watchOS (`arm64_32`, independent app) | pass | pass | pass (43) | pass | none |
| visionOS | pass | pass | pass (48) | pass | none |

- Offline self-test (`scripts/system-caps/selftest.py`, in `ci.yml`, no SDK needed): six synthetic bundles pass, 49 mutants of them and of the manifest are each rejected with the named reason.
- Negatives in the evidence record (17, all `pass`, each run on the real bundles or sources): missing usage string, entitlement not in the capability map, push without `aps-environment`, app group not entitled, app group without a UserDefaults privacy entry, extension moved into `Frameworks`, missing background task identifiers (iOS), extension group not in the host (iOS and macOS), and `BackgroundTasks` rejected by the compiler on macOS and watchOS (`is unavailable in`).
- Coverage rows in the evidence record: 107 (compile, link, package `pass`; runtime `not_run`; `appintents` package `unverified`). `backgroundtasks` has no macOS or watchOS cell (unavailable).


## 4. Coverage manifest

`examples/system-caps/coverage.json` (`syscaps-coverage-v1`, checked by `selftest.py`; the existing `coverage-v1` schema and validator are tied to the shared-core package, so this manifest has its own shape). Per capability and platform the status is `cross-compiled` or `unavailable` (the inventory says so). No `host-tested` exists: no capability runs on Linux. Every entry lists `needs_apple`: `entitlement provisioning`, `runtime`, `service`. `selftest.py` rejects a missing inventory row, a missing symbol, a status that disagrees with the inventory and an entry that drops `runtime`.

In the evidence record `compile` and `link` are `pass` for every available cell, `package` is `pass` (unsigned bundle checks), `runtime` is `not_run`, and `appintents` `package` is `unverified` because `Metadata.appintents` is made by an Apple build tool.

## 5. Findings

1. **tvOS has no notification text.** `UNMutableNotificationContent.title` and `.body` are `unavailable in tvOS` in the 27.0 SDK; the probe sets only `badge` there. The compiler said so on the first build.
2. **`Product.purchase(options:)` is unavailable on visionOS.** The probe uses `purchase(confirmIn:)` with a `UIScene` there. Also found by the first build, not from documentation.
3. **BackgroundTasks is unavailable on macOS and watchOS** in the SDK, matching the inventory. The negative compiles one source on both and is rejected by the compiler, not by a script.
4. **App Intents compiles everywhere, including watchOS and macOS, without any metadata.** Compile success says nothing about discovery.
5. **The INIX-039 map lacked the macOS push key.** Fixed by row INIX-138: `com.apple.developer.aps-environment` is now in `scripts/signing/signlib.py` (values `development`, `production`).
6. **Extension linking.** Extensions link with `-fapplication-extension` and `-e _NSExtensionMain` through `ld64.lld`; the 022 checker accepts the result, including the `NSExtension` dictionary and run-path rules. Whether the OS would load them is unverified.


## 6. Gaps

- No capability was run. Push delivery, background scheduling, link handling, intent discovery, purchases, CloudKit and shared containers are unverified (inventory `runtime` cells are `not_run`).
- Entitlements are only checked against the capability map. Whether Apple grants them is a provisioning question (8.INIX-039, 8.INIX-132, 8.INIX-040).
- App Intents metadata (`Metadata.appintents`, from `appintentsmetadataprocessor`) is not produced; without it Shortcuts and Siri cannot discover the intents. Row INIX-139. Update 2026-10-22 (5.INIX-252): the stand-in's `Metadata.appintents` is in the app and the Widget extension, and Apple's tools on the macOS VM discover it; the `appintents` package cell is pass for iOS, macOS, watchOS and visionOS in the regenerated evidence (tvOS stays unverified).
- Extensions are built for iOS, iOS simulator and macOS only. Widgets and service extensions on watchOS, visionOS and tvOS, and Siri, intents and other extension points, are not built. The allowed-platform table in `caps.py` mirrors what was built, not what Apple allows.
- `UIBackgroundModes` acceptance on tvOS and visionOS, and `UIDeviceFamily` effects on iPadOS, are unverified; iPadOS is not listed separately (same binary as iOS).
- Only device slices for tvOS, watchOS (`arm64_32`) and visionOS were built; simulators exist for iOS only.
- Detection is string and load-command level; a capability reached only through `dlopen` or a computed string is invisible.
- The AASA file is checked for shape and bundle id only; it is not served and the team id is a placeholder.
- Keychain, HealthKit, HomeKit, Sign in with Apple, camera and photos are other rows (5.INIX-024, 5.INIX-026, 7.INIX-035); only the entitlement keys appear in the map.
