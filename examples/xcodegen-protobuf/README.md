# xcodegen-protobuf (10.INIX-754)

The shape of a consumer's iOS app, with neutral names, for the Mac oracle and the Linux lane of `inix-xcodebuild`:
an XcodeGen spec (`generated/xcodegen.yml`) whose app target links a product of a local Swift package (`Package.swift`),
which depends on SwiftProtobuf 1.28.2 and runs its build plugin (`SwiftProtobufPlugin`) on `ping/v1/ping.proto`.
`Package.resolved` pins SwiftProtobuf; the consumer copies it into the generated project's workspace before `xcodebuild`.

    xcodegen generate --spec examples/xcodegen-protobuf/generated/xcodegen.yml --project examples/xcodegen-protobuf/generated
    xcodebuild -project examples/xcodegen-protobuf/generated/PingApp.xcodeproj -list
    xcodebuild -project ... -scheme PingApp -destination 'generic/platform=iOS Simulator' -onlyUsePackageVersionsFromResolvedFile \
      -skipPackagePluginValidation -skipMacroValidation CODE_SIGNING_ALLOWED=NO build
