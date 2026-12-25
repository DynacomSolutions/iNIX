# Minimal GUI app packaging probes

These Objective-C fixtures are designed to build inside an x86_64 Linux container with SDK inputs and LLVM tools. They create iOS and tvOS arm64 device `.app` bundles packaged as `.ipa` files, and macOS arm64 and x86_64 `.app` bundles packaged as ZIP files. The UI is created in code and a small resource file exercises bundle copying. No Apple platform executable is run.

`canary-inventory.json` lists the finite set of frameworks and APIs called. This is a compile, link, signature-integrity and package-layout probe, not a representative production application. It does not exercise simulator targets, resource compilers, app lifecycle execution, signing identities, provisioning profiles, device installation, notarization or store submission.

The runner uses `rcodesign` to produce and verify an ad-hoc code signature. That digest-based signature has no Apple distribution identity and no provisioning profile. It must not be described as an iOS Ad Hoc distribution signature, Developer ID signature, App Store signature or installable-device proof. Distribution signing remains separate work.

The current stable SDK acceptance profile is the same dated profile used by the SDK canary runner: iOS 27.1, tvOS and macOS 27.0 as checked on 16 October 2026. An SDK 26.0 run is diagnostic; it may build successfully while correctly failing the current-SDK gate.
