# INIX-086: xcstrings compilation compared with Xcode output

Task: 4.INIX-086. Date 2026-10-17. x86-64 Linux only; no Apple host, no Xcode run. Evidence: `docs/research/evidence/inix-086-evidence.json` (`evidence-v1`, valid against `schemas/evidence-v1.schema.json`). Tool: `scripts/l10n/l10n.py`; comparison: `scripts/l10n/compare_ground_truth.py`; tests: `python3 -I scripts/l10n/selftest.py` (26 tests, 2 of which need `L10N_GROUND_TRUTH` to point at the download directory). Follows 4.INIX-020 (`inix-020-l10n-privacy.md`).

## 1. Result

`l10n.py xcstrings` now reproduces Xcode's compiled output byte for byte for 39 files from 10 public apps built with Xcode 15.4, 26.2 to 26.6 and 27.0 beta (iOS binary plists and macOS UTF-16 XML plists). Added: `substitutions`, nested device-plus-plural variations, and the `xml16` output encoding. One Xcode 16.4 sample differs by a rule that Xcode changed later (section 4).

## 2. Ground truth

Tried in the order given in the task.

- (a) Public repositories that commit an Xcode-built app: none found by code search. Release assets were used instead: for each repository the release asset (`.ipa` or `.app` zip) was unpacked, the catalogue was fetched at the release tag's commit (blob hash checked against the git tree where the tree was read), and `l10n.py` compiled it. The `Info.plist` of each app records the Xcode build that produced it (`DTXcodeBuild`). Third-party content stays in the untrusted download directory under `.data/` and is not committed; the committed fixture (`examples/l10n-privacy/catalog-086/Substitutions.xcstrings`) was written for this task.
- (b) Apple's Xcode 27.0 image extraction: the ten extracted SDK platform directories hold headers, `.tbd` and Swift interfaces only. No `.loctable`, `.strings`, `.stringsdict` or `.xcstrings` file exists in them (checked with `find`), so they give no ground truth. Nothing was written into that directory.
- (c) `swift-corelibs-foundation` `CFOldStylePList.c` (open source) gives the runtime parser rules for hand-written `.strings`. No open-source reader of `.loctable` was examined, because no sample contains one.

| Sample (repository, release) | Platform | Xcode build (`DTXcodeBuild`) | Files compared |
|---|---|---|---|
| xiles/XCStringsEditor 0.9.1 | macOS | 15F31d (15.4) | ko strings, ko and ru stringsdict |
| visualdiffer/visualdiffer 2.2.2-alpha.1 | macOS | 17C529 (26.3) | en stringsdict (substitutions) |
| abilkhan023/swiss-knife 0.3.1 | iOS | 17C52 (26.2) | en, ru strings; ru InfoPlist.strings |
| ResistanceTo/MiniWatts 1.5.1 | iOS | 17F113 (26.6) | zh-Hans strings; widget strings |
| rrroyal/Harbour 4.2.9 | iOS | 17E202 (26.4.1) | en strings |
| EKA2L1/EKA2L1 `continous` | iOS | 17F113 (26.6) | en, zh-Hans strings and stringsdict (device variations) |
| Lakr233/Asspp 4.2.1 | iOS | 17F42 (26.5) | en, zh-Hans strings; en stringsdict |
| analogcode/Swift-Radio-Pro 4.0.0 | iOS | 17F113 (26.6) | en strings and stringsdict |
| Nyasami/Ksign `beta` | iOS | 17F42 (26.5) | 8 locales, strings and stringsdict |
| thegoodcompany-sst/TAVAttendance `pre-release` | iOS | 27A5218g (27.0 beta) | en, zh-Hans strings |
| ParthJadhav/noop 8.2.0 | iOS | 16F6 (16.4) | 7 of 8 locales equal, en differs |

The exact commits and hashes are in the evidence file. Moving tags (`continous`, `beta`, `pre-release`) are only trusted because the bytes matched; a mismatch would have been ambiguous. Licences differ per repository, so only derived facts (hashes, key names, rules) are recorded.

## 3. The GUESS items of INIX-020 section 2

| Item | Outcome | Evidence |
|---|---|---|
| Plural variable named `arg1` | **Changed** to `value` | XCStringsEditor, VisualDiffer, EKA2L1 and others: format key `%#@value@`, variable `value`. With `substitutions`, the substitution names are kept. |
| Value type from the first numeric specifier, default `d` | **Changed**: the first numeric specifier of the catalogue key, then of the forms, then `d`. Which of several specifiers wins is unverified. | Ksign key `%lld Days` with forms without any specifier compiled to `lld`. |
| Device rule shape | **Verified, with a change**: entry-level `NSStringDeviceSpecificRuleType`; the `other` form leaves the rule and becomes the plain `.strings` value of the key; a device form with plural variations is a nested entry (`NSStringLocalizedFormatKey` `%#@value@` plus `value`). A plural `other` has no sample, so it stays in the rule (still a GUESS). | XCStringsEditor (Xcode 15.4), EKA2L1 (26.6): byte equal. |
| Entries without localisations emit `key = key` in the source language | **Changed**: nothing is emitted (no file, no source lproj). The 4.INIX-020 rule is right only for entries with `extractionState` `manual` that have other languages but no source unit (Xcode 26.5 and 27.0 beta; Xcode 16.4 emitted nothing, the one known difference). A manual entry with no localisations has no sample. | TAVAttendance (6 of 6), Ksign (89 of 89), NOOP (0 of 10). |
| Source-language `new` units | **New fact**: not emitted unless the entry is `manual` (then emitted with its value). Non-source `new` units with a value are kept. | VisualDiffer, TAVAttendance, Ksign, XCStringsEditor. |
| Empty untranslated non-source units dropped | **Still unverified**: no sample holds an empty `new` unit. |
| Converting a stringsdict to binary when the output is binary | **Verified** for iOS: `.stringsdict` is `bplist00`, byte equal to `plistlib`'s writer, with keys sorted at every level. | EKA2L1, Asspp, Swift-Radio-Pro, Ksign. |
| Binary `.strings` as default encoding | **Verified for iOS** (`bplist00`, byte equal, Xcode 26.2 to 27.0 beta). **Changed for macOS**: both macOS apps hold UTF-16 XML plists (BOM, `<?xml ... encoding="UTF-8"?>`, tabs) for `.strings` and `.stringsdict`; the tool offers this as `--encoding xml16`. The default stays `binary`, because the bundle harness is iOS. `STRINGS_FILE_OUTPUT_ENCODING` itself was not seen in the build settings of either macOS project; the setting that selects the macOS format is unverified. | See section 2. |
| Duplicate keys are an error | **Unchanged and still unverified for `copystrings`** (closed source, no hand-written sample with duplicates). In the runtime parser the last duplicate wins (`CFDictionarySetValue`). The tool keeps the error as a lint. |
| Unknown escape is an error | **Changed** to the CF rule: an unknown escape keeps the character (`\q` is `q`, lowercase `\u` is `u`), a backslash before a newline is a newline, `\U` needs four hex digits here, `key;` means `key = key;`. Source: `CFOldStylePList.c` `getSlashedChar`. Whether `copystrings` rejects them is unverified. |
| `.loctable` or per-file output in Xcode 27 | **Per-file** for app resources: no sample, including the Xcode 27.0 beta app, contains a `.loctable`. The `.loctable` format of system frameworks was not examined (the SDK has none). |
| `NSStringVariableWidthRuleType` | **Still unverified**: no sample uses width variations; `l10n.py` does not compile them from catalogues. |
| Plural `other` required | **Changed** for substitutions: Xcode 26.3 emitted `direction` without `other`, so generated dictionaries are validated with `strict_other=False`. Top-level plural and device variations still need `other` in the tool; whether Xcode accepts their absence is unverified. |
| Key order | **New fact**: keys are sorted by code point at every level (the catalogue order is not used). |
| `argNumber` in substitutions | **Still unverified**: no sample; the tool writes `%N$spec` for `%arg` (GUESS). |
| Privacy manifest code lists and usage scan | **Out of scope**, unchanged: still unverified. |

## 4. Rules implemented (all byte-checked unless marked)

- A `localizations.<lang>.stringUnit` goes to `<lang>.lproj/<Table>.strings`.
- `variations.plural` becomes `{NSStringLocalizedFormatKey: "%#@value@", value: {NSStringFormatSpecTypeKey, NSStringFormatValueTypeKey, forms}}`.
- `substitutions`: the `stringUnit` value is the format key; each substitution becomes a plural variable of the same name with `NSStringFormatValueTypeKey` set to its `formatSpecifier`; `%arg` in a form becomes `%` plus the specifier (`%arg file` to `%ld file`). A variable may be used inside another variable's forms.
- `variations.device`: see section 3.
- Known version difference: before Xcode 26.5 (seen with 16.4) manual entries without a source unit got no `key = key` line; the tool follows 26.5 and later. The tool has no switch for the older rule.
- Not implemented and rejected: substitutions combined with variations, device variations that nest anything but plural, width variations.

## 5. Not covered

- `copystrings` behaviour for hand-written `.strings` (duplicates, escapes, encoding conversion); no sample with a hand-written source exists in the set.
- Runtime resolution of the compiled strings on a device.
- XML escaping of characters beyond `&` and `<` and the character set outside the samples; the samples matched byte for byte, but cover limited text.
- The `STRINGS_FILE_OUTPUT_ENCODING` and platform rule that picks UTF-16 XML on macOS; `argNumber`; plural `other` inside a device rule; `.loctable`.
- `build_bundle.py` was not re-run (it needs xtool); only its `arg1` reference was changed to `value`. `assert_bundle.py` is unchanged and still expects binary output for the catalogue table.
