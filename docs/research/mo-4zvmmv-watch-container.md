# Standalone watchOS apps: the iPhone container (mo-4zvmmv)

## What Apple refused

An IPA whose `Payload` holds only the watch app failed at upload (`docs/research/inix-592-asc-validate.md`).

| Code | Apple's complaint |
|---|---|
| 90100 | `UIDeviceFamily` [4] is not supported |
| 90508 | `DTPlatformName` is invalid |
| 90870 | the launch screen is missing |

## What Apple accepted

`watchonly-stub` was VALID in `altool` (8.INIX-286) and in App Store Connect processing (10.INIX-592). It is an iPhone app with `ITSWatchOnlyContainer` and `LSApplicationLaunchProhibited`. The watch app is in `Watch/`, has `WKWatchOnly` and has no `WKCompanionAppBundleIdentifier`.

## What the tool makes

`dist.py watch-container --input APP|XCARCHIVE --out NAME.app [--xcarchive A.xcarchive] [--ipa A.ipa]`

- An unsigned iPhone container with the watch app in `Watch/`.
- The container ID is the watch app ID without `.watchkitapp`, or `--bundle-id`.
- Versions, names and toolchain keys come from the watch app. The watch app gets `CFBundleDisplayName` if it has none.
- The SDK name and version come from the container executable. `DTSDKBuild` and `DTPlatformBuild` are set only when `--ios-sdk` names the same SDK. The output says when they are left out.
- The icon comes from the watch app's `Assets.car`, or from `--icon` (1024 px PNG).
- The executable is compiled from our own one-line C source (`--ios-sdk`, clang, lld), or given with `--stub`. No Apple binary is copied.
- No output can replace or change an input.

`dist.py export` (also as a `batch` step) and `export_archive.py` do the same for a watch-only archive with the `app-store-connect` or `validation` method. They sign the watch app first, then the container. Such an export needs `--watch-stub` or `INIX_WATCH_STUB`, or `--ios-sdk` or `INIX_SDK_IPHONEOS`. Use `--watch-icon` when `Assets.car` gives no icon. Embedded profiles now have mode 0644.

## What the offline check covers

`dist.py watch-check --path IPA|XCARCHIVE|APP` applies 24 rules and prints one line per rule with its source and any recorded Apple code. It covers:

- the `Payload` layout
- the container's platform, device family, launch screen, keys, executable, SDK and icon
- the watch app's keys, platform and icon
- every nested app and extension: bundle ID, versions, minimum OS, display name and `arm64_32`
- for signed artefacts, each embedded App Store profile and whether it allows the signed `application-identifier`

Some rules are inference, and the output says which. A pass is not Apple's verdict. The check does not verify signature seals or profile signatures.

## A fresh upload is still owner-approved

No artefact from this tool has been uploaded to Apple. An upload uses a build number of the real "iNIX" record, so it needs the owner's approval.

First export a signed IPA under `dev.inix.throwaway` with the Dynacom distribution identity and the profiles of the container and the watch app. Give `--ios-sdk`, so that the container has its SDK build keys. Put the IPA in `OUT` with this `OUT/manifest.json`, using its real version and an unused build number.

```json
[{"name": "watchonly-stub", "platform": "IOS", "file": "NAME.ipa", "version": "1.0", "build": "N"}]
```

Then the owner-approved command is:

```sh
python3 -I scripts/asc-upload/validate.py run --artefacts OUT --evidence docs/research/mo-4zvmmv-watch-container.json
```
