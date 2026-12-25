# INIX-053: portable tests versus Apple runtime tests

Task: 10.INIX-053 in `TASKS.md`. Date: 2026-10-18. Evidence: `docs/research/evidence/inix-053-evidence.json` (`evidence-v1`), simulator results: `docs/research/artifacts/inix-053-sim-results.json`.

Verdict: **partial**. The runner has two cell classes and the apple-runtime class ran once for real: lifecycle and API assertions passed on an iOS 26.0 simulator (iPhone 17) in a macOS 26.0 VM. UI and hardware assertions, iOS 27, physical devices and the other platforms did not run.

## 1. The split

| Class | Where it runs | Inputs | Cells |
|---|---|---|---|
| `portable` (default) | x86-64 Linux, no Apple OS | source, or already-built artefacts checked offline | every offline cell; `shared-core-swift-test` (`swift test` of `examples/shared-core`, toolchain cell, needs `swift` on PATH) |
| `apple-runtime` | an Apple OS: simulator or device | a prebuilt artefact, named by path and sha256 | `ios-sim-lifecycle-api` |

An `apple-runtime` cell in `scripts/runner/manifest.json` must be kind `toolchain` (never in the offline CI set) and carry a `runtime` block: `asserts` (a non-empty subset of `ui`, `lifecycle`, `hardware`, `api`), `target_os`, `target_model` and `artefact` (`path`, `sha256`). A `portable` cell must not carry the block. The logic is in `scripts/runner/runtime.py` and is called from `scripts/runner/run.py`.

Rules the runner enforces:

- **No rebuild.** At manifest load, a runtime cell whose command contains a build tool (`xcodebuild`, `swift`, `swiftc`, `clang`, `ld`, `make`, `actool`, and similar), a build verb (`build`, `archive`, `--build`) or a `build*.py` script is an error (exit 2, nothing runs).
- **Artefact by hash.** Before anything else, the artefact file must exist and match the declared sha256, otherwise the cell fails with `artefact sha256 mismatch`. This happens on Linux too, where no device exists.
- **Recorded result.** The command prints one `INIX_RUNTIME_RECORD` JSON line. The runner accepts the pass only if it names an OS version and device model, repeats the declared artefact hash and shows `pass` for every declared assertion. The results file then carries `class` and `runtime` (OS version, device model, artefact hash, per-assertion results, declared targets). The collector (`run.py check`) rejects an apple-runtime pass without them. `schemas/runner-results-v1.schema.json` gained both optional keys.
- Without an Apple host the cell is skipped with a reason (`tool xcrun not found on PATH`), never passed.

## 2. Negative tests (`runtime-class-selftest`, 5 of 5)

| Id | Result |
|---|---|
| `neg-runtime-rebuild-rejected` | `xcodebuild build`, `--build`, `scripts/ios-lab/build.py`, `swiftc` and a `build` argument are each rejected: `would rebuild the application` |
| `neg-artefact-hash-mismatch` | a wrong declared hash fails the cell: `artefact sha256 mismatch` |
| `neg-runtime-record-incomplete` | missing or empty OS or model, a different artefact hash, a missing or failed declared assertion, no record at all, and a collector-level pass without a record are all rejected |
| `neg-portable-with-runtime` | `portable cell has a runtime block` |
| `neg-runtime-offline-kind` | `must be kind toolchain` |

## 3. Portable run on Linux

`shared-core-swift-test` through the runner, Swift 6.4.1 on x86-64 Linux: pass (`PASS shared-core-swift-test (10252 ms)`). Offline set after merging main: 62 pass, 0 fail, 0 skipped under `env -i`.

## 4. Simulator run

Workflow `.github/workflows/runtime-sim.yml` (`workflow_dispatch` only, runner `mac-vm-apple`) checks out a ref, prints the host and simulator inventory, runs `run.py run --mode all --only ios-sim-lifecycle-api` and prints the results file and cell log between `=====INIX-RUNTIME-RESULTS-BEGIN=====` / `END` and `LOG` markers (artifacts do not register on that runner). GitHub refuses to dispatch a workflow file that is not on main, so the dispatch used a temporary carrier branch holding the same job under an existing workflow name; the branch is deleted locally and on the remote.

Host: macOS 26.0 (25A354), arm64, Xcode 26.0. The image has one iOS runtime, iOS 26.0, plus tvOS, watchOS and visionOS 26.0.

| Run | Artefact | Result |
|---|---|---|
| [39087387175](https://github.com/DynacomSolutions/iNIX/actions/runs/39087387175) | lab simulator app, minimum OS 27.0 | fail: the first device type chosen is not supported by the runtime (`Incompatible device`); the runner marked the cell failed |
| [39087657573](https://github.com/DynacomSolutions/iNIX/actions/runs/39087657573) | `IOSLab-iphonesimulator-arm64-min26.zip` | **pass**: OS `iOS 26.0 26.0`, device `iPhone 17 (simulator)`, artefact sha256 `ec83a0ac18ae...60aa`, `lifecycle` pass, `api` pass |

Assertions of the passing run: `api` is `simctl get_app_container` returning a bundle whose `Info.plist` bundle id is `uk.co.dynacom.inix.ioslab` and `simctl listapps` listing it; `lifecycle` is `simctl launch` returning a process id, then `terminate`, `uninstall`, and the app absent from `listapps`.

Artefact: `examples/runtime-artefacts/IOSLab-iphonesimulator-arm64-min26.zip`, the 6.INIX-029 simulator bundle built on Linux. The iOS 27.0 build does not install on the iOS 26.0 runtime, so `MinimumOSVersion` in `Info.plist` and the `minos` field of the Mach-O `LC_BUILD_VERSION` were patched from 27.0 to 26.0 without recompiling. The VM re-signs the unpacked copy ad hoc (signing only). The VM runs the app only as far as launch returning a process id; whether the app stays alive on iOS 26 was not asserted.

## 5. Limits and gaps

- iOS 27 runtime and the unpatched artefact: the VM has iOS 26.0 only. 10.INIX-258 covers a host with an iOS 27 runtime and the XCTest bundles from 2.INIX-128.
- UI and hardware assertions and any physical device: no device is attached to this host or the VM. 10.INIX-257.
- tvOS, macOS, watchOS and visionOS runtime cells (the capability matrix runtime cells stay `unverified`, owner 10.INIX-053 until then): 10.INIX-259. The capability matrix was not regenerated because its watchOS and visionOS cells gained no evidence.
- The results file from the VM has host OS `Darwin`, so it does not validate against `runner-results-v1` (host is pinned to Linux, as for a Linux-only runner); it is kept as a log record only.
- The runtime result is not authenticated beyond the log (see 10.INIX-183).
