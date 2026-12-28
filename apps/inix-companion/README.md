# iNIX Companion App and Auto-Refresh Probe

This package implements the Phase 2 iOS on-device 7-day auto-refresh companion app (`InixCompanionApp`), the cross-platform policy library (`InixCompanionCore`), and the short-cycle verification probe (`InixRefreshProbe`).

## Requirements Coverage (R1 to R9)

- **R1 (Free Personal Team):** Works with a free Apple ID Personal Team with no USD 99/year fee.
- **R2 (No Mac required):** Builds on Linux through iNIX.
- **R3 (Real native iOS apps):** Targets signed native `.ipa` apps with full iOS capability support (CoreBluetooth, Live Activities, microphone, camera, offline use).
- **R4 (On-device refresh away from home):** Uses a local loopback tunnel and a stored device pairing file so refresh runs with no PC or Mac Wi-Fi server.
- **R5 (Hands-free automation):** Registers `BGAppRefreshTask` (`dev.dynacom.inix.companion.refresh`), `AppIntents` (`RefreshInstalledAppsIntent`), and `inix://` Shortcuts deep links. Sends local `UNUserNotificationCenter` alerts if renewal fails before day 6.
- **R6 (3-app / 10-App-ID management):** Tracks active native app slots (`X / 3`) and rolling 7-day App IDs (`Y / 10`). Includes an optional LiveContainer export toggle for extra apps.
- **R7 (Atomic re-sign and no SaaS lock-in):** Uses a configurable Anisette server URL stored in `UserDefaults`. Never installs a newly signed `.ipa` until signature verification passes. Rolls back cleanly on any error.
- **R8 and R9 (Deterministic verification):** Provides Layer B Swift unit tests and Layer A real-device short-cycle verification (`refresh_before_expiry = 604500`).

## Package Structure

- `Sources/InixCompanionCore/`: Cross-platform Swift library testable on Linux with `swift test` and linkable on iOS.
  - `RefreshPolicy.swift`: Threshold evaluation, slot tracking, atomic refresh state machine, and failure alert rules.
  - `ProvisioningProfileParser.swift`: Pure-Swift CMS `.mobileprovision` XML plist extractor.
  - `CompanionURLRouter.swift`: Parser and builder for `inix://refresh-all`, `inix://refresh?bundleId=...`, `inix://status`, and `inix://probe-status`.
  - `LoopbackRefreshCoordinator.swift`: Protocol-driven coordinator with mockable transports for deterministic tests.
- `Sources/InixCompanionApp/`: SwiftUI iOS companion app (`DashboardView`, `SettingsView`, `BackgroundRefreshManager`, `AppIntents`, `Info.plist`).
- `Sources/InixRefreshProbe/`: Minimal SwiftUI probe app that reads its own `embedded.mobileprovision` and writes `Documents/inix-refresh-probe-status.json`.
- `Tests/InixCompanionCoreTests/`: Unit tests covering Layer B state transitions, Layer A threshold trigger, profile parsing, URL routing, rollback, and slot ceilings.
- `scripts/verify_layer_a_device.sh`: Real-device Layer A verification script.

## One-Time USB Bootstrap

1. Build `InixCompanionApp` and `InixRefreshProbe` on Linux with iNIX.
2. Connect the iPhone over USB once to install `InixCompanionApp` and generate the device pairing file.
3. Import the pairing file path into **Settings > Device Pairing File**.
4. Enter your self-hosted Anisette HTTPS URL in **Settings > Self-Hosted Anisette Server**.
5. Disconnect USB. Later renewals run on-device over the local loopback tunnel.

## Shortcuts Automation and URL Scheme

- `inix://refresh-all` refreshes all managed apps.
- `inix://refresh?bundleId=<id>` refreshes one app.
- `inix://status` displays slot counts and active threshold.
- Use `RefreshInstalledAppsIntent` inside an Apple Shortcuts Personal Automation (for example, daily while charging or joining Wi-Fi) to complement `BGAppRefreshTask`.

## LiveContainer Option

Enable **Export LiveContainer-compatible .ipa** in Settings to keep extra apps inside LiveContainer without exceeding the 3-app free Personal Team limit.

## Verification

### Layer B (Swift Unit Tests on Linux)

```bash
cd apps/inix-companion
swift test
```

### Layer A (Real Device Short-Cycle Verification)

1. Set the renewal threshold in Settings to **Layer A Test Override (`6d 23h 55m = 604500s`)**.
2. Open `InixRefreshProbe` to write the baseline `E1` snapshot (`Documents/inix-refresh-probe-status.json`).
3. Disconnect USB and turn off any host Wi-Fi refresh server.
4. Run the verification script:

```bash
bash apps/inix-companion/scripts/verify_layer_a_device.sh \
  --probe-json ./probe-status.json \
  --threshold-seconds 604500 \
  --timeout-seconds 3600
```

The script passes when `E2 > E1` within one hour and `dataMarker` stays unchanged.
