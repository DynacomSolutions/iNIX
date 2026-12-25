# 5.INIX-518: compile and link against the Xcode 27.1 image, move the stable pin (gap G3)

Row: 5.INIX-518 (gap G3 of `inix-059-architecture.md`, priority P1). Date: 2026-10-29. Evidence: `docs/research/evidence/inix-518-evidence.json` (`evidence-v1`, produced by `scripts/api-canaries/run.py`, schema ok, result `partial` because nothing was executed on a device).

## Which SDK each platform is pinned to

The pin is `xcode-27.1-cirrus` (`ghcr.io/cirruslabs/macos-tahoe-xcode:27.1`, manifest `sha256:2e0dce09b0e0f18a1666c399a9bd333dbab38fad3fd40dd280aaad4be925c9d7`, Xcode 27.1, build 27A9275, taken from the public Cirrus image with no Apple login and no Mac). It is now the **stable pin** (`STABLE` in `scripts/sdk/xcode_images.py`). All nine SDKs the image carries were extracted and measured (`SDKSettings.json` `Version`, tree hash from `inspect.json`):

| Platform | Stable SDK | Tree sha256 (first 12) | Why |
|---|---|---|---|
| iOS, iPadOS (iPhoneOS) | **27.1** | `dbcfba0a6007` | in the image |
| iOS Simulator (iPhoneSimulator) | **27.1** | `671a2a8278d1` | in the image |
| tvOS (AppleTVOS) | 27.0 | `68399069d3de` | the 27.1 image still ships a 27.0 SDK |
| tvOS Simulator | 27.0 | `9e3687051163` | same |
| watchOS (WatchOS) | 27.0 | `5bf8784dc6fc` | same |
| watchOS Simulator | 27.0 | `c79a16587faf` | same |
| visionOS (XROS) | 27.0 | `59be7f45f206` | same |
| visionOS Simulator | 27.0 | `ceeecc348401` | same |
| macOS (MacOSX) | 27.0 | `0fe6f5a33da3` | same (already known from 5.INIX-335) |

So the 27.1 image has a 27.1 SDK for iPhoneOS and iPhoneSimulator only. This is **narrower than the G3 text assumed** (it expected tvOS, watchOS and visionOS at 27.1 and only macOS at 27.0). `docs/research/inix-002-platform-matrix.md` section 2.2 lists "27" for those platforms in Xcode 27.1, which agrees. Nothing is silently pinned to an older SDK: the table above is code (`STABLE`), `xcode_images.py tree-check DIR` fails when an extracted tree is not exactly this table (Xcode build and every platform's SDK version), and `xcode-inputs.sh build` and `api-canaries/run.py` call it. `lld-inputs.sh` and `xcode-inputs.sh` extract with `--pin xcode-27.1-cirrus --app Xcode_27.1.app` (`stable-args`).

## Lanes

- **Stable lane**: the table above. The tree directory keeps its name `xcode-27-cirrus` (the Xcode 27 line; about 100 scripts read that path), but CI now builds it from the 27.1 pin. Previously it was Xcode 27.0 (27A266a).
- **Previous stable**: the 27.0 pin `xcode-27-cirrus` in `PINS` is unchanged (manifest `sha256:71d9dc1d...`), and every 27.0 evidence file is untouched. The Mac oracle runner (`[apple-builder, apple-xcode27]`) is still Xcode 27.0 / macOS 26.5.
- **Beta lane**: none. Cirrus has published no Xcode 27.2 image (checked 2026-10-29: tags `27`, `27-beta-4`, `27-beta-6`, `27.1`, `latest`, plus the 26 line), so there is no beta pin and nothing is mixed into `STABLE` (5.INIX-453 stays blocked). `xcode_newer.py` now compares the registry with the stable pin and reports "Xcode pin 27.1 is the newest stable Cirrus image".

## What was rerun

All Linux, x86-64, SDKs under `/var/tmp/inix-518/DL/xcode-27-cirrus` (the 27.1 tree), Swift 6.4.1, clang and ld64.lld 23.1.3.

| Cell | Result against the stable pin |
|---|---|
| API canaries (5.INIX-028), five platforms | `ALL OK`. The four canaries compile, link and pass the gate on every platform at floor 27.0 **and at the matrix floor**; the iOS matrix floor is 27.1, so the iOS build now passes the gate that was red against 27.0. Recorded SDKs: iOS 27.1, others 27.0. 30 negatives pass: Xcode 26 SDK compile fails, canary-free Mach-O fails the gate, unguarded 27 API fails, and a floor of 27.9 is rejected on every platform. |
| iOS lab (`ios-lab-run`, 6.INIX-029) | `ALL OK`: iOS device, simulator arm64 and simulator x86_64 compile, link, bundle and pass the assertions with `LC_BUILD_VERSION sdk 27.1` and minos 27.0. Gate at the iOS floor 27.1 passes; floor 27.9 is rejected. |
| Inventory (5.INIX-201) | `sdk_reconcile.py generate/verify --sdks <27.1 tree>` re-reads all SDKs: **no cell changes** (no row moved to a different version or availability). The snapshot only gains `_pin`, naming the image, build and per-platform SDK version. `check` and `capability-matrix` pass. |

Changed so these cells pass on a mixed tree: the cells that asserted `LC_BUILD_VERSION sdk 27.0` or build `27A266a` (tvos, tvos-lab, visionos-lab, watchos-lab, watch-companion, watch-vision-probes, persist-net, ui-probes, ios-lab, ios-ext, system-caps, media-hw, macos-lab, metadata, platform-reject and others) now assert the SDK version of the platform's own SDK, or 27.1 for iPhoneOS, and build `27A9275`. `xctest-run` stays on 27.0 (its XCTest frameworks, `platform-dev`, exist only for the 27.0 tree; recorded as a gap). `*.sdk` paths now use the `Platform.sdk` link instead of `Platform27.0.sdk`.

## Apple validation of a Linux-built 27.1-SDK binary

The `runtime-sim.yml` job (`runner=xcode27`) installs a Linux-built iOS simulator app on Apple's simulator and asserts launch, lifecycle and API. A new cell `ios271-sim-lifecycle-api` runs `examples/runtime-artefacts/IOSLab-iphonesimulator-arm64-sdk271.zip` (sha256 `3694bf3028ba609e31555fa736fab85c1f2d3743bf19ac23b6af3c899e08f6dd`): the iOS lab built here against iPhoneSimulator 27.1, `LC_BUILD_VERSION platform iossimulator sdk 27.1 minos 27.0`, unpatched. The control is the existing 27.0-SDK `ios27-sim-lifecycle-api`. Results are in the PR and in the section "Mac oracle result" below.

## Gaps

- tvOS, watchOS, visionOS and macOS stay on 27.0 until Cirrus (or another public source) publishes an Xcode with newer SDKs for them. Re-check with `xcode_newer.py` and the tag list; when found, change only `STABLE` and the tree check forces the rest.
- The Mac oracle host is Xcode 27.0 with iOS/tvOS/watchOS 27.0 runtimes, so a 27.1 runtime check is still missing (the simulator accepted the 27.1-SDK binary on a 27.0 runtime; that is back-deployment, not a 27.1 OS test). 5.INIX-335's note stands: the zero-margin `layoutMargins` default needs an iOS 27.1 simulator runtime.
- Not rerun locally (CI legs run them): the tvOS, watchOS, visionOS, macOS and shared toolchain cells; `ios-xtool-run` and `appintents-*` keep their own 27.0 expectations (xtool-built SDK install and the Xcode 27.0 oracle build), `asc-upload` keeps the 27A266a toolchain keys of the already-uploaded 27.0 builds.
- Extraction cost: the 27.1 image needs about 11 GB of layer downloads and a 26 GB layer cache (27.0: 19 GB). The first CI run of the 27.1 bundle hit the 240-minute limit of the `inputs` job (run 40805784201: the extraction was still running after 2 h 15 min; it started late behind the other recipes). The job limit is now 480 minutes and `xcode-inputs.sh` keeps 16 layers in memory (default was 6; about 9 GB), so one cold build fills the registry cache for later runs.

## Mac oracle result

`runtime-sim.yml`, run 40800693319 (`runner=xcode27`, `only=ios271-sim-lifecycle-api,ios27-sim-lifecycle-api`, ref `inix-518`), success on `[apple-builder, apple-xcode27]`:

- `PASS ios27-sim-lifecycle-api (55161 ms)`: control, the 27.0-SDK app, `INIX_RUNTIME_RECORD {"os_version": "iOS 27.0 27.0", "device_model": "iPhone 17 (simulator)", "artefact_sha256": "10b3c361...ee6f", "asserts": {"lifecycle": "pass", "api": "pass"}}`.
- `PASS ios271-sim-lifecycle-api (53414 ms)`: the Linux-built app against iPhoneSimulator 27.1, `{"os_version": "iOS 27.0 27.0", ..., "artefact_sha256": "3694bf30...f6dd", "asserts": {"lifecycle": "pass", "api": "pass"}}`.

So a binary linked on Linux against the iPhoneSimulator 27.1 SDK installs, launches and passes the lifecycle and API assertions on Apple's iOS 27.0 simulator runtime. No draft release or carrier branch was used; the artefact is committed.

### What the Mac run does and does not prove (coordinator note, 10.INIX-521)

The log of run 40800693319 prints `Xcode 27.0` / `Build version 27A266a` on runner `mac-vm-apple-xcode27-runner-t9p7j` (group `apple-builders`) with only the `iOS 27.0` simulator runtime. So the apple-xcode27 pool has Xcode 27.0, not 27.1. This run proves only that a binary linked on Linux against the **27.1 SDK** loads and passes lifecycle/API on **Xcode 27.0's iOS 27.0 runtime**. It says nothing about Xcode 27.1 tools or an iOS 27.1 runtime, and the `sdk` labels of the runner cells record the SDK the Linux build used, not the Mac host.

If a Mac proof of 27.1 is wanted, the runner needs (no cluster change made here): a macOS VM image carrying Xcode 27.1 (27A9275) with the iOS 27.1 simulator runtime, registered under labels `[apple-builder, apple-xcode271]` (a new label, so `apple-xcode27` jobs keep Xcode 27.0), and a `runner=xcode271` twin of `runtime-sim-27` in `runtime-sim.yml`. The pin line for scripts/sdk/xcode_images.py is already the committed `xcode-27.1-cirrus` entry (digest `sha256:2e0dce09...c9d7`, identical to `scripts/intake` `pin --tag 27.1`).
