# INIX-204: App Intents entities, queries, enums and extension targets against Xcode output

Result for row 5.INIX-204. Date 2026-10-18. Builds on `scripts/appintents/` (INIX-139).

## Finding

The stand-in `appintentsmeta.py` produces `entities`, `queries` and `enums` that equal what Xcode wrote, key for key and value for value, for the constructs the oracle covers.
No Xcode ran. The oracles are `extract.actionsdata` files inside public IPAs (INIX-086 set), read with `zipfile`:

| IPA | Tools | Content |
| --- | --- | --- |
| TAVAttendance | Xcode 27.0 beta (27A5218g) | 2 entities, 2 queries (capabilities 70), 1 enum, 7 intents, 7 App Shortcuts |
| Harbour 4.2.9 | Xcode 26.4 (17E202) | 3 entities with typed properties, 3 queries, 4 enums, app and widget extension |
| MiniWatts | Xcode 26.5 (17F113) | 2 enums, an intent with a `whenClause`, app and widget extension |
| NOOP, MiniWatts, Harbour | 26.x | `root.ssu.yaml` and `nlu/` (INIX-203, not reproduced) |

None of these IPAs ships its Swift source. Method for the comparison: `scripts/appintents/fixtures/entities/src/Oracle.swift` is our own source, with generic names,
that has the structure TAVAttendance's metadata shows (one AppEnum with four cases, two AppEntity each with an EntityStringQuery). The Swift 6.4.1 compiler writes the const values
(`OracleApp.swiftconstvalues`), the stand-in writes the JSON, and `entities`, `queries` and `enums` equal TAVAttendance's after renaming (`fixtures/entities/expected.json`).
The one value the renaming changes is the enum's mangled name, where the compiler's word substitution gives `9OracleApp04ModeB4EnumO`. The offline cell `appintents-selftest` repeats the comparison from the committed const values.

## Provenance and licences

Per the INIX-018 precedent, third-party IPA content is parsed only. Licences read from the GitHub licence API on 2026-10-18 (the INIX-022 and INIX-086 evidence files record hashes and "third-party content, not committed", but no licences):

| App | Licence | Release |
| --- | --- | --- |
| rrroyal/Harbour 4.2.9 | AGPL-3.0 | https://github.com/rrroyal/Harbour/releases/tag/v4.2.9 |
| thegoodcompany-sst/TAVAttendance `pre-release` | CC BY-NC 4.0 (file text; GitHub reports NOASSERTION) | https://github.com/thegoodcompany-sst/TAVAttendance/releases/tag/pre-release |
| ResistanceTo/MiniWatts 1.5.1 | Apache-2.0 | https://github.com/ResistanceTo/MiniWatts/releases/tag/v1.5.1 |

Harbour is copyleft and TAVAttendance is non-commercial, so neither is treated as permissive. What is committed from them is reduced to what the tests need:
- `fixtures/entities/expected.json`: TAVAttendance's JSON with every app-specific name and string replaced by generic ones (module `OracleApp`, `AlphaEntity`, `BetaEntity`, their queries, `ModeAppEnum`, cases `one` to `four`). Only structure and Xcode-assigned values (capabilities 70, visibility, flags) remain.
- `fixtures/widget/oracle-action.json`: Harbour's widget action reduced to the fields that are fixed by Xcode (flags, `systemProtocols` for `WidgetConfiguration`, `supportedModes`, visibility); no name, title, parameter or other app text.
- Both `.swiftconstvalues` files (`fixtures/entities/OracleApp.swiftconstvalues`, `fixtures/widget/Widget.swiftconstvalues`) are compiler output from our own sources (`Oracle.swift`, `examples/system-caps/Sources/Widget`); no IPA content went into them.
- MiniWatts is cited for facts in the text only; nothing from it is committed.

## Extension target

`examples/system-caps/Sources/Widget/WidgetIntent.swift` adds a `WidgetConfigurationIntent` with an `AppEnum` parameter. Run with `--src ... --module Widget` the stand-in writes
a per-extension `Metadata.appintents` (module name in the mangled names, own `enums`). Every field of the action except the identity (name, mangled name, title) and parameters equals the
`WidgetConfiguration` action in Harbour's widget extension (`outputFlags` 8, `systemProtocols`, `supportedModes`, visibility). The Xcode behaviour that each appex has its own folder is
visible in all three oracle apps. The widget that Xcode builds contains no Mach-O check here: no extension was linked.

## Probes added

- `examples/system-caps/Sources/SysCaps/Entities.swift`: `NoteKind` (AppEnum), `NoteEntity` with a `@Property`, `NoteQuery` (EntityQuery), `ShowNoteIntent` using both. iphoneos and macosx runs yield 2 intents, 1 entity, 1 query, 1 enum, 1 App Shortcut and pass `check.py`.
- `check.py` now also checks entity, query and enum keys, cross references (default query, query entity, enum and entity use in actions) and mangled names in the executable. It passes on all six oracle files (no false positive) and rejects 6 new mutants.

## Unverified

- The `SysCaps` probe has no Xcode counterpart (Xcode did not run on it); only the TAVAttendance-shaped constructs and the widget action are compared. Constructs seen in an oracle but not rebuilt: entity `@Property` of Int, optional or enum type and `DisplayRepresentation` images (Harbour; sources not available, titles there are derived localisation keys), `EntityPropertyQuery`, `IndexedEntity`, `EnumerableEntityQuery` capability bit 1 (the stand-in rejects the first two).
- `numericFormatTypeName` and enum case `image` fields (Harbour) are produced by stand-in code with no matching probe.
- Entities in a Swift package or framework other than the app module: oracle only, no probe at the time. Closed by INIX-251 (`docs/research/inix-251-appintents-entity-oracles.md`), which also covers typed entity properties, enum images and `numericFormat` with Xcode source.
- Nothing was linked or signed with the extension; nothing ran on Apple, and no Shortcuts or Siri discovery was tried (INIX-252).
