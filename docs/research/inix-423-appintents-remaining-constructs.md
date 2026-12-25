# INIX-423: the remaining App Intents constructs against Xcode 26.0

Result for row 5.INIX-423. Date 2026-10-23. Builds on `docs/research/inix-251-appintents-entity-oracles.md` (same probes, same workflow, same comparison).

## Finding

Twelve more probe apps with Swift source were built by Xcode 26.0 (17A324, macOS 26.0) on `mac-vm-apple` with `appshortcuts-ssu-oracle.yml` (`entities=...`), each dispatch from branch `inix-423`: runs 39921990295 (first build), 39923064312, 39924031810 and a last one for `Avail` (see Verified). The stand-in (`scripts/appintents/appintentsmeta.py`) now writes the same `extract.actionsdata`, `version.json` and `extract.packagedata` as Xcode for every one. The comparison is the one of INIX-251: JSON as parsed values, the known 26.0 against 27.0 paths removed, and since this row the key-value pairs of a `typeSpecificMetadata` list sorted (Xcode writes the measurement pairs in either order from build to build).

| Probe | Construct | Files matched / total | Stand-in before | Change |
| --- | --- | --- | --- | --- |
| `QueryProp` | `EntityPropertyQuery` with `EqualTo`, `Contains`, `LessThan`, `GreaterThan`, `IsBetween` comparators and `SortableBy` | 2/2 | refused | `queries.*.parameters` (one per `Property`, comparators with `comparatorTypeValue`), `sortingOptions`, capability bit 8 |
| `QueryProp2` | all ten comparators; optional, Double, URL and AppEnum properties; together with `EntityStringQuery` and with `EnumerableEntityQuery` | 2/2 | refused | same |
| `Indexed` | `IndexedEntity` (iOS 18) | 2/2 | refused | `systemProtocolMetadata` and `V2` get `com.apple.appintents.entity.Indexed` |
| `Enumerable` | `EnumerableEntityQuery`, alone and with `EntityStringQuery` (capability bit 1) | 2/2 | equal | none (26.0 capability numbers 3, 7, 11, 14 added to the known 26.0 against 27.0 paths) |
| `PropTypes` | `@Property` of `IntentPerson`, `IntentCurrencyAmount` (also optional), `Measurement` of `UnitMass`, `UnitTemperature`, `UnitDuration`, `UnitSpeed`, `UnitVolume`, `UnitEnergy` | 2/2 | units refused, person and currency equal | unit types 2 to 7 |
| `ImageUrl` | `DisplayRepresentation.Image(url:)`, `(url:width:height:)`, `(data:)`, with `isTemplate` and `displayStyle`, on an entity and on enum cases | 2/2 | refused | Xcode records no image for them: no `image` or `imageV2` key |
| `EnumDefaults` | dependency enum with custom raw values in several cases, a raw value equal to another case's Swift name, two cases with one title | 6/6 | equal | none |
| `Nested` | app package includes a framework package that includes a third | 9/9 | equal | none (probe tooling only: `Lib2`, `chain`) |
| `TwoFw` | two frameworks included by one app package | 9/9 | equal | none |
| `ShortcutsDep` | `AppShortcutsProvider` and its intent in a framework | 6/6, training 3/3 | equal | none |
| `ShortcutsStatic` | the same in a static library | 6/6 | refused | the app's `autoShortcuts` stay empty; the library's provider is not merged |
| `Avail` | intents with `@available(iOS ...)` from 16.0 to 26.0 | 2/2 | not probed | `mangledTypeName` empty after iOS 17.0; 17.1 written as 17.2 |

The ten probes of INIX-251 are unchanged and still equal; the self-test now has 22 probes.

## What Xcode does (read from the runner)

- `EntityPropertyQuery`: capability bit 8 on top of 66. Each `Property(\Entity.$x) { ... }` becomes `{"comparators": [...], "localizedTitle": <the property title>, "propertyIdentifier": x}`; each comparator is `{"comparatorTypeValue": N, "resolvableInputTypes": [], "valueType": <the property's>}` with N: EqualTo 0, NotEqualTo 1, GreaterThan 2, GreaterThanOrEqualTo 3, LessThan 4, LessThanOrEqualTo 5, Contains 6, HasPrefix 7, HasSuffix 8, IsBetween 9. `SortableBy` gives `{"entityType", "propertyIdentifier", "title": {"key": ""}}`. The mapping closure is not recorded.
- `static let properties` needs `nonisolated(unsafe)` in Swift 6 language mode. Xcode rejects `QueryProperties { ... }` inside a computed property ("Invalid builder syntax").
- `IndexedEntity` only adds the protocol marker to the entity. `IndexedEntityQuery` is an iOS 27 protocol, not in the 26.0 SDK, and stays with 5.INIX-340.
- `Image(url:)` and `Image(data:)` compile and give a display representation without an image in the metadata.
- A static library's App Shortcuts provider is in the library's own `Metadata.appintents` but not in the app's. A framework with a provider trains inside the framework (`root.ssu.yaml`, `nlu/`); the stand-in equals that byte for byte (`ssu_compare.py`, run by the workflow for `ShortcutsDep`).
- Availability: an intent introduced after iOS 17.0 has an empty `mangledTypeName` (only `mangledTypeNameV2` is set); 17.2 to 26.0 were probed. Xcode raises iOS 17.1 to 17.2.
- Default of a dependency enum: the title of the case whose identifier equals the Swift case name, otherwise the case name. `RawKind.beta = "raw-beta"` while `epsilon = "beta"`: the default `.beta` gave `Fifth`, the title of `epsilon`. Two cases with one title (`sameA`, `sameB`) gave their case names.

## Verified

- Every file of every probe SAME on the runner: run 39924031810 for all but `Avail`, where the 17.1 rounding showed up and was fixed afterwards. The `Avail` golden is from that run; the final `Avail` run is listed in the PR.
- Offline: `python3 -I scripts/appintents/selftest.py` against the committed output (`fixtures/entities/xcode/NAME`), with 9 refused constructs (3 new: unknown comparator, key path to a missing property, `IndexedEntityQuery`), and `ext_selftest.py`.

## Unverified

- Xcode 26.0 and iOS device builds only; Xcode 27 is 5.INIX-340.
- Measurement units other than the seven (for example `UnitAngle`, `UnitPressure`) were not probed and are refused. Comparators on `Measurement`, several `SortableBy` of other types and `findIntentDescription` were not probed.
- `IndexedEntityQuery`, the closure form of `DisplayRepresentation(image:)` (iOS 27 SDK only) and availability on other platforms are refused.
- Nothing ran on a device.
