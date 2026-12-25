# INIX-554: offline inputs for the corpus builds (SwiftPM binary artefacts, PlistBuddy)

Task: 4.INIX-554. Date 2026-10-30. Follows 3.INIX-537 (`inix-537-corpus-builds.md`, #556, follow-ups 6 and 7), which this branch contains. No claim of complete Xcode compatibility is made here.

## 1. Gaps first

- **The corpus build count goes from 1 to 2 of 22.** `lottie-ios` `Example (Multiplatform)` (iOS simulator) now builds; stats `LaunchAtLogin` still builds. No other target moved to built. Evidence: `docs/research/artifacts/inix-554-corpus-build.json`.
- **Maccy `Maccy` and NetNewsWire `NetNewsWire` (macOS) get past the Sparkle download and through planning, and then stop at the next missing tool:**
  - Maccy: Swift Build's `builtin-copyStrings --outputencoding UTF-16` fails on Linux, with `failed to encode .strings file as UTF-16` (the `Settings` package's `zh-HK`/`zh-hant` `Localizable.strings`).
  - NetNewsWire: the actool stand-in reports `unsupported catalogue version '1.2'`.
  - In the first full run of this row, both stopped earlier, at Swift Build reading the Sparkle Mach-O in `Sparkle.xcframework` (`Cannot open file handle … (SWBUtil.BinaryReaderError error 1.)`, in `MachOInfo`). 3.INIX-553 then installed patch 0014 in `toolchains/swift-build-patched` (Mach-O slice architecture and platform without Darwin APIs) during this row. In the run on the merged head, `ProcessXCFramework … Sparkle.xcframework … macos` succeeds.
- **NetNewsWire `NetNewsWire-iOS` stops where Xcode stops too:** `cannot find 'SecretKey' in scope`. The maintainers generate `Modules/Secrets/Sources/Secrets/SecretKey.swift` by hand from `SecretKey.swift.gyb` (`buildscripts/updateSecrets.sh`, API secrets from the environment), and it is in `.gitignore`. No build phase creates it. This is a missing input of the pin, of the same kind as the missing xcconfig files of ReactiveSwift and wikipedia-ios.
- **stats `Stats` runs its PlistBuddy Run Script and then stops at actool:** `unsupported input 'Stats.icon' (only .xcassets directories; .xcstickers and .icon are not supported)`. The input is an Icon Composer `.icon` (Xcode 26), which is actool stand-in coverage (3.INIX-537 follow-up 3).
- lottie `SizeTest` still stops on Linux at its `airbnb/swift` 1.2.0 manifest (`#error`). Its binary targets are fetched and checked, but SwiftPM rejects the manifest before it uses them.
- The PlistBuddy stand-in covers `Print`, `Set`, `Add`, `Delete`, `Save` and `Exit`, plus `-c`, `-x` and interactive input. `Help` and `-h` print the stand-in's own text, which is not compared with Apple's. Interactive mode is tested offline only, not against the Mac. `Copy`, `Merge`, `Import`, `Clear` and `Revert` are refused with `error: unsupported`. No corpus script uses them, and they were not compared with Apple's tool. Section 4 gives the oracle result.
- Package builds still clone every remote pin into one `PKGS/<identity>` folder. When two projects pin the same package at different revisions (Sparkle 2.10.0 for Maccy, 2.9.5 for NetNewsWire), the second clone replaces the first. The binary artefact store is keyed by checksum, so this does not affect the artefacts.

## 2. SwiftPM binary artefacts

- `scripts/xcodeproj-ingest/binary_artifacts.py`:
  - It reads `Package.swift` and `Package@swift-*.swift` of every package of the build as text: the local packages of the pin and each prefetched `Package.resolved` pin. **No manifest is evaluated on the host.**
  - A `.binaryTarget(name:url:checksum:)` counts when each argument is a string literal, or the name of a top-level `let`/`var` string constant. Sparkle writes `url: url` with `let url = "…/download/\(tag)/…"`, and `\(name)` interpolation of such constants is resolved.
  - Anything else is reported and stops the target with a reason. That covers a computed URL, a non-https URL and an `.artifactbundleindex`.
  - Comments are removed first, so a commented-out binary target does not count.
  - The checksum comes from the manifest. `Package.resolved` records source pins only, not binary targets.
- Fetch (host, `urllib`, https only, 1 GiB cap):
  - The archive is kept as `ARTS/<checksum>.zip` only when its sha256 equals the manifest checksum. That sha256 is what `swift package compute-checksum` reports and what SwiftPM compares.
  - If the checksum differs, or the request is redirected to a non-https URL, the partial file is deleted and the target stops with the reason.
  - An archive that is already in the store with the right sha256 is not fetched again.
- Hand-over to the sandbox:
  - SwiftPM 6.4.1 looks in its shared binary artefact cache before it downloads (`Workspace+BinaryArtifacts.swift`, `fetch`). That cache is `<cache-path>/artifacts/<key>`, where the key is the URL mangled by TSCUtility `spm_mangledToC99ExtendedIdentifier`: `[A-Za-z0-9_]` kept, everything else `_`, and a leading digit `_` too.
  - `corpus_build.py` copies the checked archives under that name into `work/pkg/cache/artifacts` and passes `--cache-path work/pkg/cache` to the sandboxed `swift-build`. SwiftPM checks the checksum again after the copy and extracts the archive into its scratch folder.
  - The build sandbox then gets `work/pkg` read-only, because the package PIF points at the extracted `.xcframework`.
  - SwiftPM's log shows each archive coming from the cache, for example `Fetched https://github.com/sparkle-project/Sparkle/releases/download/2.10.0/Sparkle-for-Swift-Package-Manager.zip from cache (0.60s)` (Maccy). There is no `NSURLErrorDomain` line, and the network namespace has only `lo`.
- Archives fetched for the corpus (sha256 = manifest checksum, all six equal):

| Package (pin) | Binary target | URL | sha256 |
|---|---|---|---|
| Sparkle 2.10.0 (Maccy) | Sparkle | `sparkle-project/Sparkle/releases/download/2.10.0/Sparkle-for-Swift-Package-Manager.zip` | `17e28312…fd959` |
| Sparkle 2.9.5 (NetNewsWire ×2) | Sparkle | `…/2.9.5/Sparkle-for-Swift-Package-Manager.zip` | `34b9b207…7a6c` |
| airbnb/swift (lottie Example) | swiftformat | `calda/SwiftFormat-nightly/releases/download/2025-12-20/SwiftFormat.artifactbundle.zip` | `0902054e…6fc0` |
| airbnb/swift (lottie Example) | SwiftLintBinary | `realm/SwiftLint/releases/download/0.55.1/SwiftLintBinary-macos.artifactbundle.zip` | `722a705d…a1d6` |
| airbnb/swift 1.2.0 (lottie SizeTest) | swiftformat | `nicklockwood/SwiftFormat/releases/download/0.51.8/SwiftFormat.artifactbundle.zip` | `69dcca93…d31d` |
| airbnb/swift 1.2.0 (lottie SizeTest) | SwiftLintBinary | `realm/SwiftLint/releases/download/0.48.0/SwiftLintBinary-macos.artifactbundle.zip` | `9c255e79…ba50` |

  The lottie Example needed SwiftLint as well as SwiftFormat. 3.INIX-537 saw only the first failed download.

## 3. What else changed to get past the downloads

- `to_pif.py`:
  - **Dynamic package products.** SwiftPM writes a `.library(type: .dynamic)` product as a `standard` target of product type `com.apple.product-type.library.dynamic` named `<product>-product`, not as a `packageProduct`. Before this change, NetNewsWire was refused: `uses package product RSParser, and no --packages PIF provides it`.
  - **Project xcconfig in a synchronized folder.** The project's own configurations were written after the extra file references had been added to the group tree. A project-level `baseConfigurationReferenceAnchor` (NetNewsWire's `xcconfig` folder) then named a reference that did not exist. Swift Build ignores such a reference silently, which here gave `SWIFT_VERSION '' is unsupported`. The order is fixed. `build_pif` now refuses any base configuration that names no reference in the group tree; the old order is refused with `xcconfig reference P0:F524 of P0 is not in the group tree`.
- `sandbox.sh`:
  - `/usr/libexec/PlistBuddy` is the stand-in, bound into a `--tmp-overlay` of the host's `/usr/libexec` that is then remounted read-only.
  - `--overlay DIR` among the read-only directories gives `DIR` a throwaway writable layer. `corpus_build.py` uses it for the pin's sources in the build step, because the stats Run Script writes a source `Info.plist`, as it does under Xcode. The host clone stays unchanged: `git status --porcelain` is empty in all 13 clones after the full run.
  - Everything else of the 3.INIX-537 sandbox is unchanged: no network, unprivileged, `CapEff` 0, and only the build's own folder is writable on the host.

## 4. PlistBuddy stand-in

- `scripts/swiftbuild/standins/plistbuddy.py` (stdlib only). Inputs are XML, binary and OpenStep property lists; the stats script reads a `project.pbxproj`.
- Entries are colon paths with or without the leading `:`. Command names are case-insensitive: stats writes `print`.
- With `-c`, the file is saved after the last command if any command changed it.
- The commands the corpus uses, all in stats `Stats` (`Set widgets extension version`):
  - `print :objects:<id>:buildSettings:MARKETING_VERSION` on `Stats.xcodeproj/project.pbxproj`;
  - `Set :CFBundleShortVersionString $MARKETING_VERSION` and `Set :CFBundleVersion $BUNDLE_VERSION` on `Widgets/Supporting Files/Info.plist`;
  - `Print CFBundleVersion` on `Stats/Supporting Files/Info.plist`.

  NetNewsWire's and wikipedia-ios's PlistBuddy lines are commented out or in CI-only scripts.
- Oracle: `scripts/swiftbuild/standins/plistbuddy_oracle.py` has 73 cases on our own fixtures (`examples/plistbuddy-fixtures`, and the pbxproj of `examples/xcodeproj-multi`). They are the corpus commands above, plus every value type, `-x`, error paths, binary and OpenStep input, missing files and unknown commands.
  - The cases ran with real `/usr/libexec/PlistBuddy` via `apple-tools-oracle` `mode=plistbuddy`, in two rounds (47 cases, then all 73):
    - `runner=xcode26` (`mac-vm-apple`, Xcode 26.0 17A324): runs 40967986682 and 40979760972;
    - `runner=xcode27` (`[apple-builder, apple-xcode27]`, Xcode 27.0 27A266a): runs 40967990489 and 40979764719.
  - Both runners report macOS 26.5 (25F71). PlistBuddy ships with macOS, not with Xcode, so the two captures come from the same tool version. They are byte-equal in all 73 cases.
  - The round-2 captures are `docs/research/artifacts/inix-554-plistbuddy-oracle-xcode26.json` and `-xcode27.json`. `selftest554.py` compares the stand-in with both on every CI run.
  - **Result: the stand-in equals PlistBuddy in all 73 cases.** In 70 cases rc, stdout, stderr and the file afterwards are byte-equal. The other 3 are whole-file `Print`s of a dictionary with more than one key (`print-all-info`, `print-all-types`, `print-root-colon`), where only the line order differs. PlistBuddy prints a dictionary in CFDictionary hash order; the stand-in prints it in file order. A `Print` of one entry, `-x` output and every saved file are byte-equal, keys sorted.
  - What the oracle showed, now in the stand-in:
    - The file is always written back as XML, including binary and OpenStep (pbxproj) input.
    - An entry error (`Print`, `Set` or `Delete` on a missing entry, `Set` on a container, `Add` of an existing key) goes to stderr. The later commands still run, the file is still saved, and the exit code is 1.
    - An unknown command, or an unknown or missing `Add` type, goes to stdout (`Unrecognized Command`, `Unrecognized Type: frob`). It stops at once with exit 1, and nothing is saved.
    - An integer or real without a leading number prints `Unrecognized Integer Format` or `Unrecognized Real Format` on stdout and changes nothing, with exit 0. A leading number is enough (`12abc` gives 12), as `strtol` reads it.
    - A bool is true only for `true`, `YES` or `1`; anything else gives false.
    - `Add` creates missing dictionaries on the way. `Exit` in a `-c` list still saves.
    - An integral real is written `<real>3</real>`; Python's plistlib would write `3.0`.
    - A date is printed as `Fri Jan 02 03:04:05 UTC 2026` with `TZ=UTC`, and a real as `1.500000`.
- In the sandbox, stats's Run Script `Set widgets extension version` completes (`PhaseScriptExecution … success`). The target then stops at actool (section 1).

## 5. Result per application target

The run is on the merged head (main with 3.INIX-537, 3.INIX-550 and 3.INIX-553 in it), with the pinned `swbuild` that carries 3.INIX-553 patch 0014 and a developer directory rebuilt from that head. The table comes from `docs/research/artifacts/inix-554-corpus-build.json`: 24 rows, 22 application targets and 2 projects refused at ingest. The `inix_537` field marks the rows whose first stop changed since the 3.INIX-537 table. Changed rows:

| Project | Target | 3.INIX-537 | Now | Why |
|---|---|---|---|---|
| lottie-ios | Example (Multiplatform) | SwiftFormat download | **built** | this row (binary artefacts) |
| Maccy | Maccy | Sparkle download | `failed to encode .strings file as UTF-16` (Swift Build `builtin-copyStrings`) | this row, then 3.INIX-553 |
| NetNewsWire | NetNewsWire | Sparkle download | actool: `unsupported catalogue version '1.2'` | this row (artefacts, dynamic products, project xcconfig), then 3.INIX-553 |
| NetNewsWire | NetNewsWire-iOS | Sparkle download | `cannot find 'SecretKey' in scope` (the pin lacks the generated file) | this row |
| stats | Stats | Run Script: `/usr/libexec/PlistBuddy: No such file or directory` | actool: `Stats.icon` not supported | this row (PlistBuddy) |
| lottie-ios | SizeTest | manifest `#error` | the same stop, after its four binary targets were fetched | - |
| Alamofire | watchOS Example WatchKit App | WatchKit stub copy | the deployment target 6.0 is below watchOS's 9.0 | 3.INIX-553 patch 0014 |
| Kingfisher | Kingfisher-watchOS-Demo | WatchKit stub copy | actool stand-in: `unsupported asset symbol generation for watchOS (INIX-141 stand-in)` | 3.INIX-553 |
| Charts | ChartsDemo-iOS | deployment target 12.0 | deployment target 13.0 | 3.INIX-550 settings (main) |

## 6. Follow-ups

1. Swift Build on Linux: `builtin-copyStrings --outputencoding UTF-16` (Maccy's `Settings` package). Maccy is next behind it.
2. actool stand-in: Icon Composer `.icon` input (stats `Stats`) and catalogue version 1.2 (NetNewsWire), with the other actool coverage of 3.INIX-537 follow-up 3.
3. Corpus pins that need a generated input (NetNewsWire `SecretKey.swift`, ReactiveSwift and wikipedia-ios xcconfig): record them as refused at ingest with the reason, or supply a placeholder input, which would be decided per pin.
4. `PKGS` per revision, not per identity, so two projects pinning one package at different revisions do not re-clone each other's checkout.

## 7. Reproduce

1. Set up the 3.INIX-537 environment (its section 7): Swift SDK copy, developer directory, clones under `SRC`.
2. Run `python3 -I scripts/xcodeproj-ingest/corpus_build.py examples/xcodeproj-corpus/pins.json SRC OUT --sdks SDKS --pkgs PKGS [--artifacts DIR] --ro …` from `/`. The binary artefacts land in `--artifacts` (default `PKGS.artifacts`).
3. `python3 -I scripts/xcodeproj-ingest/binary_artifacts.py fetch STORE PKGDIR …` fetches and checks the binary targets of given package folders on their own.
4. PlistBuddy oracle: dispatch `apple-tools-oracle` with `mode=plistbuddy` and `runner=xcode26` or `xcode27`. Decode the capture with `scripts/xcodeproj-ingest/corpus_fetch.py RUN_ID DIR`. Then run `python3 -I scripts/swiftbuild/standins/plistbuddy_oracle.py compare DIR/plistbuddy-oracle.json <(run stand-in)`.
