# 9.INIX-586: Mac-free Xcode intake by tool hash (part 1)

Date 2026-10-31. Base: origin/main at `1bc1ce50`. Plan: `inix-583-mac-retirement.md` (PR #604), section 2.3 item 4. Re-fit toolkit: `scripts/sdk/refit.py` (INIX-587, PR #615, not merged).

Goal: take in a new Xcode release with no Mac. Each component's tool hashes are read from the public Cirrus image and gated per component.

Part 1 (this PR) adds the gate. It changes neither the Mac dispatch nor `scripts/intake/oracles.json` nor `xcode-intake*.yml`, because #560 rewrites them and the batch still holds the runtime and signing oracles that rows 590 to 597 replace. Part 2 removes them (section 6).

## 1. What was added

| Piece | Where | What it does |
|---|---|---|
| New components | `scripts/intake/fetch.py` `COMPONENTS` | `ictool`: the 92 KB shim in `Developer/usr/bin` plus the real tool in `Applications/Icon Composer.app/Contents/Executables/ictool`. Also IconRendering, RenderBox, IconComposerFoundation and CoreSVG, plus the two `default.metallib` shader libraries. `coreui`: CoreUI and CoreThemeDefinition. `realitytool`: the tool, RealityToolKit and RealityKitAdditions. `xcstringstool`: the tool and XCStringsParser. TextureConverter is left to INIX-584. |
| CoreUI from the OS | `fetch.py` `dyld_info`, `_cryptex`, `macho_ids` | CoreUI and CoreThemeDefinition are not in Xcode.app. They are macOS frameworks in the dyld shared cache of the image's OS cryptex (`Preboot/<install id>/cryptex1/current/os.dmg`). `dyldcache.py`'s sealed-volume reader runs over a view of that file inside the image, so it reads only the blocks it needs. There is no 7 GB copy on disk. The install id is found by listing the volume, not hard-coded. A cached dylib's identity is its `LC_UUID`, because its `__TEXT` bytes in the cache also move when unrelated dylibs change the layout. |
| Tools-only read | `fetch.py tools` | Writes only `tools.json`, which is the gate's input, and no SDK tree. `--no-dyld` leaves the cache entries unread, and the gate refuses unread entries. |
| Gate | `scripts/intake/gate.py`, `scripts/intake/fits.json` | For each component it compares the identities of the candidate's binaries (sha256, or LC_UUID for cache dylibs) with every fitted build in `fits.json`. If every identity matches one fitted build, the status is `carried`. Any other result is `REFUSED`: a changed hash, an added, missing or unread binary, an unread component, or a mix of two fitted builds. The refusal names the tool, the files, the writers and the exact `scripts/sdk/refit.py diff --tool <component> --old <fitted> --new <candidate>` command. Info.plist files are not gated, because every bundle of a new build carries a new `DTXcodeBuild`. The drift step reports version fields instead. |
| Accept | `gate.py accept` | Adds a fitted build for one component, and only with a `refit.py` JSON report. The report's `tool` and `new.release` must match. The report's path and sha256 are stored. A report with any changed, added or removed function, or a new or removed binary, also needs `--reviewed TEXT`. |
| Intake wiring | `scripts/intake/intake.py` | The `drift` step runs the gate after the drift comparison. It adds a `Gate: <component>` row per component to `drift.md` and writes `gate.json`. The run exits 1 on any `REFUSED` row. The step list in `xcode-intake.yml` (`pin,fetch,drift,rebase`) already contains `drift`, so a dispatched intake gates with no workflow edit. Fixed in passing: the version detail of a framework plist now names the bundle. Before, it printed `A` from `Versions/A`. |
| Baseline | `scripts/intake/baselines/xcode-27.0-tools.json` | Gained the four new components, read from the same pinned image. The ten existing components re-read byte for byte the same (`tools-27.0.json`), so nothing old was replaced. |
| CI cell | `scripts/runner/manifest.json` `intake-gate-selftest` | Runs in the `go and python checks` job (offline runner mode). `intake-intake-selftest` also runs it, and so does the `Self-tests` step of `xcode-intake.yml` through `intake.py --self-test`. |

## 2. CI cell and negative tests

`gate.py --self-test` refuses each of the following. Each one must be REFUSED, or the test fails:

- one changed sha256;
- a new LC_UUID of a cache dylib;
- a missing binary, a binary too large to hash, and a component missing from `tools.json`;
- an added binary;
- a mix of one 27.0 file and one 27.1 file;
- on the committed data: actool's hash in the 27.0 baseline changed to zeros. The refusal must name `Developer/usr/bin/actool` and the `scripts/sdk/refit.py diff --tool` command;
- the command line: `gate.py check` on that changed file must exit 1 and print `| actool | actool | REFUSED |`;
- `accept` with no report, with a report for another tool or release, with a `missing` status, or with a changed function and no `--reviewed`.

The positive cases are also tested: the committed 27.0 baseline is `carried` for every component, and an accepted re-fit then carries over. A mutant gate that always matches the first fitted build fails the self-test with an `AssertionError`.

Local run (`scripts/runner/run.py run --mode offline --only intake-gate-selftest,intake-intake-selftest,intake-fetch-selftest,intake-oracles-selftest,intake-rebase-selftest,intake-sdkdrift-selftest`):

    PASS    intake-intake-selftest (786 ms)
    PASS    intake-oracles-selftest (124 ms)
    PASS    intake-rebase-selftest (290 ms)
    PASS    intake-sdkdrift-selftest (56 ms)
    PASS    intake-fetch-selftest (40 ms)
    PASS    intake-gate-selftest (99 ms)
    6 pass, 0 fail, 0 skipped

## 3. Run on the real images (no Mac)

Every read came from the Cirrus images `xcode-27-cirrus` (`sha256:71d9dc1d...6601`) and `xcode-27.1-cirrus` (`sha256:2e0dce09...c9d7`) through the existing layer reader. Nothing else was downloaded. Evidence is in `docs/research/evidence/inix-586/`.

| Read | Time | Downloaded | Note |
|---|---|---|---|
| `fetch.py tools`, 27.0 | 404 s | 0 (warm layer cache) | `tools-27.0.json`. The old components equal the committed baseline. |
| `fetch.py tools`, 27.1 | 2,650 s | 13.3 GB | `tools-27.1.json`. The old components equal `evidence/inix-521/27.1/tools.json`. |
| `refit.py diff`, 27.0 to 27.1, 12 components | about 48 min | 0 (warm) | `refit-27.0-27.1/*.json`. Peak RSS was about 9 GB for the reads. |

CoreUI's identity from the dyld cache is the same in both images: CoreUI `D58368A9...161B` (source version 975), CoreThemeDefinition `2BD1AAFB...7B25` (653.4), cryptex `A19FE379-...214B`. The 27.1 image ships the same macOS. All other binaries differ in bytes between 27.0 and 27.1, except the two RenderBox and IconRendering `default.metallib` files.

Gate on 27.0 (`gate-27.0.md`): exit 0, all 13 components `carried`.

Gate on 27.1 before any re-fit (`gate-27.1-before-refit.md`): exit 1. 12 components are REFUSED and `coreui` is carried. The intake ran offline with `intake.py run --steps drift` and the real 27.1 tools, and gave the same rows and exit 1.

The re-fit compares normalised functions; a rebuild alone does not count.

| Component | Functions compared | Changed | Result |
|---|---|---|---|
| momc, mapc, coremlc, app-intents, ictool, xcstringstool | 2,115; 1; 118; 4,123; 19,103; 7,898 | 0 | Accepted for 27.1 (`basis: refit`, `functions_changed: 0`). |
| actool | 13,813 | 3 | Stays refused. The changes are `ACAssetSymbolGenerator.parseQualifiedNames` (AssetCatalogFoundation) and two functions of `IBICCatalogNoticeProvider` (AssetCatalogKit: notices, not output). |
| ibtool | 26,322 | 3 | Stays refused. Two are `IBNoticeProvider` functions; the third is `IBHybridPackageConverter.collectAndPrepareFileReference` (IDEInterfaceBuilderKit). |
| llvm-lld | 547,731 | 1 | Stays refused: `ld::Linker::run(LTOFileCache*)`. |
| realitytool | 11,207 | 52 | Stays refused. 44 are in `FlockControllerObjC`, which runs the tool's worker processes. The other 8 are in the simulator tool proxy (`RTSimulatorToolProxy`, `RTSimulatorPlatformAdapter`, `SpawnedToolResult`, `RTSimulatorToolExecutionContext`). |
| signing | 43,328 | 1,144 | Stays refused. Every change is in `notarytool` (`APITaskManager`). codesign_allocate, stapler, xarsigner and xcsigningtool have no changed function. |
| swift-build | 62,820 | 661 | Stays refused. 17 changes are in IDEXCBuildSupportCore and 644 in SwiftPM.framework, which moved from build 25123 to 25124. |

Gate on 27.1 after the re-fit (`gate-27.1-after-refit.md`): exit 1. 7 components are carried (6 re-fitted, plus coreui). 6 are REFUSED, each naming the tool and its `refit.py` command.

So **the current stable pin 27.1 does not pass the gate** for actool, ibtool, llvm-lld, realitytool, signing and Swift Build. INIX-518 made 27.1 stable before this gate existed. Its Mac oracles ran on 27.0 pools (`inix-521-xcode-intake.md`: 9 of 15 runs printed Xcode 27.0). This is a finding, not a regression. CI is not affected: the gate runs only in a dispatched intake, and the PR trigger of `xcode-intake.yml` runs `pin,rebase`. The six components are not forced through with a `--reviewed` note here. Someone has to look at those functions against the writers (section 6).

## 4. How a new release goes in now

1. `gh workflow run xcode-intake.yml -f version=27.2` from main. The run does pin, fetch, drift and the gate, then rebase. Since 9.INIX-643 there is no Mac batch to skip: the `ref` input is gone.
2. If every component is `carried`, the fits hold.
3. For each `REFUSED` component, run the printed `scripts/sdk/refit.py diff --tool C --old 27.x --new 27.2 ...` on Linux.
4. If no function changed, run `gate.py accept --component C --version 27.2 --refit REPORT.json` and commit the report under `docs/research/evidence/`.
5. If functions changed, check them with `refit.py asm` against the writer, re-fit the writer, and accept with `--reviewed "..."`.

## 5. Limits

- The gate decides whether a fit can carry over. It does not decide whether a changed function matters. That judgement stays with the person who runs `--reviewed`, and it comes from disassembly alone (INIX-583 section 2.3, remaining risk).
- The writers themselves do not read `fits.json` yet. A Linux build on an ungated Xcode version is refused only at intake, not at build time. The writers still fail closed on an unknown major mode only (for example `watchcar.py`: 26 or 27).
- Xcode 26 is not gated. Its line is pinned (`xcode-disk-26`) and is not taken in by this kit.
- Reading the dyld cache needs about 9 GB RSS and the image's Preboot layers. With `--no-dyld` the coreui component is refused rather than skipped.
- realitytool has no Linux writer, only the USDZ checker (`scripts/reality/usdz.py`; INIX-583 lists it as an accepted loss). Its gate row tells you the tool moved. It does not show a fit.

## 6. What part 2 still needs

1. Done in 9.INIX-643 (part 2b), without waiting for INIX-597: the owner's goal is no Mac path at all, so none is kept as a fallback. Removed the `ref` input, the GitHub CLI step and the `oracles` and `collect` steps from `xcode-intake.yml` and `xcode-intake-beta.yml`. Delete `scripts/intake/oracles.json` and `oracles.py` (and the `actions: write` permission). The batch's signing oracles have their Linux replacements (590, 591). Its runtime oracle (`runtime-sim`) has none until INIX-597 lands; until then a new release has no runtime check at intake. `intake.py --self-test` now fails if either workflow names a Mac oracle, the `ref` input or `actions: write` again.
2. Done in 9.INIX-643 part 2a (`inix-643-refit-27-1.md`): every changed function differs only in Apple's build-root paths (and ld's build date), Apple's 27.1 actool and ibtool under dxrun equal the 27.0 Mac captures but for the car's release name, and all 13 components carry on 27.1. Was: review the 27.1 changes in actool (3 functions), ibtool (3), llvm-lld (1), realitytool (52), signing (1,144 in notarytool) and Swift Build (661). Re-fit or record why the writers are unaffected, then run `gate.py accept --reviewed` with the reports already in `evidence/inix-586/refit-27.0-27.1/`.
3. Writer-side refusal, as the row text asks: make the writers (or `inix build`) read `fits.json` and refuse an Xcode build whose component is not fitted. Today the refusal happens at intake.
4. Add TextureConverter to `COMPONENTS` and `fits.json` once INIX-584 merges (its row owns it).
5. A dispatch of `xcode-intake.yml` from main after this merges. The workflow is dispatchable only from main, so the gate has run inside the pod only through its self-tests.
6. When INIX-587 merges, check that `refit.py diff --tool coreui` works on the new `dyld:/System/...` entries. Its dyld path writes a 7 GB `os.dmg` per release, while `fetch.py` here reads it in place. One of the two should use the other's reader.

## 7. Cleanup

The layer cache (`/var/tmp/inix-586/layers`, hard links to INIX-596's cache plus the 27.1 layers), the refit work tree and the probe outputs under `/var/tmp/inix-586` were deleted after the run. No process of this row is left running.
