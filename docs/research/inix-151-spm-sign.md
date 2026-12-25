# INIX-151: sign iOS app bundles from a package or project build

Task: 3.INIX-151. Date 2026-10-18. x86-64 Linux, no Apple host, nothing ran on a device. Inputs: the patched Swift Build of 3.INIX-150 (patches 0001 to 0007), the Darwin Swift SDK bundle with the Xcode 27.0 SDKs, rcodesign 0.29.0, the 3.INIX-014 project reader.

## 1. Verdict

**Partial pass.** An iOS `.app` is now signed from an Xcode project build with no hand-written PIF. A SwiftPM package build still cannot produce one.

## 2. Why a package never signs an iOS app

SwiftPM's Swift Build backend sets `CODE_SIGN_IDENTITY = ""` on every package target and returns the ad hoc identity only for macOS debug builds. A package also has no application product: an executable target links a bare Mach-O, not an `.app` wrapper, so no `CodeSign` task over a bundle exists whatever the identity is. Both are SwiftPM behaviour; changing them means a SwiftPM patch plus an app product type that the manifest format does not have. Not done here (3.INIX-219).

## 3. The route that works: Xcode project to PIF

`scripts/xcodeproj-ingest/to_pif.py` reads one application target with `ingest.py` (xcconfig chains, `[sdk=]` and configuration conditions, as resolved for 3.INIX-082) and writes a JSON-PIF workspace plus build parameters, the same shapes `standins/app_pif.py` writes by hand. It keeps the resolved settings, the Swift sources and the resources the stand-ins compile (asset catalogue, string catalogue, xib). It then forces `SDKROOT`, the ad hoc identity (`--identity`, default `-`) and manual signing. It prints the replaced `CODE_SIGN_IDENTITY`: the fixture's xcconfig asks for `iPhone Developer` on device, which needs a certificate and provisioning profile that do not exist here (8.INIX-220).

It refuses with a reason, never drops: target or package dependencies, frameworks phases with files, script and copy phases, build rules, other source or resource types, unresolved settings.

Fixture: `examples/xcodeproj-ios-app/` (an `.xcodeproj` with a per-target xcconfig; the resources are the ones of `examples/swiftpm-resources`).

## 4. Results

| Check | Result |
|---|---|
| `python3 -I scripts/xcodeproj-ingest/to_pif.py --self-test` | pass: device and simulator PIF settings, file types, phase split, identity replacement, refusals (missing target, script phase) |
| `scripts/xcodeproj-ingest/e2e_pif.sh`, device cell (`arm64-apple-ios`) | `swbuild build` rc 0; `CopySwiftLibs` succeeds (`e2e_stdlib_assert.py`); `CodeSign` ran through the `DEVELOPER_DIR` stand-in and the `.app` passes `e2e_sign_assert.py` (`scripts/signing/adhoc.py` plus its tamper negatives) |
| same, simulator cell (`arm64-apple-ios-simulator`) | same |

Limits: ad hoc only; one application target; nothing ran on a device or simulator. The Release configuration and `[arch=]` per-architecture settings are resolved by the reader but only Debug is built.

## 5. Remaining

- SwiftPM: a package build yields no `.app` and no iOS signing (3.INIX-219).
- Real identities and provisioning profiles for the project route (8.INIX-220).
- Embedded frameworks, extensions and package dependencies of the project are refused by `to_pif.py`; 3.INIX-190 covers embedding in a hand-written PIF.
