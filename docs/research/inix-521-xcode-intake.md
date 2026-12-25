# 10.INIX-521: Xcode release intake kit (G6 in `inix-059-architecture.md`)

> 9.INIX-643: the `oracles` and `collect` steps, `oracles.json`, `oracles.py` and the `ref` input below are removed. The intake runs no Mac job; the tool-hash gate (`inix-586-intake.md`) decides.

One command on Linux takes a new Xcode version and produces the pin entry, the per-component drift report, one batch of Mac oracle runs and the check of our patched toolchains against newer upstream tags. It is `scripts/intake/intake.py`; the CI cell is `.github/workflows/xcode-intake.yml` (manual dispatch) and the beta lane is `.github/workflows/xcode-intake-beta.yml`. There is no `schedule:` trigger. No pin is moved: INIX-518 pastes the `pins_entry` of `pin.json`.

## Use

```
python3 -I scripts/intake/intake.py run --version 27.1 --ref <branch> --out DIR --layer-cache DIR2 --work DIR3 [--build lld,clang-x1,compiler-rt,swift-build,swift-build-driver]
gh workflow run xcode-intake.yml --ref main -f version=27.1 -f ref=<branch>        # after the merge: workflow files are dispatchable only from main
gh workflow run xcode-intake-beta.yml --ref main -f version=27.2 -f ref=<branch>
```

Needs `pyfsapfs` and `liblzfse` (`INIX_PYDEPS`, `INIX_LIBLZFSE`, as in `scripts/ci/xcode-inputs.sh`) and `gh`. Heavy parts belong under `systemd-run --user --scope -p IOWeight=10`; the layer cache needs about 45 GB for 27.0 plus 27.1.

| Step | What it does | Code |
|---|---|---|
| `pin` | Resolves the Cirrus tag to its manifest digest, counts layers, compares with `scripts/sdk/xcode_images.py`, writes `pin.json` with the ready `PINS` line. | `fetch.py` |
| `oracles` | Dispatches every workflow of `oracles.json` (15 runs) one after the other, before any wait, so no run queues behind another of the batch. Candidate 27.x uses the `apple-xcode27` twin job where one exists; the others run on the Xcode 26 pool and are marked so. | `oracles.py` |
| `fetch` | Reads the SDKs of all ten platforms (`sdks/`), `version.plist` and, for each component, the version fields and sha256 of its bundles and binaries (`tools.json`) from the image through the lazy layer reader. Nothing is reassembled. | `fetch.py` over `scripts/sdk/lazy_sdks.py` |
| `drift` | Compares with `baselines/xcode-27.0-sdk.json.gz` (per framework and per `usr/include` or `usr/lib` folder: count and digest of headers, `.tbd`, `.swiftinterface`, SDK settings) and `baselines/xcode-27.0-tools.json`. Components: SDK headers, TBDs, Swift interfaces, SDK settings, actool, ibtool, momc, mapc, coremlc, App Intents, signing, Swift Build, LLVM and lld, Xcode itself. | `sdkdrift.py`, `intake.py` |
| `rebase` | For swift-build, SwiftPM, lld, clang (`x1.patch`), compiler-rt: shallow, blob-less, sparse checkout of the pinned tag (the control) and of the newest upstream tag, then `git apply` of every patch in order. A failing patch is rejected hunk by hunk so later patches still get a verdict. | `rebase.py check` |
| `build` (with `--build`) | Runs the existing build scripts on the new tag. Only parts whose patches all apply are built; the rest are listed with the reason. | `rebase.py build` |
| `collect` | Waits for the oracle runs; conclusion, queue time and run time per job, and the Xcode version the run's log printed. | `oracles.py` |

Lanes. `stable` takes `--version`. `beta` takes the newest `-beta` or `-rc` Cirrus tag above the stable pin and upstream snapshot or rc tags; the report and artefact are named beta. Today the Cirrus list holds no beta above 27.0 (`27-beta-4` and `27-beta-6` are below it), so the beta lane skips the image steps and says so; it still runs the rebase check against the snapshot tags.

Changes to existing scripts: `scripts/swiftbuild/build_driver.sh` and `build_swbuild.sh` take `SWIFT_TAG` and `BUILDS=1`; `scripts/llvm-x1/build.sh` takes `LLVM_COMMIT`; `scripts/compilerrt/build_compiler_rt.sh` takes `PINS_ENV`. Defaults are unchanged. `scripts/lld-arm64e/build.sh` is hashed into the lld CI cache key, so it is not edited: `rebase.py` runs a copy with the new commit.

## Proof against Xcode 27.0 (the pinned release): no drift

Run on <ci-node> on 2026-10-29 (`evidence/inix-521/27.0/`). Registry digest `sha256:71d9dc1d...6601` equals the committed pin. The fingerprint of the fresh extraction equals the fingerprint of `downloads/xcode-27-cirrus/sdks`, which 6.INIX-006 extracted on 2026-10-17 by another route: SDK headers, TBDs, Swift interfaces and SDK settings all `same` for 10 SDKs (99,081 files). Tool bundles: none of the files differs from the baseline (17 actool, 12 ibtool, 3 momc, 1 mapc, 3 coremlc, 6 App Intents, 5 signing, 9 Swift Build, 9 LLVM/lld, 1 Xcode). The tool baseline (`baselines/xcode-27.0-tools.json`) was read from the pinned image by the first run, so for tools the comparison shows the run is repeatable, not that nothing changed since 2026-10-17. Mac batch: 15 of 15 runs succeeded (`oracles.json`), 5 actool, 1 ibtool, 1 apple-tools (momc, mapc, coremlc, metal), 1 App Intents, 2 codesign, 1 gatekeeper, 1 xcodebuild, 1 xcode-bundles, 1 xctest, 1 runtime-sim.

## Run against Xcode 27.1 (no pin moved)

`evidence/inix-521/27.1/`. Digest `sha256:2e0dce09...c9d7` equals the inventory pin `xcode-27.1-cirrus`. Drift, all from the same image reader:

| Component | Result |
|---|---|
| SDK headers | 14 units differ, all in `iPhoneOS.sdk` and `iPhoneSimulator.sdk` (AVFoundation, AVKit, SwiftUICore, ...). |
| SDK TBDs | 63 units. |
| SDK Swift interfaces | 464 units. |
| SDK settings | 4 (`SDKSettings.json` and `.plist` of the two iOS SDKs). |
| macOS, tvOS, watchOS, visionOS, DriverKit SDKs | identical to 27.0 (`sdk-compare.json`: 8 of 10 SDKs `same`), matching `inix-335-sdk-27-1-inventory.md`. |
| actool, ibtool, momc, mapc, coremlc, App Intents, signing, LLVM/lld | every binary differs in bytes; no bundle version number moved. |
| Swift Build | SwiftPM bundle 25123 to 25124; every binary differs. |
| Xcode | 25183.107.5 to 25183.120.5. |

The Mac batch passed 15 of 15, but 9 of the 15 ran on a pool whose log says Xcode 27.0 (or 26.0), not 27.1. A pass of those runs is therefore evidence about 27.0 only. The report prints `pool Xcode 27.0, not 27.1` on each such row. The 27.1 oracles need a 27.1 install on the `apple-xcode27` runner; that is an input to INIX-518.

## Rebase and rebuild on newer upstream tags

| Component | Pinned | Newer tag | Patches | Rebuild (this host, one build) |
|---|---|---|---|---|
| lld | llvmorg-23.1.3 | llvmorg-23.1.4 (7a941dfb2877) | 2 of 2 apply | 62 to 87 s; the built lld still prints 23.1.3 because it links the prebuilt 23.1.3 LLVM libraries |
| clang (arm64e.x1) | llvmorg-23.1.3 | llvmorg-23.1.4 | 1 of 1 | 200 s (3,297 steps); `clang version 23.1.4` |
| swift-build | swift-6.4.1-RELEASE | `swift-6.4.x-DEVELOPMENT-SNAPSHOT-2026-10-23-a` (beta lane) | 11 of 12; **0007 no longer applies** (`SwiftStdLibTool.swift`, 1 hunk rejected) | not built: a part with a broken patch is skipped |
| swift-build | same | `swift-6.4.x-DEVELOPMENT-SNAPSHOT-2026-09-26-a` (newest snapshot where all 12 apply; 0007 breaks between 09-26 and 10-07) | 12 of 12 | swbuild plus service bundle 760 s, driver 926 s |
| SwiftPM (0003) | swift-6.4.1-RELEASE | both snapshots | 1 of 1 | within the driver build |
| compiler-rt | swift-6.4.1-RELEASE | both snapshots | 3 of 3 | 120 to 138 s |

There is no stable Swift release tag above 6.4.1, so the stable lane reports `no newer tag` for swift-build, SwiftPM and compiler-rt. The stable lane found LLVM 23.1.4. Hashes of the 09-26 build: `evidence/inix-521/rebuild/swift-snapshot-2026-09-26-sha256.txt`. A single build was used (`BUILDS=1`); the twice-built, bit-identical check of `build_driver.sh` is not repeated here.

## Measured times (replace the machine-time part of the estimates in `inix-059-architecture.md` section 3)

| Step | Seconds | Notes |
|---|---|---|
| pin | 0.8 to 1.2 | one GHCR token and one manifest request |
| oracle dispatch, 15 runs | 109 to 111 | `gh workflow run`, 7 s apart |
| fetch, 27.0, cold layer cache | 8,488 | 20.0 GB downloaded, 5,005 layer loads, 99,081 files, peak 5.0 GB RSS. Walking the volume 7,140, writing SDKs 1,280 |
| fetch, 27.0, warm layer cache | 7,058 | no download; the 6-layer LRU still reloads layers (5,010 loads) |
| fetch, 27.1, cold (34 layers shared with 27.0) | 11,880 | 28.8 GB downloaded, 6,266 layer loads, 99,095 files |
| drift (fingerprint plus compare) | 4 to 66 | 25 s for the SDK fingerprint of 2.9 GB on a cold page cache |
| rebase check, five components | 170 to 214 | 457 s inside the CI pod (PR check `intake self-test`, whole job 8 min 11 s) |
| rebuild: lld, clang | 63 to 87, 200 | first build in a fresh work folder |
| rebuild: swbuild, driver, compiler-rt | 760, 926, 120 to 138 | |
| Mac batch, 15 runs | longest 8,241 | wait for a runner dominates: 71 s to 8,210 s queued; the jobs themselves ran 25 to 398 s, 1,455 s in sum. The batch finished inside the fetch step both times, so `collect` waited 47 to 94 s |
| whole run, 27.0 | 7,652 | wall, includes fetch, rebase check and lld, clang rebuild; Mac batch overlapped |
| whole run, 27.1 | 12,287 | wall |

Not measured: engineer time. Everything above is unattended machine time; a person reads `drift.md`. The engineer-day columns of section 3 stay estimates until INIX-518 does a real intake with this kit and records the hours it takes to act on a report.

## Limits

- Tool drift is byte and version-field level. It says which tool changed, not what the change means; the Mac oracle runs and the Linux writers' tests say that.
- Only 27.x images are handled (`/Applications/Xcode*.app` is found by name, but the oracle `{runner}` is `xcode27` for major 27 and `xcode26` otherwise). Xcode 28 needs the first baseline written with `--save-baseline`.
- Since 4.INIX-519 and 10.INIX-531 every oracle of the batch has an Xcode 27 twin job.
- The workflow file cannot be dispatched before it is on `main`. Its pod recipe is proved by the pull-request trigger (self-tests, pin and rebase steps, 8 min); the full pod run is proved in the 10.INIX-531 section below.
- `lld` builds against the prebuilt LLVM 23.1.3 libraries with 23.1.4 sources; that is the existing recipe, and a minor bump is within its tolerance, but a new LLVM major needs a new prebuilt install.

## 10.INIX-531: first dispatches, patch 0007, Xcode 27 twins

Dispatches (2026-10-29, one poller at 5-minute intervals):

| Workflow | Ref | Run | Start (UTC) | Result |
|---|---|---|---|---|
| `xcode-intake.yml` version=27.1 | main | 40849510896 | 09:25:26 | **failed** after 6 min 45 s: `ENOSPC` while writing SDKs. `RUNNER_TEMP` is a 512 MB tmpfs and the first version of the workflow put the layer cache and SDK tree there. |
| `xcode-intake-beta.yml` version=27.2 | main | 40849515773 | 09:25:28 | success, 7 min 36 s of job time (09:32:24 to 09:40:00): no Cirrus beta above 27.0, image steps skipped, rebase check ran. |
| `xcode-intake.yml` version=27.1 | inix-531 (fix) | 40852149837 | 09:45:37 | success at 12:38:27, 2 h 53 min wall (job start 09:48:29). Fetch 9,866 s (28.8 GB, 6,266 layer loads, 99,095 files, peak 5.0 GB RSS; walk 8,029 s), drift 22.7 s, rebase check 280.9 s, pin 0.6 s. |

Fix: the workflow now writes everything bulky under `$CI_SCRATCH/intake` (as the input recipes do). The report of the pod run equals the local 27.1 run: same 14 header, 63 TBD, 464 Swift interface and 4 settings units, SwiftPM 25123 to 25124, Xcode 25183.107.5 to 25183.120.5. This also proves the full `fetch` inside a k3s pod, which the earlier note listed as unproven. The failed run only dispatches from main what main had; the fix reaches main with this PR.

Patch 0007 (`SwiftStdLibTool.swift`): upstream added an `else` branch after the `if let`, which moved the context lines. The patch is now a one-line change with one line of context on each side, so it applies to `swift-6.4.1-RELEASE` and to `swift-6.4.x-DEVELOPMENT-SNAPSHOT-2026-10-23-a`. `rebase.py check` reports 12 of 12 swift-build patches and 1 of 1 SwiftPM patch applying on the pinned control and on the snapshot (stable lane has no newer Swift tag; beta lane has the snapshot). One build on the snapshot: `swbuild` plus `SWBBuildServiceBundle` in 824.8 s, sha256 `swbuild` 2d9c58e2...3e84, bundle e9ef73bf...db6e, resource sums a4903b8b...5e4. Not repeated twice, so no bit-identity claim.

Xcode 27 twins: `codesign-verify.yml` (`codesign27`), `xcodebuild-oracle.yml` (`show-build-settings27`, `run-path27`) and `xcode-bundles-oracle.yml` (`build-manifest27`) take `runner=xcode27` and run on `[apple-builder, apple-xcode27]` with the same steps through a YAML anchor; the Xcode 26 jobs run only when `runner != xcode27`. Branch dispatches: codesign suite run 40850676540, xcodebuild settings 40850681728, xcode-bundles 40850686583, all success on the Xcode 27 job (queued about 1 h 30 min each behind other work). `oracles.json` now passes `runner={runner}` to ibtool, apple-tools, the codesign suite, xcodebuild and xcode-bundles, and marks every entry as having an Xcode 27 twin. Scope-specific codesign jobs other than `x1-inix-419` (real identity, nested bundles, pairs, accept, watchvision) and the xcode-bundles `export-inix-344` and `compare-inix-268` scopes still have no twin; the intake batch does not use them. The Xcode 27 results of these twins have not been compared with Linux output: they are runs, not equality proofs.

## 10.INIX-546: Xcode 27 twin output against Linux output

`scripts/intake/compare27.py` reads the job log of a twin run (`gh run view RUN --log`) and compares it with the Linux writer. Results are in `docs/research/evidence/inix-546/`; the runs are the ones of 10.INIX-531 (codesign 40850676540, xcodebuild settings 40850681728, xcode-bundles 40850686583) plus a run-path run (40913990366) and a codesign run on the Xcode 27 job (40919731043) with Linux-signed artefacts from this row.

| Twin | Linux side | Result |
|---|---|---|
| `show-build-settings27` (Xcode 27.0, 27A266a) | `ingest.py` through `compare_xcodebuild.py --capture` | 370 comparisons in 24 cells, **0 differences** |
| `run-path27` | `ingest.py` plan for the two `App` variants (with and without `main.swift`) | `-parse-as-library` equal in both (absent with `main.swift`, present without). Run path: Apple's `LC_RPATH` list is `/usr/lib/swift`, `@loader_path` and `<build>/PackageFrameworks`; `ingest.py` models none of them (the first and last are added by swiftc at link time and were already listed as not modelled in `inix-301-run-path-oracle.md`). **New in Xcode 27: `-Xlinker -rpath -Xlinker @loader_path`** on the app link, which the Xcode 26.0 capture of INIX-301 did not show. LD_RUNPATH_SEARCH_PATHS is still empty. Reported, not ported: a Linux build through the patched Swift Build is not checked for it here. |
| `build-manifest27` (24 Xcode-built bundles: tvOS, visionOS, watchOS independent, watch companion, iOS with extension, Debug and Release, device and simulator) | `scripts/bundle/oracle.py roundtrip` (`assemble.py` rebuilds each bundle) and `check.py` | Path set, Info.plist and executable bytes equal Xcode's in all 24. 6 bundles (the watchOS device apps, `WatchIndependent` Release/Debug and the iOS device hosts that nest `CompanionWatch`) fail one check, `Mach-O minos equals the Info.plist minimum`: the arm64 slice of a watchOS device binary records minos 26.0 whatever is requested (`inix-035-watchos-lab.md`, 7.INIX-035), Info.plist says 10.0. Same cause on Xcode 26 and 27; 0 unexplained. |
| `codesign27` (suite scope, ad hoc and identity bundles from `suite.py run --export`) | `suite.py` expectations through `codesign_compare.py` | 0 mismatches: ad hoc bundles verify (exit 0) with entitlements equal to `suite.expected_ents` on 2, 6, 2, 2, 3 items; identity bundles exit 1 on the throwaway root, as in the Xcode 26 log. The summary of the Xcode 27 job is identical to the Xcode 26 job (run 40919736389). Raw output differs only in the Xcode version lines and two extra `--prepared`/`--validated` lines for the `.xpc` and `.bundle` items. Note: `codesign` is a macOS 26.5 tool on both runners, so this shows the twin is wired, not that Xcode 27 changed signing. |
| csreq oracle in `codesign27` | `reqtext.py` | 96 cases, **0 differences**; all 96 equal to the Xcode 26 capture. The three cases Apple accepts and we refuse on purpose are counted as agreeing (`csreq-oracle.json` `unsupported`). |

The Linux inputs for the codesign run were rebuilt in this row: `ios-lab`, `tvos-lab`, `visionos-lab`, `watchos-lab`, `macos-lab`, `ios-ext` toolchain cells (all pass) and `suite.py run --export` on their device bundles (macOS lab unsigned with `unsign.py`; 13 target and signer pairs, all controls ok, every tamper case rejected), carried to the runner on a temporary branch `inix-546-carrier` that is deleted afterwards.

### Added twins and their runs

The per-row codesign-verify files (13.INIX-637): `real-identity27`, `nested-bundles27`, `sim-pair27`, `accept27`, `sim-watchvision27`. `xcode-bundles-oracle.yml`: `export-ipa27`, `compare27`. Same pattern as before: a literal `[apple-builder, apple-xcode27]` label, `runner=xcode27`, the steps shared by a YAML anchor, `permissions: contents: write` where the Xcode 26 job has it. The scopes that read draft-release carriers were run with carriers rebuilt on Linux in this row (all drafts deleted afterwards, none published): the labs came from the `ios-ext`, `tvos-lab`, `visionos-lab`, `macos-lab` and `watch-companion` cells; `accept_build.py` made the ten device IPAs; `nested-store/build.py` made the nested artefacts (ios-ext, tvos, macos, visionos device IPAs and pkg, and the `pair-*` simulator IPAs with the real Dynacom identity); `e2e_real.sh` made the real-identity IPA. Each scope ran once on the Xcode 27 job and once on the Xcode 26 job as control.

| Scope | Xcode 27 run | Xcode 26 run | Comparison |
|---|---|---|---|
| `export-inix-344` | 40919926572 success | not rerun | job runs on Xcode 27 |
| `accept-inix-263` | 40937008437 success | 40937013576 success | Simulator IPAs (`IOSLab-iphonesimulator`) install and launch on both. **Differences, all Apple-side:** (a) the ten device-signed IPAs no longer install on the simulator on Xcode 27 (`install` exit 4, "needs to be updated by the developer", platform `tvOS`/`iOS` device binary on a simulator), where the Xcode 26 simulator installed them (exit 0, launch exit 1 or 0 per case). The Linux IPAs are device builds and are not meant to run on a simulator; no change to the writer. (b) `altool --validate-app` returned exit 1 on the two no-profile IPAs (`real-adhoc`, `real-development`) of each platform on Xcode 27 ("Missing Provisioning Profile ... embedded.mobileprovision", code 90174), exit 0 on Xcode 26. Those two variants are built without a profile on purpose (the team has no device to make one); the stricter check is new in altool 27.0.5. The `real-store` IPAs, which carry the App Store profile, validate on both. |
| `nested-inix-286` | 40955779548 (job failed on its final exit code) | 40955784617 (same) | `altool` verdict per artefact is identical on both: ios-ext VALID, tvos VALID, visionos VALID, macos REFUSED (altool: validation failed, 1 error; the Mac package refusal is the same on 26 and 27). Watch device artefacts could not be built here: `CompanionWatch` arm64_32 has no object because this host fails the `control-objc-nostubs-arm64_32` control of `watch-companion-run` (not diagnosed), so the `companion` and `watchonly` variants are missing from the batch. |
| `pair-inix-179` | 40955790379 cancelled in "Install the pair" | 40955795352 cancelled in the same step | Same on both (the pair install step does not finish inside the job; `inix-424-launch-and-watchos.md` records the pair launch gap). Not a twin difference. |
| `watchvision-inix-267` | 40955801630 failed in "Install and launch" | 40955807988 failed in the same step | Same on both: `simctl install` of the Linux-signed watchOS and visionOS simulator apps fails with `ACXServerInstallOperation` errors, the gap `inix-267-watch-vision-sim.md` documents. |
| `real-inix-220` | 40959066549 failed in "Real identity and profile" | 40959075274 failed in the same step | Same on both, for a reason on the Linux side: the IPA built by `e2e_real.sh` here fails its own assert ("CMS signature over the CodeDirectory is invalid") and Apple's `codesign --verify` says "invalid signature (code or signature have been modified)". The `swbuild` used was built from the 6.4.1 tag with patches 0001 to 0013 minus 0003 and 0011 (0012 is needed for the provisioning inputs); the installed `swbuild` in `toolchains/` lacks 0012, so the stock cell cannot run. **Follow-up row:** reproduce the 8.INIX-220 IPA with the current patch set; until then the real-identity twin is proved to schedule and to run its steps on Xcode 27 but not to validate a good IPA. |
| `compare-inix-268` | 40959157360 success | 40959163692 success | Only the visionOS package could be supplied (the watch IPAs need the missing arm64_32 object). Its Xcode-side build reports `BUILD FAILED` for the signed build in both (no signing identity on the VM); the Linux-signed versus Apple-resigned comparison of the visionOS app is identical between the runs except for the SDK and Xcode build strings (`DTXcode`, `DTSDKName` xros26.0 to xros27.0, `DTPlatformBuild` 23M336 to 24M361, `sdk` 26.0 to 27.0 in LC_BUILD_VERSION) and the code-signature size that follows. The set of fields where Linux and Apple differ is the same 12 on both. |
