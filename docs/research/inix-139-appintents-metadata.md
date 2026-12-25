# INIX-139: App Intents metadata (Metadata.appintents) on Linux

Result for row 5.INIX-139. Date 2026-10-18.

## Finding

Xcode runs `appintentsmetadataprocessor` after the link and writes `Metadata.appintents/{extract.actionsdata,version.json}` (and, for iOS targets with App Shortcuts,
`root.ssu.yaml` and `nlu/` from `appintentsnltrainingprocessor`). Its input is the `.swiftconstvalues` file that `swiftc -emit-const-values -const-gather-protocols-list`
writes, so the step is reproducible on Linux with the Swift 6.4.1 toolchain and the Xcode 27.0 SDKs.

No Apple `appintentsmetadataprocessor` binary exists in the extracted Xcode 27 material (the Cirrus image extract holds SDKs and platform frameworks only), and no Apple Mach-O was run.
A Linux replacement does exist: `tools/appintentsmeta.py` of omarchy-apple-dev (MIT, commit 66a11a3), vendored here with its licence. Its repository ships Xcode 27.0 (27A266a) golden output
for a fixture; this task reuses that oracle.

## What was added

| Path | Purpose |
| --- | --- |
| `scripts/appintents/appintentsmeta.py` | vendored stand-in, unchanged |
| `scripts/appintents/run.py` | compiles `examples/system-caps` SysCaps with const values, generates the folder, places it (`Metadata.appintents` at the root of an iOS-style bundle, `Contents/Resources/` on macOS) |
| `scripts/appintents/check.py` | bundle rules: location, `version.json`, `extract.actionsdata` keys, action and App Shortcut cross references, mangled names present in the Mach-O |
| `scripts/appintents/selftest.py` | offline cell `appintents-selftest` in `scripts/runner/manifest.json` |
| `scripts/appintents/fixtures/min/` | Xcode 27.0 const values, source, Info.plist and golden `extract.actionsdata` and `version.json` |

`scripts/bundle/check.py` and `assemble.py` are untouched (other open PRs change them); `check.py` here is a separate, additive rule set to merge into the bundle checker later.

## Evidence

- Offline: the stand-in run on Xcode's own const values writes `extract.actionsdata` and `version.json` byte-identical to Xcode's output; 8 negatives (missing or wrong version, missing key, renamed action, orphan shortcut, no phrases, empty, no folder) are rejected.
- Probe: `SysCaps` compiled for iphoneos (arm64-apple-ios17.0) and macosx (arm64-apple-macos14.0) against the 27.0 SDKs yields 1 intent (`OpenNoteIntent`, one String parameter) and 1 App Shortcut; the folder is placed in the 027 bundles; `check.py` passes with `--executable` (the mangled names `7SysCaps14OpenNoteIntentV` and the provider name occur in the linked binary); `scripts/bundle/check.py` still passes (56/56 iOS, 59/59 macOS).

## Unverified

- The probe output has no Xcode counterpart: Xcode was not run on `examples/system-caps`. Only the fixture is byte-compared. Fields that depend on the probe (parameter `resolvableInputTypes`, `supportedModes`) follow the stand-in's rules for constructs the fixture lacks.
- `root.ssu.yaml` and `nlu/` are not produced: they need Xcode's SiriSSUKitModel resources, absent from the extract (INIX-203).
- The swiftc const-values flags were taken from swift-build; the protocol list is our own (AppIntent, AppShortcutsProvider, AppEntity, AppEnum, EntityQuery, AppIntentsPackage).
- Entities, queries, enums and extension targets are not in the probe (INIX-204). Discovery by Shortcuts or Siri, and the build-time `--sdk-root` UTType lookup, are not run.
