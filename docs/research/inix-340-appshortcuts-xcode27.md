# INIX-340: the App Shortcuts training oracle and the App Intents probes on Xcode 27.0

Result for row 5.INIX-340. Date 2026-10-28. Builds on `inix-203-appshortcuts-ssu.md`, `inix-341-appshortcuts-locales.md`, `inix-423-appintents-remaining-constructs.md` and `inix-457-appintents-units-availability.md`.

## Runner

`appshortcuts-ssu-oracle.yml` has a `runner` input: `xcode26` (default, `mac-vm-apple`) or `xcode27` (the `*-xcode27` twin jobs on `[apple-builder, apple-xcode27]`: Xcode 27.0, build 27A266a, macOS 26.5). `training=yes` also runs the default training job beside `entities`. With `xcode27` the entities job exports `INIX_XCODE_BUILD`, so `probe_compare.py` generates with that build and drops the known 26.0 against 27.0 paths (strict); the offline selftest step is skipped (its goldens are Xcode 26.0). Xcode 26.0 stays the default everywhere; `appintentsmeta.py --xcode-version 17A324` selects the 26.0 behaviour.

Two dispatches from `inix-340`: run 40652437905 (training build-and-print, 34 existing entity probes, the SDK's AppIntents interface lines) and run 40659345789 (8 new probes, 10 locale and phrase variants).

## Finding

- Training: `root.ssu.yaml`, `nlu/nlu.lzfse` and `nlu/<md5>.version` of the SSUProbe app are byte for byte the stand-in's, with Xcode 27's own `SiriSSUKitModel` resources (`SAME` for iOS device build; the `.version` name equals the Xcode 26.0 golden `969fc234...`, `root.ssu.yaml` equals the golden apart from a trailing newline of the log). The 10 variants of run 40659345789 (`de`, `ja` with the `loc` catalogs, `pt-BR`, `zh-Hans`, `MixedParams`, `Synonyms`, `Negative`, `PhraseSets`, `Optional`) are all `SAME`; `Multi` is refused by Xcode 27 with the 26.0 error text ("A single phrase can only use a single parameter").
- `version.json` layout: `{"toolsVersion" : "27A266a", "version" : "3.0"}` with Xcode's spacing, no trailing newline (53 bytes), which is what `version_json` writes. The 26.0 layout note of 5.INIX-203 is closed: both builds write the same keys and the stand-in equals each (`SAME version.json` for all probes).
- All 33 existing entity probes equal Xcode 27.0 with no known-difference filter (`SAME` for every `extract.actionsdata`, `version.json` and `extract.packagedata`). `CustomDim` is refused by Xcode 27 as by 26.0.
- New probes (committed Xcode 27 output in `fixtures/entities/xcode/X27*`, `probes/NAME/xcode` holds the build):

| Probe | Xcode 27.0 behaviour | Stand-in |
| --- | --- | --- |
| `X27IndexedQuery` | `IndexedEntityQuery` adds 256 to the query `capabilities` (322 with the base 66) | added |
| `X27ImageClosure` | `DisplayRepresentation(image: { ... })` accepted | already equal |
| `X27ExecTargets` | `allowedExecutionTargets` becomes `allowedTargets` on actions, queries and the query's entity: `.default` `{type:0}`, `.main` `{type:1}`, `.appIntentsExtension` / `.widgetKitExtension` `{type:3, extensionPointIdentifier}`; absent without the property | added; several members in source order (bit order agrees in the probe) |
| `X27LongRunning` | `LongRunningIntent` and `ProgressReportingIntent` are system protocols `com.apple.link.systemProtocol.LongRunning` / `.ProgressReporting` | added (ProgressReporting only for 27: not probed on 26.0) |
| `X27Syncable` | `SyncableEntity`: `entitySyncType` 2 and the `com.apple.appintents.entity.Syncable` system protocol | added |
| `X27AnyOS` | `@available(anyAppleOS ...)` adds no platform key (the wildcard stays `*`) | added |
| `X26ValueQuery` | `IntentValueQuery`: query with `capabilities` 32, `entityType` empty, `inputValueType` and `resultValueType` | added |

- Selectable 26.0 behaviour: `actions_data` sets `XCODE27` from `--xcode-version` (27.x or later); for 26.0 the query base capability is 2 (not 66) and `ProgressReportingIntent` writes no system protocol. `selftest.py` still equals all 33 Xcode 26.0 goldens at build 17A324, and the seven new ones at 27A266a without a filter (40 probes).

## Gaps

- `AppUnionValue` (`@UnionValue`): see the 5.INIX-491 section below.
- (closed by 5.INIX-491) `allowedExecutionTargets` on an entity itself and several members in non-bit order. `ProgressReportingIntent` on Xcode 26.0 is unprobed. `SyncableEntityIdentifier` as a parameter or query type beyond the entity id is unprobed. iOS 27-only constructs not in the probes: `RelevantEntities`, `AppEntityContext`, `IntentResponseStream`.
- Only iOS device builds, `en` plus the locale variants above; no Xcode 27 run of the simulator build or non-iOS platforms.

## 5.INIX-491: union values and entity execution targets (run 40671154953 and 40672019910, `runner=xcode27`)

Both dispatches ran the `entities-xcode27` twin job (the first proof that the twin jobs run after the no-hosted-runners fix).

- Order and owner of `allowedTargets`: Xcode 27.0 keeps source order (`[.widgetKitExtension, .main, .appIntentsExtension]` is written in that order, also for an intent with `.default` last). An entity's own `allowedExecutionTargets` wins; an entity without one copies its default query's; a query never takes its entity's (`OwnQuery` has none). The stand-in did the last two wrong for the first case and now equals Xcode (`X27EntityTargets`, `X27ExecTargets`, 41 probes in the selftest).
- `@UnionValue` (`X27Union`, `X27Union2`; runs 40672019910 and 40686808492): the first probe failed on Sendable (the enum needs `: Sendable`). Xcode writes the parameter as `valueType.alternative.wrapper {appEnumIdentifier: "<Name>Cases", memberValueTypes: [one value type per case payload, source order]}` and adds an enum `<Module>.<Union>.<Union>Cases` (identifier the case name, title the case name split at lower-to-upper boundaries and capitalised: `secondItem` is `Second Item`; not the payload's type name). The case names come from the union's own const values (`cases` with `parameters`), which the first reading of the generated members had missed. The stand-in now writes both (Optional union parameters, entity, Int, Bool, Double and String payloads probed); it still refuses a union case without exactly one payload. Unprobed: acronym case names, unions in a framework, union defaults and `@Parameter` options.

## 5.INIX-499: union names, defaults, options and frameworks (Xcode 27.0, runs 40696532576, 40699440733, 40718697241)

- Case titles (`X27UnionNames`): the case name is split at lower to upper (`urlItem` is `Url Item`), lower to digit (`item2` is `Item 2`), digit to upper (`case2Go` is `Case 2 Go`) and before the last capital of a run that a lowercase letter follows (`HTTPCase` is `HTTP Case`, `parseURLNow` is `Parse URL Now`); upper to digit does not split (`a1B2` is `A 1 B2`, `uRL` is `U RL`); the first letter is capitalised; the identifier is the case name unchanged. Digit to lowercase is unprobed. `appintentsmeta.union_title` follows this.
- Options (`X27UnionOptions`): `optionsProvider` (a `DynamicOptionsProvider` returning `[Pick]`), `description`, an array and an optional union parameter equal Xcode with no generator change.
- Framework (`X27UnionFw`): a framework with a union, its entity and an intent using it equals Xcode (EntLib and EntProbe). Xcode 27.0 refuses an app parameter of the framework's union: "Unable to determine value type for type 'EntLib.LibPick'", so the stand-in needs nothing there (it also raises "unsupported value type").
- Defaults: a case default (`default: .text("hello")`) does not compile on the iOS 27 SDK ("no exact matches in call to initializer"; the `default:` overloads exist for the other value types only), so there is nothing to match; `default: nil` on an optional is the same as no default. `@UnionValue` also rejects two payloads of one type ("requires that the associated values all have distinct types") and `Data` payloads do not compile.
- The selftest runs all 46 probes with Xcode output, so every union path is covered; the cases above are in `fixtures/entities/xcode/X27Union*`.
