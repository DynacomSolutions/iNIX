# iNIX Benchmarks (ComputeSDK Structure)

iNIX publishes reproducible performance, storage I/O, compute, and reliability benchmarks aligned with the [ComputeSDK benchmark methodology](https://www.computesdk.com/methodology) and the open-source [`computesdk/benchmarks`](https://github.com/computesdk/benchmarks/tree/master) repository (branch `master`).

Raw benchmark snapshots live beside this document in [`docs/benchmarks/inix-computesdk-latest.json`](benchmarks/inix-computesdk-latest.json) and conform to the unified `dynacom.benchmark.v1` JSON schema.

## Methodology

iNIX adopts the four ComputeSDK benchmark principles:

1. **One workload per target**: every Linux iNIX compiler runs the same Apple parity fixture as the verified Apple M3 Max Xcode 27.3 baseline ([`m3max-xcode27.3-baseline.json`](../apps/inix-parity-runner/Resources/fixtures/m3max-xcode27.3-baseline.json)).
2. **Multi-sample cold and warm separation**: each measured suite runs `N=15` cold invocations and `N=15` warm invocations (after 3 unmeasured warmups for the warm series).
   - **Cold Go, CLI, storage, and CPU runs**: freshly built binaries, fixtures, and payload files are flushed with `fsync` before eviction, and best-effort unprivileged `posix_fadvise(POSIX_FADV_DONTNEED)` page-cache advice is issued before every cold iteration. Actual per-suite eviction counts (`supported`, `advised_files_total`, `failed_files_total`, `all_succeeded`) are recorded in `capabilities.eviction_result`.
   - **Cold Python compilers (`actool`, `momc`)**: best-effort `posix_fadvise(POSIX_FADV_DONTNEED)` is issued on the entry script, imported helper modules under `scripts/assets/` or `scripts/appletools/`, and fsynced fixtures. Each cold iteration also runs `python3 -B -X pycache_prefix=<empty-dir> -I` so Python compiles `.py` sources from scratch instead of loading pre-existing `__pycache__/*.pyc` bytecode. The Python interpreter binary and standard library are intentionally not evicted.
3. **Outcome-weighted composite scoring with parity verification**: latency is never scored in isolation. Every compiler iteration verifies parity against the Xcode 27.3 oracle: **5/6 byte-for-byte** (`actool`, `coremlc`, `ibtool`, `metal`, `momc`); **`scntool` canonical-content match on the empty-scene fixture (`INIXSCN1`), not raw `.scn` bytes**. Every storage and compute iteration also verifies deterministic SHA-256 digests. Any non-zero exit, timeout, or digest mismatch marks the iteration failed, excludes its duration from latency percentiles, and reduces the composite score proportionally.
4. **Raw JSON committed without cherry-picking**: every iteration duration, phase breakdown, SHA-256 digest, provenance flag (`inix_bin_external`, `git_dirty`), and tail outlier stays in the published JSON snapshot.

### Metric Directions

| Metric | Unit | Direction |
| :--- | :--- | :--- |
| Composite Score | `0-100` | Higher is better |
| Latency (`p50`, `p95`, `p99`, `min`, `max`, `mean`) | `ms` | Lower is better |
| Throughput | `MB/s` or `ops/s` | Higher is better |
| Success Rate | `%` (`0.0-1.0` in JSON) | Higher is better |
| Speedup vs Apple M3 Max | `x` (`mac_ms / linux_p50_ms`) | Higher is better (`>= 1.00x` required by [PARITY-INVARIANT.md](PARITY-INVARIANT.md)) |

### Composite Score Formula and Upstream ComputeSDK Differences

Each suite uses ComputeSDK's absolute latency-ceiling formula so scores do not shift when providers are added or removed:

```text
score(v)        = max(0.0, 100.0 * (1.0 - v / ceiling_ms))
timing_score    = 0.60 * score(median_ms) + 0.25 * score(p95_ms) + 0.15 * score(p99_ms)
composite_score = round(timing_score * success_rate * 100.0) / 100.0
```

- **Weights**: `60%` median (`p50`), `25%` `p95`, `15%` `p99`.
- **Ceilings**: `1000 ms` for `compilers`, `storage-cache`, concurrent/CPU `ci-workloads`, and `reliability`; `500 ms` for single-command CLI startup and command-spawn workloads. Upstream ComputeSDK Sandbox TTI uses a `10000 ms` ceiling, and Runwarden controlled execution suites use `15000 ms` (CPU/FS I/O) and `30000 ms` (cold/warm build). Every suite records its exact `ceiling_ms` in `methodology.ceiling_ms`.
- **Untrimmed nearest-rank percentiles**: median uses the midpoint value; `p95` and `p99` use ComputeSDK's nearest-rank formula `ceil((p / 100) * N) - 1` clamped to `[0, N - 1]`. Upstream ComputeSDK Storage trims 5% from each end; iNIX keeps all successful samples untrimmed so true tail outliers stay visible. At `N=15`, `p95` and `p99` both equal `max`. Pass `--samples 20` or `--samples 100` to separate `p95` from `p99`.

### Multi-Provider Disclosures

- **iNIX on Linux (`x86_64`)**: live `N=15` cold + `N=15` warm runs captured on Linux 7.2.15 (`x86_64`, AMD Ryzen Threadripper PRO 5995WX 64-Cores, 128 logical CPUs, 251.5 GiB RAM, Go 1.27.5, Python 3.14.10) at commit `b97533c96cef` (`git_dirty=true` prior to commit).
- **GitHub-Hosted `ubuntu-latest` (iNIX Public CI)**: verified 5-run warm median from live [Public CI run 53188468551](https://github.com/DynacomSolutions/iNIX/actions/runs/53188468551/job/164708075227) (`2027-01-01T19:34:13Z`, commit `3766dc293f1a`). Only the 5-run warm median was printed by the CI gate, so `min` and `max` display as `n/a` and its score is labelled `(median-only)`.
- **Apple M3 Max (Xcode 27.3 `27C47`)**: checked-in 3-run warm median including `xcrun` invocation overhead ([`m3max-xcode27.3-baseline.json`](../apps/inix-parity-runner/Resources/fixtures/m3max-xcode27.3-baseline.json)). Only the median was recorded (`min` and `max` are `n/a`, score is `(median-only)`). Mac `actool` also writes a partial `Info.plist` whereas Linux `actool` does not.
- **Runwarden Controlled Execution (4 vCPU / 4.0 GiB Runner Pod)**: real cgroup-verified runner execution measurements from Runwarden's `dynacom.benchmark.v1` execution harness (`runner-cpu-compute`, `runner-filesystem-io`, `runner-build-warm-cold`), using Runwarden's `15000 ms` and `30000 ms` ceilings.
- **ComputeSDK Public Provider Baselines**: published reference figures copied verbatim from [ComputeSDK `llms-full.txt`](https://www.computesdk.com/llms-full.txt) (generated `2027-01-02T09:13:05Z`, runs dated `2027-01-01` and `2027-01-02`) and [`computesdk/benchmarks`](https://github.com/computesdk/benchmarks/tree/master). These third-party numbers were measured by ComputeSDK on cloud sandbox and cloud object-storage workloads, not on our local host, and serve strictly as external context.

## Verified Results Snapshot (15 Suites, 390 / 390 Local Runs Passed)

Full raw data: [`docs/benchmarks/inix-computesdk-latest.json`](benchmarks/inix-computesdk-latest.json).

### 1. Apple Resource Compilers (`category: "compilers"`, ceiling `1000 ms`, multi-provider)

| Compiler | Provider | Warmth | N | Pass | p50 (ms) | p95 (ms) | p99 (ms) | Min (ms) | Max (ms) | Score (0-100) | vs M3 Max |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `actool` | `inix-linux-python` | warm | 15 | 100.0% | 74.644 | 78.924 | 78.924 | 72.142 | 78.924 | 92.36 | 3.94x |
| `actool` | `inix-linux-python` | cold | 15 | 100.0% | 219.897 | 225.879 | 225.879 | 213.342 | 225.879 | 77.77 | 1.34x |
| `actool` | `github-ubuntu-latest-ci` | warm | 5 | 100.0% | 38.095 | 38.095 | 38.095 | n/a | n/a | 96.19 (median-only) | 7.72x |
| `actool` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 293.955 | 293.955 | 293.955 | n/a | n/a | 70.60 (median-only) | 1.00x |
| `coremlc` | `inix-linux-go` | warm | 15 | 100.0% | 5.143 | 10.168 | 10.168 | 4.516 | 10.168 | 99.28 | 8.08x |
| `coremlc` | `inix-linux-go` | cold | 15 | 100.0% | 5.751 | 9.708 | 9.708 | 4.890 | 9.708 | 99.27 | 7.23x |
| `coremlc` | `github-ubuntu-latest-ci` | warm | 5 | 100.0% | 2.281 | 2.281 | 2.281 | n/a | n/a | 99.77 (median-only) | 18.23x |
| `coremlc` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 41.576 | 41.576 | 41.576 | n/a | n/a | 95.84 (median-only) | 1.00x |
| `ibtool` | `inix-linux-go` | warm | 15 | 100.0% | 5.516 | 9.476 | 9.476 | 4.690 | 9.476 | 99.29 | 3.44x |
| `ibtool` | `inix-linux-go` | cold | 15 | 100.0% | 5.509 | 6.480 | 6.480 | 4.782 | 6.480 | 99.41 | 3.45x |
| `ibtool` | `github-ubuntu-latest-ci` | warm | 5 | 100.0% | 2.309 | 2.309 | 2.309 | n/a | n/a | 99.77 (median-only) | 8.22x |
| `ibtool` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 18.983 | 18.983 | 18.983 | n/a | n/a | 98.10 (median-only) | 1.00x |
| `metal` | `inix-linux-go` | warm | 15 | 100.0% | 6.022 | 7.467 | 7.467 | 5.391 | 7.467 | 99.34 | 7.52x |
| `metal` | `inix-linux-go` | cold | 15 | 100.0% | 6.975 | 8.127 | 8.127 | 6.493 | 8.127 | 99.26 | 6.49x |
| `metal` | `github-ubuntu-latest-ci` | warm | 5 | 100.0% | 3.277 | 3.277 | 3.277 | n/a | n/a | 99.67 (median-only) | 13.82x |
| `metal` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 45.301 | 45.301 | 45.301 | n/a | n/a | 95.47 (median-only) | 1.00x |
| `momc` | `inix-linux-python` | warm | 15 | 100.0% | 73.437 | 81.123 | 81.123 | 70.632 | 81.123 | 92.35 | 5.37x |
| `momc` | `inix-linux-python` | cold | 15 | 100.0% | 157.204 | 166.103 | 166.103 | 151.923 | 166.103 | 83.92 | 2.51x |
| `momc` | `github-ubuntu-latest-ci` | warm | 5 | 100.0% | 40.824 | 40.824 | 40.824 | n/a | n/a | 95.92 (median-only) | 9.66x |
| `momc` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 394.334 | 394.334 | 394.334 | n/a | n/a | 60.57 (median-only) | 1.00x |
| `scntool` | `inix-linux-go` | warm | 15 | 100.0% | 4.470 | 6.540 | 6.540 | 3.620 | 6.540 | 99.47 | 7.57x |
| `scntool` | `inix-linux-go` | cold | 15 | 100.0% | 5.378 | 9.356 | 9.356 | 4.285 | 9.356 | 99.30 | 6.30x |
| `scntool` | `github-ubuntu-latest-ci` | warm | 5 | 100.0% | 2.236 | 2.236 | 2.236 | n/a | n/a | 99.78 (median-only) | 15.14x |
| `scntool` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 33.859 | 33.859 | 33.859 | n/a | n/a | 96.61 (median-only) | 1.00x |

### 2. CLI Startup & Compute / Command Execution (`category: "ci-workloads"`)

| Suite | Provider | Warmth | Ceiling (ms) | N | Pass | p50 (ms) | p95 (ms) | Min (ms) | Max (ms) | Score (0-100) | Throughput / Notes |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| `inix-cli-version` | `inix-linux-go` | warm | 500 | 15 | 100.0% | 3.893 | 4.401 | 3.270 | 4.401 | 99.18 | `inix version --json` |
| `inix-cli-version` | `inix-linux-go` | cold | 500 | 15 | 100.0% | 4.833 | 9.418 | 3.959 | 9.418 | 98.67 | `POSIX_FADV_DONTNEED` cold binary |
| `inix-cli-tool-help` | `inix-linux-go` | warm | 500 | 15 | 100.0% | 4.062 | 4.569 | 3.793 | 4.569 | 99.15 | `inix tool --help` |
| `inix-cli-tool-help` | `inix-linux-go` | cold | 500 | 15 | 100.0% | 5.115 | 5.711 | 4.583 | 5.711 | 98.93 | `POSIX_FADV_DONTNEED` cold binary |
| `inix-compute-cmd-spawn` | `inix-linux-go` | warm | 500 | 15 | 100.0% | 38.058 | 50.014 | 34.391 | 50.014 | 91.43 | 262.76 cmds/s (10 spawns/iter) |
| `inix-compute-cmd-spawn` | `inix-linux-go` | cold | 500 | 15 | 100.0% | 38.038 | 45.853 | 35.728 | 45.853 | 91.77 | 262.89 cmds/s (10 spawns/iter) |
| `inix-compute-concurrent-burst` | `inix-linux-mixed` | warm | 1000 | 15 | 100.0% | 79.584 | 85.944 | 76.936 | 85.944 | 91.79 | All 6 compilers in parallel + 6/6 SHA-256 |
| `inix-compute-concurrent-burst` | `inix-linux-mixed` | cold | 1000 | 15 | 100.0% | 221.361 | 250.722 | 215.091 | 250.722 | 76.69 | Cold 6-compiler parallel burst + 6/6 SHA-256 |
| `inix-compute-cpu-throughput` | `inix-linux-cpu` | warm | 1000 | 15 | 100.0% | 46.044 | 57.282 | 45.486 | 57.282 | 94.95 | 1,846.62 MB/s 1T SHA-256, 203.86 MB/s zlib, 14,314.47 MB/s 8T SHA-256 |
| `inix-compute-cpu-throughput` | `inix-linux-cpu` | cold | 1000 | 15 | 100.0% | 54.185 | 57.552 | 53.052 | 57.552 | 94.45 | Cold disk reload + 1,860.14 MB/s 1T SHA-256, 205.61 MB/s zlib, 14,178.11 MB/s 8T |

### 3. Filesystem & Storage I/O (`category: "storage-cache"`, ceiling `1000 ms`)

| Suite | Provider | Warmth | N | Pass | p50 (ms) | p95 (ms) | Min (ms) | Max (ms) | Score (0-100) | Throughput / Notes |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| `inix-fs-sequential-io` | `inix-linux-fs` | warm | 15 | 100.0% | 11.423 | 63.742 | 11.027 | 63.742 | 96.76 | 16 MiB seq write/read + 4x64 KiB range reads (2,801.37 MB/s combined) |
| `inix-fs-sequential-io` | `inix-linux-fs` | cold | 15 | 100.0% | 89.119 | 106.787 | 70.707 | 106.787 | 90.38 | `fsync` + `POSIX_FADV_DONTNEED` cold read (215.90 MB/s write, 1,327.80 MB/s read) |
| `inix-fs-small-files` | `inix-linux-fs` | warm | 15 | 100.0% | 16.568 | 17.973 | 15.490 | 17.973 | 98.29 | 200x4 KiB create/stat/read/unlink (48,285.85 ops/s) |
| `inix-fs-small-files` | `inix-linux-fs` | cold | 15 | 100.0% | 183.945 | 220.818 | 160.924 | 220.818 | 80.13 | Per-file `fsync` + `POSIX_FADV_DONTNEED` (4,349.13 ops/s) |

### 4. Reliability & Consistency Rollups (`category: "reliability"`)

- **`inix-compiler-reliability`**: `180 / 180` (`100.0%`) verified runs across all 6 Apple resource compilers (15 cold + 15 warm each; 5/6 byte-for-byte + `scntool` canonical-content `INIXSCN1`).
- **`inix-suite-reliability`**: `390 / 390` (`100.0%`) verified runs across all 13 local measured suites (6 compilers, 2 CLI startup, 2 storage I/O, 3 compute/burst).

### 5. Runwarden Controlled Execution Baselines (4 vCPU / 4.0 GiB Runner Pod)

Measured in a cgroup-verified Runwarden k3s runner pod (`dynacom.benchmark.v1`, `60/25/15` weights):

| Suite | Ceiling (ms) | N | Pass | p50 (ms) | p95 (ms) | p99 (ms) | Score (0-100) | Notes |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| `runner-cpu-compute` | 15,000 | 10 | 100.0% | 170.9 | 263.2 | 315.8 | 95.69 | 561.85 MB/s multi-worker SHA-256 + zlib |
| `runner-filesystem-io` | 15,000 | 10 | 100.0% | 989.6 | 1,055.4 | n/a | 93.21 | 129.35 MB/s (64 MiB write/fsync/evict/read + 500 small files) |
| `runner-build-warm-cold` (cold) | 30,000 | 5 | 100.0% | 318.6 | 334.6 | n/a | 97.83 | Cold build, archive/extract, and unittest |
| `runner-build-warm-cold` (warm) | 30,000 | 5 | 100.0% | 12.7 | 12.9 | n/a | 99.91 | 25.2x speedup vs cold |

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

## 100% ComputeSDK Upstream Benchmark Coverage (46 / 46 Tests)

Every benchmark file under `benchmarks/**/*.bench.ts` in [`github.com/computesdk/benchmarks`](https://github.com/computesdk/benchmarks/tree/master) (branch `master`, audited `2027-01-02`) is mapped below:

- **14 / 46 Implemented & Measured** (in `scripts/bench/computesdk_bench.py`, plus iNIX's 6 native Apple resource compilers)
- **16 / 46 Runwarden-Mapped** (runner pod lifecycle, OCI boot, snapshots, CRIU, soak, volumes, and passive job tracking)
- **16 / 46 Explicitly Non-Applicable** (11 cloud browser / web scraping suites and 5 third-party LLM AI Gateway suites, documented honestly rather than omitted)

| # | Upstream File (`computesdk/benchmarks` `master`) | Category | Classification | Mapped Suite(s) / Rationale |
| ---: | :--- | :--- | :--- | :--- |
| 1 | `benchmarks/sandbox/dax.bench.ts` | Sandboxes (Public) | Implemented & Measured | All 6 compilers + `inix-compute-concurrent-burst` + `runner-build-warm-cold` |
| 2 | `benchmarks/sandbox/tti.bench.ts` | Sandboxes (Public) | Runwarden-Mapped | `runner-pickup-latency`, `runner-execution-runtime` |
| 3 | `benchmarks/stealth/sandbox/cpu.bench.ts` | Sandboxes (Stealth) | Implemented & Measured | `inix-compute-cpu-throughput`, `runner-cpu-compute` |
| 4 | `benchmarks/stealth/sandbox/sandbox-cpu-burst.bench.ts` | Sandboxes (Stealth) | Implemented & Measured | `inix-compute-concurrent-burst`, `inix-compute-cpu-throughput`, `runner-cpu-compute` |
| 5 | `benchmarks/stealth/sandbox/sandbox-fs-io.bench.ts` | Sandboxes (Stealth) | Implemented & Measured | `inix-fs-sequential-io`, `inix-fs-small-files`, `runner-filesystem-io` |
| 6 | `benchmarks/stealth/sandbox/rootfs.bench.ts` | Sandboxes (Stealth) | Implemented & Measured | `inix-fs-sequential-io`, `inix-fs-small-files`, `runner-filesystem-io` |
| 7 | `benchmarks/stealth/sandbox/sandbox-fs-api.bench.ts` | Sandboxes (Stealth) | Implemented & Measured | `inix-fs-small-files` |
| 8 | `benchmarks/stealth/sandbox/sandbox-reliability.bench.ts` | Sandboxes (Stealth) | Implemented & Measured | `inix-compiler-reliability`, `inix-suite-reliability`, `runner-reliability` |
| 9 | `benchmarks/stealth/sandbox/sandbox-ci-capabilities.bench.ts` | Sandboxes (Stealth) | Implemented & Measured | `inix-cli-version`, `inix-cli-tool-help`, `inix-compute-cmd-spawn` |
| 10 | `benchmarks/stealth/sandbox/os-capabilities.bench.ts` | Sandboxes (Stealth) | Implemented & Measured | `inix-compute-cmd-spawn`, `inix-fs-sequential-io` |
| 11 | `benchmarks/stealth/sandbox/oci-tti.bench.ts` | Sandboxes (Stealth) | Runwarden-Mapped | `runner-pickup-latency` (k3s OCI image boot) |
| 12 | `benchmarks/stealth/sandbox/sandbox-burst-survival.bench.ts` | Sandboxes (Stealth) | Runwarden-Mapped | `runner-reliability` (fleet burst survival) |
| 13 | `benchmarks/stealth/sandbox/sandbox-burst-tti-1k.bench.ts` | Sandboxes (Stealth) | Runwarden-Mapped | `runner-pickup-latency` (1k fleet scale-out) |
| 14 | `benchmarks/stealth/sandbox/filesystem-snapshot.bench.ts` | Sandboxes (Stealth) | Runwarden-Mapped | `runner-build-warm-cold` (filesystem snapshot/restore) |
| 15 | `benchmarks/stealth/sandbox/sandbox-snapshot.bench.ts` | Sandboxes (Stealth) | Runwarden-Mapped | `runner-build-warm-cold` (sandbox snapshot/restore) |
| 16 | `benchmarks/stealth/sandbox/sandbox-heavy-snapshot.bench.ts` | Sandboxes (Stealth) | Runwarden-Mapped | `runner-build-warm-cold` (large working-set snapshot) |
| 17 | `benchmarks/stealth/sandbox/sandbox-snapshot-fanout.bench.ts` | Sandboxes (Stealth) | Runwarden-Mapped | `runner-pickup-latency` (snapshot pool fanout) |
| 18 | `benchmarks/stealth/sandbox/sandbox-pause-resume.bench.ts` | Sandboxes (Stealth) | Runwarden-Mapped | `runner-build-warm-cold` (warm-pool pause/resume) |
| 19 | `benchmarks/stealth/sandbox/sandbox-criu.bench.ts` | Sandboxes (Stealth) | Runwarden-Mapped | `runner-build-warm-cold` (CRIU checkpoint/restore) |
| 20 | `benchmarks/stealth/sandbox/sandbox-fidelity.bench.ts` | Sandboxes (Stealth) | Runwarden-Mapped | `runner-reliability` (snapshot/restore state fidelity) |
| 21 | `benchmarks/stealth/sandbox/sandbox-soak.bench.ts` | Sandboxes (Stealth) | Runwarden-Mapped | `runner-reliability` (sustained soak via 24h/72h/7d rollups) |
| 22 | `benchmarks/stealth/sandbox/volumes.bench.ts` | Sandboxes (Stealth) | Runwarden-Mapped | `runner-filesystem-io` (persistent cache volumes) |
| 23 | `benchmarks/storage/storage.bench.ts` | Storage | Implemented & Measured | `inix-fs-sequential-io`, `runner-filesystem-io` |
| 24 | `benchmarks/stealth/storage/storage-cold-start.bench.ts` | Storage | Implemented & Measured | `inix-fs-sequential-io` (cold `POSIX_FADV_DONTNEED` read) |
| 25 | `benchmarks/stealth/storage/storage-concurrency.bench.ts` | Storage | Implemented & Measured | `inix-fs-small-files`, `inix-compute-concurrent-burst` |
| 26 | `benchmarks/stealth/storage/storage-range-reads.bench.ts` | Storage | Implemented & Measured | `inix-fs-sequential-io` (4x 64 KiB verified byte-range reads) |
| 27 | `benchmarks/storage/snapshot-fork.bench.ts` | Storage | Runwarden-Mapped | `runner-filesystem-io` (copy-on-write volume snapshot/fork) |
| 28 | `benchmarks/stealth/composite/provider-weekly-composite.bench.ts` | Reliability & Composite | Implemented & Measured | `inix-suite-reliability`, `runner-reliability` |
| 29 | `benchmarks/reliability/sandbox-opencode.bench.ts` | Reliability & Composite | Runwarden-Mapped | `runner-reliability` (long-running agent job reliability) |
| 30 | `benchmarks/stealth/cloud-computer/cloud-computer-persistence.bench.ts` | Cloud Computer | Runwarden-Mapped | `runner-build-warm-cold` (persistent toolchain reattach) |
| 31 | `benchmarks/browser/browser.bench.ts` | Browsers & Web Data | Non-Applicable | Cloud headless browser CDP session lifecycle |
| 32 | `benchmarks/browser/browser-throughput.bench.ts` | Browsers & Web Data | Non-Applicable | Cloud browser sequential Wikipedia DOM actions/s |
| 33 | `benchmarks/browser/browser-concurrent.bench.ts` | Browsers & Web Data | Non-Applicable | Public wrapper for cloud browser concurrency |
| 34 | `benchmarks/stealth/browser/browser-concurrency.bench.ts` | Browsers & Web Data | Non-Applicable | Concurrent remote cloud browser fleet capacity |
| 35 | `benchmarks/stealth/browser/browser-playwright-readiness.bench.ts` | Browsers & Web Data | Non-Applicable | Managed Playwright browser provision readiness |
| 36 | `benchmarks/stealth/browser/browser-playwright-throughput.bench.ts` | Browsers & Web Data | Non-Applicable | Managed Playwright sequential web navigation actions/s |
| 37 | `benchmarks/stealth/browser/file-transfer.bench.ts` | Browsers & Web Data | Non-Applicable | Remote CDP browser upload/download transfers |
| 38 | `benchmarks/stealth/browser/idle-resume.bench.ts` | Browsers & Web Data | Non-Applicable | Cloud browser idle suspend and reconnect |
| 39 | `benchmarks/stealth/browser/protected-sites.bench.ts` | Browsers & Web Data | Non-Applicable | Stealth browser anti-bot evasion on protected sites |
| 40 | `benchmarks/stealth/browser/session-persistence.bench.ts` | Browsers & Web Data | Non-Applicable | Cloud browser cookie/localStorage persistence |
| 41 | `benchmarks/stealth/web-data/web-data-scrape.bench.ts` | Browsers & Web Data | Non-Applicable | Managed URL-to-markdown web scraping APIs |
| 42 | `benchmarks/ai-gateway/ai-gateway.bench.ts` | AI Gateway | Non-Applicable | Third-party LLM gateway API latency (Anthropic) |
| 43 | `benchmarks/ai-gateway/ai-gateway-openai.bench.ts` | AI Gateway | Non-Applicable | Third-party LLM gateway API latency (OpenAI) |
| 44 | `benchmarks/ai-gateway/ai-gateway-gemini.bench.ts` | AI Gateway | Non-Applicable | Third-party LLM gateway API latency (Gemini) |
| 45 | `benchmarks/ai-gateway/ai-gateway-kimi.bench.ts` | AI Gateway | Non-Applicable | Third-party LLM gateway API latency (Kimi) |
| 46 | `benchmarks/ai-gateway/ai-gateway-model-index.bench.ts` | AI Gateway | Non-Applicable | Third-party LLM gateway model/pricing catalogue scrape |

## Reproducing Locally

Run the offline self-test suite (validates percentiles, scoring, failure accounting, cold/warm separation, storage I/O, small-file churn, CPU throughput, path sanitisation, eviction, 46/46 coverage inventory, multi-provider attribution, `dynacom.benchmark.v1` schema conformance, and checked-in oracle manifests):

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
