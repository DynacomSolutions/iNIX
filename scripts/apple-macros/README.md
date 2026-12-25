# apple-macros: Linux host plugin for Apple's proprietary macro modules

Task 3.INIX-085. Research note: `docs/research/inix-085-apple-macros.md`.

One SwiftSyntax plugin executable (Linux x86-64) that serves four macro modules named exactly as in the Xcode 27 SDK
interfaces (`#externalMacro(module:type:)`): `SwiftDataMacros`, `TipKitMacros`, `AppIntentsMacros`, `FoundationMacros`.
3.INIX-556 adds one type of a fifth module, `PreviewsMacros.KitViewMacro` (UIKit and AppKit `#Preview`); `macro_dispatch.py` sends only
that type here, the rest of `PreviewsMacros` stays with the xtool bundle's server (`docs/research/inix-556-kit-preview-macro.md`).
3.INIX-572 adds the SwiftUI `#Preview` types `PreviewsMacros.SwiftUIView` (with `@Previewable`) and `PreviewsMacros.SwiftUIViewGroup_1`
(`#Preview(arguments:)`), routed here the same way (`docs/research/inix-572-swiftui-preview-macro.md`).
The compiler looks a macro up as `<module>.<type>`, so each macro type sits in a Swift module of that name.

Load it with:

    -load-plugin-executable <path>/AppleMacrosPlugin#SwiftDataMacros,TipKitMacros,AppIntentsMacros,FoundationMacros

Listing `FoundationMacros` makes the explicit plugin win over the toolchain's stock `libFoundationMacros.so`
(`negatives/control-oss-predicate.swift` shows the stock macro failing).

Layout:

- `Sources/FoundationMacros`: `PredicateMacro.swift` and `BundleMacro.swift` copied unmodified from swift-foundation
  `swift-6.4.1-RELEASE` (3b9d8f42b7923a7c1ae9ce20f3b05d1facac334e), Apache-2.0 with Runtime Library Exception
  (`LICENSE.md`). The only change is the build setting `-DFOUNDATION_FRAMEWORK` in `Package.swift`, which makes the
  macro name `Foundation` instead of `FoundationEssentials` (Apple's own build uses that condition).
- `Sources/SwiftDataMacros`, `TipKitMacros`, `AppIntentsMacros`: written for this task from the public `.swiftinterface` files only.
- `Sources/PreviewsMacros`: `KitViewMacro`, written from the interfaces and Apple's expansion text (`oracle556.sh`, `expand556.sh`, 3.INIX-556);
  `SwiftUIView` and `SwiftUIViewGroup_1` and the shared `PreviewExpansion` (`oracle572.sh`, `expand572.sh`, 3.INIX-572). `expand572.sh`
  covers every fixture of `examples/previews-kit` and replaces `expand556.sh`.
- `build-fixture.sh`: builds the plugin, then `examples/apple-macros` for an Apple SDK.
- `negative.sh` + `negatives/`: bad macro uses; each file's first line is the expected diagnostic.
- `gen_schema_requirements.py`: regenerates `Sources/AppIntentsMacros/SchemaRequirements.swift` (3.INIX-097) from Apple's public schema documentation.
- `MACROS_SCRATCH=<dir>` redirects the scratch directory of `build-fixture.sh`, `negative.sh` and `run-all.sh`.
- `run-all.sh`, `make_evidence.py`: clean rebuild of every cell, then the evidence record.

swift-syntax is pinned `exact: "604.0.0"` (revision 050f1a346fbbac0ca2cfb15a95274f7bd1cf0ccf, the swift-6.4.1-RELEASE tag).

sha256 of the copied upstream files:

    58f8712f9eb4014165946828131d570c3477342fe12dbb8d0864274c7f53de95  Sources/FoundationMacros/PredicateMacro.swift
    098539845e647f99b35c6ce7e997f87b2f9ea0d025fd3236d8f0c0948ac91c2d  Sources/FoundationMacros/BundleMacro.swift
