# INIX-251: Xcode-source oracles for typed entity properties, enum images, numeric format and cross-module entities

Result for row 5.INIX-251. Date 2026-10-22. Builds on `scripts/appintents/` (INIX-139, INIX-204) and the oracle flow of INIX-341 and INIX-342.

## Finding

Ten probe apps with Swift source were built by Xcode 26.0 (17A324, macOS 26.0) on `mac-vm-apple`, and the stand-in (`scripts/appintents/appintentsmeta.py`, fed with Swift 6.4.1 const values) now writes the same `Metadata.appintents` for every one.
Final run 39789635547 (from branch `inix-251`): 35 files compared, 35 SAME, 0 DIFFERENT. A file is `extract.actionsdata`, `version.json` or `extract.packagedata`; JSON is compared as parsed values, with the known Xcode 26.0 against 27.0 paths removed (below).

| Probe | Construct | Stand-in before | Change |
| --- | --- | --- | --- |
| `PropScalar` | `@Property` of String, Int, Double, Bool, Date, URL and their optionals | equal | none |
| `PropEnum` | `@Property` of an AppEnum, optional AppEnum, `[AppEnum]`, `[String]`, `[Int]` | equal | none |
| `PropEntity` | `@Property` of another entity, optional, `[Entity]` | equal | none |
| `PropMore` | `@Property` of DateComponents, AttributedString, `Measurement<UnitLength>`, IntentFile (also optional), `[Date]` | equal | none |
| `Numeric` | `TypeDisplayRepresentation(name:numericFormat:)` on two entities (one with synonyms) and an enum | the enum's `numericFormatTypeName` was missing | written for enums too |
| `EnumImages` | case images: `Image(systemName:)`, `Image(named:)`, with `isTemplate`, `displayStyle:`, subtitle and synonyms | refused everything but a bare `systemName` | `named` gives `imageName {_0, displayStyle}`; `isTemplate` is ignored |
| `Cross`, `CrossLink` | entity, string-query entity and enum of a framework (`EntLib`) used as app parameters, with and without an `AppIntentsPackage` in the app | refused (`unsupported value type`) | `--dependency-metadata`, `extract.packagedata` |
| `Static` | the same module as a static library, plus enums of the app itself | refused | `--static-dependency-metadata` |
| `Package` | the same module as a local Swift package | refused | same |

## What Xcode does (all read from the runner, none guessed)

- `@Property` types and numeric format on entities needed no change: the stand-in already equalled Xcode. Enum `numericFormatTypeName` is written the same as on entities.
- `DisplayRepresentation.Image`: `systemName` gives `{"systemImageName": {"_0": ...}}`, `named` gives `{"imageName": {"_0": ..., "displayStyle": 0}}`; `image` and `imageV2` are identical. `isTemplate` is not recorded, and `displayStyle: .circular` is written as 0 like `.default`.
- A framework gets its own `Metadata.appintents` (in `Frameworks/EntLib.framework/`, a copy of the one in the build products). The app's processor run receives the framework's `extract.actionsdata` (its `DependencyMetadataFileList`), so the app's own file holds no entities, queries or enums of the framework, only parameters that name them (`valueType.entity.typeName`, `linkEnumeration.identifier`).
- For a parameter whose entity or enum comes from a dependency Xcode knows nothing of the query: `dynamicOptionsSupport` is 0 (1 or 2 for an entity of the app's own module). A default value of a dependency enum is the case's title when the Swift case name equals one of the enum's identifiers (`.one` gives `One`, `.two` gives `Second`), and the case name otherwise (`.three` with raw value `raw-three` gives `three`). The stand-in does the same; whether that rule holds when two cases share a title is not probed.
- `extract.packagedata` exists next to `extract.actionsdata` only when the module declares an `AppIntentsPackage`: `{"version":1,"includes":[<mangled names of includedPackages>]}`, with `[]` for a package without any. The app with and without its own package has the same `extract.actionsdata` (`Cross` against `CrossLink`).
- A static library or Swift package is not a dependency of the other kind: its metadata is written to `<products>/EntLib.appintents/Metadata.appintents` and **merged** into the app's (actions, entities, queries and enums; the app's `packagedata` includes the library's package). Xcode lists the enums in an order that differs between builds (identical sources gave `[App, Zed, Lib]` for the library and `[Lib, Zed, App]` for the package), so `enums` is compared sorted by identifier. The stand-in writes the library's enums first.
- An app target needs an entry point (`@main`) to link, otherwise `Undefined symbols: _main`; every probe carries `Main.swift`.

Known Xcode 26.0 against 27.0 differences, as in INIX-252 (`fixtures/ext/known-diffs.json`) and removed before comparing: query `capabilities` (2 against 66; a string query 6 against 70), entity `entitySyncMetadata` and `typeSpecificMetadata`, enum `systemProtocolMetadata`. `generator.version` is passed as 17A324.

## Method

- `.github/workflows/appshortcuts-ssu-oracle.yml` has a second input, `entities` (space-separated probe names; the existing `variants` input and default run are unchanged). Job `entities` runs `scripts/appintents/probe_project.py OUT NAME` (iOS app `EntProbe` from `fixtures/entities/probes/NAME/App`, and `EntLib` from `.../Lib` as framework, or static library or local Swift package with a `kind` file), builds it unsigned for iOS, prints every file of every `Metadata.appintents` and the dependency file lists between markers, then runs `scripts/appintents/probe_compare.py NAME EntProbe.app`.
- `scripts/bundle/xcode_projects.py` gained framework, static library and local Swift package targets (`fw`, `static`, `link`, `embed_fw`, `pkgs`); its output for the existing projects is byte-identical.
- `scripts/appintents/run.py` takes `--emit-module`, `--module-dir`, `--dependency-metadata` to compile a library and the app that imports it on Linux. `scripts/appintents/check.py` accepts entities and enums of embedded frameworks and validates `extract.packagedata`.
- Const values of each probe: `fixtures/entities/probes/NAME/{EntProbe,EntLib}.swiftconstvalues` (Swift 6.4.1, host paths removed). Xcode's output: `fixtures/entities/xcode/NAME/<module>/` from `scripts/appintents/ingest_probe_logs.py` (`gh run view RUN --log > run.log`).
- Self-test `appintents-selftest` (manifest cell, offline, in CI) rebuilds all ten probes with the stand-in and requires them equal to the committed Xcode 26.0 output; it also rejects 5 changed goldens, 6 refused constructs (URL image, unknown display style, framework entity without dependency metadata, `includedPackages` that is not a type array, two packages, a static dependency that defines the same action) and checks `check.py` on an app with and without its framework, and with a bad `packagedata`.
- Runs on the runner, each from branch `inix-251`: 39777881236 (first build: the probes had no entry point), 39779097656 (first comparison), 39782092578, 39784418063, 39784932951, 39786565316 and 39789635547 (final).

## Verified

- All ten probes: stand-in equal to Xcode 26.0 (run 39789635547, 35 files SAME), and offline against the committed output (`python3 -I scripts/appintents/selftest.py`).

## Unverified

- Xcode 26.0 and iOS device builds only; Xcode 27 is 5.INIX-340. The stand-in follows the 27.0 shape, so the known paths above are removed, not matched.
- Not built from Xcode source at the time; INIX-423 did all but the closure form of `DisplayRepresentation(image:)` (docs/research/inix-423-appintents-remaining-constructs.md). The list then was: `EntityPropertyQuery`, `IndexedEntity`, `EnumerableEntityQuery`, `@Property` of IntentPerson, IntentCurrencyAmount or other Measurement units, `Image(url:)` and `Image(data:)` (refused), packages that include packages, two frameworks, a shortcut provider or shortcut phrases in a dependency (refused for static dependencies), and the closure form of `DisplayRepresentation(image:)` (iOS 27 SDK only).
- Case-title rule for dependency enum defaults: probed with distinct titles only.
- Nothing ran on a device; this row compares metadata files, not discovery (INIX-252).
