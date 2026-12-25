# xcodeproj-watch (3.INIX-553)

A WatchKit app in the two-target form (`com.apple.product-type.application.watchapp2` plus `com.apple.product-type.watchkit2-extension`), the form of the
Alamofire and Kingfisher watchOS examples of the INIX-520 corpus. The WatchKit app has no code: Swift Build copies the SDK's WatchKit stub
(`Library/Application Support/WatchKit/WK`) into it as its executable and as `_WatchKitStub/WK`, keeping only the requested architectures (`lipo -extract`).
`WatchExt` is the extension the app embeds in `PlugIns/`. Built on Linux by `scripts/xcodeproj-ingest/watch553.py` and on the Mac by
`scripts/xcodeproj-ingest/oracle553.sh`; see `docs/research/inix-553-watchkit-stub.md`.

The deployment target is watchOS 9.0: Swift Build (and Xcode) refuse `watchkit2-extension` from 9.2 on (`DeprecationDeploymentTarget` in
`watchOSShared.xcspec`: "WatchKit extensions are no longer supported"), and 9.0 is the lowest the Xcode 27 watchOS SDK accepts.

`oracle553-xcode26.log` and `oracle553-xcode27.log` (9.INIX-585) are the `=====BEGIN/END=====` blocks of `oracle553.sh`, kept with a fixed timestamp so `watch553.py compare --oracle 26=... --oracle 27=...` reads them unchanged: run 41118691657, job "WatchKit stub copy (Xcode 26)" (Xcode 26.0 17A324 in its `xcodebuild -version`), and run 41118696837, job "WatchKit stub copy (Xcode 27)" (Xcode 27.0 27A266a). The WatchExt and WatchApp executables of a fresh capture differ from an older one by their hash only (Apple's link of the same sources is not byte-stable between runs); watch553.py compares the stub byte for byte and the other files by path, so both captures give `gate: pass`.
