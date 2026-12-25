# 7.INIX-215, 7.INIX-216, 7.INIX-337, 7.INIX-338 and 7.INIX-290: shared probes on watchOS and visionOS

The 5.INIX-024, 025 and 026 probes (`examples/persist-net`, `examples/ui-probes`, `examples/media-hw-probes`) are built for watchOS (arm64_32, arm64, simulator) and visionOS (device, simulator) against the Xcode 27.0 SDKs on x86-64 Linux. Nothing is executed on Apple hardware.

Tool: `scripts/watch-vision-probes/run.py` (direct swiftc and ld64.lld with explicit `-sdk`, bundles from `scripts/bundle/assemble.py`, assertions in `assertions.py`). Evidence: `docs/research/evidence/inix-215-evidence.json` (watchOS) and `inix-216-evidence.json` (visionOS), both evidence-v1, both feeding `scripts/capability-matrix/matrix.py`.

## Result

7.INIX-338 adds two visionOS-only probes (`vs-watchconnectivity`, `vs-storyboard`, sources in `scripts/watch-vision-probes/sources/`) on the device and simulator slices. All four builds compile, link, assemble and pass the bundle assertions, so the visionOS compile, link and package cells of `watchconnectivity` and `storyboard` are pass in the matrix; the visionOS evidence is now 46 passing builds at that point. The WatchConnectivity probe uses `WCSession` (activate, application context, user info, delegate) and links `WatchConnectivity.framework`. The storyboard probe loads `Main` through `UIStoryboard` and ships a `Main.storyboardc` compiled by the 3.INIX-078 `ibtool` stand-in from `examples/ib-fixtures/ios/Main.storyboard`; that is the iOS document shape of 4.INIX-019, not an xros-authored document, and the bundle assertion only proves the compiled directory is present. `storyboard` has no row in `inix-201-sdk-availability.json`, so `run.py` treats it as available (the inventory CSV says visionOS 1.0). Runtime stays unverified (10.INIX-053).

7.INIX-337 adds two watchOS-only probes (`ws-system-stat`, `ws-uikit-nstexttable`, sources in `scripts/watch-vision-probes/sources/`) on the three watchOS slices. All six builds compile, link, assemble and pass the bundle assertions, so the watchOS cells of `system-stat` and `uikit-nstexttable` are pass in the matrix; the watchOS evidence was 54 passing builds plus 15 expected-unavailable at that point.

7.INIX-290 closes the remaining matrix gaps. Three probes build on both platforms (`xs-app-groups`, `xs-universal-links`, `xs-storekit`, sources `AppGroups.swift`, `UniversalLinks.swift`, `StoreKit.swift`, shaped on the 5.INIX-027 `Groups.swift`, `Links.swift` and `Store.swift`; the StoreKit probe leaves out `purchase`, whose signature differs on visionOS). Three build for visionOS only: `vs-healthkit` (`HKHealthStore` availability and a read authorisation request) and `vs-system-stat` and `vs-uikit-nstexttable`, which reuse the 7.INIX-337 sources (the `Stat` guard is now `#available(watchOS 27.0, visionOS 27.0, *)`). All 15 new builds compile, link, assemble and pass the bundle assertions, so the compile and link cells of `app-groups` and `universal-links`, the package cell of `storekit`, `system-stat` and `uikit-nstexttable`, and every healthkit cell on visionOS are pass. The `appintents` package cell stays `unverified` on both platforms: 5.INIX-027 records it as unverified (the bundle has no `Metadata.appintents` and no discovery check), a probe bundle cannot change that, and the cell is now owned by 5.INIX-252. The evidence is now 63 passing watchOS builds plus 15 expected-unavailable, and 58 passing visionOS builds.

121 of 136 builds pass compile, link and package; the rest are the APIs the 27.0 SDK removes from the platform (see `docs/research/inix-201-sdk-availability.json`). For those the compile must fail with the compiler's own `is unavailable in` or `no such module` diagnostic; that is recorded as an expected-unavailability negative test, never as a pass. No probe is an unexpected failure.

| Probe | Inventory row | watch-arm64_32 | watch-arm64 | watch-sim | vision-dev | vision-sim |
|---|---|---|---|---|---|---|
| mh-avfoundation | avfoundation | pass | pass | pass | pass | pass |
| mh-corebluetooth | corebluetooth | pass | pass | pass | pass | pass |
| mh-coregraphics | coregraphics | pass | pass | pass | pass | pass |
| mh-coreimage | coreimage | n/a (SDK, asserted) | n/a (SDK, asserted) | n/a (SDK, asserted) | pass | pass |
| mh-corelocation | corelocation | pass | pass | pass | pass | pass |
| mh-coreml | coreml | pass | pass | pass | pass | pass |
| mh-coremotion | coremotion | pass | pass | pass | pass | pass |
| mh-metal | metal | n/a (SDK, asserted) | n/a (SDK, asserted) | n/a (SDK, asserted) | pass | pass |
| mh-photos | photos | n/a (SDK, asserted) | n/a (SDK, asserted) | n/a (SDK, asserted) | pass | pass |
| pn-coredata | coredata | pass | pass | pass | pass | pass |
| pn-cryptokit | cryptokit | pass | pass | pass | pass | pass |
| pn-filemanager | filemanager | pass | pass | pass | pass | pass |
| pn-keychain | keychain | pass | pass | pass | pass | pass |
| pn-network | network | pass | pass | pass | pass | pass |
| pn-sqlite | sqlite3 | pass | pass | pass | pass | pass |
| pn-swiftdata | swiftdata | pass | pass | pass | pass | pass |
| pn-urlsession | urlsession | pass | pass | pass | pass | pass |
| ui-swiftui-prog | swiftui | pass | pass | pass | pass | pass |
| ui-swiftui-res | swiftui | pass | pass | pass | pass | pass |
| ui-uikit-prog | uikit | n/a (SDK, asserted) | n/a (SDK, asserted) | n/a (SDK, asserted) | pass | pass |
| ui-uikit-res | uikit | n/a (SDK, asserted) | n/a (SDK, asserted) | n/a (SDK, asserted) | pass | pass |

Per-bundle assertions: Mach-O cputype and subtype, `LC_BUILD_VERSION` platform, minos and sdk 27.0, linked frameworks, the `scripts/bundle/check.py` layout and Info.plist rules, usage strings, the persist-net Info.plist, entitlement and privacy-manifest requirements, lprojs and plurals and privacy manifest for the resource-backed UI variants, compiled Core Data model, Core ML model and (visionOS) metallib. Three mutated-bundle negatives per slice (missing usage string, missing model, missing lproj) are rejected.

## Findings

- `URLResourceValues.volumeAvailableCapacityForImportantUsage` is missing in the watchOS SDK, as in tvOS. The filemanager probe falls back to `volumeAvailableCapacity` on both.
- `UIScreen` is unavailable on visionOS. The UIKit probes use a zero-frame `UIWindow` there.
- UIKit, CoreImage, Metal and Photos have no module (or the entry point is unavailable) on watchOS; the SDK file agrees.
- The visionOS Metal probe ships a `default.metallib` built from `Probe.metal` by Apple's `metal.exe` under offline Wine (4.INIX-169, target `xros27.0`); the same library is used for the simulator because the pipeline has no `xros-simulator` triple.
- watchOS asset catalogues go through the 4.INIX-141 writer: the watch lab catalogue (app icon and complication set) is compiled for the resource-backed UI probes. The visionOS probes compile the `examples/visionos-lab` app icon plus the image set and colour set of `examples/asset-fixtures/visionos.xcassets` through the 7.INIX-289 xros writer (`scripts/assets/visioncar.py`), so the visionOS bundles ship an Assets.car (7.INIX-312). That car has no atlas packing (7.INIX-311) and no texture renditions (7.INIX-237), and CoreUI loading is untested (7.INIX-238).

- `NSTextTable` is reached through `import UIKit`: the watchOS SDK ships a UIKit Swift module (`UIKit.swiftmodule`) and `NSTextTable.h` declares the type for watchOS 2.0, so no Objective-C bridge is needed. The `ui-uikit-*` probes still fail there on the view-controller types, which is why the earlier note says UIKit has no usable module.
- `System.Stat` on watchOS: the `stat()` overloads are `@available(watchOS 27.0)`, so the probe sits behind `#available(watchOS 27.0, *)` at the 10.0 deployment target. `Stat` has no `modificationTime`; `FileType.symbolicLink` is the symlink case.

## Gaps

- Runtime, signing and distribution are unverified (7.INIX-178, 7.INIX-179, 8.INIX-040, 10.INIX-053).
- visionOS Assets.car fidelity (atlas packing 7.INIX-311, no-app-icon key format 7.INIX-310, CoreUI loading 7.INIX-238).
- The `appintents` package cell on both platforms is closed by 5.INIX-252 (`docs/research/inix-252-appintents-extension.md`): the Linux-linked app and Widget extension are discovered by Apple's tools on the macOS VM.
- Inventory availability cells that disagree with the SDK or name watch-only features on visionOS: 7.INIX-291.
- watchOS arm64 is clamped to deployment target 26.0 by the compiler (7.INIX-035); visionOS uses 27.0 as in 7.INIX-037.

## Reproduce

    systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M nice -n19 \
      python3 -I scripts/watch-vision-probes/run.py --downloads DL --work WORK --repo . --plugin AppleMacrosPlugin \
      --viraptor-actool BIN --out-dir OUT --schema schemas/evidence-v1.schema.json   # Wine, Metal installer: INIX_WINE, INIX_METAL_INSTALLER
    python3 -I scripts/watch-vision-probes/selftest.py        # offline
    python3 -I scripts/capability-matrix/matrix.py generate   # then check
