# INIX-301: iOS app run path and `-parse-as-library` against Xcode

Oracle: the `mac-vm-apple` runner, **Xcode 26.0 (17A324), not Xcode 27**, macOS 26.0. Run 39635991919, dispatched from the branch with `xcodebuild-oracle.yml -f suite=run-path`. The job copies `examples/xcodeproj-fixtures`, builds the `App` target (iphonesimulator, Debug, arm64, unsigned) twice and prints the captures between markers: once as is (`App/main.swift`), once with `main.swift` replaced by `Entry.swift` holding an `@main` type.

## Findings

| Question | Xcode 26.0 result | Prior `ingest.py` | Verdict |
|---|---|---|---|
| `-parse-as-library` with `main.swift` | absent from the `swiftc -module-name App` command | absent | matches |
| `-parse-as-library` without `main.swift` (`Entry.swift`) | present (`... -F .../Debug-iphonesimulator -parse-as-library -c -j4 ...`) | present | matches |
| Run path of an iOS app with no `LD_RUNPATH_SEARCH_PATHS` | `otool -l` shows only `/usr/lib/swift` and `<BUILT_PRODUCTS_DIR>/PackageFrameworks` (the fixture uses a local package); no `@executable_path/Frameworks`; `-showBuildSettings` lists no `LD_RUNPATH_SEARCH_PATHS` | `@executable_path/Frameworks` | **wrong, fixed** |

`@executable_path/Frameworks` comes from the Xcode project template setting, not from the product type. A project that sets it keeps it through `ingest.py`; the Capacitor project does.

## Change

`scripts/xcodeproj-ingest/ingest.py`: the invented default is gone (`run_paths_source` is `none` when the setting is empty). `/usr/lib/swift` and `PackageFrameworks` are added by swiftc at link time and are not modelled (listed in `semantics_unverified`). `scripts/xcodeproj-ingest/selftest.py` expects no run path for the fixture and passes.

## Gaps

- Simulator, Debug, arm64 only; iphoneos and Release link lines were not captured (no signing here), and the set-run-path case is covered only by the existing offline layer test.
- Xcode 26.0, not 27.
- `scripts/capacitor/build.py` end to end was not rerun (needs Swift 6.4.1, SDKs, npm).
