# macro-oracle

Differential oracle for `ingest.py` (3.INIX-082): a small executable that drives swift-build's real macro resolver
(`SWBMacro`: `MacroConfigFileParser`, `MacroValueAssignmentTable`, `MacroEvaluationScope`).
`main.swift` is the only file we own; the resolver is upstream swiftlang/swift-build, base commit
`495f7280b7d9a2eba9230d016c1b3d97bd10b2a6` (the INIX-077 checkout carries two SWBCore patches that do not touch SWBMacro).

Build (Linux, Swift 6.4.1; needs the swift-build dependency checkouts, so reuse the INIX-077 build directory):

1. Copy the swift-build checkout, add `Sources/macro-oracle/main.swift` from here.
2. In its `Package.swift` add before the `SWBMacro` target:
   `.executableTarget(name: "macro-oracle", dependencies: ["SWBMacro", "SWBUtil"], swiftSettings: swiftSettings(languageMode: .v6)),`
3. `swift build -c release --product macro-oracle --build-path <copy of the INIX-077 swb-build dir> --disable-sandbox`

Use: `python3 -I scripts/xcodeproj-ingest/oracle_diff.py --oracle <binary> --record` rewrites
`examples/xcodeproj-fixtures/oracle/expected.json` and fails on any difference. CI runs the offline half through `selftest.py`.
