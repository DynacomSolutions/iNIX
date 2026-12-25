# 3.INIX-122: generated asset and string symbol files against Xcode 26.0

Result: `GeneratedAssetSymbols.swift` and `GeneratedStringSymbols_*.swift` written by the Linux stand-ins (`scripts/swiftbuild/standins/symbols.py`, called by `actool.py` and `xcstringstool.py`) are byte-equal to Xcode 26.0 (17A324) for the forms below; every other form fails with `error: unsupported ...` instead of a guess. Xcode 27 is not covered: 4.INIX-106 repeats the oracle (runner pending).

## Oracle

`actool-oracle.yml` scopes `symbols122` (run 40174882463) and `symbols122b` (run 40191746781), `mac-vm-apple`, Xcode 26.0. Inputs: `examples/symbols-oracle` (`names`, `collide`, `kinds`, strings) and `examples/symbols-oracle/probe2` (written by `make_symbol_probes.py`). Outputs: `examples/symbols-oracle/oracle` (README there); tests: `scripts/swiftbuild/standins/selftest122.py` (manifest id `swiftbuild-standins-selftest122`). Also run: `actool` on every fixture asset alone, a matrix of platform and deployment target, and `xcodebuild` on two SwiftPM packages.

## What the old files got wrong (written from memory in 3.INIX-078)

- Swift Build passes `--generate-swift-asset-symbol-extensions NO`. The file then has no `AppKit`/`UIKit`/`SwiftUI` imports and no `Symbol Extensions` sections (flag absent or YES: 4 extension families, `#warning`s for names that clash with `UIColor.label` and the like).
- Entries sorted by leaf name (NFD, scalar order), each with a blank line after, namespaces (`provides-namespace`) as nested `enum`s placed where their first entry sorts; colours and images always both get a section; a deployment target below iOS 17, macOS 14, tvOS 17 or watchOS 10 switches to `ColorResource`/`ImageResource` with 11.0/10.13 availability plus a 2.8 KB backwards-deployment block; visionOS is always the new form. Platform and architecture make no other difference.
- Names: the words `Image` and `Color` at the end are dropped (`AccentColor` is `accent`), `TITLE CASE` is `TITLE_CASE`, `HTTPServer` is `httpServer`, `1st colour` is `_1StColour`, Swift keywords get backticks, a name that is already taken gets a `#warning` at its sorted place. `.symbolset` also gets an `ImageResource`; `.dataset` and app icons get none.
- Strings: only keys with `extractionState: manual` get a symbol; a catalogue without one gets an empty file; the default table `Localizable` puts `static var greeting` straight into `LocalizedStringResource` (there is no `.localizable`: `examples/swiftpm-resources` did not compile with Xcode), other tables get `enum <Table>`; keys with `%@`, `%lld`, `%f` become `static func name(_ arg1: String, ...)` with a `defaultValue`; the key's comment goes in the doc comment; keys sorted by bytes; keys whose symbol is taken twice get no symbol.

## Not reproduced (the stand-in fails)

Assets: extensions YES or absent; namespace ties and nested clashes; first words in capitals that are not the whole name (`ABC Def`); names that are not NFC; watchOS, visionOS and tvOS symbol files (their car writers write none). Strings: other specifiers, substitutions, repeated arguments, non-ASCII keys, keys starting with `_`, `self`, `type`, `protocol`, one-letter keys (Xcode drops `x`, reason not found).
Known oracle artefacts: macOS is case insensitive, so assets that differ only by case collapsed on the Mac; the `Icons2` namespace position in `probe2/namespaces` comes from such a merge and is left out of the test.

## Gate (4.INIX-018 matrix)

The only asset the matrix compares as equal keys and layout and the gate still refused was `ios/Variant-Platforms.imageset` (idioms `mac`, `tv`, `watch`, `car`, `vision` in an iOS catalogue); the gate now accepts those idioms for iOS platforms (macOS is unchanged). All other asset kinds are at "keys only", "write, keys differ" or "no write" in 018 and stay rejected.

## Left over

- Xcode 27 repeat: 4.INIX-106 (`symbols122` and `symbols122b` take `developer_dir`).
- Extension YES form with the conflict lists, nested namespace clashes, the remaining string forms above: more `probe2` rounds on any Xcode.
