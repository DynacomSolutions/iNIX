# 6.INIX-160: why swiftc on Linux ignores the SDK's SwiftUI cross-import overlays

Verdict: solved. The cause is a missing compiler flag, not the SDK layout.

## Root cause

`swiftc` 6.4.1 (Linux toolchain) does not pass `-enable-cross-import-overlays` to `swift-frontend`, and the frontend default is off. Apple's
driver on macOS adds it by default. With the flag off the frontend never opens `PhotosUI.framework/Modules/PhotosUI.swiftcrossimport/`
(strace shows it opening `SwiftUI.swiftcrossimport` for the SwiftUI side only, which is absent, and never the PhotosUI one). So
`_PhotosUI_SwiftUI` is not imported and `PhotosPicker` / `PhotosPickerItem` stay unresolved.

Ruled out:

- SDK layout: the `*.swiftcrossimport/SwiftUI.swiftoverlay` files exist, the paths are case correct, and `_PhotosUI_SwiftUI.framework` is present (arm64e interface and `.tbd`).
- Resource dir and sysroot: the minimal symlinked resource dir used by the labs is fine once the flag is set.
- Other crossing points: `Map` (MapKit) was also broken without the flag; Charts and WidgetKit never needed the overlay and compile either way.

## Fix

Pass `-Xfrontend -enable-cross-import-overlays` (the driver does not accept it directly: `unknown argument`). `scripts/ios-lab/run.py` and
`scripts/visionos-lab/run.py` now do, and the `INIX_CROSS_IMPORT` guard with its explicit `_PhotosUI_SwiftUI` / `_RealityKit_SwiftUI` imports
is removed from the labs. The `neg-no-cross-import-*` controls stay and now show the flag is what matters. The `cross-import-overlay` gap in
`examples/shared-core/coverage.json` is closed.

Other scripts that call `swiftc` directly (tvOS, macOS, watchOS, extension builds) do not need the flag today; add it the first time one of them
uses a symbol from a cross-import overlay (PhotosPicker, RealityView, Map and similar).

## Proof

`scripts/crossimport/check.py` (manifest cell `crossimport-check`) type-checks each snippet against the Xcode 27.0 SDKs with and without the flag:

| case | without flag | with flag |
| --- | --- | --- |
| PhotosPicker (iOS) | cannot find 'PhotosPicker' | pass |
| Map (iOS, MapKit) | cannot find 'Map' | pass |
| RealityView (visionOS) | cannot find 'RealityView' | pass |
| Charts, WidgetKit (iOS, controls) | pass | pass |

Nothing ran on an Apple platform.
