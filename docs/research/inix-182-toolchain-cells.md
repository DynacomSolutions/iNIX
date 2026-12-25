# INIX-182: toolchain cells run on a host with the Xcode 27.0 SDKs

Task: 10.INIX-182 in `TASKS.md`. Date: 2026-10-23. Host: x86-64 Linux (kernel 7.1.5), no Apple hardware. Results: `docs/research/artifacts/inix-182-results.json` (`runner-results-v1`, mode `all`, `--strict`, clean tree at `88ff651`), evidence: `docs/research/evidence/inix-182-evidence.json` (`evidence-v1`, made by `run.py evidence --investigation INIX-182`).

Verdict: **partial**. 155 cells pass, 0 fail, 5 skipped. All 56 toolchain cells that can run on Linux ran and passed (51 of 56); the 5 skipped cells are the `apple-runtime` cells, which need `xcrun simctl` or a macOS host and cannot run here. Because the run was strict, the collector (`run.py check`) names those five and exits 1; that is the honest state, not a defect.

## 1. What ran

`python3 scripts/runner/run.py run --mode all --strict --out R` with the environment of section 2, one run, one cell at a time, on a host with load average 45 to 60. The run took 5.1 hours. Slowest cells: `repro-signed-run` 42 min, `repro-signed-swift-run` 41 min, `watch-vision-run` 15 min, `watchos-lab-run` 14 min, `binary-deps-run` 12 min. Heavy cells use their own `systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M` (and `IOWeight=10` where the manifest says so). Logs are kept beside the results file; only their hashes are committed, and `run.py check R --logs R.logs` verified every hash.

The five skipped cells are `ios-sim-lifecycle-api`, `tvos-sim-lifecycle-api`, `visionos-sim-api`, `watchos-sim-lifecycle-api` and `macos-native-lifecycle-api` (reason `tool xcrun not found on PATH`). They run on the `mac-vm-apple` runner through `runtime-sim.yml` (10.INIX-259); their results are a different host's record and cannot be merged into this file without breaking its digest. Follow-up: 10.INIX-408.

## 2. Environment

| Variable | Value used |
|---|---|
| `INIX_DOWNLOADS`, `INIX_DATA` | the iNIX `.data` folder, `downloads/` (Xcode 27.0 SDKs in `xcode-27-cirrus`) |
| `INIX_WORK` | an empty folder; every cell writes below it |
| `INIX_VIRAPTOR_ACTOOL`, `INIX_VIRAPTOR` | the viraptor actool binary of 3.INIX-221 |
| `INIX_RCODESIGN` | `rcodesign` 0.29.0 from `downloads/rcodesign-0.29.0` |
| `INIX_PLUGIN` | `AppleMacrosPlugin` built from `scripts/apple-macros` (`swift build -c release`, 6 min) |
| `INIX_WINE`, `INIX_METAL_CACHE`, `INIX_METAL_TOOLS`, `INIX_WINEPREFIX` | Wine 11.19 and the verified Metal unpack cache (`toolchains/metal-wine-cache`); no installer, `INIX_METAL_INSTALLER` unset |
| `INIX_7Z` | `downloads/7zip-26.04/7zz` |
| `INIX_SWBUILD`, `INIX_BUNDLE` | `toolchains/swift-build-patched/swbuild` and a copy of the installed Darwin Swift SDK bundle |
| `INIX_LLD_ARM64E`, `INIX_LLVM_SRC` | printed by `scripts/lld-arm64e/provision.sh` (build 10 min) |
| `INIX_COMPILER_RT_IOS` | `libclang_rt.ios.a` from `scripts/compilerrt/build_compiler_rt.sh` |
| `INIX_IPSW_BIN`, `INIX_NETWORK_OK` | the ipsw v3.1.739 build of 2.INIX-048; the cell reads about 70 MB from Apple's CDN |
| `INIX_SDK26` | the macOS 26.0 SDK of the Xcode 26 image (`xcode-disk-26/sdk-hfstar`) |
| `INIX_SWIFT_RESOURCE_DIR`, `INIX_CLANG_INCLUDE_DIR` | `usr/lib/swift` and `usr/lib/swift/clang/include` of the bundle copy (the clang headers 4.INIX-087 added) |
| `INIX_SIGNING_LABS` | a folder with `ios/IOSExt.app`, `tvos/TVLab.app`, `macos/MacLab.app`, `watchos/WatchLabCompanion.app`, `visionos/VisionLab.app` (see below) |
| `INIX_COMPANION_WORK`, `INIX_VISION_WORK` | `$INIX_WORK/watch-companion` and `$INIX_WORK/visionos-lab` |
| `INIX_CAPACITOR_PROJECT` | `$INIX_WORK/capacitor/app/ios/App/App.xcodeproj` (written by `capacitor-run`) |
| `INIX_XTOOL_SDK_INSTALL_OK` | `1`, with `HOME` pointing at a private folder (below) |

Three things need care.

- **Private `HOME`.** `ios-xtool-run` runs `xtool sdk remove` and `xtool sdk install`, which would replace `~/.swiftpm/swift-sdks/darwin.artifactbundle` with its own build and delete the hand-made files in it (`OpenAppleMacrosServer`, `toolset-swb.json`). The run used a private `HOME` with a copy of the bundle and links for `.local` and `.config`. `.cache` must be a separate folder, not a link: Swift sees the two paths to one clang module cache and fails with `module '_Builtin_stddef' is defined in both`.
- **Signing labs.** The labs folder is copied from the work folders of `ios-ext-run`, `tvos-lab-run`, `macos-lab-run`, `watchos-lab-run` (`bundles/device-companion`) and `visionos-lab-run`. They must exist before `signing-adhoc-framework-tamper` and `signing-suite-run`, which come earlier in the manifest than some of the labs, so a first pass of the lab cells with `--only` fills the folders. The macOS lab is built by Swift Build, which already seals the entitlements into every Mach-O; `suite.py` rejects that input (`Entitlements present, none expected`). `scripts/signing/unsign.py` (new, with a self-test) removes the embedded signatures.
- **One pass in manifest order.** `macos-dist-run` needs the `hfsdmg-run` work folder, `watch-vision-dist-run` the `watch-companion-run` and `visionos-lab-run` folders. All come earlier, so a single pass works.

## 3. Defects found and fixed (all in this PR)

| Cell | Cause | Fix |
|---|---|---|
| `ios-lab-run`, `macos-lab-run`, `macos-lab-swbuild-sign`, `media-hw-run`, `watch-vision-probes-run` | needed `INIX_METAL_INSTALLER`; the installer is gone and the harness accepts the verified cache | the cells need `INIX_METAL_CACHE` |
| `watchos-lab-run`, `watch-companion-run`, `api-canaries-run` | manifest passed `--data {downloads}` where the harness wants the data root, so it looked in `downloads/downloads` | `--data {data}` |
| `swiftbuild-standins-selftest` (offline) | the self-test passed the ambient `INIX_RCODESIGN` to the stand-ins, so a host that sets it (every toolchain run) changed the result | the helper drops it unless a test sets it |
| `repro-signed-run`, `capacitor-run` | timeouts too short for a loaded host (1800 s for the cell and for the `build-spm` step inside `scripts/capacitor/evidence.py`) | `repro-signed-run` 7200 s; `capacitor-run` 9000 s and 5400 s inside the harness |
| `assertions-lab` | the cell read the whole work folder, simulator bundles and tamper copies included | it reads `$INIX_WORK/signing-suite` (the signed outputs, as 10.INIX-260 describes); `MacLab.app` declares the synthetic `Lab.framework` the suite stages, as the iOS and visionOS labs already did |
| `watch-vision-dist-run` | (1) `suite.py` owns the module name `check`, so `from check import ...` loaded `signing/check.py` instead of `bundle/check.py`; (2) the throwaway identity lacked the `fake` and `wwdr` entries `suite.make_profile` and `suite.check_profile` read, and `verify_app` was called without `ident`, so the profile cases (added by 8.INIX-255) were accepted | load `bundle/check.py` by path; add the entries; pass `ident`; the watch-left-unsigned case embeds the profile first |
| `ios-xtool-run` | `xtool sdk build` deletes `usr/lib/clang/17/include` of the tree it reads. The harness linked the shared `xcode-disk-26` toolchain, so the first run most likely removed that directory from `downloads` (the "missing `clang/17/include`" of 4.INIX-087 section 7) and every later run failed with `NSCocoaErrorDomain Code=4` | the harness copies the toolchains into its work folder and creates the empty `include` xtool expects. The empty directory in `downloads` was recreated once during this task and removed again by xtool; nothing else was changed there |
| `swift-probes-run_swift_probes` | the host headers in `INIX_CLANG_INCLUDE_DIR` redefine `_Builtin_intrinsics` | environment: the bundle's headers (4.INIX-087) |
| `macos-cross-run`, `watch-vision-run` | `scratch/20261017-inix-008/osxcross-target` was pruned by the CLUSTER-287 clean-up | rebuilt in place with `UNATTENDED=1 TARGET_DIR=... ./build.sh` from `downloads/osxcross-27d21e4` |

`run.py check` printed `NameError: logdir` after naming a failed cell; fixed. `run.py evidence` now takes `--investigation` and states how many toolchain cells ran.

## 4. Checks run

- `python3 scripts/runner/run.py run --mode all --strict`: 155 pass, 0 fail, 5 skipped (section 1).
- `python3 scripts/runner/run.py check docs/research/artifacts/inix-182-results.json --logs <logs>`: `consistent ({'fail': 0, 'pass': 155, 'skipped': 5}), logs verified`, exit 1 for the five strict skips.
- `go test ./...` in `schemas`: the committed toolchain results validate against `runner-results-v1`, and the collector must name exactly the five runtime cells.
- `python3 scripts/runner/selftest.py`, `scripts/signing/selftest_unsign.py`, `scripts/watch-vision-dist/selftest.py`, `scripts/assertions/selftest.py`: pass.

## 5. Cells added to main after the run

Merging `origin/main` (c93165d) brought 21 more cells: 13 offline self-tests (run by CI) and eight toolchain cells. Four of those need a macOS host and are `apple-runtime` or `xcrun` cells (`visionos-boot-recipes`, `visionos-sim-probes`, `watchos-sim-probes`, `vm-runtime-sim-run`); the other four ran afterwards on this host with the same environment (plus `INIX_WINE` from `toolchains/wine-11.19-amd64`), strict, in one separate run:

| Cell | Result |
|---|---|
| `repro-signed-macro-run` | pass (32 min) |
| `repro-signed-swb-run` | pass (16 min) |
| `metal-wine-232-run` | pass (41 s) |
| `repro-signed-swbplist-run` | **fail**, `verdict: NOT ok` |

`repro-signed-swbplist-run` (2.INIX-412) expects three builds without `SWIFT_DETERMINISTIC_HASHING` to differ and three with it to be identical. Here both groups were identical (`unset: 0 files differ between runs`, `set: 0 files differ`). The patched `swbuild` in `toolchains/swift-build-patched` was rebuilt on 2026-10-23 03:46 (2.INIX-407, path-independent driver), after 2.INIX-412 measured 22 of 46 files differing; the hash no longer varies with this binary, so the cell's premise fails and the verdict needs updating by the owner of 2.INIX-412. I did not change it. This second run is not committed as a results file: its tree was dirty at the end because the cell rewrites the tracked `examples/swiftpm-resources/.build/.lock`.

## 6. Not done

- The `apple-runtime` and `xcrun` cells (sections 1 and 5): they need a macOS host. 10.INIX-408.
- `repro-signed-swbplist-run` verdict (section 5): reported, not fixed.
- Nothing ran on a device; the owner has no action here.

## 7. One result for both hosts (10.INIX-408)

Decision: **a second results file per host that the collector reads together with the first**, not a host section per cell. Reasons: each file keeps its own digest, logs and `source` (the Linux run took 5 hours at one revision; the macOS run is minutes at another), so nothing already committed is re-signed; the runner stays one host per run; and a per-cell host section would put a second host's data under the Linux digest, which is exactly what the row says cannot be done.

- `run.py check LINUX.json --merge MAC.json` checks each file on its own (digest, log hashes, consistency), then takes every cell the first file skipped from a later file that ran it. A cell that ran in two files is an error. A skip no file ran stays a skip, so `--strict` of the first file still fails it. The output prints each file's host, revision and summary, then the merged counts.
- `schemas/runner-results-v1.schema.json`: `host.os` is `Linux` or `Darwin` and `host.arch` is `x86_64` or `arm64`, because a macOS run is a valid record. The version stays `runner-results-v1`: no key was added or removed and every committed file still validates.
- Self-test: the second file fills a skip, a skip nobody ran still fails, a double run is rejected.

Result (revision `587cfcb846d5`, simulator not device):

| File | Host | Cells | Result |
|---|---|---|---|
| `inix-408-linux-results.json` | Linux x86_64, `--mode all --strict` | 201 | 191 pass, 0 fail, 10 skipped (the macOS-only cells) |
| `inix-408-mac-results.json` | `runtime-sim.yml` on `mac-vm-apple`, run 40091243904 | 9 | 9 pass |
| `inix-408-mac-oldos-results.json` | the same workflow, run 40152887108, `only=vm-runtime-sim-oldos` | 1 | 1 pass |

`python3 scripts/runner/run.py check inix-408-linux-results.json --merge inix-408-mac-results.json --merge inix-408-mac-oldos-results.json` prints `merged: 201 cells, pass 201, fail 0, skipped 0` and exits 0. The Linux file's logs are not committed; `--logs` verified every hash on the host that ran them.

The tenth macOS cell, `vm-runtime-sim-oldos`, came in with main after the workflow's default `only` list was written, so it has its own dispatch. Its host reports Darwin kernel 25.5.0, the others 25.0.0.

How earlier runs failed (recorded, never overwritten): visionOS `bootstatus` gave no result in 150 s in two runs (39911882661, 40089306946). Fixes: a shared bounded `boot_device()` (150 s, then shutdown, erase and 240 s), a 45 s wait for the crash report of an aborted watchOS probe, the default `<name>-<UUID>` identifier in the macOS lab check, replacing real back-deployment folders in the clang-header swap, and untracking `examples/swiftpm-resources/.build`. In the final macOS run the visionOS probe cell used the retry once and then passed.
