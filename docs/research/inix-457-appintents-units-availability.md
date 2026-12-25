# INIX-457: Measurement units, Measurement comparators, other-platform availability and enum title pairs against Xcode 26.0

Result for row 5.INIX-457. Date 2026-10-25. Builds on `docs/research/inix-423-appintents-remaining-constructs.md` (same probes, workflow and comparison).

## Finding

Six probe apps were built by Xcode 26.0 (17A324) on `mac-vm-apple` with `appshortcuts-ssu-oracle.yml` (`entities="UnitsA UnitsB UnitsC MeasQuery AvailMulti EnumPairs"`), one dispatch per attempt from branch `inix-457`. Runs 40175339475 and 40175761922 stopped before any build: the runner's Python 3.9 could not parse two nested same-quote f-strings in `scripts/bundle/xcode_projects.py` (fixed, output byte-identical). Run 40191539141 built all six. Xcode's output is committed in `fixtures/entities/xcode/NAME/`; the stand-in equals it for all six (`selftest.py`, 28 probes).

| Probe | Construct | Stand-in before | Change |
| --- | --- | --- | --- |
| `UnitsA`, `UnitsB`, `UnitsC` | `Measurement` of 14 more units, as `@Property` and `@Parameter` | refused | unit types: Angle 9, Area 10, ConcentrationMass 11, Dispersion 12, ElectricCharge 13, ElectricCurrent 14, ElectricPotentialDifference 15, ElectricResistance 16, Frequency 17, FuelEfficiency 18, Illuminance 19, InformationStorage 20, Power 21, Pressure 22 (alphabetical after the seven of INIX-251/423, so 8 is probably UnitAcceleration, not probed and still refused). A parameter of these units has **no** `resolvableInputTypes` (UnitMass has one). |
| `MeasQuery` | `EntityPropertyQuery` with EqualTo, NotEqualTo, GreaterThan(OrEqualTo), LessThan(OrEqualTo), IsBetween on `Measurement` of mass, length, duration and an optional temperature; `SortableBy` | accepted, not verified | none: already equal. Comparator `valueType` is the measurement, `resolvableInputTypes` is `[]`. |
| `AvailMulti` | `@available` with macOS, watchOS, tvOS and visionOS, alone and with iOS, on 22 intents, an entity (and its query) and an enum | refused | keys `LNPlatformNameMACOS`, `WATCHOS`, `TVOS`, `VISIONOS`; versions kept as written (macOS 14.1, 14.2, watchOS 10.1, 10.2, visionOS 1.1 probed). The empty `mangledTypeName` rule depends on the iOS version only (macOS 15 or watchOS 11 alone keep the name; iOS 17.2 with other platforms is empty). |
| `EnumPairs` | dependency enum with five pairs of cases that share a title (also with custom raw values, a swapped pair, and a triple) | accepted, not verified | none: already equal. The 5.INIX-423 rule (title of the case whose identifier equals the Swift name, else the case name) holds for several pairs. |

## Unverified

- `Measurement` units as `@Parameter` for UnitLength, Temperature, Volume, Speed, Energy and Duration: the stand-in keeps one `resolvableInputTypes` entry for them (only UnitMass was probed, in 5.INIX-423). Probe them if one is ever seen to differ.
- `UnitAcceleration` and custom `Dimension` subclasses: not probed, refused.
- `Contains`, `HasPrefix` and `HasSuffix` on `Measurement`: do not compile, so Xcode has no output for them.
- `@available(..., unavailable)` and `deprecated:` are still refused. macOS and watchOS app targets (not just annotations in an iOS build) were not built.
- The final stand-in was compared with Xcode's committed output offline only; the last runner dispatch (40191539141) ran the code before the unit and availability changes. The attempt limit of three dispatches was used.
- Xcode 27 and iOS 27-only constructs stay with 5.INIX-340.

## INIX-463: run on the runner (Xcode 26.0)

Run 40248529261 (`appshortcuts-ssu-oracle.yml`, `entities` with 12 probes, one dispatch from `inix-463`). The job is red by design: the stand-in refused two probes before the change and Xcode refused one.

| Probe | Result |
| --- | --- |
| `UnitsA` `UnitsB` `UnitsC` `MeasQuery` `AvailMulti` `EnumPairs` | stand-in (the 457 final generator) equals Xcode: confirmed. |
| `UnitsP` | UnitLength, Temperature, Volume, Speed, Energy, Duration (and UnitMass) as `@Parameter`, plain and optional: equal to Xcode with the existing single `resolvableInputTypes` entry. The 457 "unverified" item is closed. |
| `UnitAccel` | `UnitAcceleration` is unit type 8 (property, parameter, optional, comparators). Its parameter has no `resolvableInputTypes`, like units 9 to 22. Added. |
| `CustomDim` | Xcode refuses a custom `Dimension` subclass: `Property 'beauty' of type 'Measurement<UnitBeauty>' is not a type supported by App Intents` (the type also needs iOS 26 to compile). The stand-in refuses it too; no output, so no golden. |
| `AvailUnavail` | `unavailable` is `obsoletedVersion: "*"` on that platform (iOS, macOS, watchOS probed); `deprecated: 18.0` is `deprecatedVersion` beside `introducedVersion` when given; `obsoleted: 26.0` is `obsoletedVersion`; `@available(*, deprecated)` is `{deprecatedVersion: "*"}` on the wildcard, which then has no `introducedVersion`; `message:` is dropped. Same on entity, query and enum. Added. |
| `PlatMac` `PlatWatch` | A macOS app target (Metadata.appintents in `Contents/Resources`) and a watchOS app target build, and the stand-in equals Xcode for an intent, entity, query, enum, measurement and App Shortcuts provider. |

Still open: `unavailable` or `deprecated` for platforms other than iOS, macOS and watchOS (tvOS, visionOS) are accepted by the same rule but not probed; a custom Dimension needs no support because Xcode refuses it. `ingest_probe_logs.py` now also reads a macOS app's `Contents/Resources` folder. Xcode 27 and iOS 27-only constructs stay with 5.INIX-340.
