# Account and service fixtures (INIX-027)

Nothing here is a credential. Each line names what a real end-to-end run needs; none of it was available, so no capability is claimed beyond cross-compilation.

| Capability | Needs from an Apple account or service | Placeholder in the probes |
|---|---|---|
| Push notifications | APNs key or certificate for the App ID, a device token from a real device | `aps-environment` in the entitlements files |
| Background tasks | A device (the system decides when tasks run) | `BGTaskSchedulerPermittedIdentifiers` in `config/info.json` |
| Universal links | `apple-app-site-association` served over HTTPS at the associated domain, team ID in the file | `fixtures/apple-app-site-association` (team `ABCDE12345` is a placeholder) |
| Deep links | A device or simulator to open the URL | `CFBundleURLTypes` scheme `inixcaps` |
| App Intents | Xcode's `appintentsmetadataprocessor` output (`Metadata.appintents`), absent on Linux | `Sources/SysCaps/Intents.swift` |
| StoreKit | Xcode StoreKit test session, or a sandbox Apple account with the product in App Store Connect | `fixtures/Products.storekit` |
| CloudKit | iCloud account on the device and a container created in the developer portal | container `iCloud.uk.co.dynacom.inix.syscaps` |
| App Groups | Group registered in the developer portal and present in the provisioning profile | `group.uk.co.dynacom.inix.syscaps` |

Provisioning of every entitlement above is INIX-039 and later (8.INIX-040); the entitlements files here are only checked against the capability map.
