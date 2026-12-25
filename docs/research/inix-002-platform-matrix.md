# INIX-002: Current platform and architecture matrix

Task: 1.INIX-002 in `TASKS.md`. Access date for every source below: **2026-10-17**. Compiled on x86-64 Linux; nothing here was executed on Apple hardware. Anything not backed by a cited source is marked **unverified**.

## 1. Sources

Apple release notes pages are client-rendered. Content was read from the same DocC JSON that backs each page (`https://developer.apple.com/tutorials/data/documentation/<path>.json`). Those pages carry no date, so release dates come from the Apple releases feed (S2).

| Id | Source | Used for |
|---|---|---|
| S1 | https://developer.apple.com/support/xcode/ (no page date) | Xcode to SDK, host, deployment target and Swift table |
| S2 | https://developer.apple.com/news/releases/rss/releases.rss (items dated 2026-06-25 to 2026-10-15; truncated at 41 items) | Release dates and build numbers |
| S3 | https://developer.apple.com/documentation/xcode-release-notes/xcode-27-release-notes | Xcode 27 contents, Intel deprecation, `arm64e.x1` |
| S4 | https://developer.apple.com/documentation/xcode-release-notes/xcode-27_1-release-notes | Xcode 27.1 |
| S5 | https://developer.apple.com/documentation/xcode-release-notes/xcode-27_2-release-notes (Beta 3) | Xcode 27.2 beta |
| S6 | https://developer.apple.com/documentation/xcode-release-notes/xcode-26_6-release-notes | Last Tahoe-hosted Xcode |
| S7 | https://developer.apple.com/documentation/macos-release-notes/macos-27-release-notes | Rosetta and macOS 28 Intel statement |
| S8 | iOS and iPadOS, watchOS, tvOS, visionOS 27 release notes under `https://developer.apple.com/documentation/<platform>-release-notes/` | `arm64e.x1` device list; no architecture drops stated |
| S9 | https://www.swift.org/blog/swift-6.4-released/ (2026-09-15) | Swift 6.4 release |
| L1 | Local inputs, section 6 (SDKSettings.json, swiftinterface headers) | Triples, architectures, minima, compiler strings |
| T1 | https://www.macrumors.com/2026/09/14/macos-golden-gate-marks-the-end-of-an-era-2/ (secondary, 2026-09-14) | Corroboration only: macOS 27 runs on Apple silicon only |

## 2. Versions

### 2.1 Xcode

| Channel | Xcode | Build | Date (S2) | Host macOS (S1, S3-S5) | Swift | Source |
|---|---|---|---|---|---|---|
| Stable | 27.1 | 27A9275 | 2026-10-15 | Tahoe 26.6 or later, Apple silicon only | 6.4 | S1, S2, S4 |
| Beta | 27.2 beta 3 | 27B5038j | 2026-10-14 | Tahoe 26.6 or later | 6.4 | S1, S2, S5 |
| Previous major | 27 | 27A266a | 2026-09-14 | Tahoe 26.6 or later | 6.4 | S1, S2, S3 |
| Last Tahoe line | 26.6 | 17F113 | 2026-06-25 | Tahoe 26.2 to 26.x | 6.3 | S1, S2, S6 |

Notes:
- Xcode 27 "will only install and run on Apple silicon Macs" (S3, Intel Deprecation). Stated for 27; 27.1 and 27.2 notes (S4, S5) repeat the same host floor and add no Intel host.
- Whether Xcode 26.6 runs on Intel Macs is **unverified** (S1 lists only macOS host versions).
- S5 known issue: Xcode 27.2 SDKs for macOS, watchOS, tvOS and visionOS wrongly report 27.1 as a valid deployment target. Do not use 27.1 as a minimum when testing against 27.2 beta.
- Clang: Apple's notes (S3) do not state an Apple Clang version. Compiler strings recovered from local inputs: section 2.3.

### 2.2 SDKs and OS releases

| Platform | Stable SDK (Xcode 27.1, S1) | Beta SDK (Xcode 27.2 beta 3, S1/S5) | Stable OS release (S2) | Beta OS (S2) |
|---|---|---|---|---|
| iOS | 27.1 | 27.2 | 27.0.1 (24A446), 2026-09-28 | 27.2 beta 4 (24B5110a), 2026-10-13 |
| iPadOS | 27 (S4 text says "iPadOS 27") | 27.2 | 27.0.1 (24A446), 2026-09-28 | 27.2 beta 4 (24B5110a), 2026-10-13 |
| macOS | 27 | 27.2 | 27.0.1 (26A434), 2026-09-28 | 27.2 beta 4 (26B5112a), 2026-10-13 |
| tvOS | 27 | 27.2 | 27.0 (24J361), 2026-09-14 | 27.2 beta 3 (24K5103f), 2026-10-05 |
| watchOS | 27 | 27.2 | 27.0.1 (24R365), 2026-09-28 | 27.2 beta 4 (24S5112a), 2026-10-13 |
| visionOS | 27 | 27.2 | 27.0.1 (24M372), 2026-09-28 | 27.2 beta 4 (24N5114a), 2026-10-13 |

Notes:
- Xcode 27.1 ships an iOS 27.1 SDK, but no iOS 27.1 OS release appears in S2 (feed is truncated at 41 items; earlier 27.0 entries are not shown). A stable iOS 27.1 runtime is **unverified**. Treat the stable runtime as 27.0.1 until a source shows otherwise.
- macOS release name for 27 is "Golden Gate" (S7).
- Mac Catalyst: iOS 27.1 specific APIs fail to compile for Catalyst in 27.1 and 27.2 beta 3 (S4, S5 known issues).

### 2.3 Swift and clang

| Item | Value | Source |
|---|---|---|
| Swift shipped in Xcode 27, 27.1, 27.2 beta 3 | Swift 6.4 (language modes 6, 5, 4.2, 4) | S1, S3-S5 |
| Swift shipped in Xcode 26.6 | 6.3 | S1 |
| swift.org stable | Swift 6.4, announced 2026-09-15; install page lists 6.4.1 | S9 |
| Apple compiler string, macOS 27.0 SDK swiftinterface | `Apple Swift version 6.4 effective-5.10 (swiftlang-6.4.0.31.4 clang-2100.3.31.1)` | L1 (local `cltools27`) |
| Apple compiler string, Xcode 26.0 SDK swiftinterface | `Apple Swift version 6.2 effective-5.10 (swiftlang-6.2.0.19.9 clang-1700.3.19.1)` | L1 (local `xcode-disk-26`) |
| Apple Clang version in Xcode 27.1 / 27.2 beta 3 | **unverified** (only the early macOS 27.0 SDK string above is available; it may predate the shipped compiler) | none |
| Upstream LLVM / Swift for Linux locally | LLVM 23.1.3; Swift 6.4.1 (`swift-6.4.1-RELEASE`) | L1 |

## 3. Triples, deployment minima and architectures

Triple evidence is the local `SDKSettings.json` and swiftinterface headers (L1). The 26.0 columns come from the Xcode 26.0 platform SDKs; the macOS 27 row comes from the macOS 27.0 SDK in `cltools27`. Versioned triples for 27 follow the pattern `-apple-<os>27.0`; this is inferred from the macOS 27 swiftinterface (`x86_64-apple-macos27.0`) and was verified for watchOS and visionOS (device and simulator) in 2.INIX-010 from the Xcode 27.0 SDKs (`SDKSettings.json`, `.tbd`, linked Mach-O); it remains unverified for tvOS.

| Platform | Device triple (arch) | Simulator triple (arch) | SDK archs (26.0 local; 27.0 where noted) | Deployment minimum (S1: Xcode 27.x) | Minimum in local SDK (L1) |
|---|---|---|---|---|---|
| iOS / iPadOS | `arm64-apple-ios27.0`, `arm64e-apple-ios27.0` | `arm64-apple-ios27.0-simulator`, `x86_64-apple-ios27.0-simulator` | device: arm64e, arm64; simulator: arm64, x86_64 | iOS 15 (iPadOS 15) up to 27 | 12.0 (26.0 SDK) |
| macOS | `arm64-apple-macos27.0`, `x86_64-apple-macos27.0`, `arm64e-apple-macos27.0` | none (native) | x86_64, x86_64h, arm64, arm64e; macOS 27.0 SDK adds `arm64e.x1` | macOS 12 up to 27 | 12.0 (27.0 SDK); 10.13 (26.0 SDK) |
| Mac Catalyst | `arm64-apple-ios27.0-macabi`, `x86_64-apple-ios27.0-macabi` | none | same archs as macOS | 13.1 (local SDK) | 13.1 |
| tvOS | `arm64-apple-tvos27.0`, `arm64e-apple-tvos27.0` | `arm64-apple-tvos27.0-simulator`, `x86_64-apple-tvos27.0-simulator` | device: arm64e, arm64; simulator: arm64, x86_64 | tvOS 15 up to 27 | 12.0 (26.0 SDK) |
| watchOS | `arm64-apple-watchos27.0`, `arm64e-apple-watchos27.0`, `arm64_32-apple-watchos27.0` (verified 2.INIX-010) | `arm64-apple-watchos27.0-simulator`, `x86_64-apple-watchos27.0-simulator` (verified 2.INIX-010) | device: arm64, arm64e, arm64_32; simulator: arm64, x86_64 | watchOS 9 up to 27 | 4.0 (26.0 SDK) |
| visionOS | `arm64-apple-xros27.0`, `arm64e-apple-xros27.0` (verified 2.INIX-010) | `arm64-apple-xros27.0-simulator`, `x86_64-apple-xros27.0-simulator` (verified 2.INIX-010) | device: arm64e, arm64; simulator: arm64, x86_64 | visionOS 1 up to 27 | 1.0 (26.0 SDK) |

Statements and their status:
- **arm64e**: listed for every device platform and macOS in L1. New `arm64e.x1` slice (Hardware-Checked Pointer Arithmetic) is introduced in Xcode 27 (S3, S8). Per S8 it targets iPhone with A20 Pro or later, Mac with M6 or later, Apple Watch with S11 or later. The watchOS 27 device SDK lists `arm64e.x1`; the visionOS 27 SDK does not (verified 2.INIX-010); tvOS is unverified. App Store upload of the `arm64e.x1` slice has a known issue with automatic signing on Tahoe 26.6 (S3).
- **arm64_32**: present for watchOS device in the 26.0 SDK (L1). Presence in the watchOS 27 SDK is **verified** (2.INIX-010: `Archs` lists arm64_32; an ILP32 Mach-O links); S8 (watchOS 27 notes) does not mention it, and the S1 watchOS device minimum is 10 for debugging.
- **x86_64 simulators**: present in the 26.0 SDKs for iOS, tvOS, watchOS and visionOS (L1). The watchOS and visionOS 27 SDKs still ship x86_64 simulator slices (verified in 2.INIX-010); other platforms were not checked here. Xcode 27 runs only on Apple silicon (S3), so any x86_64 simulator would run through Rosetta (S3 mentions simulators "used with Rosetta"). The task rule stands: a simulator binary is not a working Linux simulator.
- **Deployment target range** for Xcode 27.x per S1: iOS 15-27, iPadOS 15-27, tvOS 15-27, watchOS 9-27, visionOS 1-27, macOS 12-27. The local SDKSettings values (12.0, 10.13 and so on) are SDK-level floors and differ from Xcode's supported range; the Xcode range wins for planning.
- **Device debugging floor** in Xcode 27: iOS 17, tvOS 17, watchOS 10, visionOS (S3). This is a runtime-test constraint, not a build constraint.
- Interface Builder in Xcode 27 can compile UIKit documents without downloading a simulator (`toolchain` mode, default; S3). Relevant to INIX-045.

## 4. Decision: macOS Intel (x86_64)

**Decision (2026-10-17): treat macOS x86_64 as optional, lower-priority output. arm64 is the required macOS architecture. Do not require x86_64 for deployment target 27.0 or later. Keep x86_64 only as an opt-in cell for deployment targets below 27.0.**

Evidence:
1. Xcode 27 does not build Universal by default for macOS or DriverKit deployment target 27.0 or later: `ARCHS_STANDARD` drops x86_64, which can be added to `ARCHS` explicitly (S3, Intel Deprecation).
2. The macOS 27 SDK still "supports back deploying Universal (Intel and Apple Silicon) apps to macOS 12 and later" (S3). The SDK still lists x86_64 and x86_64h (L1, macOS 27.0 SDK).
3. Xcode 27 installs and runs only on Apple silicon; "Intel development is still possible with macOS versions that support Rosetta like macOS 27" (S3).
4. Rosetta behaviour in macOS 27 changes and "all Intel-based software will no longer be compatible with macOS 28.0, excluding legacy games" (S7). macOS 27 is therefore the last release that runs x86_64 apps.
5. macOS 27 runs only on Apple silicon Macs (T1, secondary; Apple's own statement is implied by S3 and S7 but a primary compatibility page was not retrieved: **unverified** primary).

Consequences for iNIX:
- The Linux build host is x86-64 and clang cross-targets any slice, so host CPU does not constrain producing x86_64 macOS binaries. Running them still requires an Intel Mac or Rosetta; runtime coverage for x86_64 is therefore optional and unverified by default.
- The "latest stable" macOS cell is `arm64` plus `arm64e` against the macOS 27 SDK at deployment 27.0. A separate "back-deploy Universal" cell (arm64 plus x86_64, deployment 12.0 to 26.x) is optional.
- Whether Linux-hosted tooling can emit valid Universal binaries and signed bundles is not established here (INIX-045 and later rows).
- Xcode 27 command line tools are expected to be arm64-only on the Apple side; this affects any plan that reuses Apple executables on x86-64 Linux (INIX-045). This is an inference from "Apple silicon only", not a measured fact: **unverified**.

## 5. Gaps to close

| Gap | Where to look next |
|---|---|
| Apple Clang version shipped in Xcode 27.1 and 27.2 beta 3 | Xcode toolchain `swift-frontend --version`; swiftinterface headers in the 27.1 SDKs |
| Stable iOS 27.1 / tvOS 27.0.1 runtime existence | Apple releases feed beyond the 41-item window |
| x86_64 simulator and arm64_32 in 27 SDKs | `SDKSettings.json` in 27 platform SDKs (INIX-006) |
| Primary Apple macOS 27 compatibility page | Apple macOS 27 system requirements |
| `arm64e.x1` validity per platform | SDK `SupportedTargets` in each 27 SDK |
| Xcode 27 release dates for 27.1 beta (27A9269 on 2026-09-18) and any RC | Apple releases feed |

## 6. Local inputs

Directory `<data-dir>/downloads/` (read only; names and versions only; hashes not yet recorded):

| Entry | Name or version observed | Note |
|---|---|---|
| `7zip-26.04` | 7zip 26.04 | `7zz` present |
| `apple-current.sucatalog.gz` | Apple software update catalogue | fetched 2026-10-16, contents not examined |
| `assetkit-e763558` | xtool-org/AssetKit commit `e763558` | source tarball |
| `cltools27` | pkg `com.apple.pkg.CLTools_SDK_macOS_NMOS` 27.0.0.0.1788430688 | contains `MacOSX27.0.sdk` only (macOS SDK, not a full Xcode) |
| `hfsfuse` | version not determined | source tree |
| `llvm-23.1.3` | LLVM 23.1.3 Linux X64 | `clang version 23.1.3` |
| `omarchy-apple-dev-66a11a3` | commit `66a11a37dfc0bfb755d04bde1ecbeedc17753b3b` | source tarball |
| `oras-1.3.4` | ORAS 1.3.4 | has `checksums.txt` |
| `rcodesign-0.29.0` | apple-codesign 0.29.0 x86_64 unknown linux musl | has `.sha256` |
| `swift-6.4.1` | Swift 6.4.1 RELEASE for Ubuntu 24.04 | signature and keys present; extracted `usr` |
| `xcode-disk-26` | Xcode 26.0-era platform SDKs (iOS 26.0 build 23A339, macOS 26.0 build 25A352, tvOS 23J352, watchOS 23R351, visionOS 23M336, DriverKit 25.0) | extracted SDK tree (the raw `disk.img` is no longer kept: pinned by registry digest in `scripts/sdk/xcode_images.py`, INIX-382); no toolchain `usr/bin` found at the expected path |
| `xtool-1.22.2` | xtool 1.22.2 AppImage, x86_64 | extracted `squashfs-root` |

Implications: local Xcode-derived inputs are one major version behind the current stable (26.0 versus 27.1). The only 27-generation input is the macOS 27.0 SDK in `cltools27`. No iOS, tvOS, watchOS or visionOS 27 SDK is held locally (INIX-006).
