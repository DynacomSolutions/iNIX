# 10.INIX-745: Tauri apps on Linux (macOS .app; Tauri iOS in 10.INIX-781)

`cargo tauri build --target <apple triple> --bundles app` on Linux, with the bundle made by Tauri's own macOS bundler. Users: consumer
(35.1745: release Apple legs, macos-preview), LayoutDemo (2.740: release macos-universal) and consumer app (epic 6: macos-release).
Phase 1 (10.INIX-780) is the macOS `.app`; phase 2 (10.INIX-781) is Tauri iOS (XcodeGen, CocoaPods, xcarchive).

## Why upstream does not build it on Linux

tauri-bundler compiles its macOS bundler (`src/bundle/macos`: `app.rs`, `icon.rs`, `sign.rs`, `dmg`, `ios.rs`) and tauri-cli its macOS
settings (entitlements, the `Info.plist` merge) only on macOS hosts (`#[cfg(target_os = "macos")]`). On Linux `--bundles app` is ignored
and `PackageType::MacOsBundle` is not even offered. Nothing in that code needs macOS: it writes `Info.plist` with the plist crate, the
`.icns` with the icns crate, copies resources, frameworks and `macOS.files`, and calls three programs: `codesign --force -s ID
[--options runtime] [--keychain K] [--entitlements F] PATH` (tauri-macos-sign `keychain.rs`), `xattr -crs APP` and, for
`universal-apple-darwin`, `lipo -create`. `actool` is called only for an `.icon` (Icon Composer) file, `hdiutil` only for `--bundles dmg`.

## What iNIX does (`scripts/tauri-apple`)

| File | Role |
| --- | --- |
| `patch.py` | widens those gates to Linux hosts (Cargo target deps icns, tauri-macos-sign, time, plist; `mod macos`; the app, ios and dmg dispatch arms; the package type list; error variants; the CLI's entitlements and `Info.plist` merge). `patch_binary` skips the app and dmg as on macOS hosts. The updater archive of the app is chosen by target, with the macOS tar code. Every edit must match, so a tauri version whose source moved fails instead of half patching. |
| `build.sh V OUT` | tauri-cli V from crates.io (sha256 from the crates.io index), tauri-bundler at the version of tauri-cli's own `Cargo.lock` (sha256 from that lock), `patch.py`, then `cargo build --release --locked` with only tauri-bundler's lock entry turned into the patched path. Kept per version and `patch.py` hash. |
| `bin/codesign` | rcodesign: `-s -` signs ad hoc; `--options runtime` is `--code-signature-flags runtime`; `--entitlements` is `--entitlements-xml-file`; `--shallow`, as codesign without `--deep`. Another identity needs `INIX_CODESIGN_P12` and `INIX_CODESIGN_P12_PASSWORD_FILE` (no keychain). Also `--verify` and `-d`. |
| `bin/xattr` | no-op: a Linux tree has no Finder or quarantine attributes to clear. |
| `bin/lipo` | llvm-lipo of the bundle's LLVM. |
| `compare.py` | `manifest APP` and `diff LINUX MAC`: layout, file types and modes, sha256 of every non-code file, `Info.plist` key by key, each Mach-O slice (cpu, filetype, `LC_BUILD_VERSION` platform/minos/sdk, libraries, rpaths) and its code signature (CodeDirectory version, flags, identifier, team, hash type, page size, runtime, exec segment flags, special slots, entitlements, DER entitlements, CMS or ad hoc, requirements), and the sealed file and rule lists of `_CodeSignature/CodeResources`. Standard library only, so the Mac runs the same code. |
| `mac_oracle.sh` | the Mac side: stock tauri-cli (crates.io, same version), same Rust, builds `examples/tauri-apple-probe` for aarch64 and universal, prints both manifests and codesign's view. |
| `ci.py` | `cli` (Rust if missing, then `build.sh`) for the setup action; `probe` builds the probe and diffs it with the Mac record. |

10.INIX-802: rcodesign keeps the entitlements, flags and identifier of an existing signature that the command line does not set, while Apple `codesign --force` starts from nothing. `bin/codesign` therefore strips the signature of the main executable (`inix-unsign.py`, the copy of `scripts/signing/unsign.py` that setup installs) before a sign without `--entitlements`, so a re-sign no longer keeps `allow-jit` from the earlier pass. With `--entitlements` it still keeps the old flags and identifier. `selftest_codesign.py` checks this offline with a fake rcodesign, and `ci.py resign` checks it on the probe apps with the real one, plus a control that shows rcodesign alone keeps the entitlements.

The consumer entry gets it with `components: ... tauri` (`docs/consumer-ci.md`, "Build a Tauri macOS app").

Fix on the way, in `scripts/cargo-apple/cc.sh` (10.INIX-744): the wrapper's own `--target=x86_64-apple-macos10.12` overrode rustc's
`-mmacosx-version-min` (clang `-Woverriding-option`), so every `x86_64-apple-darwin` binary had minos 10.12. The triple now carries no
version when the call gives a `-m<os>-version-min`; arm64 was not visibly hit only because its floor is 11.0.

## Evidence

Probe, same commit, Linux vs Mac (`examples/tauri-apple-probe/mac-oracle.json`, Mac oracle run
https://github.com/DynacomSolutions/iNIX/actions/runs/43190890294: macOS 26.5, Xcode 27.0, stock tauri-cli 2.12.4, rustc 1.99.0, ad hoc;
Apple `codesign --verify --strict --deep`: valid, satisfies its Designated Requirement). Linux: patched tauri-cli 2.12.4, same rustc, iNIX
SDKs, clang and ld64.lld. For `aarch64-apple-darwin` and `universal-apple-darwin` every area is equal: layout and modes, the 5 non-code
files byte for byte (the `.icns` too), all `Info.plist` keys (the merged `Info.plist` included), slices, filetype, platform, minos 11.0,
sdk 27.0, rpaths, and the ad hoc signature (identifier, flags adhoc+runtime, sha256, entitlements and DER entitlements, slots, empty CMS,
runtime 27.0.0, exec segment flags, special slots, CodeDirectory 0x20500, requirements) and the sealed resource lists. Allowed
differences (`ci.py` EXPECT):

| Area | Linux | Mac | Why |
| --- | --- | --- | --- |
| `macho.dylib_order` | lld order | ld64 order | the same libraries; symbols bind by library ordinal |
| `signature.page_size` (arm64) | 4096 | 16384 | rcodesign 0.29 has no page size option; both verify, and the consumer release jobs re-sign with rcodesign on the Mac, so shipped apps have 4096 |
| extra `CFNetwork` load | yes | no | 10.INIX-782: lld takes the first loaded definition (CFNetwork, an implicit public re-export of ApplicationServices > CoreServices); Apple's ld searches explicit libraries (Foundation) first. Relinking with the MacOSX 26.5 SDK gives the same, so it is the linker, not the SDK |

Real app, read-only: consumer app v0.2.25 (3aec507d), `cargo tauri build --target aarch64-apple-darwin --bundles app` with patched
tauri-cli 2.11.4 (its npm pin) and `APPLE_SIGNING_IDENTITY=-`, against the Mac-built release asset `consumer app-0.2.25-aarch64.app.tar.gz`
(SHA256SUMS checked). Equal: layout, 7 non-code files (icns, resources, chrome-extension files, licence page), 15 `Info.plist` keys,
platform macos, minos 11.0, rpaths, identifier, hash type, page size (4096: the release was re-signed by rcodesign), entitlements, slots,
sealed resource lists. Different only by the release steps and the Mac's Xcode 26: `Contents/CodeResources` (stapled ticket), Developer ID
CMS, team and requirement (ours is ad hoc before that step), sdk 26.0 vs 27.0, and the CFNetwork load and load order above.

SDK 27 (iNIX) vs the Mac's SDK 26: relinking the probe with the MacOSX 26.5 and 27.0 SDKs gives the same 290 imports, libraries and weak
binds; only the `LC_BUILD_VERSION` sdk field (and the signature runtime version taken from it) differs. The builds print no availability or
deprecation warnings. One visible effect: without `MACOSX_DEPLOYMENT_TARGET`, the cc crate takes `xcrun --show-sdk-version` as the C
deployment target (27.0 here, 26.x on a Mac with Xcode 26), as it does on a Mac; `cargo tauri build` always sets the variable, so Tauri
apps are not affected. No SDK 26 pin is needed.

CI: `consumer-setup.yml` job `sample` runs `ci.py probe` with the action's `tauri` component and fails on any other difference.

## Tauri iOS (10.INIX-781)

`cargo tauri ios build` drives four Mac programs: `xcodegen`, `xcodebuild` (build, archive, `-exportArchive`), `xcrun` (`simctl`, `agvtool`) and
`security` (the keychain for `IOS_CERTIFICATE`). On a Mac, the crates' build scripts also build each plugin's Swift package through swift-rs.

### What iNIX does

1. **Host gates.** `scripts/tauri-apple/patch.py` widens tauri-cli's, tauri-bundler's and cargo-mobile2's iOS host gates to Linux, and passes
   `RUSTUP_*` to Xcode's script phase.
2. **Swift code.** The patched cargo-mobile2 passes `gen/apple/.tauri/inix-cargo.toml` to the iOS `cargo build` with `--config`. Without that
   file the app links with no Swift code in it.
   - The build scripts of tauri, tauri-plugin and tauri-utils build that code only on a macOS host. `swift_patch.py` copies the consumer's
     locked versions of the three crates, widens those gates to Linux, and writes `inix-cargo.toml` as a `[patch.crates-io]`.
   - The stand-in restores `Cargo.lock` after each build.
3. **xcodebuild.** `bin/xcodebuild` sends build and archive to `inix-xcodebuild` (10.INIX-742/743), unsigned. The export signs, as Xcode's
   export re-signs an archive. The script phase ("Build Rust Code") runs with the caller's PATH, HOME and TMPDIR (`INIX_SCRIPT_ENV=caller`),
   because it talks to tauri-cli's options server on 127.0.0.1.
4. **swift.** `bin/swift` maps swift-rs's `swift build --sdk/--triple` to `--swift-sdk arm64-apple-ios --build-system native`.
   - Static products use the bundle's librarian. Setup names it libtool, so SwiftPM gives libtool's arguments (10.INIX-798).
   - `-lclang_rt.ios` comes from Xcode's clang runtimes in the bundle (`INIX_CLANG_RT_DARWIN`).
5. **security.** `bin/security` keeps file keychains. `-exportArchive` goes to `export_archive.py` (9.INIX-681) with the identities of the
   keychain search list and the profiles in `~/Library/MobileDevice`.

### Evidence

- **Mac oracle.** `scripts/tauri-apple/mac_oracle_ios.sh` uses stock tauri-cli 3.0.0-alpha.4 with Xcode 27.0, unsigned. Run 43513900617
  gave `examples/tauri-ios-probe/mac-oracle.json`. Run 43515590944 added the resource bytes and `assetutil --info`.
  - Earlier runs failed to link (undefined `_init_plugin_opener`, ...). Xcode 27's SwiftPM makes the `@_cdecl` symbols local, and swift-rs
    1.0.8 makes them global again with rustup's `llvm-objcopy`.
  - It did not find it: Xcode sets the script phase's `HOME` build setting to the account's home, and stock tauri-cli passes no
    `RUSTUP_HOME`. The rustup proxy then read the runner's own toolchain, which has no llvm-tools.
  - The oracle passes `HOME=$HOME` to Xcode.
- **Linux compared with the Mac.** The archive file list and the archive Info.plist are equal apart from `CreationDate`. The app's layout,
  file types, Mach-O platform, minos 16.0, sdk 27.0 and its 29 libraries are equal too. These differ:
  - `Info.plist`: `BuildMachineOSBuild` is absent; `DTXcode` and `DTXcodeBuild` are 2710/27A9275, from the action's Xcode 27.1 metadata,
    against 2700/27A266a. Both use the same iPhoneOS 27.0 SDK.
  - Later (CI run 45043047934, 2026-11-22) the action's bundle has the iPhoneOS 27.1 SDK (24A94232). The Mach-O sdk and the `DTSDK*` and
    `DTPlatform*` keys now differ from the Mac record too. `ci.py ios` accepts that difference only when the values are the bundle SDK's own.
  - Icons: Xcode writes the app icon PNGs as CgBI (premultiplied RGBA, `iDOT`); viraptor actool wrote plain RGB PNGs in this run. Both have the same
    sizes and the source's `tEXt` chunks. Since 10.INIX-799, viraptor actool writes CgBI PNGs too.
  - `Assets.car`: the same icon sets, multisize sets and packed images.
  - `LaunchScreen.storyboardc/Info.plist`: the same keys, another bplist encoding. The `.nib` files are equal.
  - The load order of the libraries (ld64.lld).
- **Signed export.** With the Dynacom distribution identity and the App Store profile of `dev.inix.throwaway` (local only, never in CI), the
  build gave a 5.5 MB `.ipa`:
  - signed by Apple Distribution: Dynacom Solutions Ltd (EXAMPLE001), with the profile embedded;
  - `get-task-allow` false and `beta-reports-active` true, in the XML and DER entitlements.

  CI repeats this with a throwaway CA (`ci.py ios`), and checks that a development profile is refused.
- **Not served:**
  - Pods from the trunk spec repo (their source downloads). Local pods work since 10.INIX-794 (CocoaPods 1.16.2, `components: cocoapods`).
  - `tauri ios dev` and `tauri ios run`.
