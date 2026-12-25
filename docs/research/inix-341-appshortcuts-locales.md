# INIX-341: App Shortcuts training for non-English locales

Result for row 5.INIX-341. Date 2026-10-22. Builds on INIX-203 (`docs/research/inix-203-appshortcuts-ssu.md`).

## Method

`.github/workflows/appshortcuts-ssu-oracle.yml` now has a `variants` input. With it the workflow builds one unsigned iOS app per variant (`name=region[,loc|part|reg]`) with Xcode 26.0 (17A324) on `mac-vm-apple`,
prints `Info.plist`, `root.ssu.yaml` and the app tree, and compares the stand-in against Xcode (`scripts/appintents/ssu_compare.py`). Without the input the INIX-203 job runs unchanged.
`scripts/appintents/ssu_project.py OUT REGION [loc|part|reg]` writes the project: the INIX-203 probe (3 App Shortcuts, entity and enum parameters) with `developmentRegion` REGION and, optionally,
`fixtures/ssu/<set>/{AppShortcuts,Localizable,InfoPlist}.xcstrings` (our own translations: `loc` en, de, fr, ja; `part` the same with gaps; `reg` pt-BR, zh-Hans, en-GB, fr-CA).
Runs 39680167423, 39680916102, 39681692868, 39681776616, 39683434239 (development regions and catalogs), 39686258075 and 39688122973 (comparison, which found the LZVN hash), and 39688929483 (final: 21 variants, 114 files SAME, none DIFFERENT), all Xcode 26.0 on `mac-vm-apple`.
Everything below is Xcode 26.0 (SiriSSUKitModel 21 `prefix` and 23 `standardAppShortcutNegatives` lists); Xcode 27 is INIX-340. The resources are Apple's and are not in the repository.

## Findings (from Xcode)

1. Without catalogs only the development region is trained, in `Metadata.appintents/nlu/` (one `nlu.lzfse` and `<md5>.version`). `CFBundleDevelopmentRegion` is the project's `developmentRegion`, written verbatim.
   Any region is trained, even without resource lists (`sw`, `yue`, `zh-Hans`): the locale's phrases and variables are written, there is no `{${+prefix} }`, the negatives utterance list is empty (`utterances: []`) and the `+prefix`/`+standardAppShortcutNegatives` variables are left out.
   With only the negatives list (`ar`, `ar-EG`, `he`, `iw`) the negative utterance is `${+standardAppShortcutNegatives}` without the prefix.
2. Resource choice for a locale: the file with the locale's own name (`zh_CN`, `yue_CN`, `zh_HK`, `zh_TW`, `en`), else the language's list (`iw` is `he`, `no` is `nb`), when
   - hyphenated: the region is the language's likely one (`en-US`, `en-us`, `en-Latn-US`, `ja-JP`, `pt-BR`, `ar-EG` yes; `en-GB`, `en-AU`, `en-IN`, `de-AT`, `es-MX`, `fr-CA`, `nl-BE`, `pt-PT`, `ar-SA`, `es-419`, `zh-CN`, `zh-TW`, `zh-HK` no);
   - underscored: only for 26 probed identifiers, 21 of them yes (`en_GB`, `fr_CA`, `de_AT`, `nl_BE`, `es_MX`, `pt_BR` ... yes; `pt_PT`, `pt_AO`, `ms_SG`, `sv_FI`, `es_419` no). Why these and not others is unknown (Siri's locale list is the likely cause); the stand-in raises for an underscored identifier it has not seen.
   The Chinese lists exist only as `zh_CN`, `zh_HK`, `zh_TW` and `yue_CN`; the hyphenated `zh-Hans`, `zh-Hant`, `zh-CN`, `zh-TW`, `zh-HK` get none.
   The 96 development regions probed are in `scripts/appintents/fixtures/ssu/locales/cases.json` with the chosen lists and the NLU version name.
3. Resource lists are YAML: plain, `"double-quoted"` with `\xHH` and `\uHHHH` escapes (`th`, `ru`, `pt`, `ko`, `nl`, `zh_*`) or with a double space left by an empty `${...}` (`fr`, `it`, `pt`). The NLU archive holds the text as YAML reads it
   (escapes decoded, a plain scalar's outer spaces dropped, inner double spaces kept). INIX-203 had `en` only and joined the words with single spaces: that was wrong for `fr` and `it`.
4. With string catalogs (`.xcstrings` in the project) Xcode compiles `<lang>.lproj/*.strings` and trains every language of the catalogs plus the development region:
   - Each language gets its own archive: `<lang>.lproj/nlu.appintents/{nlu.lzfse,<md5>.version}`, its model being the root model cut to that locale. The development region gets one in `Metadata.appintents/nlu/` only when it is not a catalog language
     (`reg` with region `en`, `locgb` with `en-GB`); when it is (`loc` with `en`) it is in `en.lproj/nlu.appintents` and `Metadata.appintents/nlu/` does not exist.
   - `Metadata.appintents/root.ssu.yaml` holds all locales: in every intent `corpuses.training`, in every variable `definitions`, locales in Swift hash order (`ja, fr, de, en`, differing between builds and variants, like the parameter variables);
     `+prefix` and `+standardAppShortcutNegatives` list only the locales with a resource list, sorted by locale name.
   - Phrases come from the `AppShortcuts` catalog (the key is the English phrase with `${applicationName}`, `${note}`, `${kind}` placeholders; the placeholders are renamed to `${+applicationName}`, `${NoteEntity}`, `${NoteKind}` as for English).
     A phrase with no translation in a locale is dropped; a shortcut with none translated in that locale keeps the untranslated phrases (the English key), as in `part` for `fr` and `ja`.
   - The app name is `CFBundleDisplayName` from the `InfoPlist` catalog per locale, else the Info.plist's value (`part`, `fr`: `SSU Probe`).
   - Entity and enum synonyms (`displayTypeName`, case titles) come from the `Localizable` catalog per locale, else the English text.
   - `extract.actionsdata` is the same for every variant (keys stay English; localisation is in `*.lproj/*.strings`), so INIX-139's output needs no change.
   - The version name is the MD5 of each locale's own model, so the same locale in two projects of one app name (`en` in `loc` and in `reg`) shares it.

5. Archives under 4096 bytes (locales without resource lists) are LZVN. The stand-in's LZVN encoder, never checked against Xcode before (INIX-203's archives were LZFSE), was 3 to 4 bytes off:
   its hash table index was wrong. Xcode's is `((x & 0xffffff) * 2654435761 mod 2^32) >> 18` (found by trying hashes against six Xcode archives; all six now reproduce byte for byte).
   `fixtures/ssu/lzvn` keeps five of those archives (our probe text only) with their decoded form.

## Stand-in

`scripts/appintents/appintentsmeta.py`: `resource_ref` follows finding 2; `ssu_model` writes one corpus per locale; `--string-catalogs DIR` reads `AppShortcuts`, `Localizable` and `InfoPlist` `.xcstrings`
(plain `stringUnit` values only: plural or device variations raise); `--ssu-locale-order` pins Xcode's locale order (like `--ssu-variable-order`); resource scalars are decoded (finding 3).
Verified byte for byte against Xcode 26.0 in the oracle runs, and offline in `appintents-selftest` against the recorded `root.ssu.yaml`, version names and resource choices.

## Verified (offline, from the oracle logs)

- 96 development regions: the chosen resource lists and the NLU version name equal Xcode's (selftest, placeholder lists).
- 8 catalog builds: `root.ssu.yaml` equal to Xcode's and the `.version` names of the development region and every `.lproj` equal.
- Byte-exact decoded NLU archive (FlatBuffer) for 101 single-locale builds and the 3 catalog builds whose development region has one, from the run logs with Xcode's real resource lists (a one-off check, not in the selftest).
- On the runner: `ssu_compare.py` compares root.ssu.yaml, every `nlu.lzfse` and every `.version` for the variants of the final run (run 39688929483: 21 variants, 114 files SAME, no DIFFERENT).

## Unverified

- Xcode 26.0 only (INIX-340 for 27); iOS only; device build only (the Simulator build gave the same result for `en` in INIX-203).
- Underscored identifiers other than the 26 probed (the stand-in raises); locales Xcode may reach through other routes (`CFBundleLocalizations`, `.lproj` directories without catalogs, `.strings` files instead of `.xcstrings`, per-locale `AppShortcuts.strings` written by hand).
- Plural or device variations in catalogs, `LocalizedStringResource` with a table or bundle, and `String(localized:)` phrases; several parameters, synonyms and alternate phrase sets (INIX-342).
- Siri or Shortcuts discovery on a device (INIX-252).
