# INIX-572: SwiftUI `#Preview` on Linux, and plugin servers for tvOS, visionOS and watchOS

Task: 3.INIX-572. Date 2026-10-30. Follows 3.INIX-556 (`inix-556-kit-preview-macro.md`, follow-ups 1 and 2).

## 1. Gaps first

- `#Preview(arguments:)` (`PreviewsMacros.SwiftUIViewGroup_1`) exists only in the Xcode 27 SDK. Xcode 26.0 has no such overload: Apple's
  compiler stops with `no exact matches in call to macro 'Preview'` and expands nothing (run 41042743593, Xcode 26 job). Linux builds against
  the Xcode 27 SDK, so in the Xcode 26 form (`--previews-xcode 26`) it still expands the macro, with the two Xcode 26 words. There is no Apple
  Xcode 26 text to compare that with. This is explained, not refused: the macro is reachable only through the Xcode 27 SDK.
- `@Previewable` inside a `#Preview(arguments:)` body is refused with a diagnostic: Apple's text for that shape was not captured.
- `@available` before `#Preview`: the shapes in section 3 are measured and equal. Other platforms (anything but iOS, macOS, tvOS, visionOS,
  watchOS, macCatalyst and the application-extension platforms) and labelled arguments other than `introduced:` after a platform
  (`@available(iOS, deprecated: 18.0)`) are refused with a diagnostic. Only macCatalyst and iOSApplicationExtension of the
  no-floor platforms were measured; the other application-extension platforms are treated the same way.
- One platform in two attributes (`@available(iOS 18, *) @available(iOS 19, *)`) gives the higher version, which in the fixture is also the
  later one; the two readings were not told apart.
- `@State` nested expansions: the Xcode 27 SDK declares SwiftUI's `@State` as a macro, so on Linux the `@State` properties of the
  `@Previewable` wrapper also expand, and the Linux frontend dumps those expansions. Apple's text has none of them, for Xcode 26 (property
  wrapper) and for Xcode 27 alike. `expand572.sh` leaves them out of the Linux side (they come from the SDK's `State` macro, not from
  `PreviewsMacros`); the `PreviewsMacros` expansions are compared in full.
- No corpus project gives evidence yet. Maccy, NetNewsWire and wikipedia-ios use SwiftUI `#Preview` but stop at the packages stage of
  3.INIX-537, before any Swift is compiled. The evidence is the fixture `examples/previews-kit`, which also compiles to an object on Linux
  (`-wmo -c`).
- Previews are only expanded and type-checked. Nothing renders them on Linux (no Xcode Previews agent).

## 2. Change

- Plugin servers for tvOS, visionOS and watchOS. These platforms come from the Xcode 27 SDK extraction, not from the xtool bundle, so
  before this row their `Developer` had no `usr/lib/swift/host/plugins` and no `swift-plugin-server`, and every Apple macro failed there with
  `plugin for module 'PreviewsMacros' not found`.
  - `make_swift_sdk.py --xcode-sdks` writes `extra-platforms/<P>/Developer` in the bundle: the extraction's entries linked, the plugin
    markers copied from the bundle's iPhoneOS plugin directory, and `usr/bin/swift-plugin-server`, a relative link to the bundle's
    `OpenAppleMacrosServer`. It refuses an extraction that already has `usr`.
  - `make_developer_dir.py` links an extra platform's `Developer` to that directory when the bundle has it.
  - `make_macro_bundle.py` shadows those platforms as it does the bundle's own, so `macro_dispatch.py` serves them too.
- `PreviewsMacros.SwiftUIView` (`#Preview` with a SwiftUI body, with or without `@Previewable`) and `PreviewsMacros.SwiftUIViewGroup_1`
  (`#Preview(arguments:)`) in `scripts/apple-macros/Sources/PreviewsMacros`, registered in `AppleMacrosPlugin` and routed there by
  `make_macro_bundle.py` (`TYPES`). The xtool server's expansion of `SwiftUIView` was empty, so a SwiftUI preview registered nothing on Linux.
- `PreviewExpansion.swift` holds the registry type shared with `KitViewMacro` (3.INIX-556) and the labelled `body:` form, which
  `KitViewMacro` used to refuse.
- `scripts/apple-macros/oracle572.sh` (Mac, `apple-tools-oracle` mode `preview572`, Xcode 26 and Xcode 27 jobs) and
  `scripts/apple-macros/expand572.sh` (Linux) run the same `swiftc -typecheck -Xfrontend -dump-macro-expansions` over every fixture of
  `examples/previews-kit`. `expand572.sh` compares every expected file, and a file it has no command for counts as a failure. It replaces
  `expand556.sh`.

## 3. Apple's expansion

Xcode 26.0 (17A324) and Xcode 27.0 (27A266a). Xcode 27 writes the Xcode 26 text plus two words, `nonisolated struct` and
`@MainActor static func makePreview()`, for every fixture below, as for `KitViewMacro`.

- The registry type is the one of `KitViewMacro`: `@available(iOS 17.0, macOS 14.0, tvOS 17.0, visionOS 1.0, watchOS 10.0, *)`, `fileID`,
  `line`, `column`, and `makePreview()` calling `DeveloperToolsSupport.Preview(<the macro's arguments as written>)`.
- `SwiftUIView`, no `@Previewable`: the `Preview` closure declares
  `func __b_buildView(@SwiftUI.ViewBuilder body: () -> any SwiftUI.View) -> any SwiftUI.View { body() }` and returns
  `__b_buildView <the body closure as written>`, 12 columns in.
- `SwiftUIView` with `@Previewable`: the closure declares `struct __P_Previewable_Transform_Wrapper: SwiftUI.View`. Its properties are
  the `@Previewable` declarations without that attribute, separated by an empty line. Its `var body: some SwiftUI.View` holds the other
  statements, as written, comments included, 4 columns further right. A statement written on the line of the previous token
  (`{ @Previewable @State var n = 0; Text("\(n)") }`) starts a new line. The closure returns `__P_Previewable_Transform_Wrapper()`.
- Labelled `body:` (`#Preview("Name", body: { ... })`, UIKit, AppKit and SwiftUI): the argument list is kept as written and the `body:`
  argument becomes the wrapped closure: `DeveloperToolsSupport.Preview("Name", body: { ... })`. The formatting pass moves a one-line closure
  inside that body 12 columns further than in the trailing form; `KitViewMacro` writes its builder's `buildBlock` on one line, as Apple does,
  so that the text stays equal.
- `@available` before the macro (any of the types), measured in `Availability.swift`, `AvailabilityMore.swift` and
  `ArgumentsAvailability.swift`: the call goes one level in, under
  `if #available(<condition>) { ... } else { throw DeveloperToolsSupport.PreviewUnavailable() }`. The condition merges the platform
  versions of every `@available` attribute, sorted by platform name, followed by `*`. A version gets a minor component when it has none
  (`18` gives `18.0`; `18.2.1` stays), `@available(iOS, introduced: 18.0)` counts as `iOS 18.0`, and versions at or below the registry
  type's floor (iOS 17.0, macOS 14.0, tvOS 17.0, visionOS 1.0, watchOS 10.0) are left out. With none left there is no `if`, as for
  `@available(iOS 17, *)` in 3.INIX-556. macCatalyst and iOSApplicationExtension have no floor and stay. An attribute that starts with `*`
  (`@available(*, deprecated)`) adds no condition and is repeated, as written, on the registry type, after its own `@available`.
- `SwiftUIViewGroup_1` (Xcode 27 SDK, iOS 26.0, macOS 27.0, tvOS 26.0, watchOS 26.0, visionOS 26.0 and later): no local function. The
  call is `DeveloperToolsSupport.Preview(<arguments as written>) <the body closure as written>`, the closure moved right by 8 columns;
  the formatting pass breaks a one-line closure.

## 4. Gate: expansion text

`expand572.sh` against Apple's text in `examples/previews-kit/expected/xcode26` and `xcode27`. Linux output:
`.data/DynacomSolutions/iNIX/inix-572/linux-expansions`. Exit 0: every file equal.

| Fixture | Targets | Expansions | Xcode 26.0 | Xcode 27.0 |
|---|---|---|---|---|
| `SwiftUIPreviews.swift` | iOS 17.0 sim, macOS 14.0, tvOS 17.0 sim, watchOS 10.0 sim, visionOS 1.0 sim | 10 each | equal | equal |
| `Labelled.swift` | the same 5 | 6 (iOS, tvOS, visionOS), 4 (macOS), 3 (watchOS) | equal | equal |
| `SwiftUIPreviewable.swift` | iOS 17.0 sim | 5 (+ nested `@State`, section 1) | equal | equal |
| `UIKitPreviews.swift` | iOS 17.0 sim, iOS 26.0 sim, tvOS 17.0 sim, visionOS 1.0 sim | 9 each | equal | equal |
| `UIKitMisplaced.swift` | iOS 17.0 sim | 2 | equal | equal |
| `AppKitPreviews.swift` | macOS 14.0 | 5 | equal | equal |
| `Availability.swift` | iOS 17.0 sim, macOS 14.0, watchOS 10.0 sim | 6, 6, 5 | equal | equal |
| `AvailabilityMore.swift` | iOS 17.0 sim, macOS 14.0 | 8 each | equal | equal |
| `SwiftUIArguments.swift` | iOS 17.0 sim (Apple: availability errors), iOS 26.0 sim, macOS 26.0 (Apple: macOS 27.0 errors) | 4 each | no overload (section 1) | equal |
| `ArgumentsAvailability.swift` | iOS 17.0 sim, iOS 26.0 sim | 5 each | no overload (section 1) | equal |

tvOS and visionOS were refused on Linux before this row (3.INIX-556 section 1); they are now equal.

Shapes: everything of 3.INIX-556; SwiftUI bodies with no arguments, a name, a name with `"` and `\`, traits, a name and two traits, several
views with a comment and a nested one-line closure, a `let` statement, a one-line body, `@available` before the macro, the macro in a type
and in a function; one and two `@Previewable` declarations,
with traits, with other statements and a comment, labelled, and on one line; the labelled `body:` form with a name, with traits and without
arguments, for UIKit, AppKit and SwiftUI; `#Preview(arguments:)` with a name, with traits, a multi-statement body with a comment, a one-line
body, and the labelled form.

Mac runs (`apple-tools-oracle`, mode `preview572`): 41024572414 (first fixtures, both Xcodes), 41033052019 (the extended fixtures),
41042743593 (the `arguments:` fixtures), 41044883850 (`@available`), 41049669535 (more `@available` shapes). In every run the Xcode 27
text is the Xcode 26 text plus the two words, wherever Xcode 26 expands at all.

Refusals, checked by hand on Linux: `@available(iOS, deprecated: 18.0)`, `@available(linux 1, *)` and `@Previewable` in a
`#Preview(arguments:)` body each give one `PreviewsMacros.<type> (Linux plugin, 3.INIX-572): ... is not supported` error.

All the fixtures with SwiftUI, labelled and `@available` previews also compile to one object on Linux
(`swiftc -wmo -c -parse-as-library`, iOS 26.0 simulator).

## 5. Follow-ups

1. Corpus evidence for SwiftUI `#Preview` once Maccy, NetNewsWire or wikipedia-ios get past the packages stage (3.INIX-537).
2. `@Previewable` in a `#Preview(arguments:)` body: capture Apple's text, then implement.

## 6. Reproduce

1. Build the plugin: `swift build -c release` in `scripts/apple-macros`.
2. `make_swift_sdk.py ... --xcode-sdks <extraction>`, then `make_macro_bundle.py --bundle <that> --plugin <plugin> --out SDKS/darwin.artifactbundle`,
   then `make_developer_dir.py --bundle SDKS/darwin.artifactbundle --out DEV --stubs --xcode-sdks <extraction>`.
3. `scripts/apple-macros/expand572.sh SDKS/darwin.artifactbundle DEV OUT` (both forms; exit 0 when every file is equal).
4. Mac: dispatch `apple-tools-oracle` with `mode=preview572`.
