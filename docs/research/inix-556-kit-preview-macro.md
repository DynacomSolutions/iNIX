# INIX-556: `PreviewsMacros.KitViewMacro` (UIKit and AppKit `#Preview`) on Linux

Task: 3.INIX-556. Date 2026-10-30. Follows 3.INIX-537 (`inix-537-corpus-builds.md`, follow-up 5), where Nuke's two app targets stopped with `OpenAppleMacros: Could not find macro 'KitViewMacro' in module 'PreviewsMacros' (from macro 'Preview')`.

## 1. Gaps first

- tvOS: the Linux expansion fails before the macro runs (`plugin for module 'PreviewsMacros' not found`). The AppleTVOS, AppleTVSimulator, XROS, XRSimulator, WatchOS and WatchSimulator platforms come from the Xcode 27 SDK extraction (`make_developer_dir.py --xcode-sdks`, 4.INIX-199), not from the xtool bundle, so they have no `usr/lib/swift/host/plugins` and no plugin server. This affects every Apple macro on those platforms (SwiftUI `#Preview` too), not only this one. Follow-up 1.
- Only the trailing-closure form is implemented. A body passed as a labelled `body:` argument is refused with a diagnostic; Apple's text for it was not captured.
- The other `PreviewsMacros` types (SwiftUI `#Preview`, `@Previewable`) stay with the xtool bundle's `OpenAppleMacrosServer`. Its SwiftUI `#Preview` expands to nothing, unlike Xcode; that is outside this row (follow-up 2).
- NukeDemo now compiles its previews and stops later, at the asset catalogue (`unsupported asset symbol generation with a single-size iOS app icon (INIX-351 stand-in)`), a tool gap that is not part of this row.

## 2. Where the macro lives

- `#Preview` with a `UIView`/`UIViewController` body (UIKit) or an `NSView`/`NSViewController` body (AppKit) is declared in `UIKit.swiftinterface` and `AppKit.swiftinterface` as `#externalMacro(module: "PreviewsMacros", type: "KitViewMacro")`.
- On Linux, the xtool bundle's `swift-plugin-server` is `OpenAppleMacrosServer` (3.INIX-016), a closed binary in `~/.swiftpm/swift-sdks/darwin.artifactbundle` that knows `PreviewsMacros` but not `KitViewMacro`. It is not in the repository or in `toolchains/`, so it cannot be extended.
- The repository's own plugin is `scripts/apple-macros` (`AppleMacrosPlugin`, 3.INIX-085; the pinned build in `toolchains/apple-macros-plugin` is left as it is). `scripts/macro-plugin-load/macro_dispatch.py` (3.INIX-098) sits in front of both servers.

## 3. Change

- `scripts/apple-macros/Sources/PreviewsMacros/KitViewMacro.swift`: a `PreviewsMacros` module with only `KitViewMacro`, registered in `AppleMacrosPlugin`.
- `macro_dispatch.py`: a route key `<module>.<type>` sends one macro type to a backend before the module's own route. `make_macro_bundle.py` routes `PreviewsMacros.KitViewMacro` to `AppleMacrosPlugin`; `loadPluginLibrary` and every other `PreviewsMacros` type still go to `OpenAppleMacrosServer`.
- Xcode 27 writes two more words than Xcode 26: `nonisolated struct` and `@MainActor static func makePreview()`. The plugin writes the Xcode 27 form by default. `make_macro_bundle.py --previews-xcode 26` gives the Xcode 26 form: it adds `"env": {"INIX_PREVIEWS_MACROS_XCODE": "26"}` to the bundle's `macro-dispatch.json`, and `macro_dispatch.py` passes that to its backends. A variable in the compiler's own environment does not work: `swift-frontend` starts the plugin server with an empty environment (seen with `strace -e execve`: `execve(".../macro-dispatch", [...], NULL)`).
- `scripts/apple-macros/oracle556.sh` (Mac, `apple-tools-oracle` mode `preview556`, Xcode 26 and Xcode 27 jobs) and `scripts/apple-macros/expand556.sh` (Linux) run the same `swiftc -typecheck -Xfrontend -dump-macro-expansions` over `examples/previews-kit`. Apple's text is in `examples/previews-kit/expected/xcode26` (and `xcode27`).

What Apple's expansion is (Xcode 26.0 17A324; Xcode 27.0 is the same plus the two words above):

- One type `struct <unique name>: DeveloperToolsSupport.PreviewRegistry` with `@available(iOS 17.0, macOS 14.0, tvOS 17.0, visionOS 1.0, watchOS 10.0, *)`. The name is `context.makeUniqueName("PreviewRegistry")`, so it is the same on Linux.
- `fileID`, `line` and `column` are computed properties. The line and column are those of the `#`, not of an attribute before it (`@available(iOS 17, *) #Preview` gives the `#Preview` line). The macro's own attributes are not repeated on the type.
- `makePreview()` calls `DeveloperToolsSupport.Preview(<the macro's arguments as written>)` (no parentheses without arguments) with a trailing closure that declares a local one-element `@resultBuilder struct __B_Builder<Content>` and `func __b_buildContent`, and returns `__b_buildContent <the body closure as written>`.
- The body closure is moved right by 12 spaces, the indentation of the line it lands on, wherever the macro stands (file scope, in a type, in a function). The compiler's formatting pass then breaks a one-line nested closure (`[1, 2].forEach { _ in ... }`) onto separate lines; comments stay.
- Apple accepts the macro in a type and in a function, with no diagnostic. So does the Linux plugin.

## 4. Gate: expansion text

`expand556.sh` expands every fixture once per form (it sets the `env` entry of `macro-dispatch.json` for each and puts the file back), and compares its output, file by file, with Apple's after dropping trailing blank lines. Linux output: `.data/DynacomSolutions/iNIX/inix-556/linux-expansions`.

| Fixture | Target | Expansions | Xcode 26.0 | Xcode 27.0 |
|---|---|---|---|---|
| `UIKitPreviews.swift` | iOS 17.0 simulator | 9 | equal | equal |
| `UIKitPreviews.swift` | iOS 26.0 simulator | 9 | equal | equal |
| `UIKitMisplaced.swift` (in a type, in a function) | iOS 17.0 simulator | 2 | equal | equal |
| `AppKitPreviews.swift` | macOS 14.0 | 5 | equal | equal |
| `UIKitPreviews.swift` | tvOS 17.0 simulator | 9 | refused on Linux (no plugin server, section 1) | same |

Shapes covered: no arguments, a name, a name with `"` and `\`, `traits:` alone, a name with two traits, `fixedLayout(width:height:)`, a `UIView`, `UILabel`, `UIViewController`, `NSView`, `NSTextField` and `NSViewController` body, several statements with a comment, a nested one-line closure, `@available` before the macro, and the macro in a type and in a function.

Mac runs: `apple-tools-oracle` run 40972545495 (Xcode 26 job 123792562734; Xcode 27 job 123792562365).

## 5. Nuke

`corpus_build.py --only Nuke` (`docs/research/artifacts/inix-556-nuke-build.json`) in the sandbox of 3.INIX-537 (`sandbox.sh`, no network, unprivileged), with the macro bundle made from this branch's plugin (`make_macro_bundle.py` on top of `make_swift_sdk.py`, then `make_developer_dir.py`):

| Target | Before (3.INIX-537) | Now |
|---|---|---|
| NukeTestsHost | failed: `Could not find macro 'KitViewMacro' in module 'PreviewsMacros'` | built |
| NukeDemo | failed: same | macros pass (`NukeUI/ImageLoader+Previews.swift` compiles); stops at actool: `unsupported asset symbol generation with a single-size iOS app icon (INIX-351 stand-in)` |

Nuke's own shape is `@available(iOS 17, *) #Preview("Cell Reuse (Slow Network)") { PreviewGridViewController() }`, the "Available controller" row of the fixture. Nuke's code was only built in the sandbox; on the Mac only our fixture was expanded.

## 6. Follow-ups

1. Plugin servers for the platforms that `make_developer_dir.py --xcode-sdks` adds (tvOS, visionOS, watchOS): shadow `Developer/usr/lib/swift/host/plugins` and `usr/bin/swift-plugin-server` for them as `make_macro_bundle.py` does for the bundle's platforms.
2. SwiftUI `#Preview` (`PreviewsMacros.SwiftUIView`): `OpenAppleMacrosServer` expands it to nothing; Xcode's text can be captured and served the same way.

## 7. Reproduce

1. Build the plugin: `swift build -c release` in `scripts/apple-macros`.
2. `make_swift_sdk.py`, then `make_macro_bundle.py --bundle <that> --plugin <plugin> --out SDKS/darwin.artifactbundle --no-sdk-floor`, then `make_developer_dir.py --bundle SDKS/darwin.artifactbundle ... --xcode-sdks ...`.
3. `scripts/apple-macros/expand556.sh SDKS/darwin.artifactbundle DEV OUT` (both forms; exit 0 when every iOS and macOS file is equal).
4. Mac: dispatch `apple-tools-oracle` with `mode=preview556`.
5. Nuke: `corpus_build.py examples/xcodeproj-corpus/pins.json SRC OUT --sdks SDKS --only Nuke ...` (3.INIX-537 section 7).
