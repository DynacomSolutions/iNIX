# examples/ios-extensions

Row 6.INIX-030. A host app and six app extensions for iOS and the iOS simulator, built on x86-64 Linux with `scripts/ios-ext/run.py` (see `docs/research/inix-030-ios-extensions.md`).

| Target | Extension point | Notes |
|---|---|---|
| `Host` | | SwiftUI app, App Intents shortcut, starts a Live Activity, writes to the app-group store |
| `Share` | `com.apple.share-services` | `UIViewController` with an activation rule, completes through `NSExtensionContext` |
| `Widget` | `com.apple.widgetkit-extension` | timeline widget plus a Live Activity with a Dynamic Island |
| `NotificationService` | `com.apple.usernotifications.service` | `UNNotificationServiceExtension` |
| `NotificationContent` | `com.apple.usernotifications.content-extension` | `UNNotificationContentExtension` view controller |
| `IntentsExt` | `com.apple.intents-service` | `INExtension` (SiriKit) |
| `AppIntentsExt` | `com.apple.appintents-extension` | `AppIntentsExtension` with one `AppIntent` |

`Sources/Shared` (module `IOSExtShared`) holds the app-group id, the store and the Live Activity attributes; it is compiled with `-application-extension` and linked into every target.
`config/info.json` holds the host's extra Info.plist keys and each extension's `NSExtension` dictionary; `config/host.entitlements` and `config/extension.entitlements` name the shared app group.
`Negative/` holds two sources that must not compile (extension-unsafe `UIApplication.shared`, an API newer than the deployment target).

Offline check: `python3 -I scripts/ios-ext/selftest.py`. Full build: `scripts/ios-ext/run.py` (needs the Xcode 27.0 SDKs, Swift 6.4.1, LLVM 23.1.3, viraptor/actool and rcodesign).
