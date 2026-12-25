# watchos-lab

SwiftUI watchOS app linking `../shared-core` (INIX-035): navigation, Digital Crown, WatchKit haptics, a HealthKit workout session, local notifications, WatchConnectivity activation and a WidgetKit complication (`WatchLabComplication`), plus an iOS companion (`WatchLabCompanion`) that carries the watch app in `Watch/`.

Built on Linux by `scripts/watchos-lab/build.py` (direct `swiftc` and `ld64.lld`; SwiftPM has no watchOS Swift SDK here). Report: `docs/research/inix-035-watchos-lab.md`. Nothing here has run on a watch or simulator. `coverage.json` lists the cross-compiled slices per feature.
