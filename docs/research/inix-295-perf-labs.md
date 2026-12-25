# INIX-295 and INIX-319: perf and determinism for the remaining cells

Tasks: 10.INIX-295, 10.INIX-319, 10.INIX-474 in `TASKS.md`. Dates 2026-10-25 and 26. Extends `docs/research/inix-055-perf-determinism.md`. Nothing ran on Apple hardware.
Raw reports (host runs, `.data/DynacomSolutions/iNIX/inix-295/`): `macos-319.json`, `rest.json`, `pw-host.json`, `sign-2.json`. Build trees were under `/var/tmp/inix-295` and are deleted.

## 1. What changed in `scripts/runner/perf.py`

- Every run records `load1_before`, `load1_after` (1-minute load average), `out_tree` (output-tree files and bytes) and the CPU ratio.
- `--quiet-load N` judges a cell noisy when any run saw load1 above N; `--attempts` repeats it, `--wait-quiet` waits for the load to drop first. The verdict carries `quiet_load1_threshold`, `max_load1`, `noisy` and every attempt. A noisy cell is labelled `NOISY` in the summary and in the evidence statement.
- `--skip-missing` skips (and prints) a cell whose inputs are absent. Cell `export` copies a cold result below `{work}` as another cell's input. `needs` now honours cell `vars`.
- New cells in `perf-cells.json`: `tvos-lab`, `visionos-lab`, `watchos-lab`, `ios-ext`, `spm-swiftbuild` (patched Swift Build, `scripts/runner/perf-swiftbuild.sh`, key poison: the arm64 simulator triple built into the same scratch and cache), `repro-signed-objc`, `repro-signed-swift`, `signing-suite`. `ios-lab` and `macos-lab` now use the pinned verified Metal cache (no installer, 4.INIX-384).
- k3s: `ci.yml` gains a manual `workflow_dispatch` that runs only the `perf` job on a `k3s-runners` pod (inputs from the registry, systemd-run shim). Normal events are unchanged.
- Threshold: the 10.INIX-055 note gives no number; it describes load 75 to 110 as noisy. This work uses load1 at or below 32 (a quarter of the 128 CPUs) as quiet.

## 2. Host quietness

The host never got quiet: load1 was 40 to 260 for the whole period (other iNIX workers). Every host result below is therefore labelled **NOISY**. CPU seconds, RSS and sizes are steady; wall times are not measurements. The k3s pod run (section 5) is the only attempt at quiet wall times.

## 3. 10.INIX-319: macos-lab verdict

`perf.py run --cells macos-lab --cold-twice` with no `SOURCE_DATE_EPOCH` or other override (only the tool paths):
**GOOD**: cold, warm and cold2 byte-equal over 1043 artefacts (including `dist/MacLab.dmg`, with the 10.INIX-293 excludes), poison `failed-loudly` (exit 1). NOISY: load1 74 to 103.

| Run | Wall s | CPU s | RSS MiB | cgroup MiB | Out tree | Cache | load1 before > after |
|---|---|---|---|---|---|---|---|
| cold | 383.9 | 531 | 2482 | 5622 | 827 MiB / 3064 files | 627 MiB / 1927 | 83.0 > 74.4 |
| warm | 345.4 | 505 | 2420 | 4162 | 827 MiB / 3064 | 627 MiB / 1950 | 73.4 > 83.2 |
| poison | 0.4 | 0.2 | 40 | 27 | stops at the first step | | 102.8 > 102.8 |
| cold2 | 359.0 | 505 | 2453 | 5853 | 827 MiB / 3064 | 627 MiB / 1927 | 102.8 > 86.8 |

The poison run stops after 0.4 s at the `swbuild-sign` step (exit 1): with the pinned cache the poison flips the files under the cache, and the lab fails before any output. Isolation holds, but the poison no longer reaches the Metal step as in 055. The 055 report and evidence now carry this cell (`docs/research/artifacts/inix-055-perf-report.json`, `docs/research/evidence/inix-055-evidence.json`, regenerated).

## 4. 10.INIX-295: new cells (host, serial, all NOISY)

All cells: cold, warm, poison and cold2. Wall in seconds, CPU = user + system, RSS = largest process, cache = cache dir after the run, out = output tree.

| Cell | Artefacts | cold wall / CPU | RSS MiB | Out tree | Cache | load1 range | determinism | isolation |
|---|---|---|---|---|---|---|---|---|
| ios-lab (rerun, pinned Metal cache) | 627 | 353 / 259 | 1211 | 617 MiB / 1503 files | 639 MiB | 57 to 92 | byte-equal, cold2 equal | failed-loudly |
| tvos-lab | 216 | 511 / 467 | 1740 | 1020 MiB / 1627 | 0 | 34 to 70 | byte-equal | unchanged (cache-unused) |
| visionos-lab | 78 | 403 / 365 | 1747 | 649 MiB / 903 | 0 | 39 to 52 | byte-equal | unchanged (cache-unused) |
| watchos-lab | 197 | 833 / 779 | 1830 | 1777 MiB / 2580 | 0 | 33 to 56 | byte-equal | unchanged (cache-unused) |
| ios-ext | 1205 | 481 / 451 | 1792 | 1017 MiB / 2717 | 0 | 33 to 59 | byte-equal | unchanged (cache-unused) |
| spm-swiftbuild (device triple) | 13 | 156 / 85 | 1047 | 0.3 MiB / 13 | 181 MiB | 83 to 146 | byte-equal | failed-loudly; second triple in the same cache: see below |
| repro-signed-objc | 16 | 2.4 / 1.5 | 92 | small / 29 | 0 | 82 | byte-equal | unchanged (cache-unused) |
| repro-signed-swift | 32 | 196 / 178 | 1358 | 1 MiB / 72 | 307 MiB | 69 to 143 | byte-equal | unchanged |
| signing-suite (5 labs, ad hoc and restricted) | 199 | 26 to 46 | 24 | n/a | 0 | 44 | byte-equal | unchanged (cache-unused) |

- The tvOS, visionOS, watchOS and extension labs keep no cache between runs (the byte-flip poison finds nothing to flip: `cache-unused`), so warm and poison are not faster and prove nothing. Their module caches live in the work dir and are rebuilt each run, as 055 found for the iOS and macOS labs.
- Second triple in one cache (swiftbuild backend): the arm64 iOS simulator triple built into the same `--scratch-path` after the device build. Cache grew from 181 to 352 MiB (the two triples keep separate intermediates), the run exits 0, and the device products are byte-equal to the cold run (key poison `unchanged`). The second-triple build is small (3 s) because the shared package and module caches are reused.
- Swift Build is slower to build cold than the native backend (156 s against 66 s in 055, different package and debug configuration), but the warm rebuild is 2.6 s.
- Signing: `signing-suite` needs the unsigned lab apps. The cell takes the device apps exported from the lab cells, strips the code signature of the macOS lab (Swift Build signs it, 3.INIX-224; `unsign.py`) and uses the watchOS companion app (the suite rejects the standalone watch app: it wants a primary and one alternate CodeDirectory on a watchOS device slice and the unsigned lab app has none). The suite mints a new throwaway identity with random keys on every run, so identity-signed outputs and the identity material (`*/identity/*`, `w/id*`) differ by design; they are excluded and the ad hoc and restricted outputs and `results.json` are byte-equal. The first attempt without the exclusion reported DIFFERENT and FALSE-PASS: an artefact of the random identity, not of the signer.
- Extension (`ios-ext`) is the six-extension iOS lab, signed ad hoc. repro-signed covers the two Linux-reachable passes (Objective-C, Swift); the macro and swb passes need the network namespace and are left to `scripts/repro-signed/run.sh`.

## 5. k3s pod run

`ci.yml` `perf` job, `k3s-runners`. Findings from three dispatches (runs 40175804758, 40192005040, 40196425736):
- The shim must accept `--` after `systemd-run` (fixed).
- Pod load1 was 0.9 to 28 (node load; quiet by the 32 threshold at the start).
- `asset-compile` and `tvos-lab` ran in the pod: tvos-lab cold 605 s, warm 558 s, poison 572 s, byte-equal, rss 1834 MiB, load1 27.8, quiet by the threshold (the run was within 10 % of the host's 511 s, so the host was not the bottleneck for this cell).
- `spm-swiftbuild` and `repro-signed-*` cannot run in the pod: the pod has no Darwin Swift SDK bundle at `~/.swiftpm/swift-sdks/darwin.artifactbundle` and the `rcodesign` layout differs from the host (`rcodesign-0.29.0/*/rcodesign` is missing). Follow-up: supply both through the `xcode-inputs` recipe.
- The full seven-cell pod run with `--cold-twice` is section 6.

## 6. Pod run, seven cells, cold twice (10.INIX-474)

Run 40215762009 (`k3s-runners` pod, 64 CPUs, started with load1 27.7, 3 h 18 min), all seven cells GOOD: byte-equal cold, warm and cold2. Every cell's largest load1 (before or after any of its runs) is at most 30.8, below the 32 threshold, so these wall times are **quiet** (not NOISY). Walls in seconds from the job log; CPU and per-run load1 were not in that log (the print is added now, see below).

| Cell | cold | warm | poison | cold2 | RSS MiB | max load1 | isolation |
|---|---|---|---|---|---|---|---|
| ios-lab | 352.6 | 311.0 | 301.6 (exit 1) | 331.2 | 1240 to 1281 | 27.7 | failed-loudly |
| asset-compile | 0.4 | 0.4 | 0.4 | 0.4 | 49 | 12.1 | unchanged (cache-unused) |
| module-cache | 51.4 | 0.2 | 11.2 (exit 1) | 51.4 | 1241 | 24.0 | failed-loudly; 3 key poisons: both simulator module sets exit 1, second triple in one cache exit 0 |
| tvos-lab | 570.8 | 591.6 | 557.8 | 550.1 | 1811 to 1860 | 18.2 | unchanged |
| visionos-lab | 443.3 | 448.1 | 447.7 | 504.5 | 1800 to 1849 | 30.8 | unchanged |
| watchos-lab | 976.6 | 953.2 | 949.8 | 941.8 | 1905 to 1933 | 30.8 | unchanged |
| ios-ext | 539.7 | 545.1 | 559.5 | 628.3 | 1779 to 1862 | 19.1 | unchanged |

- Against the NOISY host cold runs (section 4) the quiet pod is 0 to 17 % slower: tvos 571 s against 511, visionos 443 against 403, watchos 977 against 833, ios-ext 540 against 481, ios-lab 353 against 353. The host figures carry load noise, so only the pod figures are measurements.
- Warm runs of the labs without a cache (tvOS, visionOS, watchOS, ios-ext) are not faster (cache-unused), as on the host. `module-cache` is the one cell with a large warm effect: 51.4 s cold, 0.2 s warm.
- The `perf-report` artefact of this run could not be downloaded: `gh run download` reports no artefact and the REST listing is empty. The runner's artefact service does not register the upload (the same finding as `apple-tools-oracle.yml`). The job now also prints the report and evidence between `PERF-REPORT-BEGIN` and `PERF-REPORT-END` markers in the log (gzip, base64; the recovery command is in the step), and each per-run line carries CPU seconds and load1 before and after. The numbers above are from the existing log lines. The run is not repeated for the seven cells: it is usable, and a repeat would cost another 3 h 18 min for no new information; the new cells (below) are run once with the new print.

## 7. Pod inputs for the Swift SDK cells (10.INIX-474)

- Darwin Swift SDK bundle. The host bundle is `xtool sdk build` output built from the Xcode 26 toolchain on a private disk image. The pod now gets a bundle assembled by `scripts/ci/darwin_bundle.py` in the `xcode-inputs.sh pull` step (the existing registry-cached recipe; no new cache): the platform SDKs are links into `xcode-27-cirrus/sdks`, the Swift runtime and module folders (`usr/lib/swift`, `swift_static`, `clang`, `swift-5.0`, `swift-5.5`, `swift-6.2`, without `swift/host`; 4886 files, 1.6 GB, clang 21) come from the same Cirrus Xcode 27 image through `scripts/sdk/lazy_xcode.py extract`, and `ld64.lld`, `llvm-lib`, `dsymutil` are LLVM 23.1.3 behind the xtool `ld64.lld` trampoline. The bundle is not byte-identical to the host's (Xcode 27 instead of 26 runtime folders, LLVM 23 instead of 21 tools) and the macro-server plugin directory entries are not included; `OpenAppleMacrosServer` is placed as before.
- Proof (host, no pod): the toolchain subset extracted by the same code from the Cirrus image, the bundle assembled in an empty `HOME` by `darwin_bundle.py`, then `scripts/runner/perf-swiftbuild.sh` for `arm64-apple-ios` built `examples/swiftpm-resources` with the patched Swift Build: exit 0, "Build complete!", products `Plain`, `ResApp`, `PackageFrameworks`, `swiftpm-resources_ResApp.bundle`. `darwin_bundle.py --self-test` passes.
- `rcodesign`: the recipe lays it out at `rcodesign-0.29.0/rcodesign`; the host has `rcodesign-0.29.0/<archive dir>/rcodesign`, which `scripts/repro-signed/build.py` and `perf-swiftbuild.sh` glob. `pull` adds the archive-directory link.
- `xorriso`: the pod has none (`no xorriso` in the log), and `repro-signed` packages a `.dmg` with it. The recipe now builds xorriso 1.5.8.pl02 from the pinned GNU tarball (sha256 `b1455ecafbf0692ddafe1d71002a96f2ce2d77f4deae602678261ce033f97bc8`, no readline, acl, xattr or zlib) into `downloads/xorriso/bin`, and `xcode-inputs.sh env` puts it on `PATH`. A host build of the same flags links only libc and libiconv. Changing the recipe changes its key, so the bundle is rebuilt once (about 2.5 h).
- The `perf` job also pulls `apple-macros-plugin` (the prebuilt Linux plugin of the macro pass).

## 8. repro-signed macro and swb passes in the harness

New cells `repro-signed-macro` and `repro-signed-swb` call `scripts/repro-signed/run.sh` with the pass name (five builds-twice passes each: default, fixed, nomap, nocache, nohash) inside its loopback-only network namespace (`unshare --net --mount --map-root-user`; the pod has `unshare`). The compared artefacts are those of the `fixed` pass; the pass verdicts stay in `s/res`. `run.sh` gets `MINFREE_GB` (default still 600) because the pod disk is small, and the cells reuse one signing identity under `{work}/repro-ident`. Whether the pod allows user and network namespaces and has `ip` is decided by the run; the result is in section 9.

## 9. Pod runs with the new inputs

Run 40245731712 (the first with the rebuilt `xcode-inputs` bundle, cold and warm and poison, no cold2) and a single rerun 40252260073 of the three failed cells. Load1 is in the log per run.

| Cell | Result in the pod |
|---|---|
| repro-signed-objc | ran: GOOD, byte-equal; cold 3.0 s, warm 2.0 s, poison 2.0 s; NOISY (max load1 39.5, the first run started at 27.4 and rose) |
| repro-signed-swift | ran: GOOD, byte-equal; cold 231.4 s (cpu 224.9 s, rss 1411 MiB), warm 216.3 s, poison 225.5 s; NOISY: the cold run saw load1 39.5 to 21.1; warm 21.1 to 16.4 and poison 16.4 to 15.6 are quiet |
| spm-swiftbuild | did not run, twice. Run 1: `libswiftCore.so` not found (exit 127). Run 2, after pointing `LD_LIBRARY_PATH` at the toolchain's `lib/swift/linux`: the toolchain's libncurses/libtinfo 6.4 copies shadowed the system ones (`symbol lookup error ... _nc_safe_fopen`). Now fixed in `perf-swiftbuild.sh` (a library folder without ncurses and tinfo), not re-run |
| repro-signed-macro | the network namespace works in the pod (`unshare --net --map-root-user` and `ip link set lo up` ran; the shared-inputs step passed after the placeholder fix). The first `swift build` of the macro package then failed after 23 s (exit 5); the log only keeps the tail (the `-Xmanifest` and `--build-system native` deprecation warnings), so the cause is not known. Not re-run |
| repro-signed-swb | did not run: `build.py` looks for the patched Swift Build at `<downloads>/../toolchains/...`, but the pod keeps it under `/scratch/toolchains`. The cell now links `toolchains` beside `downloads`; not re-run |

First run, same cells: spm-swiftbuild exit 127 (libswiftCore, above); macro and swb exit 6 (the pod bundle lacked `Developer/usr/lib/swift/host/plugins` and `usr/bin/swift-plugin-server`, which `make_macro_bundle.py` shadows). `scripts/runner/perf-macro-stubs.sh` now adds them (outside `darwin_bundle.py` so the inputs cache key is unchanged).

Conclusion: the Darwin Swift SDK bundle, `rcodesign` layout and `xorriso` inputs work in the pod (the two repro-signed passes that need them ran and are byte-equal). The pod permits the loopback-only namespace. `spm-swiftbuild`, `repro-signed-macro` and `repro-signed-swb` have no pod timings.

## 9b. Reruns of the three cells (10.INIX-484)

`perf` cells with `keep_log` (spm-swiftbuild, repro-signed-macro, repro-signed-swb) now print every run's whole log between `PERF-LOG-BEGIN <cell> <run>` and `PERF-LOG-END` (gzip, base64; decode like PERF-REPORT). `scripts/repro-signed/build.py` now prints the whole failure output, not a 600-byte tail. Walls under load1 <= 32 are quiet; others NOISY.

| Run | Cell | Result |
|---|---|---|
| 40261294033 | spm-swiftbuild | GOOD in the pod, byte-equal, isolation failed-loudly. cold 7.2 s (cpu 13.0 s, rss 360 MiB, load1 29.4 to 30.0, quiet), warm 2.2 s, poison exit 1 in 1.2 s, second triple in the same cache exit 0 (2.2 s), cold2 6.6 s (load1 rose to 32.8, NOISY). The ncurses/tinfo fix works. |
| 40261294033 | repro-signed-macro, repro-signed-swb | exit 5 and 127: `libswiftCore.so` not found (the macro cause is the full log; it was not a swift-build defect). |
| 40277476999 | macro | `AppleMacrosPlugin` still lacked `libswiftCore.so`: swift-frontend does not pass `LD_LIBRARY_PATH` to the plugin, and the plugin's RUNPATH names the build host's Swift folder, then `$ORIGIN`. |
| 40277476999 | swb | the patched swift-build now ran, then `clang -r` failed: "not a COFF object" on `Greeter.LinkFileList`. `darwin_bundle.py` links `toolset/bin/llvm-lib` to LLVM's COFF `llvm-lib`; xtool's is `llvm-libtool-darwin`. |
| 40652254303 | repro-signed-macro | GOOD, byte-equal, isolation unchanged. cold 295.8 s (cpu 288.0 s, rss 692 MiB, load1 24.1 to 32.3, NOISY), warm 318.0 s (32.3 to 24.8, NOISY), poison 271.8 s (24.8 to 15.1, quiet, exit 0). Passes: macro-fixed 16 files identical; default, nomap and nocache differ (as designed: signing time, no path map, compile cache location); nohash 0 files differ (INFO). |
| 40652254303 | repro-signed-swb | built to `Demo-product`, then `error: unable to spawn process 'dsymutil'`: Swift Build runs `dsymutil` from PATH. Fixed after the run (`perf-swiftlibs.sh` appends the bundle `toolset/bin` to PATH); rerun in the next row. |
| 40661613128 (10.INIX-489) | repro-signed-swb | GOOD, byte-equal, isolation unchanged, with the `dsymutil` fix. cold 190.0 s (cpu 164.2 s, rss 401 MiB, load1 59.1 to 75.2), warm 190.8 s (75.2 to 82.4), poison 207.2 s (82.4 to 84.5, exit 0): all NOISY, the node load was 59 to 85. swb-fixed 16 files identical; default, nomap and nocache differ as designed; nohash 0 files differ (INFO). No cold2 (cold_twice off). |

Fixes: `perf-swiftlibs.sh` (runtime on `LD_LIBRARY_PATH` for swift-build, bundle `toolset/bin` on PATH), `run.sh` links the runtime beside the macro plugin (`$ORIGIN`), `perf-macro-stubs.sh` repoints `llvm-lib` to `llvm-libtool-darwin`. None needs a recipe change, so the inputs cache key is unchanged. These are input bugs; no pod limit was found.

## 10. Gaps

- `repro-signed-swb` pod walls are NOISY (load1 59 to 85); a quiet wall needs a rerun when the node load is at most 32. `repro-signed-macro` cold and warm are also NOISY (up to 32.3).
- `repro-signed-macro` cold and warm walls are NOISY (load1 up to 32.3); only the poison wall (271.8 s) is quiet. `spm-swiftbuild` cold, warm and poison are quiet, cold2 is NOISY.
- `repro-signed-objc` and `repro-signed-swift` wall times are NOISY (cold swift run at load1 39.5); only the warm and poison swift runs are under 32.
- The Darwin bundle in the pod is Xcode 27 based and not byte-identical to the host bundle, so pod and host product bytes are not compared.
- The `perf-report` artefact is not downloadable from the pod (log print added).
- The watchOS standalone app is rejected by `signing-suite` (it expects a primary and an alternate CodeDirectory on device slices; a pre-existing suite input rule, not investigated here); the companion is used instead.
- Host numbers from 10.INIX-295 stay NOISY (load 40 to 260); the quiet numbers are the pod ones in section 6 (max load1 at most 30.8).
