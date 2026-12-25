# examples/capacitor-ios

Pinned Capacitor 7.6.9 shell for INIX-017 (`docs/research/inix-017-capacitor.md`). Only inputs are committed: `package.json`, `package-lock.json` (registry URLs and integrity hashes), `capacitor.config.json` and `www/` (our own two-file web app). `node_modules/` and the generated `ios/` project are not committed; Capacitor (MIT) and the plugins `@capacitor/app` 7.1.2 and `@capacitor/preferences` 7.0.2 (MIT) come from npm.

Target matrix: iOS device (`arm64-apple-ios`) and iOS simulator (`arm64-apple-ios-simulator`), Xcode 27.0 SDKs, debug. Capacitor has no tvOS, watchOS or visionOS platform; none is attempted.

API inventory: UIKit application delegate, WKWebView through Capacitor's `CAPBridgeViewController`, plugin classes `AppPlugin` and `PreferencesPlugin` (Swift, `UserDefaults`).

Deterministic command (needs npm registry and GitHub once, then offline):

    npm ci --ignore-scripts && npx cap add ios --packagemanager SPM   # exits 1 after writing ios/ (pod install is attempted)
    npx cap sync ios
    python3 -I scripts/capacitor/build.py --project ios/App/App.xcodeproj --sdks <xcode-27 sdks> --work <dir> --swift-bin <swift 6.4.1 bin> --actool <INIX-018 actool>

Expected artefacts: `<dir>/<cell>/out/App.app` for `iphoneos` and `iphonesimulator`, `<dir>/report.json`. Assertions are in `build.py` (INIX-022 checker plus eleven Capacitor checks). Negative tests are run by `scripts/capacitor/evidence.py`. Nothing is signed or run.
