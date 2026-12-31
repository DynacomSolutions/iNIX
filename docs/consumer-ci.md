# Apple builds in another repository's CI (consumer entry)

> This guide is for repositories of Dynacom Solutions. The action reads its inputs from a private registry. Outside that organisation, start with the quick start in the [README](../README.md).

10.INIX-741. Use this when a DynacomSolutions repository must build for macOS or iOS on Linux, without a Mac runner and without an iNIX checkout.

## Platform support

iNIX builds `arm64` apps for macOS and `arm64` simulator binaries for iOS, tvOS and watchOS.
watchOS device builds support both `arm64_32` and `arm64`.
The iOS device build also supports optional `arm64e` and `arm64e.x1` slices with the patched linker.

Rows 10.INIX-919 and 10.INIX-939 to 10.INIX-942 retired Intel (`x86_64`) output for macOS and these simulators, along with the Rosetta check.
Tools reject these Intel targets and name `arm64` in the error message.

## What you get

The action `DynacomSolutions/iNIX/.github/actions/setup` installs iNIX's pinned inputs into the job:

| Tool | Version | Variable |
| --- | --- | --- |
| Swift toolchain (`swift`, `swiftc`; on `PATH` first) | 6.4.1 | `INIX_SWIFT_BIN` |
| Darwin Swift SDK bundle `darwin` (triples `arm64-apple-ios`, `arm64-apple-ios-simulator`, `arm64-apple-macosx`; no x86_64 triple, 10.INIX-919, 10.INIX-942) | Xcode 27.1 SDKs | `INIX_SWIFT_SDK`, `INIX_SWIFT_SDKS_PATH` |
| SDK folders | MacOSX 27.0, iPhoneOS, iPhoneSimulator of Xcode 27.1 | `INIX_SDK_MACOSX`, `INIX_SDK_IPHONEOS`, `INIX_SDK_IPHONESIMULATOR` |
| LLVM `clang`, `ld64.lld`, `llvm-objdump` and the rest (on `PATH` after Swift) | 23.1.3 | `INIX_CLANG`, `INIX_LD64_LLD`, `INIX_LLVM_BIN` |
| `rcodesign` (ad hoc and certificate signing, notary) | 0.29.0 | `INIX_RCODESIGN` |
| `dxrun` (with `components: swift dxrun`) | this iNIX commit | `DXRUN`, `INIX_DXRUN` |
| Cargo set-up for `aarch64-apple-darwin`, `aarch64-apple-ios`, `aarch64-apple-ios-sim` (with `components: swift dxrun rust`): linker, `CC_`/`CXX_`/`AR_` for the cc crate, an `xcrun` stand-in, and the dxrun test runner | this iNIX commit | `CARGO_TARGET_<TRIPLE>_LINKER`, `CARGO_TARGET_<TRIPLE>_RUNNER` |
| Darwin root for `dxrun` (with `dxrun`) | macOS 26.6 shared cache and system files of the Xcode 27.1 Cirrus image, Darwin's `/bin` (`sh`, `bash`, `stty`, ...), XCTest runtime and Swift overlay of Xcode 27.1 | `DXROOT`, `INIX_XCTEST` |
| Patched `qemu-aarch64` and the `dxtrap` plugin (x86-64 or explicit `DXTRAP`) | qemu 11.1.3 with iNIX patches 0001 and 0002 | `QEMU`, `INIX_DXTRAP` |
| `darwin-run SECONDS PROGRAM [ARGS...]` (with `dxrun`; on `PATH`) | `scripts/darwinuser/run.sh` | `INIX_DARWIN_RUN` |
| iOS simulator runtime for `dxrun` (with `dxrun`, unless `simulator: false`) | iOS 27.0 (24A434) of the Xcode 27.1 Cirrus image; XCTest and Swift Testing of the Xcode 27.1 iPhoneSimulator platform | `SIMROOT`, `INIX_SIM_DEVELOPER`, `INIX_SIM_TEST_FLAGS` |
| `sim-run SECONDS PROGRAM [ARGS...]` and `sim-xctest SECONDS BUNDLE.xctest` (with `dxrun`, unless `simulator: false`; on `PATH`) | `scripts/darwinuser/simrun.sh`, `simxctest.sh` | `INIX_SIM_RUN`, `INIX_SIM_XCTEST` |
| `cargo-tauri` (with `components: tauri`; on `PATH`): `cargo tauri build --target aarch64-apple-darwin --bundles app` makes the macOS `.app` on Linux, with `codesign` (rcodesign), `xattr` (no-op) and `lipo` (llvm-lipo) stand-ins on `PATH` | tauri-cli of the `tauri-cli` input (default 2.12.4) from crates.io, patched by `scripts/tauri-apple/patch.py` | `INIX_TAURI_BIN` |
| Tauri iOS (with `components: tauri xcodeproj`; on `PATH`): `xcodegen`, and `xcodebuild`, `xcrun`, `security`, `swift`, `swift-rs-clang` stand-ins for `cargo tauri ios init` and `cargo tauri ios build` | XcodeGen 2.46.0 built from source (`scripts/tauri-apple/xcodegen.sh`); `scripts/tauri-apple/bin` | `TAURI_INIX_ENV`, `INIX_CLANG_RT_DARWIN`, `SWIFT_RS_CLANG` |
| `sim-launch [--springboard] [--screenshot PATH] [--alive SECONDS] [--wait-for TEXT] APP.app [ARGS...]` (with `dxrun`, unless `simulator: false`; on `PATH`): install and launch an iOS simulator app with the runtime's `backboardd`; with `--springboard` the device also runs SpringBoard and the app opens through it, as `simctl launch` does | `scripts/darwinuser/simlaunch.py`, `machbroker`, `fixtures/lshost.c`, `fixtures/notifyhost.c`, `simbridge/` | `INIX_SIM_LAUNCH`, `INIX_MACHBROKER`, `INIX_LSHOST`, `INIX_SIM_CATALOGUE`, `INIX_NOTIFYHOST`, `INIX_SIMBRIDGE`, `INIX_APPSNAP` |
| `inix-xcodebuild` (with `components: swift dxrun xcodeproj`; on `PATH`): `xcodebuild build`, `test` and unsigned `archive` of the repository's own `.xcodeproj` | `scripts/xcodeproj-ingest/inix_xcodebuild.py`, Swift Build (patched `swbuild` and `swift-build`, `toolchains.lock`) | `INIX_XCODEBUILD`, `INIX_SWBUILD`, `INIX_DEVELOPER_DIR`, `INIX_XCCONFIG`, `INIX_PYDEPS` (the pinned numpy wheel that app icon scaling needs, installed once per node) |
| `pod` (with `components: cocoapods`; on `PATH`): CocoaPods 1.16.2 for `pod install` into the workspace | Ruby 3.3.6 and the gem closure pinned in `scripts/ci/cocoapods-inputs.sh` (built in iNIX CI, one registry artefact) | none |
| `inix-safari-web-extension-converter` (with `components: swift xcodeproj`; on `PATH`): `xcrun safari-web-extension-converter` for a web extension folder; its Xcode project builds with `inix-xcodebuild` | `scripts/safari-ext/convert.py` | `INIX_SAFARI_WEB_EXTENSION_CONVERTER` |
The action writes the variables to the job environment. It also writes `env.sh` in the folder of the `home` output; source it in a shell that does not have the job environment.

On Linux, the `dmg-attach` action exports `INIX_ATTACH726` for read-only DMG inspection. It reads UDIF images with zlib, raw, zero and sparse ignore chunks. It accepts GPT or Apple partition maps with one HFS+ volume. It needs no toolchain or registry credentials. Pin it to a reviewed iNIX commit.

## Setup time

10.INIX-785. Every CI job has at most 10 minutes, so the action is held to 3 minutes on a cold node and 30 s on a warm one (job `timing` of `.github/workflows/consumer-setup.yml` fails above either).

10.INIX-935. The cold time is mostly the registry download (about 12 GB), so a slow node made the check fail on pull requests that did not touch setup (#1041, #1044, #1057, #1060: cold 299 to 520 s, the same code 111 s on a free node). The job now judges what the repository controls (`node-load.sh verdict`):
- It records the bytes that the pod receives. A cold run above the layer sizes of the registry manifests (times 1.02, plus 150 MB: about 400 MB in all, so one more copy of any bundle above that size fails) fails: an extra download. A warm run above 64 MB fails: a lost cache hit. Both fail on a busy node too.
- It samples the receive rate each second. The seconds with at least 2 MB/s are download seconds. The seconds with an idle network are the repository's own time (unpack, configure, the rest) and always count.
- The download seconds beyond what a 150 MB/s node needs for the same bytes are taken out of the cold time. The 180 s and 30 s limits stay. A download that is slow for a reason in the repository (a pull moved to the slow replica) is not caught by time, only by its bytes and by the host choice test (10.INIX-872).
- Both limits grow with the pressure that the run measured over its own window (the highest of node and pod IO and CPU waits, at most 100%): at 63% the cold limit is 293 s. A free node keeps the limits within 10%. Over the scaled limit with a pressure of 40% or more, the time is NOT MEASURED, not a failure (PR 1063 attempt 3: cold 525 s, node I/O stalled 50%, 13 GB received). The bytes rules still fail an extra download or a lost cache hit on any load. The step log prints the pressure, the throttled seconds and a disk probe.
- A time still over a limit on a node whose load samples are busy is NOT MEASURED, as before. The step log prints the bytes, the download seconds and the verdict text. Settings: `INIX_RX_FACTOR`, `INIX_RX_SLACK`, `INIX_WARM_RX_MAX`, `INIX_REF_RATE`, `INIX_NET_ACTIVE`. Test: `selftest_node_load.py`.

- The toolchain bundle, the Darwin root and the simulator runtime are each unpacked once per node and key into the cache folder (`inix-xcode`, `inix-dxroot`, `inix-simroot` below `INIX_NODE_CACHE`; without that variable, a folder of the job), streamed from the registry, the three in parallel. Later jobs on that node, and parallel jobs that wait for the first, reuse them read-only.
- The toolchain leaves out what no Apple build uses (`.github/actions/setup/toolchain-cache.sh`): of LLVM Fortran, MLIR, lldb, BOLT, GPU offload, the clang tooling (clangd, clang-tidy), compiler-developer tools (llc, opt, lli) and static libraries; of Swift lldb, sourcekit-lsp, docc and Embedded Swift. `INIX_LLVM_BIN` keeps clang, the lld family, the `llvm-*` binary tools (ar, nm, objdump, objcopy, lipo, libtool-darwin, dwarfdump) and `dsymutil`.
- `dxrun` and the qemu artefact are cached per node as well.
- A job that only uses `darwin-run` can pass `simulator: false` (10.INIX-848): setup then leaves out the iOS simulator runtime, about 8 GB to unpack on a node that has not got it yet, and `SIMROOT`, `INIX_SIM_*`, `sim-run`, `sim-xctest` and `sim-launch` are not set or installed. The default is `true`, so a job that passes nothing gets what it got before.
- `SIMROOT` (14.INIX-809) is the real path `.../Runtime.simruntime/Contents/Resources/RuntimeRoot`, as on a Mac. The old path `<root>/RuntimeRoot` stays as a symlink to it. `sim-run` and `sim-launch` pass the real path as `DYLD_ROOT_PATH` and `SIMULATOR_ROOT`, so the runtime's dyld loads the accessibility bundles (UIKit.axbundle). Use `$SIMROOT` as it is; do not build another path to the runtime. `SIMROOT_HOME` names the runtime root folder (it holds `.inix-simroot`, `Developer` and `Runtime.simruntime`), because the parent of `SIMROOT` is no longer that folder.
- The Darwin root and the simulator runtime are unpacked by `scripts/ci/root-unpack.sh` (10.INIX-848): a progress line every 30 s, a stalled download resumed, and a job cancelled during the unpack leaves its finished layers and partial download for the next job on the node.
- The simulator runtime comes without its non-English localisations by default (`sim-locales`, below; 10.INIX-825): 4 zstd layers (`ci/inix-simroot-trim`, pushed by iNIX CI), fetched and unpacked in parallel by `scripts/ci/root-unpack.sh simroot-trim` (the same progress lines, resume and kept layers as above) into `inix-simroot-trim/KEY` in the cache folder. Three quarters of the full runtime's 577k files are non-English `.lproj` content, and its cold pull is bound by the number of files written. Without the trimmed artefact (an iNIX ref whose CI has not packed it) the action falls back to the full runtime.
- The trimmed toolchain is also kept as its own zstd artefact (`ci/inix-xcode-trim`, pushed by iNIX CI), so a cold node reads about a third of the bytes and skips the one-core gunzip of the full bundle; without it the action falls back to the full bundle.
- The toolchain layer is downloaded to a file before it is unpacked (`.github/actions/setup/blob-fetch.sh`, 10.INIX-803): an attempt ends only when no data arrives for 60 s, not after a fixed time, and the next attempt resumes the part with a Range request; the file's sha256 must match the layer digest. A slow node is slower, not failed.
- After a green main run, the `protect` job makes the CI node's registry replica hold the four artefacts of that commit, so a pinned commit never waits on a replica miss.
- Each large layer is read from the faster of the registry replica and the primary (10.INIX-858): `blob-fetch.sh` reads the first 8 MiB from the replica, and from the primary too when the replica gives less than 50 MB/s. The replica runs on one node. A runner on another node read it at about 5 MB/s, so a cold setup there took 20 minutes or more. The log line `blob-fetch: ... read HOST N MB/s; fetching from HOST` shows the choice. The `timing` job measures this rate first. When even the faster host cannot deliver the simulator runtime in 3 minutes, the job gives a warning and does not run the cold and warm measurement.
- oras reads from the same host (10.INIX-872). Every `blob-fetch.sh` probe writes its result to the node's choice file (`CI_SCRATCH/registry-choice`), and the oras shim reads it; with no choice yet, the first oras read probes once and the reads beside it wait for that result. The log line `ci: oras reads from the primary ...` shows it. The `timing` job's check (`setup-rate.sh`) estimates the cold setup's own reads: every large layer at the same time, plus the oras inputs, plus 60 s for unpacking. A node that reads one stream fast but all of them slowly gets the warning too.
- The action prints its time (`inix setup: Ns in all (toolchain, dxroot, simroot)`) and gives it as the `seconds` output.

## Run a Darwin test binary (`components: swift dxrun`)

> **Scope note:** `dxrun` (including `DXRUN_NOPATCH=1` mode) executes user-supplied Darwin binaries for Linux CI compatibility only. It does not bypass DRM, FairPlay, or code-signing enforcement.

10.INIX-760. `darwin-run` runs an ARM64 Mach-O program through `dxrun`. [Linux ARM64](native-arm64.md) runs it directly. Linux x86-64 uses `qemu-aarch64`. Both use the Darwin root for `/System` and `/usr/lib`. The program's exit code and output pass through, so it works as a test runner:

```yaml
      - uses: DynacomSolutions/iNIX/.github/actions/setup@<commit SHA on iNIX main>
        with:
          registry-user: ${{ secrets.INIX_REGISTRY_USER }}
          registry-password: ${{ secrets.INIX_REGISTRY_PASSWORD }}
          components: swift dxrun
      - run: |
          "$INIX_CLANG" --target=arm64-apple-macos11 -isysroot "$INIX_SDK_MACOSX" -fuse-ld=lld -framework CoreFoundation -o selftest selftest.c
          darwin-run 600 ./selftest "$PWD"
```

- The first argument is a time limit in seconds; the program is stopped after it (exit code 124).
- Put the binary and the files it writes on a host path such as the work tree or `$CI_SCRATCH`. Paths under the root's own folders (`/System`, `/Library`, `/Applications`) are served from the root, which is read-only.
- Cargo: set `CARGO_TARGET_AARCH64_APPLE_DARWIN_RUNNER="darwin-run 600"`. The Cargo linker set-up is 10.INIX-744.
- The action sets `DXROOT` and `INIX_XCTEST`. The root includes the macOS XCTest Swift overlay, `libXCTestSwiftSupport.dylib` and the Swift modules of `Testing.framework`.
- For SwiftPM tests, derive the platform developer folder from the guest `INIX_XCTEST` path. Pass its framework and module folders to SwiftPM and its framework and library folders to the linker:

```sh
developer_guest=$(dirname "$(dirname "$(dirname "$INIX_XCTEST")")")
platform_developer="$DXROOT$developer_guest/Platforms/MacOSX.platform/Developer"
frameworks="$platform_developer/Library/Frameworks"
developer_lib="$platform_developer/usr/lib"
swift build --swift-sdk arm64-apple-macosx --build-system native --build-tests -c release \
  -Xswiftc -F -Xswiftc "$frameworks" -Xswiftc -I -Xswiftc "$developer_lib" \
  -Xlinker -F -Xlinker "$frameworks" -Xlinker -L -Xlinker "$developer_lib"
DYLD_FRAMEWORK_PATH="$developer_guest/Platforms/MacOSX.platform/Developer/Library/Frameworks:$developer_guest/Platforms/MacOSX.platform/Developer/Library/PrivateFrameworks" \
  DYLD_LIBRARY_PATH="$developer_guest/Platforms/MacOSX.platform/Developer/usr/lib" \
  darwin-run 600 "$INIX_XCTEST" .build/arm64-apple-macosx/release/MyTests.xctest
```

- The Swift SDK bundle does not contain XCTest. These flags load Apple's target-specific module and link its support library from `DXROOT`.
- Swift Testing uses the same flags and the same command. Write `import Testing` and `@Test` functions. `xctest` runs the XCTest cases first and the `@Test` functions after them. Check for the line `Test run with N tests`, because a bundle that links only `Testing` runs no `@Test` function and still exits with 0. Link `XCTest` too, as Xcode and SwiftPM do.
- For app-hosted tests and separate UI targets, see [Run project tests on Linux](#run-project-tests-on-linux).
- Use the release configuration for macOS XCTest cross-builds. SwiftPM signs debug macOS products with entitlements and needs Apple's `codesign`.
- The first job on a node unpacks the root (about 7 GB on disk; about 2.8 GB is downloaded) into the cache folder, `inix-dxroot/KEY`. Later jobs on that node reuse it. It is pulled in parallel with the toolchain (see [Setup time](#setup-time)).
- Sockets: loopback TCP and UDP (`127.0.0.1`, `::1`; listen, accept, connect, non-blocking I/O) and tokio's kqueue driver work (10.INIX-757). A connect or send to any other address fails with `ENETUNREACH` unless `DXRUN_NET=1` is set; a bind to any address is allowed. Local (AF_UNIX) sockets work too: bind, listen, accept and connect on a path (the temp dir, `tempfile`, a local IPC endpoint), datagrams between bound paths, and the peer's credentials (`peer_cred`, `getpeereid`) (10.INIX-784). A path under `/var/run` keeps `ENOSYS`: Apple's daemons listen there and none of them runs under dxrun.
- Keychain (10.INIX-753): every `darwin-run` of a job joins one macOS session (`DXRUN_SESSION`, set by the action to `$RUNNER_TEMP/darwin-session`). The first `darwin-run` starts it (about 10 s): Apple's `securityd` under dxrun. The Security framework's keychain calls (`SecKeychain*`, keyring crates) and `/usr/bin/security` then work as on the Mac runner. Like the Mac runner's user, `$HOME` gets a locked login keychain, `~/Library/Keychains/login.keychain-db`, as the default and the only search-list entry. A CI script that makes its own keychain uses the same `security` commands as on the Mac (`create-keychain`, `unlock-keychain`, `default-keychain -s`, `list-keychains -s`, `lock-keychain`, `delete-keychain`), run with `darwin-run`. The session has no window server, as a Mac CI job has none: a locked keychain refuses a find without asking for a password (-25293 or -25308, as the Mac answers). Unset `DXRUN_SESSION` to run with no session.
- Environment (10.INIX-922): the first Darwin process gets what a Mac process has. `PATH` keeps the host's entries, as a CI job on the Mac keeps the runner's, so a Darwin program that runs a host tool by name (a stand-in `codesign`, `cargo`) finds it. dxrun adds `/bin` and `/sbin` when the host `PATH` lacks them (a Linux host lists `/usr/bin` only), and sets launchd's `/usr/bin:/bin:/usr/sbin:/sbin` when there is no `PATH`. `cat` or `sleep` run by name are then the root's Darwin tools: a name in `/usr/bin`, `/bin`, `/usr/sbin` or `/sbin` that the root has in another of these folders is missing from the first, as on a Mac, and the search goes on. `TMPDIR` is the per-user temp directory (`/var/folders/XX/NAME/T/`, the string that `confstr` answers) when the host has no `TMPDIR` and the root has that folder writable; a host `TMPDIR` stays. Child programs keep the environment their parent gives them.
- What dxrun does not serve yet (for example `CGEventSourceCreate`, `IOPlatformUUID`, `launchctl managername`) is listed in the board rows 10.INIX-738, 752 and 758.

## Run iOS simulator tests (`components: swift dxrun`)

10.INIX-761. `sim-run` starts a Linux-built iOS-simulator program (`arm64-apple-ios-simulator`, `aarch64-apple-ios-sim`) the way `simctl spawn` does on a Mac: the macOS dyld of the Darwin root hands it to the simulator runtime's `dyld_sim`. No simulator is booted, so this covers logic tests without `launchd_sim` or a host app. `sim-xctest` runs an XCTest bundle in it with the iPhoneSimulator platform's `xctest` agent, covering both XCTest and Swift Testing cases. `inix-xcodebuild test` runs unit tests only (standalone or app-hosted). For UI tests (XCUITest), use `scripts/darwinuser/xcuitest_run.py` with `sim-launch --xcuitest` (see [XCUITest, VoiceOver and Interactive Simulator Lanes](#xcuitest-voiceover-and-interactive-simulator-lanes)).

```yaml
      - uses: DynacomSolutions/iNIX/.github/actions/setup@<commit SHA on iNIX main>
        with:
          registry-user: ${{ secrets.INIX_REGISTRY_USER }}
          registry-password: ${{ secrets.INIX_REGISTRY_PASSWORD }}
          components: swift dxrun
      - run: |
          swift build --swift-sdk arm64-apple-ios-simulator --build-system native --build-tests $INIX_SIM_TEST_FLAGS
          sim-xctest 900 .build/arm64-apple-ios-simulator/debug/MyPackagePackageTests.xctest
```

- `INIX_SIM_TEST_FLAGS` gives `swift build` the XCTest and Testing frameworks and Swift modules, which the Swift SDK bundle does not have. It is several words: leave it unquoted.
- The exit code is `xctest`'s (0 when all tests pass, 1 when one fails). Pass extra environment to the test process with `SIM_EXTRA_ENV="NAME=value ..."`; the simulator process gets only the environment a `simctl spawn` gives it.
- The device's data folder (its `HOME` and `TMPDIR`) is `SIMHOME`, under `$INIX_HOME/sim-device`.
- Cargo: with `components: swift dxrun rust`, `cargo test --target aarch64-apple-ios-sim` runs the test binaries under `sim-run` (the rust component's runner reads `SIMROOT`).
- The first job on a node unpacks the runtime into the node's cache, as for the Darwin root.
- Locales (10.INIX-825): by default (`sim-locales: en`) the runtime has no non-English localisations. In every bundle that has an English one (`en.lproj`, `en_*.lproj`, `Base.lproj`, `English.lproj`) the others are left out; a bundle with only non-English localisations keeps them. A system string asked for in another language then comes back in English, as on a Mac whose runtime lacks that language: Foundation falls back to the bundle's development region. Your own app's and test bundle's `.lproj` folders are not touched. If your tests check system text in other languages (for example `-AppleLanguages (fr)` and a UIKit button title), give the full runtime; its first pull on a node is slower:

```yaml
      - uses: DynacomSolutions/iNIX/.github/actions/setup@<commit SHA on iNIX main>
        with:
          registry-user: ${{ secrets.INIX_REGISTRY_USER }}
          registry-password: ${{ secrets.INIX_REGISTRY_PASSWORD }}
          components: swift dxrun
          sim-locales: all
```

## Launch an iOS simulator app (`components: swift dxrun`)

10.INIX-778. `sim-launch` does what `simctl install`, `simctl launch`, a liveness check and `simctl terminate` do on a Mac, for a UIKit or SwiftUI app built for `arm64-apple-ios-simulator`. It copies the app into a fresh device, starts the runtime's `backboardd` beside it (UIKit stops at launch without it: "backboardd isn't running"), starts the app, checks that it is still running after `--alive` seconds (default 5), then terminates it. This is the route that 10.INIX-770 made equal to the Mac on Linux (`docs/research/inix-770-ios-launch-verdict.md`).

```yaml
      - run: |
          swift build --swift-sdk arm64-apple-ios-simulator --build-system native -c release --product MyApp
          mkdir -p MyApp.app && cp app/Info.plist .build/arm64-apple-ios-simulator/release/MyApp MyApp.app/
          rcodesign sign MyApp.app
          sim-launch --alive 5 --wait-for "MyApp: started" MyApp.app
```

- The `.app` needs an `Info.plist` with at least `CFBundleIdentifier`, `CFBundleExecutable` and `CFBundlePackageType` `APPL` (example: `examples/consumer-ci/app/Info.plist`; keep it out of the target's source folder, where SwiftPM rejects an `Info.plist`). SwiftPM does not make the bundle; copy the executable and the plist into it as above.
- Exit code 0: the app started, was still running after `--alive` seconds, and was terminated. Exit code 1: it did not start, it exited before then, or it never printed the `--wait-for` text (crash, `exit()`); the last lines of the launch log are printed. Exit code 2: usage or a missing input. Exit code 75 (`--springboard`, 14.INIX-939): runningboardd started the app twice, so the device log holds the lines of both runs; launch the device again.
- Output: `BUNDLE_ID: PID` when the app starts (as `simctl launch`), the app's own stdout and stderr, then `alive after N s` and `terminated`. Write to stderr, or flush stdout, if a line must appear before the terminate.
- `backboardd`'s and the bootstrap stand-in's output goes to the device's launch log, `$INIX_HOME/sim-launch/<UDID>/Logs/launch-<BUNDLE_ID>.log`.
- Pass environment to the app with `SIMCTL_CHILD_NAME=value` (the app gets `NAME=value`), as with `simctl launch`. `SIMCTL_CHILD_DYLD_INSERT_LIBRARIES` reaches the app only, not `backboardd` or the bootstrap stand-in (10.INIX-742).
- `--until-exit`: wait for the app to exit by itself (bounded by `--timeout`) and exit with its status, instead of the `--alive` check and terminate. `inix-xcodebuild test` runs hosted tests this way.
- `--screenshot PATH` with `--springboard` (14.INIX-810): after the `--alive` window, write the screen as a PNG at `PATH`, as `simctl io screenshot` does. It has the device type's pixel size (iPhone 17 Pro: 1206x2622) and no Dynamic Island (the device starts with `SBSuppressDynamicIslandCompletely`, which the Mac's CoreSimulatorBridge sets for each screenshot). The pixels are the newest frame that backboardd's SimFramebuffer stand-in kept (the first, 10th, 60th and 200th submit and every 30th), so give `--alive` enough seconds for the app to be on screen and a later frame to follow. Exit code 1 when no frame exists or its size is not the screen's. Compare with the Mac's screenshot with `scripts/darwinuser/imgcmp.py` (at least 99% of the pixels within 8/255; `--mask-top` hides the status bar). `sb865_linux.sh` checks it against the Mac's screenshot of ScreenProbe (Mac oracle run 44071759665) in the springboard lane.
- `--screenshot PATH` without `--springboard` (14.INIX-921, needs `INIX_APPSNAP`, which the `appshot` lane builds): for an app that no SpringBoard opens, so that it has no scene and backboardd shows no frame of it. A library (`scripts/darwinuser/appsnap`, built by the setup action) is inserted into the app only. After the `--alive` window sim-launch asks it for a snapshot, and the app draws its own visible windows on the CPU (`-[CALayer renderInContext:]`, lowest window level first, on black) at the screen's scale, with the pixel size above. Not in the picture: the status bar, the Dynamic Island, the home indicator and system blurs, which SpringBoard and the render server draw. Exit code 1 when the app writes no PNG or its size is not the screen's. The `appshot` lane checks an app with a classic window (`fixtures/appsnap-probe.m`, the test pattern of ScreenProbe) against the same Mac screenshot.
- `--io-screenshots` (14.INIX-920, only with `--springboard`, not with `--screenshot`): the device keeps the Dynamic Island (it starts without `SBSuppressDynamicIslandCompletely`) and writes `sim-launch.json` in its folder (`SIM_LAUNCH_HOME/UDID`) while it runs. `simctl.py io booted screenshot [--type=png] [--mask=ignored] PATH` (or `io UDID screenshot PATH`) then does what the Mac's CoreSimulatorBridge does for each screenshot: it makes the bridge stand-in write the key live through cfprefsd, waits for the next frame of backboardd's SimFramebuffer stand-in, converts it, and clears the key. The PNG is the screen without the island, as the Mac's. The frame before it has the island, and the island is back after the clear. Create `Logs/ctl/done` in the device folder to end the `--alive` window early. `scripts/darwinuser/iosnap.py` is the host side (`--self-test`). The setup action does not install `simctl.py` or `iosnap.py` in `$INIX_HOME/bin` yet, and the `xcrun simctl` shim does not serve `io`: a consumer runs `python3 -I scripts/darwinuser/simctl.py io ...` from a checkout of iNIX. Known limit: the stand-in keeps one frame file for each submit stream, so a frame with the island can replace the file in the 1.5 s before the copy. The lane tries a screenshot up to 8 times.
- QuartzCore swapchain check (14.793). Set `INIX_QUARTZCORE_METALLIB` to the iOS 27 simulator's QuartzCore `default.metallib` and `VK_DRIVER_FILES` to the Lavapipe ICD. Run `python3 -IB scripts/darwinuser/selftest_simgpu791.py`. The fixture runs the backdrop imageblock and SIMD blur through the softmtl wire in bounds modes 0 and 2. A mock IOSurface passes the GPU readback to the production swapchain dump code. The fixture checks the dump and the PNG from `simctl io screenshot`.
- To give `backboardd` its own GPU bridge, start `mtlhost FIFO_DIR`. Set `INIX_JOB_ENV_com_apple_backboardd` to `DYLD_INSERT_LIBRARIES=SOFTMTL_DYLIB INIX_SOFTMTL_GPU=FIFO_DIR` before `sim-launch --springboard`. Each FIFO pair serves one process at a time.
- For the full-screen comparison, run the same scene with blur and system chrome on both systems. Match the simulator runtime, device, appearance and status bar settings. Capture `mac.png` with `xcrun simctl io booted screenshot mac.png`. Capture `linux.png` with `python3 -IB scripts/darwinuser/simctl.py io UDID screenshot linux.png`. Run `python3 -IB scripts/darwinuser/imgcmp.py linux.png mac.png --diff diff.png`. This checks all pixels, including system chrome. At least 99% must be within 8/255 in every RGBA channel.
- `--timeout SECONDS` (default 600) bounds the whole run.
- `--wait-for TEXT`: start the `--alive` window only once a line of the app's stdout or stderr contains `TEXT` (exit code 1 if the app exits first or `--timeout` ends). Without it the window starts when the app's process is spawned. Under qemu on a busy runner the app can still be in dyld or SwiftUI start-up 5 s later, so it is killed before it prints anything and its first line is lost (10.INIX-779: run 42997202592). Print a start line to stderr and pass it here.
- The terminate is a `SIGKILL`, as `simctl terminate`: output still buffered in the app (stdout to a pipe or file is fully buffered) is lost. Write lines that must be seen to stderr, or flush stdout.
- `backboardd` stays up for the whole `--alive` window. It used to crash about 60 s after its start, in its own dispatch timer (10.INIX-770). dxrun now makes the kernel workloops that libdispatch asks for with `kqueue_workloop_ctl` (10.INIX-790), and a 120 s run has no crash.
- Launch modes: headless `sim-launch` starts `backboardd` and the app without SpringBoard, so `App.init` runs without a UI scene (use `sim-xctest` for logic tests). Full-scene `sim-launch --springboard` boots SpringBoard, FrontBoard, `runningboardd`, and on-demand system services so the app gets a live scene, display framebuffer, touch input, and XCUITest support. CI gates these full-scene and snapshot lanes in `.github/workflows/consumer-setup.yml`: `springboard`, `iosnap`, `appshot`, `pingshot`, `siminput`, `simaccept466-share`, `simaccept466-safari`, `simgpu793`, `vo789`, `xcuitest787-ios`, and `xcuitest787-tvos`.
- How it runs: `machbroker` (from the qemu artefact) is the booted device's Mach port broker. `lshost` (`scripts/darwinuser/fixtures/lshost.c`, built at set-up for the simulator) is the bootstrap stand-in: it starts `com.apple.backboardd` from the runtime's own launchd plist, answers for `com.apple.GameController.gamecontrollerd`'s services (`backboardd` crashes without them), and starts the app once `backboardd` has checked in `com.apple.backboard.display.services` (`scripts/darwinuser/coresim_catalogue.json`: `launchDaemons`, `launchOnDemand`, `launchAfter`). The Darwin root holds CoreSimulator's `iphoneos` platform frameworks (`SimulatorHID`, `SimFramebuffer`), which `backboardd` loads.

## Install and run a launchd agent or daemon (`components: swift dxrun launchd`)

10.INIX-751. `launchctl` on `PATH` is a stand-in (`scripts/darwinuser/launchctl.py`) for the part of launchctl that installs and runs launchd jobs: `bootstrap`, `bootout`, `print`, `list`, `kickstart [-k] [-p]`, `kill`, legacy `load [-w]` and `unload`, `enable`, `disable`. A script that installs a LaunchAgent on a Mac runs unchanged: `launchctl print gui/$(id -u)` answers, so it takes the LaunchAgent path without `sudo`.

```yaml
      - uses: DynacomSolutions/iNIX/.github/actions/setup@<iNIX main SHA>
        with:
          registry-user: ${{ secrets.INIX_REGISTRY_USER }}
          registry-password: ${{ secrets.INIX_REGISTRY_PASSWORD }}
          components: swift dxrun launchd
      - run: |
          launchctl bootstrap "gui/$(id -u)" ~/Library/LaunchAgents/dev.example.agent.plist
          launchctl print "gui/$(id -u)/dev.example.agent" | grep 'state = running'
```

- The job runs as launchd runs it: its own session, cwd `WorkingDirectory` or `/`, stdin `/dev/null`, stdout and stderr appended to `StandardOutPath` and `StandardErrorPath`, launchd's environment (`HOME`, `USER`, `LOGNAME`, `SHELL`, `TMPDIR`, `PATH` `/usr/bin:/bin:/usr/sbin:/sbin`, `XPC_FLAGS`, `XPC_SERVICE_NAME`, `OSLogRateLimit`, `SSH_AUTH_SOCK` in `gui/<uid>`) plus `EnvironmentVariables`. `RunAtLoad`, `KeepAlive` (true, `SuccessfulExit`, `Crashed`), `ThrottleInterval` (10) and `ExitTimeOut` (5) behave as launchd's. `bootout` sends `SIGTERM`, then `SIGKILL` after `ExitTimeOut`, and returns when the job has stopped.
- A Mach-O program runs under dxrun with the network on (`DXRUN_NET=1`: its sockets are the pod's own). Its environment has two names of dxrun's own as well: `DYLD_SHARED_REGION` and `__CFPREFERENCES_AVOID_DAEMON`. Any other program (a Linux ELF such as the runner's `node`, or a script) runs as it is.
- Output, exit codes and error text are the Mac's (`launchd751_eq.py`: no differences on the keys a script reads). `print` shows the keys scripts read (`state`, `pid`, `runs`, `last exit code`, `last terminating signal`, `path`, `program`, `arguments`, the environment blocks, `properties`), not launchd's coalition and jetsam bookkeeping.
- Domains: `gui/<uid>` and `user/<uid>` of the caller; `system` for root, as on a Mac (a user may `print system`). `UserName` needs root.
- Lifetime: each loaded job has a supervisor process. It lives until `bootout` or the end of the CI job, as a launchd service lives until the Mac shuts down. A pod does not outlive its job, so a later workflow run cannot read the status of a service installed by an earlier one: check it in the same job.
- Not provided: Apple's own `/bin/launchctl` under dxrun (it needs launchd's private protocol, 10.INIX-738), XPC services, `launchctl managername` and `asuser` (10.INIX-753), and launch-on-demand keys (`Sockets`, `MachServices`, `WatchPaths`, `StartInterval`, `StartCalendarInterval`).

## Build a Tauri macOS app (`components: tauri`)

10.INIX-745, details in `docs/research/inix-745-tauri-apple.md`. Upstream tauri-cli bundles a `.app` only on a macOS host. With `tauri` in
`components` (it implies `rust`) the action builds the `tauri-cli` version you name from crates.io with Tauri's own macOS bundler enabled
on Linux. The bundle is made by the same Tauri code as on a Mac: Info.plist (with your `Info.plist` merged), the `.icns`, resources,
`macOS.files`, frameworks, then `codesign --force -s IDENTITY [--options runtime] [--entitlements FILE]` of each binary and the app.

```yaml
      - uses: DynacomSolutions/iNIX/.github/actions/setup@<commit SHA on iNIX main>
        with:
          registry-user: ${{ secrets.INIX_REGISTRY_USER }}
          registry-password: ${{ secrets.INIX_REGISTRY_PASSWORD }}
          components: swift rust tauri
          tauri-cli: 2.12.4            # the version your Mac job pinned
      - run: npm ci                    # if beforeBuildCommand needs it
        working-directory: app
      - run: cargo tauri build --ci --target aarch64-apple-darwin --bundles app
        working-directory: app/src-tauri
        env:
          APPLE_SIGNING_IDENTITY: "-"   # ad hoc, as the Mac job did before its own signing step
```

- `tauri-cli` 2.x and 3.x (tested: 2.11.4, 2.12.4, 3.0.0-alpha.4; 10.INIX-795) are served. Give the version your project pins.
- Call `cargo tauri` (or `cargo-tauri`), not `npm run tauri`: the npm package `@tauri-apps/cli` is a prebuilt Linux binary without the macOS
  bundler.
- Always give `--target`: the bundle lands in `target/<triple>/release/bundle/macos/<productName>.app`. Only `aarch64-apple-darwin` is served: `x86_64-apple-darwin` and
  `universal-apple-darwin` fail, because iNIX makes arm64 macOS apps only (10.INIX-919). The `rust` component installs no x86_64 macOS standard library, so `cargo` and
  `cargo tauri` stop first with rustc's "target may not be installed" error. Do not follow its `rustup target add` advice: build `aarch64-apple-darwin`.
- Signing: `APPLE_SIGNING_IDENTITY: "-"` signs ad hoc. For a certificate, set `INIX_CODESIGN_P12` and `INIX_CODESIGN_P12_PASSWORD_FILE` (a .p12
  file and its password file; there is no keychain), or sign afterwards with `rcodesign sign --p12-file ... --for-notarization`, as the
  consumer release jobs already do. Notarise, staple and dmg: `.github/workflows/apple-distribute.yml` (10.INIX-747).
- `--bundles dmg` is not served (no `hdiutil`); make the dmg with 10.INIX-747. An `.icon` (Icon Composer) file needs `actool` and is not
  served; PNG and `.icns` icons are.
- Rust: PATH's `cargo` when there is one (install it before this action; the `rust` component adds the three Apple targets with
  `rustup`), else the action installs Rust 1.99.0 with those targets under the tools folder. tauri-cli 2.12.4 (the default) and 3.0.0-alpha.4 come prebuilt from the registry (`scripts/ci/tauri-inputs.sh versions`, 10.INIX-791), in seconds; another version is built in the job (about 5 minutes).

### Updater archive, install and verify (10.INIX-755)

`cargo tauri build --target aarch64-apple-darwin --bundles app` with `bundle.createUpdaterArtifacts: true` and `TAURI_SIGNING_PRIVATE_KEY` also writes `APP.app.tar.gz` and `APP.app.tar.gz.sig` on Linux. A job can then check what a user gets, with no Mac:

- `python3 -I scripts/tauri-apple/minisign.py verify --pubkey KEY.pub --sig APP.app.tar.gz.sig APP.app.tar.gz` checks the signature as tauri-plugin-updater does (Ed25519 over the BLAKE2b-512 of the file, the key id and the trusted comment). An altered archive and a signature of another key are refused.
- `tar -xzf APP.app.tar.gz -C DIR` gives the bundle. `codesign --verify --deep --strict APP.app` (the stand-in on `PATH`) accepts it and refuses a bundle with an altered resource. For a bundle it runs `scripts/signing/adhoc.py` (ad hoc first, then an identity signature): the main executable's CodeDirectory, the files that CodeResources seals and the nested code. For an identity signature it also runs `rcodesign verify` on the main executable (CMS signature). It does not check the CMS signature of nested code, a certificate chain or notarisation.
- A dmg opens by `python3 -I scripts/gatekeeper/attach726.py attach IMAGE MOUNTPOINT` and `... detach MOUNTPOINT`, the Linux route for `hdiutil attach -nobrowse -readonly -mountpoint` (10.INIX-726). `scripts/bundle/assemble.py make_macos_dmg` writes a dmg on Linux (needs xorriso).
- `scripts/tauri-apple/ci.py install` does all of this for `examples/tauri-apple-probe` (consumer setup, lane `tauri2`).
- `scripts/tauri-apple/ci.py launch` (10.INIX-924, 10.INIX-930, consumer setup lanes `tauritar` and `tauridmg`, components `swift rust tauri dxrun`, `simulator: false`) starts the installed app under `dxrun` from the `.tar.gz` install (`tauritar`) and from the `.dmg` volume (`tauridmg`). It builds a run variant of the probe (`examples/tauri-apple-probe/run-report.rs`) and runs it under `lshost`, `wshost`, and `machbroker`. Both lanes pass `--require webview` and gate on `wk: created`, `setup`, `start`, `finish`, and `js TITLE WIDTH`: Tauri creates its window and WebView, loads the page, and runs page JavaScript.
- `scripts/tauri-apple/spctl929.py` (10.INIX-929, consumer setup lane `tauripolicy`) runs `spctl --assess` on the installed ad hoc bundle (`.app.tar.gz`, the same bundle quarantined, and the attached `.dmg`) under `dxrun` with `lsd`, `trustd`, `securityd`, and `syspolicyd`. It compares the answers against the Mac record `examples/tauri-apple-probe/mac-spctl.txt`.
- `scripts/darwinuser/wk927_linux.sh` (10.INIX-927, consumer setup lane `build`) runs `wkprobe` under `lshost` and `machbroker` and requires the Mac's lines: `wk: created`, `loading`, `start`, `commit`, `finish` and `js iNIX 320` (about 60 s, bounded at 150 s). lshost serves the `com.apple.lsd.` names by default (10.INIX-666). WebKit looks up `com.apple.lsd.mapdb` while it makes a WKWebView; a served name gives a port that nothing receives on, so `wk: created` never appears. It was no dxrun change: the 14.INIX-814 merge and main hang the same way with the default names and pass without them.
- `scripts/darwinuser/wk749_linux.sh` (10.INIX-749, 10.INIX-951, 10.INIX-954, consumer setup lane `build`) runs `wkpage` with `/usr/libexec/lsd` behind `lshost` and `machbroker`, loading a local HTML file (`loadFileURL`) with a script. It uses WebKit's default response policy and requires `wk: created`, `loading`, `start`, `response mime=text/html canShow=1 url=page.html`, `commit`, `finish` and `js iNIX page 42 320`. In lane `build` it runs with `WK749_SNAP=require` and gates the 320x240 WebView snapshot (`wk: snap 320x240`, `wk: snap centre R G B`, and `scripts/darwinuser/wk749_snap.py` checking the PNG size, red centre and rendered top-left text pixels). When a pinned Mac capture exists at `docs/research/artifacts/inix-render-plan/mac-wkpage-*.png` (or `WK749_ORACLE` is set), it compares pixels via `scripts/darwinuser/imgcmp.py` (99% within 8/255, diff written to `diff.png`); while no pinned Mac PNG exists it logs `wk749: oracle PENDING` unless `WK749_ORACLE_REQUIRE=1` is set (`WK749_ORACLE=none` skips the oracle check). Cross-process Mach semaphores (`P_SEMA` shared via `memfd` futex in `dxrun` under `DXRUN_TASKTOKENS=1`) allow WebContent and WebKit.GPU to synchronise the snapshot stream. It adds up to 240 s to lane `build` (about 60 s before the lsd run, which scans CoreTypes.bundle).
- `scripts/tauri-apple/ci.py update` (10.INIX-928, consumer setup lane `tauriupdate`) runs the update driver of the installed app under `dxrun`. The run variant of the probe holds `examples/tauri-apple-probe/run-update.rs`, which does what `tauri-plugin-updater` 2.14 does on macOS, with the standard library, `minisign-verify` (the crate the plugin uses, pinned `=0.2.5`) and `flate2`. With `--inix-update=ENDPOINT` the app asks the endpoint (`{{target}}`, `{{arch}}` and `{{current_version}}` filled in), reads the JSON, downloads the archive of `platforms.darwin-aarch64`, and checks its minisign signature against `plugins.updater.pubkey` of its own config. A version in the signature's trusted comment must be the announced version. Only then it unpacks the archive into a staging folder next to the app (dropping the top folder, as the plugin does), swaps the bundle by two renames, and starts the new version with `--inix-updated`, which prints its version and the setting that the old version wrote. The probe is built as 0.1.0 and 0.2.0 with a throwaway key, and 0.1.0 runs against a local server on 127.0.0.1 in five scenarios. `good`: the bundle on disk equals the 0.2.0 build (files, modes, Mach-O, signature), passes `codesign --verify --deep --strict`, and the new version prints `update: running 0.2.0`. `tampered` (one flipped bit in the archive) and `wrongkey` (the signature of another key): `update: refused: signature: ...`, exit 5, the bundle unchanged, nothing unpacked. `uptodate` and `nocontent` (204): nothing to do. `run.sh` exits 0 whatever the app did, so `ci.py` reads the exit code from lshost's `exited status` line (`lshost_exit`). `update-selftest` checks the verdict code offline. Not served in `tauriupdate`: the `renamex_np` swap of the plugin (the fallback of two renames runs), the privileged install (AppleScript), and `https` endpoints (the local server speaks `http`).

## Run a WebKit page spec under dxrun (10.467)

Source the consumer setup environment with dxrun components. Run the example from the repository root:

```sh
bash scripts/darwinuser/wk749_linux.sh --spec examples/consumer-ci/webkit.spec.json "$OUT"
```

Set `OUT` to a fresh output directory. The example writes `saved.png` from the 320 × 240 WebView.
The runner stops at the first failed step. It reports the step number, action and failure in `run.txt`.
The runner exits with 1 for a step failure, 3 for WebContent termination, 4 for a spec or step timeout, or 64 for an invalid spec.
The outer dxrun launcher can time out with exit code 124.

A spec is a JSON object with an ordered, non-empty `steps` array. Each step has an `action` field and accepts `timeoutMs`.
The default is 5 seconds per step, 60 seconds for navigation and 90 seconds for a snapshot. The whole spec has a 210-second limit.

| Action | Fields and behaviour |
| --- | --- |
| `navigate` | Start the spec with this action. Supply `html` (inline content), `file` (local HTML, relative to the spec), or `url` (absolute HTTP or HTTPS). WebKit waits for navigation to finish. |
| `waitForSelector` | Supply a CSS `selector`. Wait until it matches at least one element. |
| `waitForFunction` | Supply a JavaScript `expression`. Wait for a truthy result. Expressions can return a promise. |
| `evaluate` | Run a JavaScript `expression` and log its result. Add an optional JSON primitive `expect` for strict equality. |
| `assertText` | Supply a `selector` and string `expect`. Check exact `textContent`, including whitespace. |
| `assertAttribute` | Supply a `selector`, `attribute` and string or null `expect`. Use null for an absent attribute. |
| `assertCount` | Supply a `selector` and non-negative integer `expect`. Count all matches. |
| `click` | Supply a `selector`. Call the DOM element's click method. |
| `fill` | Supply a `selector` and string `value`. Set an editable text input or textarea and dispatch input and change events. |
| `snapshot` | Supply a unique PNG filename as `path`. Write the current WebView snapshot inside the output directory. |

Actions and single-element assertions require exactly one match in the main document.
Use an explicit wait step for changes that the page makes asynchronously.
Clicks and fills use DOM events and leave any follow-up navigation to the spec.
Run specs you trust. They execute JavaScript in the loaded page.

Run the SDK-free parser, DOM script and launcher self-tests with Python 3 and Node.js:

```sh
python3 -I scripts/darwinuser/selftest_wk749_spec.py
```

## Build a Tauri iOS app (`components: tauri xcodeproj`)

10.INIX-781, details in `docs/research/inix-745-tauri-apple.md`. With `tauri` and `xcodeproj` together, `cargo tauri ios init` and
`cargo tauri ios build` run on Linux unchanged. XcodeGen 2.46.0 is built from its pinned source tarball. The Xcode tools tauri-cli calls come
from `scripts/tauri-apple/bin`, which goes on `PATH` first:

- `xcodebuild`: build and archive go to `inix-xcodebuild`; `-exportArchive` goes to `scripts/bundle/export_archive.py` (9.INIX-681).
- `xcrun`: `simctl list runtimes` and `agvtool new-version`.
- `security`: file keychains for `IOS_CERTIFICATE`.
- `swift`: the `swift build --sdk` call of swift-rs (the plugins' Swift code), mapped to the Darwin Swift SDK.

tauri-cli starts `xcodebuild` with a filtered environment. The stand-in reads the action's variables back from the file in `TAURI_INIX_ENV`.

```yaml
      - uses: DynacomSolutions/iNIX/.github/actions/setup@<commit SHA on iNIX main>
        with:
          registry-user: ${{ secrets.INIX_REGISTRY_USER }}
          registry-password: ${{ secrets.INIX_REGISTRY_PASSWORD }}
          components: swift rust tauri xcodeproj
          tauri-cli: 3.0.0-alpha.4     # the version your Mac job pinned
      - run: cargo tauri ios init --ci       # or commit gen/apple
        working-directory: app/src-tauri
      - run: cargo tauri ios build --ci --target aarch64 --export-method app-store-connect
        working-directory: app/src-tauri
        env:
          IOS_CERTIFICATE: ${{ secrets.IOS_CERTIFICATE }}                     # base64 .p12 of the Apple Distribution identity
          IOS_CERTIFICATE_PASSWORD: ${{ secrets.IOS_CERTIFICATE_PASSWORD }}
          IOS_MOBILE_PROVISION: ${{ secrets.IOS_MOBILE_PROVISION }}           # base64 App Store profile
```

- The `.ipa` lands where it does on a Mac: `gen/apple/build/arm64/<productName>.ipa`. Unsigned (no `IOS_CERTIFICATE`), the build makes the
  `.xcarchive` in `gen/apple/build/` and the export stops with "No signing certificate", as Xcode's does.
- The archive equals the Mac build of the same commit (Xcode 27.0) in its file list, its Info.plist, the app's layout, Mach-O platform,
  minos and libraries. These differ:
  - `Info.plist`: `BuildMachineOSBuild` is absent, and `DTXcode` and `DTXcodeBuild` are those of the action's Xcode 27.1 metadata.
  - The SDK: the action's bundle has the iPhoneOS 27.1 SDK (24A94232), the Mac's Xcode 27.0 the iPhoneOS 27.0 SDK (24A430). So the Mach-O
    `sdk` and `DTSDKName`, `DTSDKBuild`, `DTPlatformVersion` and `DTPlatformBuild` differ. The check requires that they name the bundle's SDK.
  - The asset catalog: viraptor actool writes `Assets.car` and the app icon PNGs. Since 10.INIX-799 the icons are CgBI, as Xcode writes them.
  - The libraries' load order (ld64.lld).

  `scripts/tauri-apple/ci.py ios` checks this in CI (`EXPECT_IOS`).
- The export signs with the profile's entitlements. For `app-store-connect`, `get-task-allow` is false and `beta-reports-active` is true, in
  the XML and the DER entitlements. A development profile is refused for `app-store-connect`.
- Not served:
  - Pods from the trunk spec repo (their source downloads). Local `:path` pods work with the `cocoapods` component (10.INIX-794, below).
  - `tauri ios dev` and `tauri ios run`: no device or Xcode run.
  - `--open`.
- Rust and tauri-cli: as for the macOS app above. The `aarch64-apple-ios` and `aarch64-apple-ios-sim` targets are added.

## Build, test and archive an Xcode project (`components: swift dxrun xcodeproj`)

10.INIX-742 and 10.INIX-743. `inix-xcodebuild` takes `xcodebuild`'s arguments, so a Mac job's lines carry over with the command name changed:

```yaml
      - uses: DynacomSolutions/iNIX/.github/actions/setup@<commit SHA on iNIX main>
        with:
          registry-user: ${{ secrets.INIX_REGISTRY_USER }}
          registry-password: ${{ secrets.INIX_REGISTRY_PASSWORD }}
          components: swift dxrun xcodeproj
      - run: |
          inix-xcodebuild -project ios/MyApp.xcodeproj -scheme MyApp -configuration Debug \
            -destination 'platform=iOS Simulator,name=iPhone 17' CODE_SIGNING_ALLOWED=NO test
          inix-xcodebuild -project ios/MyApp.xcodeproj -scheme MyApp -configuration Release \
            -destination generic/platform=iOS -archivePath "$RUNNER_TEMP/MyApp.xcarchive" CODE_SIGNING_ALLOWED=NO archive
```

- `test` builds and runs the unit and UI test targets in the scheme's test action. Use `-only-testing:TARGET` to select a target. See [Run project tests on Linux](#run-project-tests-on-linux). The command prints the test output and returns 0 for `** TEST SUCCEEDED **` or 65 for `** TEST FAILED **`.
- To give the tests environment variables, set `TEST_RUNNER_NAME=value` in the job; the tests get `NAME=value`, as with `xcodebuild`.
- `archive` needs `-destination generic/platform=iOS`, `-archivePath` and `CODE_SIGNING_ALLOWED=NO`. It runs Swift Build's install action (strip, dSYM) for the scheme's archive configuration (default `Release`). It then writes the `.xcarchive` as Xcode 27.1 does: `Info.plist` (`ApplicationProperties` with an empty `SigningIdentity` and `Team`, `ArchiveVersion` 2, `Name`, `SchemeName`), `Products/Applications/APP.app`, unsigned, and `dSYMs/APP.app.dSYM`, with the binary's UUID. To sign and export it, use `.github/workflows/apple-distribute.yml` (10.INIX-747).
- `build` and `test` also accept `generic/platform=iOS Simulator`, `platform=macOS` and `generic/platform=macOS` (arm64). Build-setting overrides (`KEY=VALUE`), `-derivedDataPath` and `-workspace` (with the `cocoapods` component) work as with `xcodebuild`. To sign and package an unsigned iOS archive, use `.github/workflows/apple-distribute.yml` (`export` and `upload`) or Tauri iOS (`scripts/bundle/export_archive.py`). The command does not support tvOS, watchOS, visionOS or Mac Catalyst destinations.
- The product is named as Xcode names it, `$(FULL_PRODUCT_NAME)`: `$(PRODUCT_NAME)` plus the product type's extension (a `KEY=VALUE` override wins). It need not match the target name or the product's file reference in the `.pbxproj` (a Tauri iOS project has `tauri-ios-probe_iOS.app` there for `PRODUCT_NAME` `TauriIosProbe`); 10.INIX-797.
- Swift package dependencies are fetched from `Package.resolved`. If the test bundle and its host app both link the same package product, Swift Build makes that product a dynamic framework and embeds it in both, as Xcode does. This uses SwiftPM patch 0020 (`scripts/swiftbuild/patches`, built by `scripts/ci/swiftpm-driver-inputs.sh`) and `--experimental-build-dylibs-as-frameworks`.
- The project runs unsandboxed in the pod, as `swift build` does, because the pod has no user namespaces for bubblewrap. On a Linux host it runs in the usual sandbox.
- Differences from the Mac that do not change the layout:
  - The archived binary has 851 symbols where Xcode's has 873. The open-source Swift 6.4.1 compiler does not call `objc_retain_xN`/`objc_release_xN` or `___chkstk_darwin`; the link has `dyld_stub_binder` instead.
  - The app's `Info.plist` has no `BuildMachineOSBuild`, because no macOS build runs.
  - `DTXcode`/`DTXcodeBuild` name Xcode 27.1, the pinned SDKs.
- How it was compared: `scripts/xcodeproj-ingest/oracle742.sh` runs the same `xcodebuild test` and `archive` on the Mac runner, for the sample and for auralos's `AuralOSAgentHostApp` (run 43195061378).

## Install CocoaPods pods (`components: swift dxrun xcodeproj cocoapods`)

10.INIX-794. With `cocoapods`, `pod` is on `PATH`. `pod install` writes the workspace and `Pods/Pods.xcodeproj` on Linux, as on a Mac. Then
`inix-xcodebuild -workspace` builds the scheme with the pods.

```yaml
      - uses: DynacomSolutions/iNIX/.github/actions/setup@<commit SHA on iNIX main>
        with:
          registry-user: ${{ secrets.INIX_REGISTRY_USER }}
          registry-password: ${{ secrets.INIX_REGISTRY_PASSWORD }}
          components: swift dxrun xcodeproj cocoapods
      - run: pod install
      - run: inix-xcodebuild -workspace App.xcworkspace -scheme App -destination generic/platform=iOS build
```

- Pinned downloads only: Ruby 3.3.6 from cache.ruby-lang.org, libyaml 0.2.5 for Ruby's psych (static), and 45 gems from rubygems.org, each by version and SHA-256. CI builds them into one
  artefact. `sh scripts/ci/cocoapods-inputs.sh selftest` checks the pins offline.
- `pod` keeps its temporary files in the project folder, because xcodeproj renames them into the project.
- Tested: `examples/cocoapods-probe`, an iOS app with one local `:path` pod, linked as a static framework (`scripts/cocoapods/ci.py probe`).
- Not tested here: pods from the trunk spec repo (they need their source downloads) and pods with `[CP] Embed Pods Frameworks` or resource phases.
- In an `inix` toolset pod (`INIX_POD=1`), `pod` comes from the pod's Ruby layer.
- Tauri iOS (`components: swift rust tauri xcodeproj cocoapods`): the `pod` stand-in of the tauri component runs this CocoaPods, so `cargo tauri ios init` runs `pod install` for the pods that the app or a plugin declares. The `xcodebuild` stand-in then builds the CocoaPods workspace (the app's project and `Pods.xcodeproj`) with `inix-xcodebuild -workspace`. Without `cocoapods`, a project with pods stops at `pod install` with a message. Cell `tauri-apple-pods794-selftest` tests both stand-ins offline.

## Run project tests on Linux

Use the `swift dxrun xcodeproj` components. Keep the simulator enabled for iOS. From the root of this repository, run either example with the setup action or the public image and a complete Apple root.

```sh
inix-xcodebuild -project examples/test-apps/TestApps.xcodeproj \
  -scheme DesktopTest -destination 'platform=macOS' test
inix-xcodebuild -project examples/xctest-runner-ref/Ref.xcodeproj \
  -scheme UIProbe -destination 'platform=iOS Simulator,name=iPhone 17' test
```

**macOS.** The `DesktopTest` scheme exercises three paths. To run one, add `-only-testing:` followed by its target name.

- `DesktopTestTests` uses `import Testing`, `@Test` and `#expect`. Apple's `xctest` runs the Linux-built bundle under `dxrun`. The runner checks the binary for Swift test discovery records (`__swift5_tests`). When records are present, it requires a passing Swift Testing summary with at least one test. A successful XCTest phase with zero Swift tests cannot hide a discovery failure.
- `DesktopTestUITests` uses `TEST_HOST`. The app loads its XCTest bundle in a private window session. The tests send mouse events and check AppKit controls.
- `DesktopAutomationTests` is a separate Swift UI test target. Set `TEST_TARGET_NAME` to the app and include the app as a target dependency. The driver launches the app in a separate process. It reads the app's AppKit accessibility hierarchy and sends actions over a private socket pair. The driver applies only to the UI test build. It does not change system Accessibility permissions.

The macOS driver provides a subset of `XCUIApplication` in the test module. It supports launch arguments, environment, launch, state and termination. Query buttons, static text, text fields, sliders, checkboxes and windows by identifier or label. Check `exists`, `waitForExistence(timeout:)`, `label` or `value`, and use `click()` for controls that accept a press. This path cannot drive system UI, other apps or macOS VoiceOver. It does not run Apple's full macOS automation service.

**iOS simulator.** A standalone unit test uses `sim-xctest`. For a hosted unit test, `sim-launch --until-exit` starts the host with `libXCTestBundleInject.dylib` and an `XCTestConfiguration` file. For a UI target, the runner stages the target app and Apple's XCTRunner, starts SpringBoard and connects to `testmanagerd`. The example waits for the app's visible Ready label. A crash during launch can occur after XCTest reports the app in the foreground.

For a VoiceOver UI target, set `INIX_SIM_VOICEOVER_GROUPS=1` in the job before you run `inix-xcodebuild test`. The simulator sets grouped navigation, waits for accessibility and the VoiceOver daemon, and starts XCTRunner only after the VoiceOver server accepts connections. The [VoiceOver probe](../examples/xctest-probe/Tests/UITests.swift) also waits for the app's own button and its spoken label. Each navigation action and the audit run once. An IPC error fails the test.

## Build a macOS app (`components: swift xcodeproj`)

10.INIX-746. `inix-xcodebuild ... -destination 'platform=macOS' build` (also `generic/platform=macOS`, and `arch=arm64`) builds the scheme's macOS app with Swift Build, for arm64, as a Mac job does. The `dxrun` component is not needed.

- The product is a deep bundle: `Contents/Info.plist`, `Contents/MacOS/EXE`, `Contents/Resources` (compiled storyboards in `Base.lproj`, `Assets.car`, `AppIcon.icns`), `Contents/PlugIns/EXT.appex` for an embedded app extension (`dstSubfolder = PlugIns`, as Xcode 16 and later write it) and `Contents/PkgInfo`. The folder `Products/Debug` also holds the app extension and the `.swiftmodule` folders, as on the Mac.
- A scheme need not be in `xcshareddata`: `-scheme NAME` names a native target when no shared scheme has that name, and builds it as the scheme Xcode makes for that target.
- With `CODE_SIGNING_ALLOWED=NO` the bundle has no `_CodeSignature`, and the executables have the linker's ad hoc signature, as on the Mac.
- Add the `dxrun` component to run `test`. The `archive` action requires an iOS device destination.
- Differences from the Mac:
  - A Debug build is one executable per target. Xcode splits it into `EXE`, `EXE.debug.dylib` and `__preview.dylib`. That split needs `libPreviewsJITStubExecutor.a` from `MacOSX.platform/Developer/usr/lib`, which the pinned Xcode inputs do not hold (the iOS simulator runtime brings its own). `inix-xcodebuild` asks for the split only when the developer folder has that library. The same applies to an iOS device build, which needs it from `iPhoneOS.platform/Developer/usr/lib` (10.INIX-794). For an app extension the split also needs an `-alias` for `_NSExtensionMain`, which `ld64.lld` refuses (it cannot alias a symbol of a dylib).
  - `DTXcode` and `DTXcodeBuild` name Xcode 27.1, and there is no `BuildMachineOSBuild`.
  - A storyboard must be in the subset of `scripts/ib/macnib.py`. The converter's `Main.storyboard`, with its `WKWebView`, is in it (see the next section).

## Install Clang in a job-local Xcode overlay

Use this command to install the Linux drivers in an Xcode toolchain overlay.

```sh
sh .github/actions/setup/install-darwin-clang.sh "$INIX_CLANG" "$toolchain/bin"
```

If you vendor the action, run the script from that copy.
The drivers default to `-fclang-abi-compat=17` for the constrained template symbols used by prebuilt Apple Clang libraries.
An explicit `-fclang-abi-compat=` option on the command line or in a response file takes precedence.

## Build, sign and notarise a Cargo macOS app on Linux, from another organisation (10.INIX-818)

A consumer repository in another organisation can build, sign, and notarise a Cargo macOS desktop app for Apple silicon with this route:

- A private action of another organisation cannot be used (iNIX's Actions access is "organization"). Write a copy for the consumer: `python3 -I scripts/consumer/vendor_action.py --rev <40-character SHA of iNIX main> --dest <consumer>/.github/actions/inix-apple-toolchain`. It copies the action, the script folders that `setup.sh` and the artefact `key()` functions read, and the files of the offline release checks. Since 10.INIX-830 it also holds what the `xcodeproj` component (`inix-xcodebuild`) needs: `scripts/swiftbuild`, `scripts/xcodeproj-ingest`, `scripts/safari-ext`, `scripts/bundle` and the stand-in files of `make_developer_dir.py`. `python3 -I scripts/consumer/selftest_vendor_action.py` checks the copy. `INIX-VENDORED` names the commit. The keys equal those of the commit, so the registry bundle is found. Run the copy as a local action: `uses: ./.github/actions/inix-apple-toolchain/.github/actions/setup`.
- The consumer needs the registry secrets `INIX_REGISTRY_USER` and `INIX_REGISTRY_PASSWORD`, and a runner pool inside the cluster (e.g. `k3s-runners`).
- Components `swift dxrun rust` with `simulator: false`. Install Rust with rustup first (the action adds the Apple targets), then `cargo build --release --target aarch64-apple-darwin`.
- Package, sign, notarise and staple with Linux tools: `rcodesign sign --p12-file ... --for-notarization APP`, `rcodesign notary-submit --api-key-file ... --wait ZIP`, `rcodesign staple APP`. Make the zip with Python (`ditto -c -k --keepParent` layout).
- Check the result without a Mac: `python3 -I scripts/signing/adhoc.py --identity --rcodesign "$INIX_RCODESIGN" APP` (bundle seal), `rcodesign verify EXECUTABLE`, and `python3 -I scripts/gatekeeper/static_inputs.py ZIP` (exit 0 only for "Notarized Developer ID": chain at the timestamp, stapled ticket, cdhash in the ticket). They replace `codesign --verify`, `stapler validate` and `syspolicy_check distribution`. `darwin-run 120 EXECUTABLE --version` starts the app.

## Safari Web Extension (10.INIX-746)

A Safari Web Extension needs an Xcode project that wraps the web files. `xcrun safari-web-extension-converter` makes it on a Mac. On Linux, `scripts/safari-ext/convert.py` does the same, with the same flags and the same output as Xcode 27.0 (checked against the Mac record `docs/research/artifacts/inix-746/converter-record.txt`). The setup action with `components: swift xcodeproj` puts it on `PATH`, beside `inix-xcodebuild`, as `inix-safari-web-extension-converter` (`INIX_SAFARI_WEB_EXTENSION_CONVERTER`):

```yaml
      - uses: DynacomSolutions/iNIX/.github/actions/setup@<commit SHA on iNIX main>
        with:
          registry-user: ${{ secrets.INIX_REGISTRY_USER }}
          registry-password: ${{ secrets.INIX_REGISTRY_PASSWORD }}
          components: swift xcodeproj
      - run: |
          inix-safari-web-extension-converter extension/web --project-location "$RUNNER_TEMP/out" \
            --app-name "My Connector" --bundle-identifier com.example.My-Connector \
            --macos-only --swift --no-open --no-prompt --copy-resources --force
          inix-xcodebuild -project "$RUNNER_TEMP/out/My Connector/My Connector.xcodeproj" -scheme "My Connector" \
            -configuration Debug -destination 'platform=macOS' CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO build
```

- Without the wrapper (a checkout of iNIX): `python3 -I scripts/safari-ext/convert.py ...`.
- The converter refuses a flag it does not serve, with a message (see `--help`).
- Test: `scripts/safari-ext/selftest_convert.py` (offline) and `scripts/safari-ext/selftest_build.py` (needs the setup action's tools: the cell `safari-ext-build746`). The second one runs the lines above on `examples/safari-web-extension` and compares the product with the Mac record: file list, both `Info.plist` files, and the arm64 `LC_BUILD_VERSION` of both executables.
- The converter's `Main.storyboard` (a `WKWebView`, a window with `restorable="NO"`, a menu bar) compiles on Linux. `scripts/ib/selftest_746.py` compares the compiled and linked `.storyboardc` of six variants, and Xcode's own copy, byte for byte with the Mac record `docs/research/artifacts/inix-746/storyboard-record.txt`. The random UUIDs and connection orders of each Mac run are taken from that run's files.
- Limits: the record has one deployment target (26.5) and one document. Other targets, other web view settings and other presentation styles are refused with a message. A storyboard in `Base.lproj` keeps menu and window titles localisable (`NSLocalizableString`). The record has no copy outside `Base.lproj`, so the stand-in assumes that the folder name is the cause. The order of identifiers inside the `Info.plist` dictionaries is a hash order that is known only for observed sets of keys. Other sets are written sorted: a valid file with other bytes.

## Signing, Packaging and Distribution (`.github/workflows/apple-distribute.yml`)

Use `.github/workflows/apple-distribute.yml` to sign, package, notarise, verify, and upload Apple builds on Linux without macOS runners.
The workflow runs `scripts/distribute/dist.py batch` with one step per line. Every step accepts `--mode` with `dry-run` (default, fake credentials), `validate` (checks secrets offline and calls Apple APIs read-only), or `real`.

- `release-macos`: signs a macOS `.app` with a Developer ID Application certificate, creates a zip and pure HFS+ `.dmg` (with optional `/Applications` link and Finder layout), notarises both, staples the tickets, and runs offline Gatekeeper (`spctl`) and bundle verification.
- `notarise`, `verify`, and `secrets`: submit an archive or `.dmg` to Apple's notary service (`notarise`), run offline `codesign`, `spctl`, and stapler checks (`verify`), or check secret shapes offline (`secrets`).
- `export`: signs an unsigned `.xcarchive` with an Apple Distribution `.p12` and provisioning profiles via `scripts/bundle/export_archive.py` to produce a signed `.ipa`.
- `watch-container` and `watch-check`: put a standalone watchOS app in the iPhone container that App Store Connect requires, and check the known App Store rules offline. `export` makes the container itself for a watch-only archive.
  The app needs no iPhone companion: the container holds only a stub, and iOS does not launch it. See [the record](research/mo-4zvmmv-watch-container.md).
- `upload`: uploads a signed build to App Store Connect / TestFlight. Uploads stop at App Store Connect processing. Full App Review submission is not run yet.
- Tauri iOS one-step export: `cargo tauri ios build --ci --target aarch64 --export-method app-store-connect` runs `scripts/bundle/export_archive.py` automatically when `IOS_CERTIFICATE`, `IOS_CERTIFICATE_PASSWORD`, and `IOS_MOBILE_PROVISION` are set.

## XCUITest, VoiceOver and Interactive Simulator Lanes

iNIX runs full-scene XCUITest and interactive simulator acceptance lanes in `.github/workflows/consumer-setup.yml`.
These lanes are verified in iNIX CI and are not yet wrapped by `inix-xcodebuild test`.

- `scripts/darwinuser/xcuitest_run.py`: assembles `<Name>-Runner.app`, writes the `.xctestconfiguration`, and launches it under `sim-launch --xcuitest` with Apple's `testmanagerd` and `XCTRunner`.
- `xcuitest787-ios` and `xcuitest787-tvos`: run iOS (SpringBoard) and tvOS (PineBoard) XCUITest suites end to end.
- `watchvision`: builds `examples/sim-probe` for watchOS and visionOS, opens it through Carousel or SurfBoard, checks its colour on the screen, and runs its XCUITest suite. Outside CI, use `inix sim run` and `inix sim test`
  ([record](research/mo-4zvmmv-watch-vision-devices.md)).
- `vo789`: runs live VoiceOver XCUITest (`--check-voiceover`) with accessibility navigation.
- `siminput`: sends live touch input to a SpringBoard app and verifies the touch response.
- `simaccept466-share` and `simaccept466-safari`: verify ShareSheet presentation and Mobile Safari launch under SpringBoard.
- `simgpu793`: runs live Lavapipe GPU blur in `backboardd` using QuartzCore `default.metallib` and verifies the rendered screenshot.

## Platform Coverage, Metal Shaders, Devices, and Swift Macros

- **Consumer action vs iNIX CI runtime coverage**: `.github/actions/setup` exposes iOS, iPadOS, and macOS SDKs and tools for consumer repositories. iNIX CI also maintains tvOS, watchOS, and visionOS 27.0 simulator runtime coverage through `simrt`, `vmrtsim`, `xcuitest787-tvos`, and `watchvision`.
- **Metal shaders and Core ML**: `.github/workflows/metal-linux.yml` translates Metal AIR to Vulkan SPIR-V and runs the `runtime` and `corpus` lanes on Lavapipe. Lane `simgpu793` runs QuartzCore `default.metallib` and Lavapipe GPU blur inside `backboardd`. The consumer `setup` action does not bundle the Metal compiler yet, and Core ML runtime behaviour remains unverified.
- **Simulated devices**: iNIX ships device definitions for five simulated devices: `iPhone 17 Pro`, `iPad Pro (12.9-inch) (4th generation)`, `Apple TV 4K (3rd generation)`, `Apple Watch Series 11 (46mm)`, and `Apple Vision Pro`.
- **Swift macros**: the consumer Swift SDK bundle uses `OpenAppleMacrosServer`, which covers `SwiftUIMacros`, `FoundationModelsMacros`, and `PreviewsMacros`. Macros for `SwiftData`, `TipKit`, `AppIntents`, and `#Predicate` are not yet covered in the consumer bundle.

## Run it in an `inix` toolset pod (`INIX_POD=1`)

10.INIX-882. A cluster agent pod of the toolset `inix` (`agent-run --toolset inix`) already holds the Apple SDKs, LLVM, Swift 6.4.1, rcodesign, the Darwin root, the iOS simulator runtime and the patched qemu under `/opt/inix`. It names them in `INIX_CLANG`, `INIX_LLVM_BIN`, `INIX_SWIFT_BIN`, `INIX_SDK_*`, `INIX_RCODESIGN`, `DXROOT`, `SIMROOT`, `SIMROOT_HOME` and `QEMU`. `INIX_POD=1` makes `setup.sh install` use them and not pull the xcode-inputs bundle (several GB):

```sh
INIX_CI_REGISTRY=<registry-host:port> REGISTRY_USER=... REGISTRY_PASSWORD=... INIX_POD=1 INIX_COMPONENTS="swift dxrun xcodeproj" sh .github/actions/setup/setup.sh install
. "${INIX_HOME:-$TMPDIR/ci/inix}/env.sh"
inix-xcodebuild -project P.xcodeproj -scheme S -destination 'platform=iOS Simulator,name=iPhone 17' CODE_SIGNING_ALLOWED=NO build test
```

- Set `INIX_CI_REGISTRY` (or `CI_REGISTRY_CACHE`) to your OCI registry host:port when using `xcodeproj`. The pod holds `REGISTRY_USER` and `REGISTRY_PASSWORD` (the read-only account `inix-pull`). Only the `xcodeproj` component reads the registry: `swbuild` and `actool` (`ci/inix-toolchain-swift-build-relocatable` and `-viraptor-actool`), the swbuild and SwiftPM driver inputs. Without that component, no registry login is needed.
- It fetches the pinned `OpenAppleMacrosServer` (a public download, checked by sha256) and the numpy wheel. It builds `dxrun`, the Swift SDK copy (`INIX_XCODEPROJ_SDKS`, `make_swift_sdk.py`) and `xcconfig` (`INIX_XCCONFIG`) from the checkout.
- Components: `swift`, `dxrun`, `xcodeproj`, `launchd`. `rust` and `tauri` are refused (the pod has no pinned Rust toolchain). `simulator: false` is `INIX_SIMULATOR=false`.
- `setup.sh pod-check` prints the pod's Xcode tree, or names what the pod lacks. Test: `scripts/ci/selftest_setup_pod.py`.

## Use it

```yaml
jobs:
  ios:
    runs-on: k3s-runners
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
      - uses: DynacomSolutions/iNIX/.github/actions/setup@<commit SHA on iNIX main>
        with:
          registry-user: ${{ secrets.INIX_REGISTRY_USER }}
          registry-password: ${{ secrets.INIX_REGISTRY_PASSWORD }}
      - run: swift build --swift-sdk arm64-apple-ios-simulator --build-system native --product MyHost
      - run: |
          "$INIX_CLANG" --target=arm64-apple-macos11 -isysroot "$INIX_SDK_MACOSX" -fuse-ld=lld -o hello hello.c
          rcodesign sign hello hello.signed
```

Rules:

1. Use `runs-on: k3s-runners` (or another label of the org pool, such as `k3s-org-main` or `k3s-<repo>`). The tools come from the cluster registry, which only pods in the cluster can reach. The pool of DynacomSolutions repositories (scale set `dynacomsolutions-ci`) is in the cluster. GitHub-hosted runners and pools of other organisations cannot pull.
2. Pass the two organisation secrets `INIX_REGISTRY_USER` and `INIX_REGISTRY_PASSWORD`. They must hold a read-only registry account (`inix-pull`, which reads `ci/inix-*` only). No organisation or repository secret may hold an account that writes. Every private repository of the organisation can read these secrets. A public repository must be added to the secrets' repository list first. Since 22 Nov 2026 the two inputs are optional: a runner pod of the owner pools already holds `REGISTRY_USER` and `REGISTRY_PASSWORD` (the organisation account, which reads every repository), and the action then uses them.
3. Pin a full commit SHA of iNIX `main` whose `consumer setup` run passed. That run tags the commit's bundle so that the registry keeps it. A commit that is not on `main` has no bundle and the action stops with a message.
4. Use `--build-system native` with `swift build`. The setup action also links the bundle into SwiftPM's default folder (`~/.swiftpm/swift-sdks`), unless that folder already holds another `darwin.artifactbundle`. `examples/consumer-ci/check.sh` never reads that folder (10.INIX-888): it gives `--swift-sdks-path "$INIX_SWIFT_SDKS_PATH"` to every `swift build`. Do the same if a stale bundle may be there.
   Static library products (`.library(type: .static)`, as swift-rs makes) build with `--swift-sdk`. The bundle's librarian is `libtool` (`llvm-libtool-darwin`), so SwiftPM gives it `-static -o`, as on the Mac.
5. The tools go to `$CI_SCRATCH/inix` (the pod's scratch disk), not to the 512 MB work folder.

No iNIX token is necessary: iNIX's Actions access setting is "organization", so workflows in the organisation can use its actions and reusable workflows.

Rust (10.INIX-744, details in `docs/research/inix-744-rust-apple-targets.md`): install Rust yourself (rustup); with `rust` in `components`
the action adds the three Apple targets when `rustup` is on `PATH`. Then `cargo build --target aarch64-apple-darwin` and the others work as
on a Mac. `cargo test` runs `aarch64-apple-darwin` and `aarch64-apple-ios-sim` test binaries under dxrun (with `dxrun` in `components`:
`DXROOT`, 10.INIX-760, and `SIMROOT`, 10.INIX-761). `aarch64-apple-ios` builds only. `x86_64-apple-darwin` is not served: the `rust` component installs no standard library for it, and iNIX's linker and runner for it refuse with a message that names arm64 (iNIX makes arm64 macOS apps only).

With `rust` or `tauri` in `components`, `INIX_LD64_LLD` is iNIX's patched `ld64.lld` (`scripts/lld-arm64e`, `scripts/ci/ld64-inputs.sh`). It binds a symbol to the same dylib as Apple's `ld` does (10.INIX-782). On a registry miss the action warns and keeps the stock LLVM `ld64.lld`.

## Tested here

`.github/workflows/consumer-setup.yml` runs the action as a consumer would, with the same secrets, and then `examples/consumer-ci/check.sh` (13.INIX-905: as parallel jobs, `sample consumer (LANE)`, each with `CONSUMER_CI_LANE` set to build, simrun, simsvc, simlaunch, xcbuild, springboard or projgen and only the setup components it needs; the lanes `cargodarwin` (no simulator runtime) and `cargoios` run the Cargo step for two triples each; the Tauri apps run as `sample consumer: Tauri apps (tauri2, tauri3 or ios)`):

- Lane `appshot` (14.INIX-921): `scripts/render/appshot-lane.sh` runs `sim-launch --screenshot` of `fixtures/appsnap-probe.m` with no SpringBoard. The PNG is 1206x2622 and equals the Mac's `simctl io screenshot` of the same test pattern (`docs/research/artifacts/inix-865/mac-sim-44071759665.png`, 99% within 8/255). It is its own lane, so that the springboard lane does not take more time.
- Lane `iosnap` (14.INIX-920): `scripts/render/iosnap-lane.sh` runs ScreenProbe under SpringBoard with `--io-screenshots`, then `simctl.py io booted screenshot`. The screenshot equals the Mac's `simctl io screenshot` (99% within 8/255), the frame before it differs in the island's top rows only, and a second screenshot shows the island came back after the clear. Same device identifier and folders as the springboard lane, so it restores the same LaunchServices seed. A SpringBoard boot, in its own job, so that the springboard lane gets no new step.
- Lane `projgen` (10.INIX-754, 10.INIX-840): XcodeGen 2.46.0 generates `examples/xcodegen-protobuf/generated/PingApp.xcodeproj`, and the project file, the scheme and the workspace data have the SHA-256 of the Mac's XcodeGen output (Mac run 43615556212). Then `inix-xcodebuild` builds the scheme `PingApp` for the iOS Simulator with consumer XcodeGen flags. The build needs SwiftProtobuf 1.28.2 (commit `ebc7251dd5b37f627c93698e4374084d98409633`) and protoc 36.2 (SHA-256 `121f6c7afe1d4d0e3ea6aab9432038599250134cbf4474cb1167d2c7decd4278`). The owner approved these two fetches on 25 Nov 2026 (10.INIX-913). `scripts/ci/protobuf-inputs.sh` makes them one registry artefact (`ci/inix-protobuf-inputs`): the `dxinputs` job fetches them once on a registry miss and pushes, and the lane pulls the artefact and checks the commit, the SHA-256 and `libprotoc 36.2`. The lane fetches nothing. Last, `sim-launch --device` starts the built `PingApp.app` on the iPad Pro (12.9-inch) (4th generation) and on the iPhone 17 Pro. The app prints UIKit's idiom, model and system name: the iPad's equal the Mac's (Mac run 43669985919), and the iPhone's idiom 0 is in the Mac record of 14.INIX-807; its model and system name are not recorded on a Mac yet. It also prints the device type's `SIMULATOR_MODEL_IDENTIFIER` and main screen size, and the 9 bytes of the protobuf message that it serialised. Last of all (10.INIX-912), `scripts/render/pingshot-lane.sh` opens the built app through SpringBoard (`sim-launch --springboard --screenshot`) and compares the 1206x2622 PNG with the Mac's `simctl io screenshot` of the same app (`docs/research/artifacts/inix-912/mac-pingapp-RUNID.png`, made by `scripts/darwinuser/oracle912.sh`): 99% of the pixels within 8/255, the top 180 pixel rows (the status bar) masked. While no Mac reference is in the repository the gate is pending: the lane keeps the screenshot as CI evidence and passes. The SpringBoard boot is cold (no LaunchServices seed) and takes about 5 minutes, so the step runs only when it can matter: `scripts/ci/pingshot-select.sh` says `run` in a release run, once a Mac reference is in the repository, and when the commit changes a file that the screenshot reads (the files of the SpringBoard seed key, the lane's own files, `examples/xcodegen-protobuf`). Otherwise `check.sh` skips step 15d and the lane needs neither `INIX_SIMBRIDGE` nor the longer limit: `check.sh` gets 1500 s with the screenshot and 1080 s without it, inside a job limit of 30 minutes.
- `swift build --swift-sdk TRIPLE` of the sample package's `ConsumerHost` product for `arm64-apple-ios-simulator`, `arm64-apple-ios` and `arm64-apple-macosx`. Each binary's `LC_BUILD_VERSION` must give the platform and the package minimum (iOS 16.0, macOS 13.0).
- `clang --target=arm64-apple-macos11 -isysroot $INIX_SDK_MACOSX -fuse-ld=lld` of a CoreFoundation C program (platform macos, minos 11.0).
- An ad hoc `rcodesign` signature of that program.
- `dxrun` is an aarch64 ELF.
- Under `darwin-run`: the C test binary `examples/consumer-ci/c/selftest.c` (5 cases pass with exit code 0, one an absolute symlink into the Darwin root (10.INIX-756); with `--fail` the exit code is 1) and the macOS `ConsumerHost` (Swift, Foundation, AppKit) print what they should.
- Under `sim-run`: the iOS-simulator `ConsumerHost` (Swift, Foundation, UIKit). Then `swift build --build-tests $INIX_SIM_TEST_FLAGS` for `arm64-apple-ios-simulator` and `sim-xctest` of the bundle: 2 XCTest cases and 2 Swift Testing cases pass; with `CONSUMER_CI_FAIL=1` one case fails and the exit code is 1.
- Under `sim-launch`: the SwiftUI app `ConsumerApp` (`examples/consumer-ci/Sources/ConsumerApp`, packed with `app/Info.plist` and signed ad hoc) starts beside `backboardd`, prints its first line (`--wait-for "ConsumerApp: started"`), is alive 5 s after it and is terminated, exit code 0. With `SIMCTL_CHILD_CONSUMER_APP_EXIT=1` the app exits at once and the exit code is 1.
- `inix-xcodebuild` on `examples/consumer-ci/ConsumerHostApp.xcodeproj`, an app with app-hosted unit tests shaped like auralos's `AuralOSAgentHostApp`: `test` runs 3 cases inside `ConsumerHostApp.app` in the iOS simulator runtime (exit code 0; with `TEST_RUNNER_CONSUMER_CI_FAIL=1` one fails, exit code 65). `archive` gives the files of `ConsumerHostApp.xcarchive.txt` (Xcode's own list), arm64, iOS 16.0, unsigned, with the dSYM's UUID.
- `ConsumerRenamedApp.xcodeproj`, the same project with the app's `PRODUCT_NAME` = `ConsumerRenamed`: `build` gives `ConsumerRenamed.app` and `archive` `Products/Applications/ConsumerRenamed.app` with `dSYMs/ConsumerRenamed.app.dSYM` (10.INIX-797).
- `launchctl` (the `launchd` component): `scripts/darwinuser/launchd751.sh` installs a user agent (`fixtures/agent751.c`), which reaches a TCP listener and logs "attested and ready", then reads it with `print` and `list`, restarts it through `KeepAlive` after `kill -9`, `kickstart -k`, `kill TERM`, `bootout`, the error answers, `load`/`unload` and a job that exits 3. `launchd751_eq.py` must find no difference from the Mac's launchd (`docs/research/artifacts/inix-751/mac-oracle.txt`).
- The Cargo probe crate (`examples/cargo-apple-probe`) for the three Apple triples; its `aarch64-apple-darwin` and `aarch64-apple-ios-sim` tests run and must equal the Mac record (`mac-oracle.json`, 12 of 12 each).
- The Tauri probe app (`examples/tauri-apple-probe`) with `cargo tauri build --bundles app` for `aarch64-apple-darwin`; the `.app` must equal the Mac build of the same commit (`mac-oracle.json`, from `scripts/tauri-apple/mac_oracle.sh`) in layout, file contents, Info.plist, Mach-O slices, platform, minos, sdk, libraries and ad hoc signature (`scripts/tauri-apple/compare.py`; the allowed differences are listed in `ci.py`).
- The Tauri iOS probe (`examples/tauri-ios-probe`, tauri-cli 3.0.0-alpha.4): `cargo tauri ios init`, then `ios build` unsigned, whose `.xcarchive` must equal the Mac build of the same commit (`mac-oracle.json`, from `scripts/tauri-apple/mac_oracle_ios.sh`) apart from `EXPECT_IOS`; then signed with a throwaway CA for `app-store-connect` (`get-task-allow` false, `beta-reports-active` true, XML and DER), and refused with a development profile (`scripts/tauri-apple/ci.py ios`).

How the dxrun inputs are made (jobs `dxinputs`, `dxroot` and `simroot`, on a registry miss; the Darwin root and the simulator runtime build in parallel jobs): `scripts/ci/dxqemu-inputs.sh build` compiles qemu 11.1.3 from its sha256-pinned tarball with `scripts/darwinuser/qemu/patches`, then `dxtrap.so`, then `machbroker` (with a pinned Go 1.26.5 when the pod has none). `scripts/ci/dxroot-inputs.sh build` reads the public Cirrus `macos-tahoe-xcode:27.1` image through the lazy layer reader (no disk image is reassembled). It extracts the arm64e dyld shared cache from the cryptex and runs `mkroot.py patch`, `unpac` and `prebind` on it. It then fetches `scripts/darwinuser/root/system.txt` and `consumer-data.txt` (the XCTest runtime of Xcode and CoreSimulator's `iphoneos` platform frameworks) with `fetchroot.sh`. Both are pushed to `ci/inix-dxqemu-inputs` and `ci/inix-dxroot-inputs`, keyed by a hash of their scripts and lists. The root is pushed as two zstd tar layers. `scripts/ci/simroot-inputs.sh build` reads the iOS 27.0 runtime asset's Restore dmg from the same image's Data volume (`scripts/darwinuser/fetchsim.sh`), unpacks it with a pinned 7-Zip 26.04, patches the runtime's `dyld_sim` shared cache once (`mkroot.py simpatch`, `simunpac`), and adds the iPhoneSimulator test frameworks of `scripts/darwinuser/root/sim-developer.txt`. It is pushed to `ci/inix-simroot-inputs` as two zstd tar layers (the `dyld_sim` cache and the rest).

## Related entries

- Rust targets (Cargo linker, runner and `CC_*` variables): 10.INIX-744, `scripts/cargo-apple/`.
- Tauri macOS `.app` on Linux: 10.INIX-745, `scripts/tauri-apple/` (above); Tauri iOS: 10.INIX-781 (above).
- Notarise, staple, dmg and App Store upload as a reusable workflow: 10.INIX-747, `.github/workflows/apple-distribute.yml`.
- Drag-install dmg with the `/Applications` link: add `--applications-link` to the `dmg` or `release-macos` step (10.INIX-756); `verify --path X.dmg --link Applications=/Applications` checks it. Links inside the app (framework `Versions/Current`) are kept as links.
- Darwin root and `qemu-aarch64` for `dxrun` in a pod: 10.INIX-760 (above).
- iOS simulator runtime, `sim-run` and `sim-xctest` in a pod: 10.INIX-761 (above).
- iOS simulator app launch, `sim-launch`: 10.INIX-778 (above); the launch route itself: 10.INIX-770.
- launchd agents and daemons, `launchctl`: 10.INIX-751 (above), `docs/research/inix-751-launchd-agent.md`.

## Registry write accounts in iNIX CI (152.654)

No repository or organisation secret holds a registry account that writes. The images under `ci/inix-*` are read by main jobs and by consumers, so a pull request job must not be able to replace one.

- A job on the default branch (a push to `main`, or a manual run on `main`) asks the Runwarden release login for the release account of the owner: the step `.github/scripts/registry-release-login.sh` (a copy of `docs/examples/registry-release-login.sh` of Runwarden) needs `permissions: id-token: write` on the job. Jobs that push: `inputs` and `texture-oracle` of `ci.yml`, and `dxinputs`, `dxroot`, `simroot` and `protect` of `consumer-setup.yml`.
- `consumer-setup.yml` runs after the CI gate of `main` as a called workflow (job `consumer-setup` of `ci.yml`). It keeps the event `push` and the ref `main` of the CI run. A `workflow_run` event cannot get the release login, so the old trigger is gone.
- A pull request job, and a manual run on another branch, has only the pod account of the owner. The workflow sets `INIX_CI_PR_PREFIX=dynacomsolutions/inix-pr`. The oras shim (`scripts/ci/oras-replica.sh`) then writes `PRIMARY/ci/NAME` to `PRIMARY/dynacomsolutions/inix-pr/NAME`. It reads `ci/NAME` first and the prefix second. `blob-fetch.sh` and `setup-rate.sh` do the same. Main never reads the prefix, so a pull request cannot change what main or a consumer uses.
- The shim, `blob-fetch.sh` and `setup-rate.sh` are in no `key()` hash, so this change rebuilds no bundle.
- Tests: `scripts/ci/selftest_oras_pr.py`, the cases `pr-only`, `pr-main` and `pr-off` of `selftest_blob_fetch.py`, and `pr-prefix` of `selftest_setup_rate.py`.

## Remote, BuildKit and distributed Metal shader caches

Use `.github/actions/setup/remote-cache.sh` (backed by `scripts/ci/remote_cache.py` and `scripts/ci/metal_cache_sync.py`) for deterministic, isolated CI caching across both GitHub-hosted `ubuntu-latest` runners and self-hosted BuildKit pipelines.

### Deterministic cache keys and `actions/cache`

Every cache key binds together the toolchain or compiler digest, target triple, SDK version, host architecture, and source/manifest hash. `restore_keys` retain the full toolchain, target, SDK, and host prefix so fallback restores never poison across targets or compiler versions.

```sh
sh .github/actions/setup/remote-cache.sh actions-cache \
  --cache-root "$RUNNER_TEMP/inix-cache" \
  --toolchain-digest "$TOOLCHAIN_DIGEST" \
  --target-triple arm64-apple-ios-simulator \
  --sdk-version 27.1 \
  --input Package.swift
```

Use `remote-cache.sh dirs --cache-root DIR --create --format env` to create and export the wired environment variables (`SCCACHE_DIR` and `INIX_METAL_SHADER_CACHE`). Read `swiftpm_scratch` from `remote-cache.sh dirs --cache-root DIR --format json` (or `swiftpm_scratch_path` from `actions-cache`) and pass it directly to `swift build --scratch-path`.

### BuildKit registry cache flags

Generate safe `--cache-from` and `--cache-to` flags for `docker buildx build` or `buildctl`:

```sh
FLAGS=$(sh .github/actions/setup/remote-cache.sh buildkit-flags \
  --registry-ref ghcr.io/org/repo-cache \
  --target-triple arm64-apple-ios-simulator \
  --sdk-version 27.1 \
  --toolchain-digest "$TOOLCHAIN_DIGEST" \
  --mode max \
  --format shell)
```

Target triple, SDK version, host architecture, and toolchain digest are always bound into the generated tag digest, even when a custom `--scope` or explicit tag is provided. Pass `--read-only` on pull request jobs that should consume cache layers without pushing.

### Generic archive pack and unpack

`remote-cache.sh pack` builds a deterministic PAX `tar.gz` archive with a SHA-256 manifest (`inix-cache-manifest.json`), preserving empty directories (such as bare Git repositories in SwiftPM caches). `remote-cache.sh unpack` requires `--expected-key KEY` (or explicit `--allow-any-key`), rejects symlinks, hardlinks, special files, path traversal, and unsafe destinations (empty, `.`, `/`, cwd, or parents of cwd), streams via `r|` over a bounded gzip stream under a total byte budget, verifies every file digest, and swaps atomically into place. It refuses to replace a non-empty directory that does not already carry `.inix-cache-meta.json`. In default non-strict mode, corrupt, truncated, or deeply nested archives log a warning and fall back cleanly so builds never fail due to cache corruption.

> **Trust boundary:** SHA-256 manifests verify archive integrity, not origin. Trusted branches and release jobs must never restore or merge cache archives produced by untrusted fork or pull-request jobs.

### Distributed Metal shader cache sync

`scripts/ci/metal_cache_sync.py` packs, unpacks, and merges `compile_source_cached` entries across CI runners:

```sh
# Runner 1: pack valid entries deterministically (optionally evict corrupt 64-hex entries)
sh .github/actions/setup/remote-cache.sh metal-pack \
  --cache-dir "$INIX_METAL_SHADER_CACHE" \
  --archive metal-cache.tar.gz \
  --evict-corrupt

# Runner 2: verify compiler digest and SHA-256 manifests, then merge atomically
sh .github/actions/setup/remote-cache.sh metal-merge \
  --archive metal-cache.tar.gz \
  --dest-dir "$INIX_METAL_SHADER_CACHE"
```

Archives carry `index.json` tagged with the SHA-256 digest of `VERSION_STRING` and every compiler module in `scripts/swiftbuild/standins/metal.py` (`metal.py`, `msl.py`, `mslparse.py`, `reflect.py`, `bcw.py`, `llir.py`, `bitcode.py`, `airv29.py`). If an archive's compiler digest does not match the local runner, `metal-merge` rejects it with a warning to prevent cross-compiler poisoning. As above, never merge Metal cache archives from untrusted fork or pull-request jobs into trusted branches.

Test: `python3 -I scripts/ci/selftest_remote_cache.py`.

Status note: these helpers and offline self-tests are verified in CI. Live multi-runner CI throughput benchmarks (`>= 1:1` against native macOS) remain pending before `actions_buildkit` and `metal_cache` move from `Partial` to `Verified`.
