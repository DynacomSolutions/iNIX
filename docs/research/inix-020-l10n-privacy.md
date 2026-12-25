# INIX-020: localisation and privacy resources

Task: 4.INIX-020. Date 2026-10-17. Everything ran on x86-64 Linux (kernel 7.1.5); no Apple host. Evidence: `docs/research/evidence/inix-020-evidence.json` (`evidence-v1`, valid against `schemas/evidence-v1.schema.json`). Fixtures: `examples/l10n-privacy/`. Tool: `scripts/l10n/` (`l10n.py`, `assert_bundle.py`, `build_bundle.py`, `selftest.py`; Python stdlib only). Asset catalogues (4.INIX-018) and storyboards (4.INIX-019) are out of scope. Nothing was run on a device, so runtime is `unverified`.

## 1. Why a tool is needed

3.INIX-013 showed that SwiftPM's native backend copies `.strings`, `.xcstrings` and `.stringsdict` raw, and that Swift Build calls `xcstringstool` (an Apple-only arm64 binary, absent on Linux). So no compilation, plist conversion or validation happens on Linux today. `l10n.py` does these steps; 3.INIX-078 can wrap it as the `xcstringstool` shim.

## 2. Formats and behaviour implemented

Items marked **GUESS** are not confirmed by Apple documentation or open-source code and need a real Xcode output to confirm. **Update (4.INIX-086): most items were checked against Xcode-built public apps; the outcomes, and the changed shapes (plural variable `value`, device `other` moved to `.strings`, no `key = key` for plain entries, CF escape rules, `xml16` for macOS), are in `inix-086-xcstrings-compare.md`. The text below is the original 4.INIX-020 state.**

- `.strings`: old-style property list text, `"key" = "value";`, `/* */` and `//` comments, escapes `\n \t \r \" \\ \Uxxxx` and octal (CFPropertyList rules). Input may be UTF-8, UTF-16 (BOM) or binary. Duplicate keys are an error (**GUESS**: `copystrings` may only warn). An unknown escape is an error (**GUESS**: CFPropertyList keeps the character).
- `STRINGS_FILE_OUTPUT_ENCODING`: Xcode's default is `binary`; the tool writes `bplist00` (via `plistlib`), or UTF-8, or UTF-16 with BOM on request. iOS bundles hold binary `.strings`, and the same setting is applied to InfoPlist.strings.
- `.stringsdict`: root dictionary; each entry has `NSStringLocalizedFormatKey` whose `%#@var@` variables name sub-dictionaries with `NSStringFormatSpecTypeKey = NSStringPluralRuleType`, a numeric `NSStringFormatValueTypeKey` and plural keys from `zero one two few many other` (`other` required). Entry-level `NSStringVariableWidthRuleType` (documented in `NSBundle.h` of the SDK) and `NSStringDeviceSpecificRuleType` (**GUESS** for its exact shape) need an `other` key. CLDR categories are checked per locale as warnings: en one/other, fr one/many/other, ar all six, ja other. Converting a stringsdict to binary when the output encoding is binary is a **GUESS**.
- `.xcstrings` (JSON, version 1.0/1.1): each localisation with a `stringUnit` becomes a `.strings` line in `<lang>.lproj/<Table>.strings`; `variations.plural` becomes a stringsdict entry; `variations.device` (keys iphone, ipad, ipod, mac, appletv, applewatch, applevision, other) becomes a device rule entry. Guessed details: plural variable named `arg1`, value type taken from the first numeric specifier (default `d`), entries without localisations emit `key = key` in the source language, `new` empty non-source units are dropped, device entry shape. Not implemented and rejected explicitly: `substitutions`, nested device-within-plural variations.
- `PrivacyInfo.xcprivacy`: validated keys `NSPrivacyTracking`, `NSPrivacyTrackingDomains`, `NSPrivacyCollectedDataTypes`, `NSPrivacyAccessedAPITypes`; the five required-reason categories with their reason codes (FileTimestamp, SystemBootTime, DiskSpace, ActiveKeyboards, UserDefaults) from Apple's "Describing use of required reason API"; collected data type and purpose names from "Describing data use in privacy manifests". Aggregation follows what Xcode's Generate Privacy Report shows: tracking is the OR of all files, domains and reason codes and purposes are unioned, a data type is linked or tracking if any file says so. Xcode does not ship a merged file; each manifest stays at its bundle or framework root and the tool writes the merge as a separate report. The code lists are from memory of Apple's pages and unchecked against a current copy (**GUESS** for completeness).
- Usage descriptions: a regex scan of Swift/Objective-C sources maps eight common APIs (camera, location, Bluetooth, motion, photos, contacts, Face ID, microphone) to `NS*UsageDescription` keys; a blank value counts as missing. This is a subset, not Apple's full list, and a source scan, not Xcode's binary analysis.

## 3. Bundle

`build_bundle.py` builds `scripts/ios-xtool/app` with xtool 1.22.2 and Swift 6.4.1 against the installed Xcode 27.0 SDK (read-only; `xtool sdk install` not run), adds `Permissions.swift` (AVCaptureDevice, CLLocationManager), then writes into `Hello.app`: `{en,fr,ar,ja}.lproj/` with `Localizable.strings`, `Localizable.stringsdict`, `InfoPlist.strings` (hand-written, converted) and `Catalog.strings`, `Catalog.stringsdict` (compiled from the catalogue under table `Catalog`, because the same table name would collide with the hand-written files), `PrivacyInfo.xcprivacy` at the root, `Dep.bundle/PrivacyInfo.xcprivacy`, and in `Info.plist` `CFBundleDevelopmentRegion`, `CFBundleLocalizations` and the usage keys. The aggregate is written outside the bundle. Info.plist and Mach-O edits are not Xcode-identical: xtool writes the Info.plist, the tool only adds keys.

Finding: with the installed Swift SDK, any clang module import (`import AVFoundation`, even Foundation-level C modules for new code) fails: `stdbool.h` not found and `_c_standard_library_obsolete requires feature found_incompatible_headers__check_search_paths`. The installed toolchain has no `clang/*/include` directory. The harness works around it with `-Xcc -isystem <Swift 6.4.1 host clang 21 include>` through `unsafeFlags` in the scratch copy (a different clang version than Apple's 17). Whether this affects 2.INIX-007's baseline app is not examined here; it should be fixed in the SDK build (follow-up 3.INIX-078 area).

## 4. Results

| Resource | Result |
|---|---|
| `.strings` (en, fr, ar, ja) | parsed, converted to binary, round-trip checked in all three encodings; syntax error rejected |
| `.stringsdict` | all four locales valid, no CLDR warnings (Arabic has six forms); bad plural key, missing `other`, bad value type and undefined variable rejected; compiled catalogue output validated too |
| `.xcstrings` | plural and device variations compiled for four locales; invalid plural key, missing `other`, invalid device key and unsupported version rejected |
| RTL | `ar.lproj` present and holds right-to-left script; no layout-direction behaviour tested (needs runtime) |
| Usage descriptions | InfoPlist.strings per locale, keys in Info.plist, used-API check passes; missing key rejected in both the tool and the bundle assertion |
| `PrivacyInfo.xcprivacy` | app and dependency validated and aggregated (tracking true, one domain, linked+tracking location with merged purposes, UserDefaults reasons merged); bad reason code, malformed plist, unknown keys rejected |
| Bundle | lproj layout, CFBundleLocalizations equals lproj set, development region, binary encoding, root manifest, report equals recomputed aggregate; 6 bundle mutants (missing lproj, missing root manifest, wrong region, text strings, missing usage key, dropped Arabic `few`) rejected |

`python3 -I scripts/l10n/selftest.py` runs 17 tests; the harness ran 12 negative commands, all non-zero for the stated reason.

## 5. Not verifiable without real Xcode output

- Byte-for-byte equality with `xcstringstool compile` and `copystrings` output, including every GUESS in section 2. Done for catalogue compilation in 4.INIX-086 (`inix-086-xcstrings-compare.md`); `copystrings` for hand-written `.strings` is still open.
- Whether iOS resolves the plural, device-variation and Arabic strings from this bundle (runtime).
- App Store Connect privacy-manifest validation, and whether the reason-code and data-type lists are current.
- Asset-catalogue and storyboard compilation (4.INIX-018, 4.INIX-019) and the Swift Build integration (3.INIX-078).

INIX-197: the installed Swift SDK now ships clang resource headers, so `build_bundle.py` no longer borrows the Swift 6.4.1 host headers (they redefined `_Builtin_intrinsics`). The SDK has no `libclang_rt.ios.a`, so the harness links the INIX-090 build through the required `--compiler-rt-ios` argument (runner env `INIX_COMPILER_RT_IOS`), which supplies `__isPlatformVersionAtLeast`.
