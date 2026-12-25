# INIX-003: Required API and capability inventory

Task: 1.INIX-003 in `TASKS.md`. Access date for every source below: **2026-10-17**. Compiled on x86-64 Linux; nothing here was built or run on Apple hardware, and no API was compiled. Every row is therefore **source inspection only** (evidence status `untested`). Machine-readable matrix: `docs/research/inix-003-api-inventory.csv` (132 rows, UTF-8, comma separated, RFC 4180 quoting).

Inputs (unmerged pull requests on this repository): the INIX-001 build-path audit (`docs/research/inix-001-build-path-audit.md`) and the INIX-002 platform matrix (`docs/research/inix-002-platform-matrix.md`). From them: Xcode 27.1 (stable, SDK 27.x, Swift 6.4) and Xcode 27.2 beta 3 (SDK 27.2) are the current lanes; iOS is the only platform with any iNIX code, and that code runs on macOS over SSH, so it is not Linux build support.

## 1. Sources

Apple documentation pages are client-rendered. Content was read from the DocC JSON that backs each page: `https://developer.apple.com/tutorials/data/documentation/<path>.json`. These pages carry no date; release dates come from INIX-002 (Apple releases feed).

| Id | Source (DocC JSON path under the base above) | Used for |
|---|---|---|
| D | `<framework>/<symbol>.json`, for example `healthkit.json`, `swiftui/asyncimage.json`. The exact path per row is in the CSV column `availability_source` (`DocC:<path>`) | `metadata.platforms[].introducedAt`: minimum OS per platform |
| RN-i | `ios-ipados-release-notes/ios-ipados-27-release-notes.json` | iOS and iPadOS 27.0 additions |
| RN-m | `macos-release-notes/macos-27-release-notes.json` | macOS 27.0 additions |
| RN-t | `tvos-release-notes/tvos-27-release-notes.json` | tvOS 27.0 additions |
| RN-w | `watchos-release-notes/watchos-27-release-notes.json` | watchOS 27.0 additions |
| RN-v | `visionos-release-notes/visionos-27-release-notes.json` | visionOS 27.0 additions |
| RN-x27 | `xcode-release-notes/xcode-27-release-notes.json` | Toolchain and resource-tool changes in Xcode 27 |
| RN-x271 | `xcode-release-notes/xcode-27_1-release-notes.json` | Xcode 27.1 (stable): Mac Catalyst known issues only; no SDK API additions listed |
| RN-x272 | `xcode-release-notes/xcode-27_2-release-notes.json` (beta 3) | Xcode 27.2 beta |
| RN-i272, RN-m272, RN-t272, RN-w272, RN-v272 | `<platform>-release-notes/<platform>-27_2-release-notes.json` (iOS and iPadOS beta 4, macOS beta 4, tvOS beta 3, watchOS beta 4, visionOS beta 4) | 27.2 beta additions |
| S | INIX-002 matrix and INIX-001 audit (see above) | Versions, triples, Intel decision, absent-platform findings |

Fetch note: `ios-ipados-27_1-release-notes.json` returns HTTP 404. Apple's index lists only the 27 and 27.2 iOS/iPadOS notes, so there is **no separate iOS 27.1 release-notes page**. The Xcode 27.1 SDK ships iOS 27.1 (S) but its additions are not enumerated by the sources above, except the items found in RN-i272 (UIKit default layout margins on 27.1 and later).

## 2. Cell vocabulary (CSV platform columns)

Columns: `iOS, iPadOS, macOS, tvOS, watchOS, visionOS, macCatalyst`. `macCatalyst` is extra, because 6.INIX-033 needs it; it is not counted among the six required platforms.

| Cell | Meaning |
|---|---|
| `<version>` such as `15.0` or `27.0` | Minimum OS that has it. From DocC `introducedAt`, or for new-in-27 rows from the platform release note that lists it (the note's SDK version). `27.1` and `27.2 beta` are used where a source says so. |
| `unavailable` | The platform is absent from the DocC platform list for that framework or symbol page, or an override states it. This is an **Apple platform fact** and is separate from implementation status. DocC absence is a metadata signal, not a compile proof. |
| `unverified` | No source checked. This cell is open work. It is **not** a claim of unavailability. For new-in-27 rows, a platform whose own 27 release note does not list the item is `unverified`, not `unavailable`. |

Precedence for each cell: row override (from release notes or a stated rule) first; then DocC. For new-in-27 rows the DocC value is used only to mark `unavailable` (framework page lacks the platform); available platforms stay `unverified` unless a note gives the version, because DocC pages for new members are often the parent type with an older minimum.

Rows whose kind is `resource`, `build-tool`, `policy` or `capability` often have no DocC page. Their platform cells are `unverified` unless an override applies; applicability to each platform is itself undecided and later rows must record it.

### Other columns

| Column | Meaning |
|---|---|
| `id`, `kind` | Stable row id; kind is `api`, `resource`, `entitlement`, `build-tool`, `policy` or `capability` |
| `new_in_27` | `yes` when introduced or changed incompatibly in the 27.x SDKs per a release note |
| `required_resource_compiler_or_entitlement` | Tool or entitlement or Info.plist key a build needs, `none` if none identified |
| `owning_row` | `<epic>.<id>` scaffold row that must exercise it. New-in-27 API rows are owned by `5.INIX-028` (current-release canaries) or by the platform scaffold named for AppKit/visionOS/tvOS specifics |
| `assertions_needed` | Pipe list from `compile`, `link`, `package`, `runtime`. `runtime` means a device run, never implied by compile |
| `implementation_status` | `not_implemented` on every row. No scaffold, probe or Linux build exists in the repository. The existing iNIX iOS path runs on macOS over SSH (INIX-001) and does not count |
| `evidence_status` | `untested` on every row |
| `availability_source` | `DocC:<path>`, `release-notes-27`, `none` |
| `notes` | Scope, caveats, known issues |

## 3. Unavailable on platform versus not yet implemented

These are different facts and are kept in different places.

- **Unavailable on platform**: an Apple fact, held in the six platform columns as `unavailable`. Example: `appkit` is `unavailable` on iOS, tvOS, watchOS and visionOS; `trustinsights` lists only iOS and iPadOS among the six. A scaffold must assert that an unavailable symbol is rejected (row 6.INIX-034), never silently fall back to iOS.
- **Not yet implemented**: an iNIX status, held in `implementation_status`. Every row is `not_implemented`. This covers both applicable and unavailable cells: nothing is claimed as working anywhere. Also not implemented: any Linux-side resource compiler (actool, ibtool, momc, coremlc, metal, xcstringstool, realitytool, ba-package), signing, notarisation or upload path.
- **Unverified**: neither of the above is known. Those cells stay visible.

## 4. Coverage by row

Counts are per platform column over all 132 rows (CSV is the source of truth).

| Platform | Version cell | `unavailable` | `unverified` |
|---|---|---|---|
| iOS | 88 | 14 | 30 |
| iPadOS | 88 | 14 | 30 |
| macOS | 71 | 24 | 37 |
| tvOS | 60 | 28 | 44 |
| watchOS | 52 | 42 | 38 |
| visionOS | 73 | 17 | 42 |
| macCatalyst (extra) | 56 | 14 | 62 |

New-in-27 rows: 53 (40 api, 7 build-tool, 4 policy, 1 resource, 1 entitlement). Of those, cells carrying a 27.x version: iOS 35, iPadOS 36, macOS 24, tvOS 15, watchOS 11, visionOS 20, macCatalyst 3.

Rows per owning scaffold: 5.INIX-023: 8; 5.INIX-024: 8; 5.INIX-025: 13; 5.INIX-026: 9; 5.INIX-027: 7; 5.INIX-028: 36; 6.INIX-029: 7; 6.INIX-030: 4; 6.INIX-031: 6; 6.INIX-032: 11; 6.INIX-033: 3; 6.INIX-034: 1; 7.INIX-035: 4; 7.INIX-036: 2; 7.INIX-037: 5; 8.INIX-039: 2; 8.INIX-040: 1; 8.INIX-041: 2; 8.INIX-042: 1; 8.INIX-043: 1; 8.INIX-044: 1. Row 7.INIX-038 (extended-platform capability matrix) has no owned rows; it consumes the 5.x and 7.x rows. The 5.INIX-028 rows are canary candidates: that row must select at least one per required platform and affected compiler feature from them.

## 5. Current-release-only (27.x) items

All from release notes dated by INIX-002 releases (Xcode 27.1: 2026-10-15; Xcode 27.2 beta 3: 2026-10-14; iOS 27.2 beta 4: 2026-10-13). Examples with the platforms their notes list:

- SwiftUI, listed on all five of iOS/iPadOS, macOS, tvOS, watchOS, visionOS: new `@State` macro implementation (back-deploys to iOS 17 aligned OSes), `AsyncImage` HTTP caching and `asyncImageURLSession`, `TabsPickerStyle`, `TextInputBorderShape`, `concentricCornerRadii`, data-item `alert`/`confirmationDialog` (back-deployed to iOS 15, macOS 12, tvOS 15, watchOS 8, visionOS 1).
- SwiftUI document model (`ReadableDocument`, `WritableDocument`, `Document`, multi-document `fileExporter`): iOS, macOS, visionOS notes only.
- System `Stat`: all five platform notes. VideoToolbox low-latency scaler/interpolation: iOS, macOS, tvOS, visionOS.
- StoreKit subscription Bundles/Suites and managed volume purchase values: all five. Offer-code `VerificationResult`: iOS, macOS, visionOS.
- UIKit: `UIScene.extendStateRestoration` (iOS, tvOS, Catalyst, visionOS); mandatory scene-based life cycle (apps fail to launch otherwise); launch screen Info.plist key required for iOS/iPadOS apps built with the 27.0 SDK (App Store rejects when it starts accepting 27.0-SDK builds); `navigationBarMinimization`; `NSTextTable` for UIKit.
- AppKit (macOS only): `NSRefreshController`, `NSTextSelectionManager`, toolbar/segmented `role`, hot-corner presentation option. DiskImageKit (macOS).
- Entitlement/capability: `com.apple.developer.background-tasks.continued-processing.inference` (Core AI, background Neural Engine; iOS and macOS notes); TrustInsights (iOS note, requires entitlement and network); `arm64e.x1` slice (iOS, macOS, watchOS notes; tvOS and visionOS validity unverified; known App Store upload issue with automatic signing on Tahoe 26.6).
- Build tools (Xcode 27): Swift 6.4; `ld64` removed (`-ld_classic` unsupported); Interface Builder `toolchain` compile mode (no simulator needed); Icon Composer 2.0; Background Assets localised packs and `ba-package`; Swift dependency scanner requires unique Clang module names; C++ interop additions.
- 27.1 / 27.2 beta: iOS 27.1 default `UIView` layout margins become zero; `AppTrackingTransparency` expanded prompt (iOS 27.2 beta; selector renamed twice across betas, so the final spelling is unstable and the row must be re-read at execution); JSON `.xcproj` project format (Xcode 27.2 beta 2 and later); Mac Catalyst builds cannot use iOS 27.1-specific APIs (known issue in 27.1 and 27.2 beta 3; wrap in `#if !targetEnvironment(macCatalyst)`); macOS, watchOS, tvOS and visionOS 27.2 SDKs wrongly accept 27.1 as a deployment target.
- Deprecations tracked as rows: On Demand Resources (use Background Assets), `FileDocument`, `canOpenURL:`, `WKExtension`, original MetricKit `MX*` types.

Stable versus beta lanes are separate: the `27.2 beta` marker appears in the cell, not mixed with 27.0 cells. The only 27.2-sourced rows are `att-expanded` and `uikit-layout-margins-271` (27.1 behaviour reported in the 27.2 notes) and `xcproj-json`.

## 6. Explicit exclusions

1. **No claim of exhaustive Apple API coverage.** The matrix is a finite set of probes (132 rows). Frameworks not listed are out of scope; adding one needs an explicit decision (TASKS.md coverage rule).
2. **Release-note scope only.** Current-release rows come from the Xcode and platform 27, 27.1 and 27.2 release notes. Apple's per-symbol "What's new" pages and Swift evolution proposals were not swept, so symbols that never appear in release notes are absent.
3. **Excluded by decision, with reason:** Apple Intelligence and Private Cloud Compute features, Siri and Dictation behaviour, Health app redesign, AirPort Utility, Weather Highlights, Fitness+, Wallet and Digital ID, Safari, Mail, Messages, Clock, Finder, Files, Hearing Test and other first-party app or system-service notes (no third-party SDK surface); DVDPlayback (removed from the macOS 27 SDK); Rosetta, Gatekeeper `spctl`, CoreStorage and TCC changes (host behaviour, not an app API); Xcode IDE-only features (Previews, Instruments, Device Hub, Coding Intelligence, MCP tools, Source Editor, themes, Organizer); C++ standard library changes beyond the interop row; Swift Testing and Swift Package Manager `swift test` options (host test runner, not app APIs; XCUIVoiceOverService is kept).
4. **Excluded as not releasable in 27.0:** RealityKit Gaussian Splat Component API ("will be available in an upcoming release"). It stays as a visible row with no assertions (`realitykit-gaussian`) so it is not forgotten.
5. **Excluded platforms and targets:** DriverKit, CarPlay (simulator unsupported, per 27.2 notes) and the iPhone Duo device/simulator runtime are not covered by any epic 5 to 8 row. Mac Catalyst is a supplement column, not a required platform.
6. **Excluded evidence:** no compile, link, package, signing or runtime result exists for any row. A row with a version number is not a pass.
7. **macOS Intel (x86_64):** one policy row (`arm64e-rosetta-intel`); decision stays as in INIX-002 (optional, arm64 required). No other x86_64 rows.
8. **Licensing, credentials and account access:** out of scope (task rule). Entitlement and service rows record dependencies only; their end-to-end assertions (APNs, CloudKit, StoreKit, Store upload) need account fixtures and are not substituted by mocks.

## 7. Gaps and limits

- Minimum versions for pre-27 rows rely on DocC `metadata.platforms`. DocC can omit a platform for a framework whose symbols exist only on a subset, and the framework page minimum can differ from an individual symbol's. Symbol-level cells for modifiers on large types (for example `digitalCrownRotation`, `toolbarVisibility`) point at the parent type page and are not symbol-exact; the `notes` column says where.
- `sqlite3` (system library), `icon-composer`, `mediasharing-ext`, `tv-brand-assets`, `reality-assets` and all `capability` / `policy` / `build-tool` / `resource` rows lack a DocC page, so most platform cells are `unverified`.
- `arm64e.x1` on tvOS and visionOS and `arm64_32` on watchOS 27: carried over as unverified from INIX-002.
- `macCatalyst` cells are mostly `unverified`: the 27 notes rarely name Catalyst.
- Hardware, permission-prompt and service behaviour (location, Bluetooth, motion, camera, APNs, CloudKit, StoreKit) are runtime-only on Apple devices and must remain separate assertions.
- Release notes change during betas; revalidate the 27.2 beta rows at execution time, and any 27.1 additions not yet published as release notes.

## 8. Reproduction

The CSV was generated by a one-off script (not committed) from the row definitions plus live DocC fetches on 2026-10-17 from an x86-64 Linux host (`curl`/Python, no Apple software). Re-fetching a `DocC:<path>` from the CSV with the base URL in section 1 reproduces the platform minimums. Parsing: `python3 -c "import csv; list(csv.DictReader(open('docs/research/inix-003-api-inventory.csv')))"`.
