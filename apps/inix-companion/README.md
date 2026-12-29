# iNIX Companion App and Auto-Refresh Probe

Use a free Apple Personal Team to install two native apps on an iPhone or iPad with iOS or iPadOS 17 or later. The companion renews the seven-day provisioning profiles and signs the apps on the device. The probe reports its installed profile and a persistent data marker.

The live signer supports the two apps from the USB setup. Adding a dashboard record does not supply a binary or register an App ID. The LiveContainer preference does not enable signing or export of other apps. Allow two of the three active app slots and two App IDs. Apple enforces the account limits.

The offline tests use a temporary identity and simulated services. Use the [device check](#layer-a-real-device-short-cycle-verification) to verify a real account, device and tunnel.

## Package Structure

- `Sources/InixCompanionCore/`: Cross-platform Swift library testable on Linux with `swift test` and linkable on iOS.
  - `RefreshPolicy.swift`: Threshold evaluation, slot tracking, atomic refresh state machine, and failure alert rules.
  - `ProvisioningProfileParser.swift`: Pure-Swift CMS `.mobileprovision` XML plist extractor.
  - `CompanionURLRouter.swift`: Parser and builder for `inix://refresh-all`, `inix://refresh?bundleId=...`, `inix://status`, and `inix://probe-status`.
  - `LoopbackRefreshCoordinator.swift`: Protocol-driven coordinator with mockable transports for deterministic tests.
- `Sources/InixCompanionApp/`: SwiftUI iOS companion app (`DashboardView`, `SettingsView`, `BackgroundRefreshManager`, `AppIntents`, `Info.plist`).
- `Sources/InixCompanionLive/` and `Sources/CCompanion/`: Apple sign-in, profile verification, native signing, paired TLS and installation.
- `Sources/InixRefreshProbe/`: Minimal SwiftUI probe app that reads its own `embedded.mobileprovision` and writes `Documents/inix-refresh-probe-status.json`.
- `Tests/InixCompanionCoreTests/`: Unit tests covering Layer B state transitions, Layer A threshold trigger, profile parsing, URL routing, rollback, and slot ceilings.
- `scripts/verify_layer_a_device.sh`: Real-device Layer A verification script.

## One-Time USB Bootstrap

Use a trusted computer with USB device access, `usbmuxd`, OpenSSL 3, [rcodesign](https://github.com/indygreg/apple-platform-rs/releases) and the iNIX checkout. Use a trusted Anisette v3 HTTPS server that both the computer and phone can reach. Enable Developer Mode on the phone and accept the trust prompt when you connect it.

Download `InixCompanionApp.ipa`, `InixRefreshProbe.ipa` and `SHA256SUMS` from the same [release build](../../scripts/ios-companion/README.md). In the repository root, activate your Python virtual environment. Set `ASSETS` to the download directory, `UDID` to the device identifier, `ANISETTE_URL` to the HTTPS base URL and `EXPORT` to a new private directory outside the checkout.

```bash
python3 -m pip install -r scripts/signing/personal_team/requirements.txt
(cd "$ASSETS" && sha256sum --check SHA256SUMS)
inix companion-bootstrap --assets "$ASSETS" --udid "$UDID" \
  --anisette "$ANISETTE_URL" --output "$EXPORT"
```

You can also run `python3 -I scripts/signing/personal_team/cli.py` with the same arguments. Use `--team-id` to select a team if necessary. Enter your Apple Account, a new transfer passphrase, the password and any verification code at the prompts. The command registers the device and both App IDs, requests a development identity, signs both apps, enables paired Wi-Fi connections and checks each USB installation. It does not revoke certificates.

**Protect both export files.** Transfer only `iNIX.inixsetup` to Files on the phone. The encrypted file includes the signing key, pairing material and app binaries. The separate `device.mobiledevicepairing` contains an unencrypted pairing key. Store it privately on the trusted computer. Never attach either file to an issue or a release.

1. Trust the developer in iOS Settings if prompted. In iNIX Companion, open **Settings > USB Setup**, enter the transfer passphrase and select **Import encrypted setup**. Choose `iNIX.inixsetup`. Check that both apps appear on the dashboard.
2. Connect a separate, device-local VPN that routes back to the paired phone, such as a local WireGuard loopback configuration. Under **Local tunnel**, enter the device IPv4 address from that configuration. Use a private or loopback address. Allow local network access when iOS asks. The companion does not create a VPN.
3. In **Apple Account**, sign in with the same account and enter the verification code if prompted. The device-only Keychain stores the password and developer token for renewal after the first unlock. **Sign out** removes the saved Apple session. It keeps the USB setup.
4. Disconnect USB. Keep the local tunnel active on Wi-Fi and allow access to Apple and Anisette. No desktop refresh service is needed. If iOS stops the companion during its own upgrade, reopen it to check the installed profile.

## Shortcuts Automation and URL Scheme

- `inix://refresh-all` checks all managed apps and renews those inside the renewal window.
- `inix://refresh?bundleId=<id>` checks one app. Use its full team-specific bundle ID from the dashboard.
- `inix://status` displays slot counts and active threshold.
- iOS chooses when to run background refresh. For a scheduled check, create a Shortcuts automation that opens `inix://refresh-all`. The default renewal window is 24 hours. **Refresh All Apps** on the dashboard requests an immediate renewal.

## Verification

### Layer B (Swift Unit Tests on Linux)

Run from the repository root with Swift 6 and the OpenSSL and zlib development headers. The signed integration tests skip unless you provide a fixture. Generate one from the two unsigned release files with the bootstrap dependencies and `rcodesign`. Set `FIXTURE` to a new private directory for the temporary test identity.

```bash
python3 -I scripts/signing/personal_team/selftest_bootstrap.py --assets "$ASSETS" --fixtures "$FIXTURE"
export INIX_COMPANION_FIXTURE="$FIXTURE"
swift test --package-path apps/inix-companion -Xswiftc -swift-version -Xswiftc 5
swift test --package-path apps/inix-companion -Xswiftc -swift-version -Xswiftc 6
python3 -I scripts/signing/personal_team/selftest_expiry_refresh.py
bash apps/inix-companion/scripts/selftest_layer_a.sh
```

### Layer A (Real Device Short-Cycle Verification)

1. Set the renewal threshold in Settings to **Layer A Test Override (`6d 23h 55m = 604500s`)**.
2. Open `InixRefreshProbe`. In Files, copy `inix-refresh-probe-status.json` from the probe's Documents to `before.json`. Record the complete bundle ID as `PROBE_ID`, including the team suffix.
3. Disconnect USB and stop any host refresh service. Keep the local VPN active. Once the profile is at least five minutes old, open `inix://refresh-all` from Shortcuts. A background renewal test requires a separate scheduled run.
4. Reopen the probe after renewal and copy the new report to `after.json`. Compare the two files on the computer. The script reads snapshots and does not contact the device.

```bash
bash apps/inix-companion/scripts/verify_layer_a_device.sh \
  --bundle-id "$PROBE_ID" --initial-json ./before.json --probe-json ./after.json \
  --threshold-seconds 604500 \
  --timeout-seconds 3600
```

The script checks for a later expiry on the same bundle with an unchanged, non-empty `dataMarker`. Restore **Use Default** in Settings after the test. If the companion cannot verify the previous install after an error, inspect the installed profile before retrying.

## Forced-Expiry Automated & Real-Device Test Prompt

Use the automated forced-expiry harness to test renewal triggers, rollback recovery, Personal Team slot limits, and data preservation before releasing a build.

### Automated Verification

```bash
# Run deterministic offline forced-expiry verification (PASS, wiped dataMarker FAIL, non-advancing expiry FAIL).
bash apps/inix-companion/scripts/test_forced_expiry.sh --offline

# Run the Swift unit test suite when Swift 6 is available on the host.
swift test --package-path apps/inix-companion --filter ForcedExpiryRenewalTests
```

### Real-Device Test Prompt

Print the full step-by-step device prompt for an operator testing on a paired iPhone or iPad:

```bash
bash apps/inix-companion/scripts/test_forced_expiry.sh --device-prompt
```

1. Confirm both apps show crisp icons and the labels **iNIX Companion** and **iNIX Probe**.
2. Test the country-flag dropdown language selector in **Dashboard** and **Settings**. Switch to **ไทย**, confirm text wraps cleanly without clipping, then switch back to **English (UK)**.
3. Copy `Documents/inix-refresh-probe-status.json` from **iNIX Probe** to `before.json`. Record `PROBE_ID`, `profileUUID`, `expirationDate`, and `dataMarker`.
4. In **iNIX Companion > Settings > Refresh Policy**, select **Use Layer A Test Override (`6d 23h 55m = 604500s`)**. Disconnect USB and keep only the device-local VPN active.
5. After the profile is at least five minutes old, trigger `inix://refresh-all` from Shortcuts or tap **Refresh All Apps**.
6. Optional failure drill: disable Anisette or the local VPN, run a refresh, confirm rollback status and notification alert, then restore connectivity and retry.
7. Copy the updated `Documents/inix-refresh-probe-status.json` to `after.json` and run `verify_layer_a_device.sh`. Confirm `E2 > E1`, a new `profileUUID`, and an unchanged `dataMarker`.
8. Restore **Use Default (`24h = 86400s`)** in Settings when the check finishes.
