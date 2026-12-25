# INIX-055: performance, determinism and cache isolation

Task: 10.INIX-055 in `TASKS.md`. Date: 2026-10-18. Everything ran on x86-64 Linux (kernel 7.1.5); nothing ran on Apple hardware. Evidence: `docs/research/evidence/inix-055-evidence.json` (`evidence-v1`), raw numbers in `docs/research/artifacts/inix-055-perf-report.json`.

Verdict: **partial, with a clear result for four cells.** The measuring script works and is tested offline. The iOS lab, the macOS lab, an SPM build and the asset compile each ran cold, warm and against a poisoned cache. All four are byte-reproducible (the macOS lab only with `SOURCE_DATE_EPOCH` set, section 4; since 10.INIX-293 the lab sets it itself for the `.dmg`). A poisoned cache never produced a false pass: three cells failed loudly and the fourth keeps no cache. Other labs, per-key poisoning and a quiet host are follow-ups (section 6).

## 1. The script

`scripts/runner/perf.py` (standard library only; cell `runner-perf-selftest` runs `--self-test` offline).

- `run --spec scripts/runner/perf-cells.json --downloads DIR --work DIR --out report.json [--cells ID,ID] [--cold-twice] [--var NAME=VALUE]`, serial, one cell at a time.
- Per cell: **cold** (empty cache dir), **warm** (same cache, fresh output dir), **poison** (a copy of the warm cache with the first byte of every file flipped, plus alien entries `alien-aarch64-darwin/entry.bin` and `alien.key`), and with `--cold-twice` a second **cold2** from an empty cache. Output and cache directories use the same paths in every run, so a path embedded in an artefact cannot look like nondeterminism.
- Each run is wrapped in `systemd-run --user --scope -q -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M` (switch off with `--no-scope`; `/usr/bin/time` is not installed here).
- Recorded per run: wall time; user and system CPU and peak RSS of the largest process from `wait4` rusage (the same source as `/usr/bin/time -v`); the scope's cgroup `memory.peak` (read from inside the scope, because the scope ends with the command); cache size after the run; log hash; sha256 of every artefact (symlinks as their target).
- Verdicts: **determinism** = artefact sets of cold and warm (and cold2) byte-equal. **cache isolation** = the poison run fails (non-zero exit, `failed-loudly`) or produces the same bytes (`unchanged`); exit 0 with other bytes is `FALSE-PASS` and fails the script. A cell whose cache stays empty is marked `cache-unused`, because poisoning then proves nothing. Exit 0 all good, 1 a bad cell, 2 harness error.
- The cells and what they put in the cache dir (`{cache}`) are in `perf-cells.json`. The labs set `XDG_CACHE_HOME`, `TMPDIR` and `INIX_METAL_CACHE` to it, so the Wine prefix and the unpacked Metal tools (2.4 GB, 2200 files) are the cache. The SPM cell uses `--cache-path` and `--scratch-path` inside it. Excluded from the artefact sets: lab logs and the evidence JSON (they hold timestamps and scratch paths), the resource-dir symlink farm, module caches and Python bytecode.

The offline self-test proves: a self-checking cache is `failed-loudly`; a cell that trusts a poisoned cache is `FALSE-PASS`; random output is `DIFFERENT`; a failing cold run gets no warm run; an empty cache is flagged; `exclude` works; the helpers.

## 2. Host

128 cores, 251 GB RAM, load average 74 / 91 / 108 (1, 5, 15 min) before the lab batch, 67.7 after; 145 GB available. Another batch ran at 87 / 104 / 125. **Wall times therefore carry large noise** (cold2 was slower than cold for two cells; the warm run of the iOS lab is 24 % faster than cold only because other workers eased off). CPU time, RSS and sizes are far steadier than wall time. Runs were strictly serial. No sudo, nothing outside the scratch folder.

## 3. Measurements

Wall seconds, CPU = user + system seconds, RSS = peak of the largest process, cgroup = scope `memory.peak` (includes page cache), cache = size after the run.

| Cell | Run | Wall s | CPU s | RSS MiB | cgroup MiB | Cache MiB / files | Exit |
|---|---|---|---|---|---|---|---|
| ios-lab (613 artefacts) | cold | 417.5 | 302.1 | 1240 | 3829 | 2383 / 2233 | 0 |
| | warm | 319.6 | 286.8 | 1206 | 1672 | 2383 / 2248 | 0 |
| | poison | 345.9 | 282.6 | 1187 | 1799 | 2383 / 2265 | 1 |
| | cold2 | 504.9 | 323.8 | 1237 | 2916 | 2383 / 2233 | 0 |
| macos-lab (396) | cold | 544.4 | 378.3 | 1727 | 3984 | 2371 / 2181 | 0 |
| | warm | 453.1 | 357.7 | 1689 | 2474 | 2371 / 2199 | 0 |
| | poison | 539.0 | 360.2 | 1700 | 2404 | 2371 / 2218 | 1 |
| | cold2 | 564.7 | 394.3 | 1730 | 5475 | 2371 / 2181 | 0 |
| spm-build (13) | cold | 65.7 | 57.0 | 1231 | 1330 | 61 / 134 | 0 |
| | warm | 3.4 | 1.0 | 103 | 87 | 61 / 142 | 0 |
| | poison | 4.2 | 0.6 | 95 | 44 | 61 / 148 | 1 |
| | cold2 | 79.5 | 55.9 | 1192 | 1301 | 61 / 134 | 0 |
| asset-compile (25) | cold | 1.2 | 0.3 | 57 | 33 | 0 / 0 | 0 |
| | warm | 1.2 | 0.3 | 57 | 29 | 0 / 0 | 0 |
| | poison | 1.0 | 0.3 | 57 | 29 | 0 / 2 | 0 |
| | cold2 | 1.8 | 0.3 | 57 | 28 | 0 / 0 | 0 |

Cells: `ios-lab` = `scripts/ios-lab/run.py` (device, simulator arm64 and x86_64, resources, Metal through Wine, assertions, 12 negatives); `macos-lab` = `scripts/macos-lab/run.py` (app with XPC service, login item, tool and plug-in, ad hoc signing, `.pkg` and `.dmg`, assertions); `spm-build` = `swift build --swift-sdk arm64-apple-ios --build-system native -c release --product ShareCore` of `examples/shared-core` (the sample with a remote dependency needs the network and was not used); `asset-compile` = the `actool` stand-in on the iOS lab catalogue for iphoneos and iphonesimulator.

Reading the table:

- **Warm helps little.** Both labs wipe their work dir on start and keep no incremental state, so the only warm gain is the Metal route's Wine prefix and unpacked tools, which the cold run also builds in about a minute. The measured 1.2 to 1.3 times is mostly host noise. The SPM native build gains 19 times (65.7 s to 3.4 s) because it reuses the build directory and the repository cache; that is the one real incremental cache.
- **Memory is small.** Largest single process 1.2 GiB (iOS lab), 1.7 GiB (macOS lab), 1.2 GiB (SPM compile), 57 MiB (assets). The scope peak is 2 to 5.5 GiB including page cache and child processes, well under `MemoryHigh=8G`.
- **CPU:** about 5 CPU-minutes for the iOS lab, 6.3 for the macOS lab, 1 for the SPM compile, 0.3 s for assets.
- **Storage:** 2.4 GB of cache per lab (Wine prefix and Metal tools, identical content in both). The labs' work dirs were not sized; INIX-029 states 1.3 GB.

## 4. Determinism

| Cell | cold vs warm | cold vs cold2 |
|---|---|---|
| ios-lab | byte-equal (613 files) | byte-equal |
| macos-lab with `SOURCE_DATE_EPOCH=1735689600` | byte-equal (396) | byte-equal |
| macos-lab without it | **`dist/MacLab.dmg` differs** (395 of 396 equal) | **differs** |
| spm-build | byte-equal (13) | byte-equal |
| asset-compile | byte-equal (25) | byte-equal |

- Findings that the measuring itself exposed: Python bytecode (`__pycache__/*.pyc`) written into the stand-in launcher dirs differs between runs and is excluded (it is not an output); the first lab run also showed the same two `.pyc` files per SDK family.
- The `.dmg` carries real times from xorriso unless `SOURCE_DATE_EPOCH` is set, as 2.INIX-112 found for the signed pipeline. `scripts/macos-lab/run.py` did not set it when this was measured. Since 10.INIX-293 it pins `SOURCE_DATE_EPOCH=1735689600` for the dist step unless the caller sets one, and the perf cell no longer sets it. The report for the run without it is `docs/research/artifacts/inix-055-perf-report-no-source-date-epoch.json`.
- This extends 2.INIX-012 (offline rebuild) and 2.INIX-112/113 (signed outputs, host tools): those proved the signed `.app`, `.ipa`, `.zip` and `.dmg` across directories and times; this adds the labs' full artefact trees across cold and warm caches.

## 5. Cache isolation

| Cell | Poison run | Verdict |
|---|---|---|
| ios-lab | exit 1; both `metal-*` steps fail, so the lab stops (`NOT ALL OK`) | failed loudly |
| macos-lab | exit 1; `metal-macos` fails, then assembly and signing steps | failed loudly |
| spm-build | exit 1, `error: missing required module 'SwiftShims'` | failed loudly |
| asset-compile | exit 0, same bytes | unchanged, but `cache-unused`: no state outside the output dir |

No poisoned or alien cache changed an artefact while the exit code stayed 0. The stand-in Metal route verifies the installer hash and an `ok.json` marker, so a corrupted cache stops it. Limits, honestly:

- The poison flips every file at once. It proves that corruption is detected, not that each cache entry is keyed by host, target, SDK, compiler and sources. A key-specific test (right bytes, wrong key: another SDK's module cache, an arm64 object for an x86_64 build) is row 294.
- The labs' module caches live in the work dir and are rebuilt, not shared; cross-platform entries cannot be reused there by construction. SwiftPM keys its scratch path by triple (`arm64-apple-ios`), which this run did not stress with a second triple in one cache.
- Page cache and memory.peak: the scope peak counts file cache, so it overstates real memory.

## 6. Gaps

| Gap | Row |
|---|---|
| macOS lab did not pin `SOURCE_DATE_EPOCH`, so its `.dmg` was not reproducible by default | 293 (fixed) |
| Key-specific cache poisoning and a cache-key audit (host, target, SDK, compiler, sources) for the Metal cache and SwiftPM | 294 |
| tvOS, watchOS, visionOS, extension, signing and repro-signed cells, the SwiftPM `swiftbuild` backend, and a quiet-host rerun for trustworthy wall times | 295 |
| CI integration of the report and thresholds | 10.INIX-056 |

## 7. Reproduce

```sh
python3 -I scripts/runner/perf.py --self-test
# the script adds the systemd-run scope itself
python3 -I scripts/runner/perf.py run --downloads DL --work WORK --out report.json --cold-twice \
  --var viraptor=VIRAPTOR_ACTOOL --var wine=WINE --var installer=METAL_INSTALLER_EXE [--cells ios-lab,spm-build]
python3 -I scripts/runner/perf.py evidence report.json --out evidence.json
go test ./schemas/
```
The lab cells need the Xcode 27.0 SDKs, Swift 6.4.1, LLVM 23.1.3, rcodesign, 7-Zip, Wine and the owner's Metal installer (4.INIX-107). About 45 minutes per lab with `--cold-twice`.
