# iNIX Benchmarks (ComputeSDK Structure)

iNIX publishes reproducible performance, storage I/O, compute, and reliability benchmarks aligned with the [ComputeSDK benchmark methodology](https://www.computesdk.com/methodology) and the open-source [`computesdk/benchmarks`](https://github.com/computesdk/benchmarks/tree/master) repository (branch `master`).

Raw benchmark snapshots live beside this document in [`docs/benchmarks/inix-computesdk-latest.json`](benchmarks/inix-computesdk-latest.json) and conform to the unified `dynacom.benchmark.v1` JSON schema.

## Methodology

iNIX adopts the four ComputeSDK benchmark principles:

1. **One workload per target**: every Linux iNIX compiler runs the same Apple parity fixture as the verified Apple M3 Max Xcode 27.3 baseline ([`m3max-xcode27.3-baseline.json`](../apps/inix-parity-runner/Resources/fixtures/m3max-xcode27.3-baseline.json)).
2. **Multi-sample cold and warm separation**: each measured suite runs `N=15` cold invocations and `N=15` warm invocations (after 3 unmeasured warmups for the warm series).
   - **Cold Go, CLI, storage, and CPU runs**: freshly built binaries, fixtures, and payload files are flushed with `fsync` before eviction, and best-effort unprivileged `posix_fadvise(POSIX_FADV_DONTNEED)` page-cache advice is issued before every cold iteration. For `inix-fs-sequential-io`, `POSIX_FADV_DONTNEED` is issued twice per cold iteration: once before the full sequential read and again immediately before the 4x 64 KiB cold range reads (because the full read refills the page cache), with Linux `mincore(2)` page-residency verification recorded alongside kernel advice acceptance (`advice_accepted`, `advised_files_total`, `failed_files_total`, `mincore_resident_pages`). Note that `advice_accepted: true` means the kernel accepted the `POSIX_FADV_DONTNEED` advice call; actual page eviction on local storage is additionally checked via `mincore(2)` where available. Storage suites detect the mount filesystem type from `/proc/mounts` (recording `filesystem_type`, e.g. `xfs`) and mark cold runs unsupported/skipped if run on a memory-backed filesystem (`tmpfs`/`ramfs`).
   - **Cold command spawn (`inix-compute-cmd-spawn`)**: `POSIX_FADV_DONTNEED` is advised on the fsynced `inix` binary before every individual cold spawn outside the timed window. Shared kernel and dynamic loader pages remain resident.
   - **Cold Python compilers (`actool`, `momc`)**: best-effort `posix_fadvise(POSIX_FADV_DONTNEED)` is issued on the entry script, imported helper modules under `scripts/assets/` or `scripts/appletools/`, and fsynced fixtures. Each cold iteration also runs `python3 -B -X pycache_prefix=<empty-dir> -I` so Python compiles `.py` sources from scratch instead of loading pre-existing `__pycache__/*.pyc` bytecode. The Python interpreter binary and standard library are intentionally not evicted.
   - **Warm storage writes**: warm iterations in `inix-fs-sequential-io` and `inix-fs-small-files` deliberately omit `fsync` (`warm_write_fsync: false`) to measure buffered page-cache throughput, while cold iterations call `fsync` (`warm_write_fsync: true`).
3. **Outcome-weighted composite scoring with parity and integrity verification**: latency is never scored in isolation.
   - **Compilers (`inix-compiler-*` and `inix-compute-concurrent-burst`)**: every iteration verifies parity against the Xcode 27.3 oracle: **5/6 byte-for-byte SHA-256** (`actool`, `coremlc`, `ibtool`, `metal`, `momc`); **`scntool` canonical-content SHA-256 match on the empty-scene fixture (`INIXSCN1`), not raw `.scn` bytes**.
   - **Storage & CPU payload suites (`inix-fs-sequential-io`, `inix-fs-small-files`, `inix-compute-cpu-throughput`)**: every iteration verifies deterministic SHA-256 digests (`inix-fs-sequential-io` verifies the full 16 MiB payload and all 4x 64 KiB range reads outside the raw read timer; `inix-fs-small-files` hashes all 200 files outside the timed I/O phases and records the actual computed combined SHA-256 digest; `inix-compute-cpu-throughput` verifies single-core SHA-256, zlib level-6 output, and all parallel worker digests).
   - **CLI & command-spawn suites (`inix-cli-version`, `inix-cli-tool-help`, `inix-compute-cmd-spawn`)**: verified by exit code 0 and expected stdout output tokens (not SHA-256).
   - Any non-zero exit, timeout, I/O error, output mismatch, or SHA-256 mismatch marks the iteration failed, excludes its duration from latency percentiles, and reduces the composite score proportionally.
4. **Raw JSON committed without cherry-picking**: every iteration duration, phase breakdown, SHA-256 digest, provenance flag (`inix_bin_external`, `git_dirty`), and tail outlier stays in the published JSON snapshot.

### Metric Directions

| Metric | Unit | Direction |
| :--- | :--- | :--- |
| Composite Score | `0-100` | Higher is better |
| Latency (`p50`, `p95`, `p99`, `min`, `max`, `mean`) | `ms` | Lower is better |
| Throughput | `MiB/s` (binary `1024^2 B/s`; decimal `MB/s` also recorded in JSON) or `ops/s` | Higher is better |
| Success Rate | `%` (`0.0-1.0` in JSON) | Higher is better |
| Speedup vs Apple M3 Max | `x` (`mac_ms / linux_p50_ms`) | Higher is better (`>= 1.00x` required by [PARITY-INVARIANT.md](PARITY-INVARIANT.md)) |

### Composite Score Formula and Percentile Method Disclosures

Each suite uses ComputeSDK's absolute latency-ceiling formula so scores do not shift when providers are added or removed:

```text
score(v)        = max(0.0, 100.0 * (1.0 - v / ceiling_ms))
timing_score    = 0.60 * score(median_ms) + 0.25 * score(p95_ms) + 0.15 * score(p99_ms)
composite_score = round(timing_score * success_rate * 100.0) / 100.0
```

- **Weights**: `60%` median (`p50`), `25%` `p95`, `15%` `p99`.
- **Ceilings**:
  - Local iNIX suites: `1000 ms` for `compilers`, `storage-cache`, `inix-compute-concurrent-burst`, `inix-compute-cpu-throughput`, and `inix-compiler-reliability`; `500 ms` for `inix-cli-version`, `inix-cli-tool-help`, and `inix-compute-cmd-spawn`.
  - `inix-suite-reliability` rollup: `methodology.ceiling_ms` is `null` (`methodology.ceiling_mode: "mixed"`), and every individual row records its own `ceiling_ms` (`500.0` for `cli-version`, `cli-tool-help`, and `compute-cmd-spawn`; `1000.0` for all other suites) so every row's score recomputes cleanly from its declared `ceiling_ms`.
  - Runwarden controlled execution suites: `5000 ms` for `runner-cpu-compute`; `15000 ms` for `runner-filesystem-io` and `runner-build-warm-cold` (cold and warm).
  - Upstream ComputeSDK Sandbox TTI uses a `10000 ms` ceiling.
- **Percentile method differences (explicit disclosure)**:
  - **Local iNIX suites**: untrimmed nearest-rank percentiles (`ceil((p / 100) * N) - 1` clamped to `[0, N - 1]`; midpoint for median). Keeping all successful samples untrimmed preserves true tail outliers. At `N=15`, `p95` and `p99` both equal `max`. Pass `--samples 20` or `--samples 100` to separate `p95` from `p99`.
  - **Runwarden controlled execution suites**: untrimmed linear-interpolated percentiles (`(p / 100) * (n - 1)`, R type 7 / `PERCENTILE.INC`).
  - **Upstream ComputeSDK shared helper**: nearest-rank percentiles with 5% end-trimming on each end.
- **Throughput units & read timing**: local storage and CPU suites report binary `MiB/s` (`1024^2` bytes/s) alongside decimal `MB/s` (`10^6` bytes/s) in JSON. In `inix-fs-sequential-io`, raw read I/O (`read_ms`) is timed separately from SHA-256 verification (`verify_ms`), so read throughput reflects storage I/O rather than hash CPU.

### Multi-Provider Disclosures

- **iNIX on Linux (`x86_64`)**: live `N=15` cold + `N=15` warm runs captured on Linux 7.2.15 (`x86_64`, AMD Ryzen Threadripper PRO 5995WX 64-Cores, 128 logical CPUs, 251.5 GiB RAM, detected storage filesystem `xfs`, Go 1.27.5, Python 3.14.10) at commit `f2b13f0ab213` (`git_dirty=false`, `inix_bin_external=false`, captured `2027-01-02T12:40:43Z`).
- **GitHub-Hosted `ubuntu-latest` (iNIX Public CI)**: verified 5-run warm median from live [Public CI run 53188468551](https://github.com/DynacomSolutions/iNIX/actions/runs/53188468551/job/164708075227) (`2027-01-01T19:34:13Z`, commit `3766dc293f1a`). Only the 5-run warm median was printed by the CI gate, so `p95`, `p99`, `min`, `max`, and `mean` are `null` in JSON (rendered as `n/a`) and its score is labelled `(median-only)`.
- **Apple M3 Max (Xcode 27.3 `27C47`)**: checked-in 3-run warm median including `xcrun` invocation overhead ([`m3max-xcode27.3-baseline.json`](../apps/inix-parity-runner/Resources/fixtures/m3max-xcode27.3-baseline.json)). Capture date is not recorded in the baseline fixture (`captured_at: null`). Only the median was recorded (`p95`, `p99`, `min`, `max`, and `mean` are `null` in JSON, rendered as `n/a`, and score is `(median-only)`). Mac `actool` also writes a partial `Info.plist` whereas Linux `actool` does not.
- **Runwarden Controlled Execution (4 vCPU / 4.0 GiB Runner Pod)**: controlled 4 vCPU / 4.0 GiB Linux k3s runner execution benchmark (`2027-01-02T10:45:42Z`, `dynacom.benchmark.v1`), using Runwarden's `5000 ms` (`runner-cpu-compute`) and `15000 ms` (`runner-filesystem-io`, `runner-build-warm-cold`) ceilings and untrimmed R type 7 linear-interpolated percentiles.
- **ComputeSDK Public Provider Baselines**: published reference figures copied verbatim from [ComputeSDK `llms-full.txt`](https://www.computesdk.com/llms-full.txt) (generated `2027-01-02T09:13:05Z`, runs dated `2027-01-01` and `2027-01-02`) and [`computesdk/benchmarks`](https://github.com/computesdk/benchmarks/tree/master). These third-party numbers were measured by ComputeSDK on cloud sandbox and cloud object-storage workloads, not on our local host, and serve strictly as external context.

## Verified Results Snapshot (15 Suites, 390 / 390 Local Runs Passed)

Full raw data: [`docs/benchmarks/inix-computesdk-latest.json`](benchmarks/inix-computesdk-latest.json).

### 1. Apple Resource Compilers (`category: "compilers"`, ceiling `1000 ms`, multi-provider)

| Compiler | Provider | Warmth | N | Pass | p50 (ms) | p95 (ms) | p99 (ms) | Min (ms) | Max (ms) | Score (0-100) | vs M3 Max |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `actool` | `inix-linux-python` | warm | 15 | 100.0% | 82.637 | 89.888 | 89.888 | 79.057 | 89.888 | 91.45 | 3.56x |
| `actool` | `inix-linux-python` | cold | 15 | 100.0% | 248.998 | 278.748 | 278.748 | 229.876 | 278.748 | 73.91 | 1.18x |
| `actool` | `github-ubuntu-latest-ci` | warm | 5 | 100.0% | 38.095 | n/a | n/a | n/a | n/a | 96.19 (median-only) | 7.72x |
| `actool` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 293.955 | n/a | n/a | n/a | n/a | 70.60 (median-only) | 1.00x |
| `coremlc` | `inix-linux-go` | warm | 15 | 100.0% | 4.766 | 5.492 | 5.492 | 3.963 | 5.492 | 99.49 | 8.72x |
| `coremlc` | `inix-linux-go` | cold | 15 | 100.0% | 6.532 | 12.667 | 12.667 | 5.484 | 12.667 | 99.10 | 6.36x |
| `coremlc` | `github-ubuntu-latest-ci` | warm | 5 | 100.0% | 2.281 | n/a | n/a | n/a | n/a | 99.77 (median-only) | 18.23x |
| `coremlc` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 41.576 | n/a | n/a | n/a | n/a | 95.84 (median-only) | 1.00x |
| `ibtool` | `inix-linux-go` | warm | 15 | 100.0% | 4.119 | 4.790 | 4.790 | 3.871 | 4.790 | 99.56 | 4.61x |
| `ibtool` | `inix-linux-go` | cold | 15 | 100.0% | 6.066 | 6.798 | 6.798 | 4.894 | 6.798 | 99.36 | 3.13x |
| `ibtool` | `github-ubuntu-latest-ci` | warm | 5 | 100.0% | 2.309 | n/a | n/a | n/a | n/a | 99.77 (median-only) | 8.22x |
| `ibtool` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 18.983 | n/a | n/a | n/a | n/a | 98.10 (median-only) | 1.00x |
| `metal` | `inix-linux-go` | warm | 15 | 100.0% | 6.002 | 7.167 | 7.167 | 5.502 | 7.167 | 99.35 | 7.55x |
| `metal` | `inix-linux-go` | cold | 15 | 100.0% | 8.000 | 13.320 | 13.320 | 6.796 | 13.320 | 98.99 | 5.66x |
| `metal` | `github-ubuntu-latest-ci` | warm | 5 | 100.0% | 3.277 | n/a | n/a | n/a | n/a | 99.67 (median-only) | 13.82x |
| `metal` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 45.301 | n/a | n/a | n/a | n/a | 95.47 (median-only) | 1.00x |
| `momc` | `inix-linux-python` | warm | 15 | 100.0% | 82.864 | 96.301 | 96.301 | 78.757 | 96.301 | 91.18 | 4.76x |
| `momc` | `inix-linux-python` | cold | 15 | 100.0% | 181.444 | 192.692 | 192.692 | 172.604 | 192.692 | 81.41 | 2.17x |
| `momc` | `github-ubuntu-latest-ci` | warm | 5 | 100.0% | 40.824 | n/a | n/a | n/a | n/a | 95.92 (median-only) | 9.66x |
| `momc` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 394.334 | n/a | n/a | n/a | n/a | 60.57 (median-only) | 1.00x |
| `scntool` | `inix-linux-go` | warm | 15 | 100.0% | 5.546 | 6.064 | 6.064 | 4.992 | 6.064 | 99.42 | 6.11x |
| `scntool` | `inix-linux-go` | cold | 15 | 100.0% | 6.100 | 11.626 | 11.626 | 5.270 | 11.626 | 99.17 | 5.55x |
| `scntool` | `github-ubuntu-latest-ci` | warm | 5 | 100.0% | 2.236 | n/a | n/a | n/a | n/a | 99.78 (median-only) | 15.14x |
| `scntool` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 33.859 | n/a | n/a | n/a | n/a | 96.61 (median-only) | 1.00x |

### 2. CLI Startup & Compute / Command Execution (`category: "ci-workloads"`)

| Suite | Provider | Warmth | Ceiling (ms) | N | Pass | p50 (ms) | p95 (ms) | Min (ms) | Max (ms) | Score (0-100) | Throughput / Notes |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| `inix-cli-version` | `inix-linux-go` | warm | 500 | 15 | 100.0% | 4.426 | 5.385 | 3.353 | 5.385 | 99.04 | `inix version --json` (exit code + output check) |
| `inix-cli-version` | `inix-linux-go` | cold | 500 | 15 | 100.0% | 6.118 | 8.027 | 5.656 | 8.027 | 98.62 | `POSIX_FADV_DONTNEED` advised before each run |
| `inix-cli-tool-help` | `inix-linux-go` | warm | 500 | 15 | 100.0% | 5.374 | 7.779 | 4.256 | 7.779 | 98.73 | `inix tool --help` (exit code + output check) |
| `inix-cli-tool-help` | `inix-linux-go` | cold | 500 | 15 | 100.0% | 5.881 | 7.218 | 5.237 | 7.218 | 98.72 | `POSIX_FADV_DONTNEED` advised before each run |
| `inix-compute-cmd-spawn` | `inix-linux-go` | warm | 500 | 15 | 100.0% | 40.429 | 44.787 | 36.708 | 44.787 | 91.57 | 247.35 cmds/s (10 spawns/iter, exit code + JSON check) |
| `inix-compute-cmd-spawn` | `inix-linux-go` | cold | 500 | 15 | 100.0% | 55.400 | 75.461 | 49.212 | 75.461 | 87.32 | 180.51 cmds/s (`POSIX_FADV_DONTNEED` before every spawn) |
| `inix-compute-concurrent-burst` | `inix-linux-mixed` | warm | 1000 | 15 | 100.0% | 85.007 | 88.006 | 82.827 | 88.006 | 91.38 | All 6 compilers in parallel + 6/6 SHA-256 parity |
| `inix-compute-concurrent-burst` | `inix-linux-mixed` | cold | 1000 | 15 | 100.0% | 236.877 | 254.763 | 230.699 | 254.763 | 75.60 | Cold 6-compiler parallel burst + 6/6 SHA-256 parity |
| `inix-compute-cpu-throughput` | `inix-linux-cpu` | warm | 1000 | 15 | 100.0% | 48.658 | 49.638 | 47.902 | 49.638 | 95.10 | 1,758.63 MiB/s 1T SHA-256, 194.23 MiB/s zlib, 13,358.38 MiB/s 8T SHA-256 |
| `inix-compute-cpu-throughput` | `inix-linux-cpu` | cold | 1000 | 15 | 100.0% | 57.729 | 59.578 | 56.528 | 59.578 | 94.15 | Cold disk reload + 1,743.77 MiB/s 1T SHA-256, 192.48 MiB/s zlib, 12,976.48 MiB/s 8T |

### 3. Filesystem & Storage I/O (`category: "storage-cache"`, ceiling `1000 ms`, detected `xfs`)

Notes: warm writes do **not** call `fsync` (`warm_write_fsync: false`); cold writes call `fsync`. In `inix-fs-sequential-io`, raw read I/O (`read_ms`) is timed separately from SHA-256 verification (`verify_ms`), and `POSIX_FADV_DONTNEED` is issued before both the full read and the 4x 64 KiB cold range reads (0 / 122,880 pages resident via `mincore(2)`). In this snapshot, warm `inix-fs-sequential-io` median (`50.192 ms`) was higher than cold (`33.923 ms`) because the first 10 warm samples took ~50 ms while the final 5 took ~12 ms due to concurrent host background I/O noise. In `inix-fs-small-files`, all 200 files are hashed outside the timed I/O phases and the actual computed combined SHA-256 digest is recorded.

| Suite | Provider | Warmth | N | Pass | p50 (ms) | p95 (ms) | Min (ms) | Max (ms) | Score (0-100) | Throughput / Notes |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| `inix-fs-sequential-io` | `inix-linux-fs` | warm | 15 | 100.0% | 50.192 | 58.235 | 11.689 | 58.235 | 94.66 | 16 MiB buffered write (no `fsync`) / read (raw read 1,552.80 MiB/s, write 408.14 MiB/s; SHA-256 timed separately) |
| `inix-fs-sequential-io` | `inix-linux-fs` | cold | 15 | 100.0% | 33.923 | 60.763 | 29.283 | 60.763 | 95.53 | `fsync` + double `POSIX_FADV_DONTNEED` (0 resident pages via `mincore`; write 808.86 MiB/s, raw read 1,262.03 MiB/s) |
| `inix-fs-small-files` | `inix-linux-fs` | warm | 15 | 100.0% | 20.031 | 21.447 | 18.776 | 21.447 | 97.94 | 200x4 KiB sequential create (no `fsync`) / stat / read / unlink (39,938.10 ops/s, all 200 files SHA-256 verified) |
| `inix-fs-small-files` | `inix-linux-fs` | cold | 15 | 100.0% | 176.489 | 284.148 | 135.317 | 284.148 | 78.04 | Per-file `fsync` + `POSIX_FADV_DONTNEED` (4,532.86 ops/s, all 200 files SHA-256 verified) |

### 4. Reliability & Consistency Rollups (`category: "reliability"`)

- **`inix-compiler-reliability`** (ceiling `1000 ms`): `180 / 180` (`100.0%`) verified runs across all 6 Apple resource compilers (15 cold + 15 warm each; 5/6 byte-for-byte + `scntool` canonical-content `INIXSCN1`).
- **`inix-suite-reliability`** (ceiling `mixed`, with per-row `ceiling_ms` of `500 ms` for CLI/spawn rows and `1000 ms` for all other rows): `390 / 390` (`100.0%`) verified runs across all 13 local measured suites (6 compilers, 2 CLI startup, 2 storage I/O, 3 compute/burst).

### 5. Runwarden Controlled Execution Baselines (4 vCPU / 4.0 GiB Runner Pod)

Measured inside a cgroup-verified 4 vCPU / 4.0 GiB Linux k3s runner pod (`2027-01-02T10:45:42Z`, `dynacom.benchmark.v1`, `60/25/15` weights). Runwarden computes untrimmed linear-interpolated percentiles (`(p/100)*(n-1)`, R type 7 / `PERCENTILE.INC`), whereas ComputeSDK's shared helper uses nearest-rank with 5% end-trimming and local iNIX suites use untrimmed nearest-rank.

| Suite | Ceiling (ms) | N | Pass | p50 (ms) | p95 (ms) | p99 (ms) | Min (ms) | Max (ms) | Score (0-100) | Notes |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| `runner-cpu-compute` | 5,000 | 10 | 100.0% | 170.863 | 263.1683 | 315.8097 | 167.208 | 328.970 | 95.69 | 561.85 MB/s multi-worker SHA-256 + zlib |
| `runner-filesystem-io` | 15,000 | 10 | 100.0% | 989.579 | 1,055.4337 | 1,069.9395 | 883.271 | 1,073.566 | 93.21 | 129.35 MB/s (64 MiB write/fsync/evict/read + 500 small files) |
| `runner-build-warm-cold` (cold) | 15,000 | 5 | 100.0% | 318.553 | 334.6410 | 336.1578 | 316.432 | 336.537 | 97.83 | Cold build, archive/extract, and unittest |
| `runner-build-warm-cold` (warm) | 15,000 | 5 | 100.0% | 12.662 | 12.8828 | 12.9102 | 12.183 | 12.917 | 99.91 | 25.16x speedup vs cold |

### 6. ComputeSDK Public Provider Baselines (External Published Reference)

Copied verbatim from [ComputeSDK `llms-full.txt`](https://www.computesdk.com/llms-full.txt) (generated `2027-01-02T09:13:05Z`). These are published third-party cloud sandbox and storage numbers measured by ComputeSDK on remote infrastructure, not on our local host.

| ComputeSDK Leaderboard | Last Run | Ranked | #1 Leader | #2 Provider | #3 Provider | Metric |
| :--- | :--- | ---: | :--- | :--- | :--- | :--- |
| Burst TTI (`sandbox-tti`) | 2027-01-01 | 54 | Kedge (20 ms) | Isorun (105 ms) | Promigence (189 ms) | Median TTI (ms, lower is better) |
| DAX (`sandbox-dax`) | 2027-01-01 | 49 | Kedge (24.22 s) | Mosaic (29.48 s) | Promigence (31.09 s) | Median workload (s, lower is better) |
| Sandbox CPU (`sandbox-cpu`) | 2027-01-02 | 61 | LithosAI (66.28) | Miosa (61.77) | Platinum (61.28) | Weekly score (0-100, higher is better) |
| Sandbox CPU Burst (`sandbox-cpu-burst`) | 2027-01-02 | 61 | Kedge (89.79) | Miosa (77.54) | Freestyle (76.99) | Weekly score (0-100, higher is better) |
| Sandbox FS I/O (`sandbox-fs-io`) | 2027-01-02 | 61 | Kedge (92.54) | Amber (82.62) | LithosAI (80.39) | Weekly score (0-100, higher is better) |
| Sandbox Rootfs (`sandbox-rootfs`) | 2027-01-02 | 61 | Kedge (90.43) | Amber (84.88) | Isorun (84.83) | Weekly score (0-100, higher is better) |
| Storage Upload 10 MB (`storage-lifecycle`) | 2027-01-01 | 9 | Azure Blob (134 ms) | Archil (287 ms) | Vercel Blob (356 ms) | Median upload (ms, lower is better) |
| Storage Download 10 MB (`storage-lifecycle`) | 2027-01-01 | 9 | AWS S3 (127 ms) | Azure Blob (152 ms) | Tensorlake (163 ms) | Median download (ms, lower is better) |

## ComputeSDK Upstream Benchmark Classification (100% Classified: 46 / 46 Tests)

Every benchmark file under `benchmarks/**/*.bench.ts` in [`github.com/computesdk/benchmarks`](https://github.com/computesdk/benchmarks/tree/master) (branch `master`, audited `2027-01-02`) is classified honestly below into four distinct categories (all counts and percentages are computed dynamically from the inventory):

- **2 / 46 (`4.35%`) `measured_equivalent`**: directly measures the equivalent workload
- **12 / 46 (`26.09%`) `measured_partial_analogue`**: measures a related iNIX/CI analogue with documented scope differences (**14 / 46 = `30.43%` measured in total**, alongside iNIX's 6 native Apple resource compilers)
- **16 / 46 (`34.78%`) `runwarden_scope_not_measured`**: belongs to the runner/orchestration layer (CRIU, snapshot/restore, pause/resume, volume fork, fleet burst TTI, soak, etc.) and is **not currently measured** by any existing harness
- **16 / 46 (`34.78%`) `non_applicable`**: cloud-sandbox browser, web-scraping, and third-party LLM gateway tests out of scope

| # | Upstream File (`computesdk/benchmarks` `master`) | Category | Classification | Mapped Suite(s) | Rationale |
| ---: | :--- | :--- | :--- | :--- | :--- |
| 1 | `benchmarks/sandbox/dax.bench.ts` | Sandboxes (Public) | `measured_partial_analogue` | All 6 compilers + `inix-compute-concurrent-burst` + `runner-build-warm-cold` | Partial analogue: Apple resource builds and Runwarden cold/warm builds instead of remote JS/Bun clone+install+typecheck |
| 2 | `benchmarks/sandbox/tti.bench.ts` | Sandboxes (Public) | `runwarden_scope_not_measured` | None | Runner/orchestration scope, not currently measured: 100-sandbox concurrent burst provisioning to first command |
| 3 | `benchmarks/stealth/sandbox/cpu.bench.ts` | Sandboxes (Stealth) | `measured_equivalent` | `inix-compute-cpu-throughput`, `runner-cpu-compute` | Directly measures single-core and multi-core SHA-256 + zlib compression |
| 4 | `benchmarks/stealth/sandbox/sandbox-cpu-burst.bench.ts` | Sandboxes (Stealth) | `measured_partial_analogue` | `inix-compute-concurrent-burst`, `inix-compute-cpu-throughput`, `runner-cpu-compute` | Partial analogue: local parallel 6-compiler burst + 8T SHA-256 and 4 vCPU cgroup compute vs cloud sandbox throttling |
| 5 | `benchmarks/stealth/sandbox/sandbox-fs-io.bench.ts` | Sandboxes (Stealth) | `measured_partial_analogue` | `inix-fs-sequential-io`, `inix-fs-small-files`, `runner-filesystem-io` | Partial analogue: upstream runs a SQLite suite (inserts, queries, transactions, concurrent reads); iNIX measures sequential I/O, fsync, cold eviction, and small-file churn without SQLite |
| 6 | `benchmarks/stealth/sandbox/rootfs.bench.ts` | Sandboxes (Stealth) | `measured_equivalent` | `inix-fs-sequential-io`, `inix-fs-small-files`, `runner-filesystem-io` | Directly exercises workspace filesystem sequential throughput and small-file operations |
| 7 | `benchmarks/stealth/sandbox/sandbox-fs-api.bench.ts` | Sandboxes (Stealth) | `measured_partial_analogue` | `inix-fs-small-files` | Partial analogue: local POSIX create/stat/read/unlink latency vs remote sandbox RPC filesystem API |
| 8 | `benchmarks/stealth/sandbox/sandbox-reliability.bench.ts` | Sandboxes (Stealth) | `measured_partial_analogue` | `inix-compiler-reliability`, `inix-suite-reliability` | Partial analogue: upstream runs per-minute remote sandbox create/probe/destroy checks; iNIX rolls up pass rate, determinism, and SHA-256 parity/integrity across one local multi-sample run of all 13 suites |
| 9 | `benchmarks/stealth/sandbox/sandbox-ci-capabilities.bench.ts` | Sandboxes (Stealth) | `measured_partial_analogue` | `inix-cli-version`, `inix-cli-tool-help`, `inix-compute-cmd-spawn` | Partial analogue: verifies iNIX CLI JSON readiness, tool help, and repeated subprocess execution vs broad cloud-sandbox package probes |
| 10 | `benchmarks/stealth/sandbox/os-capabilities.bench.ts` | Sandboxes (Stealth) | `measured_partial_analogue` | `inix-compute-cmd-spawn`, `inix-fs-sequential-io` | Partial analogue: exercises Linux process spawning, POSIX fsync, posix_fadvise, and filesystem detection vs broad sandbox namespace/network probes |
| 11 | `benchmarks/stealth/sandbox/oci-tti.bench.ts` | Sandboxes (Stealth) | `runwarden_scope_not_measured` | None | Runner/orchestration scope, not currently measured: OCI container image boot latency |
| 12 | `benchmarks/stealth/sandbox/sandbox-burst-survival.bench.ts` | Sandboxes (Stealth) | `runwarden_scope_not_measured` | None | Runner/orchestration scope, not currently measured: fleet survival under admission burst load |
| 13 | `benchmarks/stealth/sandbox/sandbox-burst-tti-1k.bench.ts` | Sandboxes (Stealth) | `runwarden_scope_not_measured` | None | Runner/orchestration scope, not currently measured: 1,000-sandbox scale-out burst TTI |
| 14 | `benchmarks/stealth/sandbox/filesystem-snapshot.bench.ts` | Sandboxes (Stealth) | `runwarden_scope_not_measured` | None | Runner/orchestration scope, not currently measured: filesystem snapshot creation and restore |
| 15 | `benchmarks/stealth/sandbox/sandbox-snapshot.bench.ts` | Sandboxes (Stealth) | `runwarden_scope_not_measured` | None | Runner/orchestration scope, not currently measured: whole-sandbox snapshot and restore |
| 16 | `benchmarks/stealth/sandbox/sandbox-heavy-snapshot.bench.ts` | Sandboxes (Stealth) | `runwarden_scope_not_measured` | None | Runner/orchestration scope, not currently measured: large working-set snapshot and restore |
| 17 | `benchmarks/stealth/sandbox/sandbox-snapshot-fanout.bench.ts` | Sandboxes (Stealth) | `runwarden_scope_not_measured` | None | Runner/orchestration scope, not currently measured: concurrent snapshot fanout cloning |
| 18 | `benchmarks/stealth/sandbox/sandbox-pause-resume.bench.ts` | Sandboxes (Stealth) | `runwarden_scope_not_measured` | None | Runner/orchestration scope, not currently measured: stateful environment pause and resume |
| 19 | `benchmarks/stealth/sandbox/sandbox-criu.bench.ts` | Sandboxes (Stealth) | `runwarden_scope_not_measured` | None | Runner/orchestration scope, not currently measured: Linux CRIU process checkpoint/restore |
| 20 | `benchmarks/stealth/sandbox/sandbox-fidelity.bench.ts` | Sandboxes (Stealth) | `runwarden_scope_not_measured` | None | Runner/orchestration scope, not currently measured: process/filesystem fidelity across snapshot/restore |
| 21 | `benchmarks/stealth/sandbox/sandbox-soak.bench.ts` | Sandboxes (Stealth) | `runwarden_scope_not_measured` | None | Runner/orchestration scope, not currently measured: multi-hour synthetic soak testing |
| 22 | `benchmarks/stealth/sandbox/volumes.bench.ts` | Sandboxes (Stealth) | `runwarden_scope_not_measured` | None | Runner/orchestration scope, not currently measured: cross-sandbox persistent volume detach/reattach |
| 23 | `benchmarks/storage/storage.bench.ts` | Storage | `measured_partial_analogue` | `inix-fs-sequential-io`, `runner-filesystem-io` | Partial analogue: upstream measures cloud object-storage upload/download/delete via provider SDK; iNIX measures local filesystem write, fsync, read, SHA-256 verify, and unlink |
| 24 | `benchmarks/stealth/storage/storage-cold-start.bench.ts` | Storage | `measured_partial_analogue` | `inix-fs-sequential-io` | Partial analogue: upstream measures first remote object-storage request (DNS/TCP/TLS/auth); iNIX measures cold local read after fsync + POSIX_FADV_DONTNEED (mincore verified) |
| 25 | `benchmarks/stealth/storage/storage-concurrency.bench.ts` | Storage | `measured_partial_analogue` | `inix-compute-concurrent-burst` | Partial analogue: concurrent multi-process workspace I/O across 6 parallel compilers (`inix-fs-small-files` runs sequentially and is excluded here) |
| 26 | `benchmarks/stealth/storage/storage-range-reads.bench.ts` | Storage | `measured_partial_analogue` | `inix-fs-sequential-io` | Partial analogue: upstream runs 200 random reads per cell on a 1 GiB remote object at concurrency 1 and 16; iNIX runs 4x 64 KiB fixed reads on a local 16 MiB file with fresh eviction before cold range reads |
| 27 | `benchmarks/storage/snapshot-fork.bench.ts` | Storage | `runwarden_scope_not_measured` | None | Runner/orchestration scope, not currently measured: copy-on-write volume snapshot/fork |
| 28 | `benchmarks/stealth/composite/provider-weekly-composite.bench.ts` | Reliability & Composite | `measured_partial_analogue` | `inix-suite-reliability` | Partial analogue: single-run cross-suite reliability and composite rollup across all 13 local suites vs multi-day cloud composite |
| 29 | `benchmarks/reliability/sandbox-opencode.bench.ts` | Reliability & Composite | `runwarden_scope_not_measured` | None | Runner/orchestration scope, not currently measured: multi-turn coding-agent execution inside remote sandboxes |
| 30 | `benchmarks/stealth/cloud-computer/cloud-computer-persistence.bench.ts` | Cloud Computer | `runwarden_scope_not_measured` | None | Runner/orchestration scope, not currently measured: multi-hour cloud desktop persistence across idle/reattach |
| 31 | `benchmarks/browser/browser.bench.ts` | Browsers & Web Data | `non_applicable` | None | Cloud headless browser CDP session lifecycle |
| 32 | `benchmarks/browser/browser-throughput.bench.ts` | Browsers & Web Data | `non_applicable` | None | Cloud browser sequential Wikipedia DOM actions/s |
| 33 | `benchmarks/browser/browser-concurrent.bench.ts` | Browsers & Web Data | `non_applicable` | None | Public wrapper for cloud browser concurrency |
| 34 | `benchmarks/stealth/browser/browser-concurrency.bench.ts` | Browsers & Web Data | `non_applicable` | None | Concurrent remote cloud browser fleet capacity |
| 35 | `benchmarks/stealth/browser/browser-playwright-readiness.bench.ts` | Browsers & Web Data | `non_applicable` | None | Managed Playwright browser provision readiness |
| 36 | `benchmarks/stealth/browser/browser-playwright-throughput.bench.ts` | Browsers & Web Data | `non_applicable` | None | Managed Playwright sequential web navigation actions/s |
| 37 | `benchmarks/stealth/browser/file-transfer.bench.ts` | Browsers & Web Data | `non_applicable` | None | Remote CDP browser upload/download transfers |
| 38 | `benchmarks/stealth/browser/idle-resume.bench.ts` | Browsers & Web Data | `non_applicable` | None | Cloud browser idle suspend and reconnect |
| 39 | `benchmarks/stealth/browser/protected-sites.bench.ts` | Browsers & Web Data | `non_applicable` | None | Stealth browser anti-bot evasion on protected sites |
| 40 | `benchmarks/stealth/browser/session-persistence.bench.ts` | Browsers & Web Data | `non_applicable` | None | Cloud browser cookie/localStorage persistence |
| 41 | `benchmarks/stealth/web-data/web-data-scrape.bench.ts` | Browsers & Web Data | `non_applicable` | None | Managed URL-to-markdown web scraping APIs |
| 42 | `benchmarks/ai-gateway/ai-gateway.bench.ts` | AI Gateway | `non_applicable` | None | Third-party LLM gateway API latency (Anthropic) |
| 43 | `benchmarks/ai-gateway/ai-gateway-openai.bench.ts` | AI Gateway | `non_applicable` | None | Third-party LLM gateway API latency (OpenAI) |
| 44 | `benchmarks/ai-gateway/ai-gateway-gemini.bench.ts` | AI Gateway | `non_applicable` | None | Third-party LLM gateway API latency (Gemini) |
| 45 | `benchmarks/ai-gateway/ai-gateway-kimi.bench.ts` | AI Gateway | `non_applicable` | None | Third-party LLM gateway API latency (Kimi) |
| 46 | `benchmarks/ai-gateway/ai-gateway-model-index.bench.ts` | AI Gateway | `non_applicable` | None | Third-party LLM gateway model/pricing catalogue scrape |

## Reproducing Locally

Run the offline self-test suite (validates percentiles, composite scoring, score recomputation across all suites including Runwarden and mixed-ceiling reliability rows, failure accounting, cold/warm separation, storage I/O double eviction + `tmpfs` guard, small-file non-zero corruption detection, `cmd-spawn`, concurrent 6-compiler burst, CPU throughput, path sanitisation, 46/46 4-tier classification, multi-provider attribution, `dynacom.benchmark.v1` schema conformance, checked-in oracle manifests, and the checked-in JSON snapshot):

```sh
python3 -I scripts/bench/computesdk_bench.py --self-test
```

Run the full 15-suite benchmark against `inix` built from `HEAD` and write a fresh JSON snapshot:

```sh
python3 -I scripts/bench/computesdk_bench.py \
  --samples 15 \
  --output docs/benchmarks/inix-computesdk-latest.json
```

Run the M3 Max Xcode 27.3 CI parity and `>= 1.0x` performance gate:

```sh
python3 -I scripts/ci/verify_m3max_oracle_parity.py --samples 5 --perf-gate
```

For end-to-end ARM64 C/Objective-C/Swift build, signing, and execution comparisons across macOS Xcode, Linux `x86_64`, and native Linux `arm64`, see [`scripts/benchmark/xcode-vs-inix/`](../scripts/benchmark/xcode-vs-inix/benchmark.py).
