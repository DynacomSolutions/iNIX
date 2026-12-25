# INIX-342: App Shortcuts training for more phrase constructs

Result for row 5.INIX-342. Date 2026-10-22. Builds on INIX-203 (`docs/research/inix-203-appshortcuts-ssu.md`) and INIX-341 (`docs/research/inix-341-appshortcuts-locales.md`).

## Method

The `variants` input of `.github/workflows/appshortcuts-ssu-oracle.yml` takes a new part, `src=NAME`: `name=region[,loc|part|reg|neg][,src=NAME]` builds `scripts/appintents/fixtures/ssu/src/NAME.swift` instead of the INIX-203 probe
(`ssu_project.py OUT REGION [catalogs] [src=NAME]`) and compares the stand-in with Xcode 26.0 (17A324) on `mac-vm-apple`, byte for byte, as in INIX-341: `root.ssu.yaml`, every `nlu.lzfse` and every `.version`.
`extract.actionsdata` of every variant is printed to the log as well. Every probe also went through the Linux stand-in first (Swift 6.4.1 const values, `fixtures/ssu/<NAME>.swiftconstvalues`).
Runs 39697792763, 39699526154 (first builds: they found the gaps below) and 39700495635 (final: 11 variants, 45 files SAME, none DIFFERENT), all Xcode 26.0.
The SiriSSUKitModel resources are Apple's and not in the repository (INIX-203).

## Findings (from Xcode)

1. Several parameters in one phrase are an Xcode error, not a training case: `Multiple parameters detected in phrase. A single phrase can only use a single parameter.` (entity and entity, enum and entity, enum and enum, and the same entity twice).
   Xcode checks the phrase when `appintentsmetadataprocessor` runs, so the build fails and no `Metadata.appintents` exists. The stand-in now raises the same error.
2. Other phrase errors: no `${applicationName}` (`Invalid Utterance. Every App Shortcut utterance should have one '${applicationName}' in it.`) and a `String` parameter (`Invalid parameter type. AppEntity and AppEnum are the only allowed types for text`).
   The application name twice in one phrase is accepted and trained as written (`${+applicationName} open notes in ${+applicationName}`).
3. Optional parameters train like required ones: an optional entity or enum in a phrase gives the same `${NoteEntity}` or `${NoteKind}` variable. Xcode also writes a variable for every entity or enum parameter of the shortcut's intent that its phrases do not use
   (probe `Optional`: `Priority`, optional and with a default, and `NoteEntity` are variables though the phrase only uses `${NoteKind}`). `ssu_model` already did the same, and the build compared SAME.
4. Several phrases per shortcut: all phrases become utterances of the intent in source order, whatever the position of the application name or the punctuation (10 phrases, `'` doubled by YAML quoting as before).
   One intent in two shortcuts gives two intents `<Intent>_<n>`, `n` the shortcut's index, each with its own phrases. One shortcut with phrases that use different parameters (one each, or none) is fine; the variable list holds each parameter once.
5. Entity and enum synonyms (`TypeDisplayRepresentation(name:synonyms:)`, `DisplayRepresentation(title:subtitle:synonyms:)`) are not trained: `root.ssu.yaml` is built from `displayTypeName` and the case titles only (the case subtitle is ignored too).
   The synonyms appear in `extract.actionsdata` as `synonyms` of the entity or enum and of the case's `displayRepresentation`, as `{"alternatives": [], "key": ...}`; the stand-in did not emit them and raised on the case form (INIX-139 gap, closed here).
6. Negative phrases (`AppShortcutsProvider.negativePhrases`, `NegativeAppShortcutPhrases(phrases:)`) appear in `extract.actionsdata` as `negativePhrases: [{"phrase": {...}}]` and in `root.ssu.yaml` as utterances of the `+negative` intent, in source order and
   before the `{${+prefix} }${+standardAppShortcutNegatives}` utterance. They get the same `${+applicationName}` rename as phrases and are translated from the `AppShortcuts` catalog per locale like phrases: a phrase without a translation is dropped, and a locale with none
   translated keeps the untranslated keys (probe `neg` catalog: `de` has both, `fr` only the first, `ja` none and so the English text).
7. The development region of a catalog build changes nothing but the locale order (Swift hash order, pinned by `--ssu-locale-order`) for these constructs: `negcat` (region `en`) and `negde` (region `de`) differ in that order only.

## Stand-in

`scripts/appintents/appintentsmeta.py`: `synonym_list` (entity and enum synonyms), `negative_phrases` (`negativePhrases`, no longer an error), `check_phrases` (the three Xcode errors above), `ssu_model` writes the provider's negative phrases into `+negative`.
`scripts/appintents/ssu_project.py` takes `src=NAME` and the catalog set `neg`; probes are `fixtures/ssu/src/{Multi,Optional,OptionalPhrase,OptionalEnum,Synonyms,Negative,PhraseSets,DupIntent,RepeatParam,StringParam,MixedParams,NoAppName,TwoNames}.swift`
with their Swift 6.4.1 const values next to them.

## Verified

- On the runner (run 39700495635, `ssu_compare.py`): `Optional`, `OptionalPhrase`, `OptionalEnum`, `Synonyms`, `Negative` (development region only, and with the `neg` catalog under regions `en` and `de`), `PhraseSets`, `DupIntent`, `MixedParams`, `TwoNames`:
  `root.ssu.yaml`, `nlu.lzfse` and `.version` SAME for 11 variants (45 files).
- Offline (`appintents-selftest`, `fixtures/ssu/phrases`): `root.ssu.yaml` and the NLU version names of those 11 builds equal Xcode's (placeholder resource lists), the synonyms and negative phrases of `extract.actionsdata` equal Xcode's, and the four rejected phrase forms raise.
- `extract.actionsdata` of `Synonyms` and `Negative` against Xcode 26.0's, whole file: equal but for the known Xcode 26.0 against 27.0 differences (`generator.version`, the query `capabilities`, and the entity and enum fields 26.0 does not write), as noted in INIX-203.

## Unverified

- Xcode 26.0 only (INIX-340 for 27); iOS device build only.
- Synonyms and negative phrases in other locales beyond the `neg` catalog (de, fr, ja, en): a locale with negative phrases but no `standardAppShortcutNegatives` list raises in the stand-in, as nothing was probed there.
- Negative phrases with a parameter, `parameterPresentation:` and `AppShortcut` arguments other than `intent`, `phrases`, `shortTitle` and `systemImageName` (the stand-in rejects them).
- Plural or device variations in catalogs and phrases built from `String(localized:)` (INIX-341's gaps are unchanged).
- Siri or Shortcuts discovery on a device (INIX-252).
