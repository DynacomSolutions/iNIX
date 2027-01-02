# iNIX Benchmarks (ComputeSDK Structure)

iNIX publishes reproducible performance and reliability benchmarks aligned with the [ComputeSDK benchmark methodology](https://www.computesdk.com/methodology) and the open-source [`computesdk/benchmarks`](https://github.com/computesdk/benchmarks) scoring model (`benchmarks/sandbox/scoring.ts` and `types.ts`).

Raw benchmark snapshots live beside this document in [`docs/benchmarks/inix-computesdk-latest.json`](benchmarks/inix-computesdk-latest.json) and follow the unified `dynacom.benchmark.v1` JSON schema.

## Methodology

iNIX adopts the four ComputeSDK benchmark principles:

1. **One workload per target**: every Linux iNIX compiler runs the same Apple parity fixture as the verified Apple M3 Max Xcode 27.3 baseline ([`m3max-xcode27.3-baseline.json`](../apps/inix-parity-runner/Resources/fixtures/m3max-xcode27.3-baseline.json)).
2. **Multi-sample cold and warm separation**: each benchmark runs `N=15` cold invocations and `N=15` warm invocations sequentially (after 3 unmeasured warmups for the warm series).
   - **Cold runs (Go compilers and CLI)**: the freshly built `inix` binary and generated fixture files are flushed with `fsync` before the first run, and best-effort unprivileged `posix_fadvise(POSIX_FADV_DONTNEED)` page-cache advice is issued on the binary and fixtures before every cold iteration. Actual per-suite eviction counts (`supported`, `advised_files_total`, `failed_files_total`, `all_succeeded`) are recorded in `capabilities.eviction_result`.
   - **Cold runs (Python compilers: `actool`, `momc`)**: best-effort `posix_fadvise(POSIX_FADV_DONTNEED)` is issued on the entry script, imported helper modules under `scripts/assets/` or `scripts/appletools/`, and the fsynced fixture files. Each cold iteration also runs `python3 -B -X pycache_prefix=<empty-dir> -I` so Python compiles `.py` sources from scratch instead of loading pre-existing `__pycache__/*.pyc` bytecode (note that `-I` ignores `PYTHON*` environment variables, so `-X pycache_prefix` is passed on the CLI). The Python interpreter binary and standard library are intentionally not evicted.
3. **Outcome-weighted composite scoring with parity verification**: latency is never scored in isolation. Every compiler iteration verifies parity against the Xcode 27.3 oracle: **5/6 byte-for-byte** (`actool`, `coremlc`, `ibtool`, `metal`, `momc` verified for exact byte-for-byte SHA-256 parity); **`scntool` canonical-content match on the empty-scene fixture (`INIXSCN1`), not raw `.scn` bytes**. Any non-zero exit, timeout, or digest mismatch marks the iteration failed, excludes its duration from latency percentiles, and penalises the composite score proportionally.
4. **Raw JSON committed without cherry-picking**: every iteration duration, phase breakdown, SHA-256 digest, provenance flag (`inix_bin_external`, `git_dirty`), and tail outlier stays in the published JSON snapshot.

### Metric Directions

| Metric | Unit | Direction |
| :--- | :--- | :--- |
| Composite Score | `0-100` | Higher is better |
| Latency (`p50`, `p95`, `p99`, `min`, `max`, `mean`) | `ms` | Lower is better |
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
- **Ceilings (difference from upstream ComputeSDK)**: upstream ComputeSDK Sandbox TTI uses a `10 s` (`10000 ms`) ceiling. iNIX uses tighter ceilings suited to local sub-second compiler and CLI workloads: `1000 ms` (`1 s`) for single-fixture Apple resource compilers (`compilers` and `reliability`), and `500 ms` for CLI startup workloads (`ci-workloads`). Every suite records its exact `ceiling_ms` in `methodology.ceiling_ms`.
- **Percentiles and trimming (difference from upstream ComputeSDK)**: median uses the standard midpoint value; `p95` and `p99` use ComputeSDK's nearest-rank formula `ceil((p / 100) * N) - 1` clamped to `[0, N - 1]`. Upstream ComputeSDK Storage (`benchmarks/storage/stats.ts`) trims 5% from each end before computing percentiles; iNIX keeps all successful samples untrimmed so true tail outliers stay visible. This trimming difference has no effect at `N=15` (`floor(15 * 0.05) = 0`), but does affect runs at `N >= 20`. At `N=15`, `ceil(0.95 * 15) - 1 = 14` and `ceil(0.99 * 15) - 1 = 14`, so `p95` and `p99` both equal `max` (the worst run). Pass `--samples 20` or `--samples 100` to separate `p95` from `p99`.

### Apple M3 Max Baseline Disclosures

- **Median-only baseline (`N=3`)**: the checked-in Apple M3 Max macOS 27.3.1 / Xcode 27.3 (`27C47`) baseline ([`m3max-xcode27.3-baseline.json`](../apps/inix-parity-runner/Resources/fixtures/m3max-xcode27.3-baseline.json)) recorded only the 3-run warm median per compiler, including `xcrun` invocation overhead. Because individual Mac iteration timings were not recorded, `min`, `max`, `mean`, `p95`, and `p99` carry no tail-spread data. In the table below, Mac `min` and `max` are shown as `n/a`, and the Mac composite score is labelled `(median-only)`.
- **`actool` partial `Info.plist`**: on macOS, `actool` also writes a partial `Info.plist` file as part of the measured invocation, whereas Linux `actool` (`scripts/assets/maccar.py`) does not.
- **`scntool` parity scope**: 5/6 compilers (`actool`, `coremlc`, `ibtool`, `metal`, `momc`) are verified byte-for-byte; `scntool` is a canonical-content match on the empty-scene fixture (`INIXSCN1`), not raw `.scn` bytes.

### Categories and Suites

- `compilers`: `inix-compiler-actool`, `inix-compiler-coremlc`, `inix-compiler-ibtool`, `inix-compiler-metal`, `inix-compiler-momc`, `inix-compiler-scntool`
- `ci-workloads`: `inix-cli-version`, `inix-cli-tool-help`
- `reliability`: `inix-compiler-reliability` (aggregated cold + warm determinism and parity pass rate across all 6 compilers)

## Verified Results Snapshot

Measured on Linux `x86_64` (AMD Ryzen Threadripper 3990X, 128 logical CPUs, 204.3 GiB RAM, Linux 7.2.14, Go 1.27.5, Python 3.14.10; `inix` built from repo source, `git_dirty=true` at capture time prior to commit) against the checked-in Apple M3 Max macOS 27.3.1 / Xcode 27.3 (`27C47`) baseline. Full raw data: [`docs/benchmarks/inix-computesdk-latest.json`](benchmarks/inix-computesdk-latest.json).

### Resource Compilers (`category: "compilers"`, ceiling `1000 ms`, `N=15` cold + `N=15` warm)

| Compiler | Provider | Warmth | N | Pass | p50 (ms) | p95 (ms) | p99 (ms) | Min (ms) | Max (ms) | Score (0-100) | vs M3 Max |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `actool` | `inix-linux-python` | warm | 15 | 100.0% | 96.493 | 145.195 | 145.195 | 93.748 | 145.195 | 88.40 | 3.05x |
| `actool` | `inix-linux-python` | cold | 15 | 100.0% | 276.028 | 296.321 | 296.321 | 265.178 | 296.321 | 71.59 | 1.06x |
| `actool` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 293.955 | 293.955 | 293.955 | n/a | n/a | 70.60 (median-only) | 1.00x |
| `coremlc` | `inix-linux-go` | warm | 15 | 100.0% | 5.347 | 6.965 | 6.965 | 4.769 | 6.965 | 99.40 | 7.78x |
| `coremlc` | `inix-linux-go` | cold | 15 | 100.0% | 6.236 | 22.374 | 22.374 | 5.647 | 22.374 | 98.73 | 6.67x |
| `coremlc` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 41.576 | 41.576 | 41.576 | n/a | n/a | 95.84 (median-only) | 1.00x |
| `ibtool` | `inix-linux-go` | warm | 15 | 100.0% | 5.394 | 6.565 | 6.565 | 4.940 | 6.565 | 99.41 | 3.52x |
| `ibtool` | `inix-linux-go` | cold | 15 | 100.0% | 6.194 | 7.600 | 7.600 | 5.341 | 7.600 | 99.32 | 3.06x |
| `ibtool` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 18.983 | 18.983 | 18.983 | n/a | n/a | 98.10 (median-only) | 1.00x |
| `metal` | `inix-linux-go` | warm | 15 | 100.0% | 7.337 | 8.295 | 8.295 | 6.617 | 8.295 | 99.23 | 6.17x |
| `metal` | `inix-linux-go` | cold | 15 | 100.0% | 7.592 | 10.277 | 10.277 | 7.020 | 10.277 | 99.13 | 5.97x |
| `metal` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 45.301 | 45.301 | 45.301 | n/a | n/a | 95.47 (median-only) | 1.00x |
| `momc` | `inix-linux-python` | warm | 15 | 100.0% | 92.146 | 155.888 | 155.888 | 89.532 | 155.888 | 88.24 | 4.28x |
| `momc` | `inix-linux-python` | cold | 15 | 100.0% | 203.039 | 481.301 | 481.301 | 191.883 | 481.301 | 68.57 | 1.94x |
| `momc` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 394.334 | 394.334 | 394.334 | n/a | n/a | 60.57 (median-only) | 1.00x |
| `scntool` | `inix-linux-go` | warm | 15 | 100.0% | 5.057 | 7.265 | 7.265 | 4.740 | 7.265 | 99.41 | 6.70x |
| `scntool` | `inix-linux-go` | cold | 15 | 100.0% | 5.952 | 18.550 | 18.550 | 5.452 | 18.550 | 98.90 | 5.69x |
| `scntool` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 33.859 | 33.859 | 33.859 | n/a | n/a | 96.61 (median-only) | 1.00x |

### CLI Startup (`category: "ci-workloads"`, ceiling `500 ms`, `N=15` cold + `N=15` warm)

| Suite | Provider | Warmth | N | Pass | p50 (ms) | p95 (ms) | p99 (ms) | Min (ms) | Max (ms) | Score (0-100) |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `inix-cli-version` | `inix-linux-go` | warm | 15 | 100.0% | 4.741 | 5.471 | 5.471 | 4.137 | 5.471 | 98.99 |
| `inix-cli-version` | `inix-linux-go` | cold | 15 | 100.0% | 5.378 | 7.891 | 7.891 | 4.777 | 7.891 | 98.72 |
| `inix-cli-tool-help` | `inix-linux-go` | warm | 15 | 100.0% | 5.016 | 5.909 | 5.909 | 4.488 | 5.909 | 98.93 |
| `inix-cli-tool-help` | `inix-linux-go` | cold | 15 | 100.0% | 5.833 | 7.113 | 7.113 | 5.187 | 7.113 | 98.73 |

### Parity Reliability Rollup (`category: "reliability"`, `180 / 180` verified runs)

All 6 resource compilers achieved `30 / 30` (`100.0%`) pass rate across 15 cold and 15 warm runs (`180 / 180` total verified compiler executions): 5/6 byte-for-byte (`actool`, `coremlc`, `ibtool`, `metal`, `momc`); `scntool` canonical-content match on the empty-scene fixture (`INIXSCN1`), not raw `.scn` bytes.

## Reproducing Locally

Run the offline self-test suite (validates percentiles, composite scoring, failure accounting, cold/warm separation, path sanitisation, `fsync`/`fadvise` eviction, baseline disclosures, `dynacom.benchmark.v1` schema conformance, and checked-in oracle manifests):

```sh
python3 -I scripts/bench/computesdk_bench.py --self-test
```

Run the full benchmark suite against `inix` built from `HEAD` and write a fresh JSON snapshot:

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
