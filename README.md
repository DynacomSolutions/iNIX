<p align="center"><img src="docs/brand/inix-icon.svg" width="128" height="128" alt="iNIX icon"></p>

<h1 align="center">iNIX</h1>

<p align="center">Build, run, test, sign, notarise, and distribute Apple apps on Linux without macOS runners.</p>

## Overview

iNIX runs Apple build, test, and distribution pipelines on Linux CI runners.
It targets `arm64` for iOS, iPadOS, and macOS in consumer CI workflows.
It also maintains Linux CI runtime coverage for tvOS, watchOS, and visionOS 27.0 simulators.

## Quick Start

For the container workflow, use a Linux `amd64` host. On Linux `arm64`, follow the [native dxrun guide](docs/native-arm64.md) to run ARM64 Mach-O programs directly. Use a Mac with Xcode to supply the Apple SDKs. iNIX contains no Apple files. The Apple licence terms for your copy of Xcode apply to them.

1. Install the CLI on Linux (`amd64` or `arm64`) or macOS (`arm64`). The installer checks the SHA-256 of the download.

   ```sh
   curl -fsSL --proto '=https' https://github.com/DynacomSolutions/iNIX/releases/latest/download/install.sh | sh
   ```

2. Copy the SDKs, the Darwin root and the simulator runtime from your Mac into `~/.inix`. The Mac needs the CLI too.

   ```sh
   inix pull user@my-mac
   ```

   With no SSH access, run `inix pack` on the Mac, copy the archive, and run `inix pull ARCHIVE`. `--components sdks` takes only the SDKs, which are enough for builds.

3. Check the result.

   ```sh
   inix doctor
   ```

4. Run a command in the iNIX container image. It has the compilers and the iNIX tools. Docker or Podman must be installed. Your project is mounted at `/workspace`, and `~/.inix` is mounted read-only.

   ```sh
   inix run -- inix doctor
   ```

Each release has build attestations. To check one: `gh attestation verify inix-linux-amd64.tar.gz --repo DynacomSolutions/iNIX`.

`inix --help` lists every command. [SECURITY.md](SECURITY.md) says what iNIX does not isolate. Build only projects that you trust.

## Capability Matrix

### 1. Consumer CI Action (`.github/actions/setup` and `inix-xcodebuild`)

The full action reads prebuilt inputs from a private registry of Dynacom Solutions, so it works only in that organisation. With a root from `inix pull` (input `root`), the components `swift` and `dxrun` work without a registry.

| Area | Supported capabilities |
| --- | --- |
| Apple builds | iOS, iPadOS, and macOS `arm64` builds via SwiftPM, Cargo, Clang, and `inix-xcodebuild`. Optional `arm64e` and `arm64e.x1` slices for iOS device links. |
| iOS simulator unit tests | Standalone XCTest and Swift Testing bundles via `sim-xctest`. App-hosted unit tests via `inix-xcodebuild test`. |
| macOS tests | `inix-xcodebuild test` runs XCTest, Swift Testing and hosted AppKit tests under `dxrun`. |
| UI test targets | On the iOS simulator, Apple's XCTRunner and testmanagerd run XCUITest. On macOS, a Swift driver can launch a separate AppKit app, query controls and click buttons. See [test examples and limits](docs/consumer-ci.md#run-project-tests-on-linux). |
| SpringBoard app launch and screenshots | Full-scene iOS simulator launch via `sim-launch --springboard`. Pixel-verified screenshots via `--screenshot`, `--io-screenshots`, and `simctl io screenshot`. |
| CocoaPods | `pod install` and workspace builds via `inix-xcodebuild -workspace` for local `:path` pods. |
| Tauri macOS and iOS | macOS `.app` builds, updater archives, and signed `.ipa` export via `cargo tauri ios build --export-method app-store-connect`. |
| Metal shader compilation (`metal-wine`) | Optional `metal-wine` component for native `x86-64` execution of user-supplied Apple Metal Developer Tools for Windows under offline Wine (`scripts/metal-wine/`). Bundles no Apple binaries. |
| macOS runtime and WebView | `dxrun` macOS CLI execution, `launchd` agents via `launchctl`, `WKWebView` page specs and snapshots, Tauri `.app`/`.dmg` launch gated with `--require webview`, and `spctl --assess`. |
| SwiftUI previews and device debugging | `inix preview` discovers `#Preview` and `PreviewProvider` targets and writes a placeholder PNG unless an external SwiftUI renderer (`--renderer`) is supplied. `inix debug` forwards a `pymobiledevice3` debugserver tunnel to host LLDB. |
| Physical iOS device management | `inix device` lists, pairs, enables Wi-Fi lockdown, reveals Developer Mode, checks status, and installs signed `.ipa` files over USB (`usbmuxd` / macOS) or Wi-Fi/Tailscale TCP (`--host` + `--pairing`). See [docs/device-cli.md](docs/device-cli.md). |

### 2. Reusable Distribution Workflow (`.github/workflows/apple-distribute.yml`)

| Area | Supported capabilities |
| --- | --- |
| macOS release | Developer ID signing, pure HFS+ `.dmg` packaging with Finder layout, notarisation, stapling, and offline Gatekeeper (`spctl`) verification via `release-macos`, `notarise`, and `verify`. |
| iOS export and upload | Unsigned `.xcarchive` to signed `.ipa` export (`export`) and App Store Connect / TestFlight upload (`upload`). |
| iOS Personal Team | [Sign and install the companion and probe](apps/inix-companion/README.md) with `inix companion-bootstrap`. On-device renewal needs a local VPN and a trusted Anisette v3 service. |
| Upload boundary | App Store uploads stop at App Store Connect processing. Full App Review submission is not run yet. |

### 3. iNIX CI-Verified Capabilities Not Yet Exposed via `inix-xcodebuild`

| Area | CI-verified route |
| --- | --- |
| XCUITest and VoiceOver | iOS and tvOS (PineBoard) XCUITest via `scripts/darwinuser/xcuitest_run.py` and `sim-launch --xcuitest` (`xcuitest787-ios`, `xcuitest787-tvos`), plus VoiceOver XCUITest (`vo789`). |
| Interactive simulator lanes | Live touch input (`siminput`), ShareSheet (`simaccept466-share`), and Mobile Safari (`simaccept466-safari`). |
| watchOS and visionOS devices | `inix sim run` and `inix sim test` install an app on a watchOS or visionOS 27.0 simulator device, open it through Carousel or SurfBoard, keep the screen, and run XCUITest (`watchvision`). |
| Extended simulator runtimes | tvOS, watchOS, and visionOS 27.0 simulator runtimes (`simrt`, `vmrtsim`). |
| Metal on Linux | AIR-to-SPIR-V shader translation and Vulkan/Lavapipe execution (`metal-linux.yml`), plus QuartzCore `default.metallib` and Lavapipe GPU blur in `backboardd` (`simgpu793`). |

Preview and debugger command details are in [docs/preview-debugger.md](docs/preview-debugger.md).

## Current Limits

- The macOS UI driver supports a subset of `XCUIApplication` for the target app only. System UI, other apps and macOS VoiceOver automation are outside that subset.
- `inix-xcodebuild` supports `build` and `test` for macOS destinations. `archive` requires an iOS device destination.
- The consumer `setup` action exposes iOS, iPadOS, and macOS SDKs only by default and does not bundle Apple's Metal compiler. Optional native `x86-64` Metal compilation is available via the `metal-wine` component using a user-supplied `Metal_Developer_Tools*.exe` installer (or private CI cache) under offline Wine (`scripts/metal-wine/`).
- Core ML runtime behaviour is unverified.
- Public CocoaPods trunk repositories are untested. Only local `:path` pods are tested.
- `OpenAppleMacrosServer` covers `SwiftUIMacros`, `FoundationModelsMacros`, and `PreviewsMacros` only. `SwiftData`, `TipKit`, `AppIntents`, and `#Predicate` are not covered in the consumer bundle yet.
- App Store Review submission is unverified. Uploads stop at App Store Connect processing.

## Documentation

- [Zero-gaps and performance parity invariant](docs/PARITY-INVARIANT.md)
- [Benchmarks (ComputeSDK structure: 5/6 byte-for-byte resource compilers; `scntool` canonical-content match on the empty-scene fixture (`INIXSCN1`), not raw `.scn` bytes)](docs/benchmarks.md)
- [Consumer CI guide](docs/consumer-ci.md)
- [Physical device CLI (`inix device`)](docs/device-cli.md)
- [Reusable Apple distribution workflow](.github/workflows/apple-distribute.yml)
- [Platform and API capability matrix (INIX-038)](docs/research/inix-038-capability-matrix.md)
