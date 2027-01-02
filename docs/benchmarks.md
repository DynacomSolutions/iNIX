# iNIX Benchmarks (ComputeSDK Structure)

iNIX publishes reproducible performance and reliability benchmarks aligned with the [ComputeSDK benchmark methodology](https://www.computesdk.com/methodology) and the open-source [`computesdk/benchmarks`](https://github.com/computesdk/benchmarks) scoring model (`benchmarks/sandbox/scoring.ts` and `types.ts`).

Raw benchmark snapshots live beside this document in [`docs/benchmarks/inix-computesdk-latest.json`](benchmarks/inix-computesdk-latest.json) and follow the unified `dynacom.benchmark.v1` JSON schema.

## Methodology

iNIX adopts the four ComputeSDK benchmark principles:

1. **One workload per target**: every Linux iNIX compiler runs the exact same Apple parity fixture as the verified Apple M3 Max Xcode 27.3 baseline ([`m3max-xcode27.3-baseline.json`](../apps/inix-parity-runner/Resources/fixtures/m3max-xcode27.3-baseline.json)).
2. **Multi-sample cold and warm separation**: each benchmark runs `N=15` cold invocations and `N=15` warm invocations sequentially (after 3 unmeasured warmups for the warm series). Cold runs evict binary and fixture pages with unprivileged `posix_fadvise(POSIX_FADV_DONTNEED)` before each iteration, and Python-backed compilers also pass `-B` (`PYTHONDONTWRITEBYTECODE=1`) during cold runs.
3. **Outcome-weighted composite scoring**: latency is never scored in isolation. Every compiler iteration verifies exact SHA-256 parity against the Xcode 27.3 oracle (`5/6` byte-for-byte for `actool`, `coremlc`, `ibtool`, `metal`, `momc`; canonical `INIXSCN1` content match for `scntool`). Any non-zero exit, timeout, or SHA-256 mismatch marks the iteration failed, excludes its duration from latency percentiles, and penalises the composite score proportionally.
4. **Raw JSON committed without cherry-picking**: every iteration duration, phase breakdown, SHA-256 digest, and tail outlier stays in the published JSON snapshot.

### Metric Directions

| Metric | Unit | Direction |
| :--- | :--- | :--- |
| Composite Score | `0-100` | Higher is better |
| Latency (`p50`, `p95`, `p99`, `min`, `max`, `mean`) | `ms` | Lower is better |
| Success Rate | `%` (`0.0-1.0` in JSON) | Higher is better |
| Speedup vs Apple M3 Max | `x` (`mac_ms / linux_p50_ms`) | Higher is better (`>= 1.00x` required by [PARITY-INVARIANT.md](PARITY-INVARIANT.md)) |

### Composite Score Formula

Each suite uses ComputeSDK's absolute latency-ceiling formula so scores do not shift when providers are added or removed:

```text
score(v)        = max(0.0, 100.0 * (1.0 - v / ceiling_ms))
timing_score    = 0.60 * score(median_ms) + 0.25 * score(p95_ms) + 0.15 * score(p99_ms)
composite_score = round(timing_score * success_rate * 100.0) / 100.0
```

- **Weights**: `60%` median (`p50`), `25%` `p95`, `15%` `p99`.
- **Ceilings**: `1000 ms` (`1 s`) for single-fixture Apple resource compilers (`compilers` and `reliability`), and `500 ms` for CLI startup workloads (`ci-workloads`).
- **Percentiles**: median uses the standard midpoint value; `p95` and `p99` use ComputeSDK's nearest-rank formula `ceil((p / 100) * N) - 1` clamped to `[0, N - 1]`. At `N=15`, `ceil(0.95 * 15) - 1 = 14` and `ceil(0.99 * 15) - 1 = 14`, so `p95` and `p99` both equal `max` (the worst run). Pass `--samples 20` or `--samples 100` to separate `p95` from `p99`.

### Categories and Suites

- `compilers`: `inix-compiler-actool`, `inix-compiler-coremlc`, `inix-compiler-ibtool`, `inix-compiler-metal`, `inix-compiler-momc`, `inix-compiler-scntool`
- `ci-workloads`: `inix-cli-version`, `inix-cli-tool-help`
- `reliability`: `inix-compiler-reliability` (aggregated cold + warm determinism and SHA-256 parity across all 6 compilers)

## Verified Results Snapshot

Measured from commit `c8d12fb2b12b` on Linux `x86_64` (AMD Ryzen Threadripper 3990X, 128 logical CPUs, 204.3 GiB RAM, Linux 7.2.14, Go 1.27.5, Python 3.14.10) against the checked-in Apple M3 Max macOS 27.3.1 / Xcode 27.3 (`27C47`) baseline. Full raw data: [`docs/benchmarks/inix-computesdk-latest.json`](benchmarks/inix-computesdk-latest.json).

### Resource Compilers (`category: "compilers"`, ceiling `1000 ms`, `N=15` cold + `N=15` warm)

| Compiler | Provider | Warmth | N | Pass | p50 (ms) | p95 (ms) | p99 (ms) | Min (ms) | Max (ms) | Score (0-100) | vs M3 Max |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `actool` | `inix-linux-python` | warm | 15 | 100.0% | 97.513 | 187.689 | 187.689 | 93.810 | 187.689 | 86.64 | 3.01x |
| `actool` | `inix-linux-python` | cold | 15 | 100.0% | 96.961 | 105.487 | 105.487 | 94.253 | 105.487 | 89.96 | 3.03x |
| `actool` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 293.955 | 293.955 | 293.955 | 293.955 | 293.955 | 70.60 | 1.00x |
| `coremlc` | `inix-linux-go` | warm | 15 | 100.0% | 6.226 | 13.698 | 13.698 | 5.291 | 13.698 | 99.08 | 6.68x |
| `coremlc` | `inix-linux-go` | cold | 15 | 100.0% | 6.305 | 69.967 | 69.967 | 5.625 | 69.967 | 96.82 | 6.59x |
| `coremlc` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 41.576 | 41.576 | 41.576 | 41.576 | 41.576 | 95.84 | 1.00x |
| `ibtool` | `inix-linux-go` | warm | 15 | 100.0% | 5.214 | 72.047 | 72.047 | 4.682 | 72.047 | 96.81 | 3.64x |
| `ibtool` | `inix-linux-go` | cold | 15 | 100.0% | 7.415 | 13.965 | 13.965 | 6.321 | 13.965 | 99.00 | 2.56x |
| `ibtool` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 18.983 | 18.983 | 18.983 | 18.983 | 18.983 | 98.10 | 1.00x |
| `metal` | `inix-linux-go` | warm | 15 | 100.0% | 7.372 | 9.207 | 9.207 | 6.483 | 9.207 | 99.19 | 6.15x |
| `metal` | `inix-linux-go` | cold | 15 | 100.0% | 9.014 | 81.960 | 81.960 | 7.522 | 81.960 | 96.18 | 5.03x |
| `metal` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 45.301 | 45.301 | 45.301 | 45.301 | 45.301 | 95.47 | 1.00x |
| `momc` | `inix-linux-python` | warm | 15 | 100.0% | 94.963 | 104.314 | 104.314 | 91.647 | 104.314 | 90.13 | 4.15x |
| `momc` | `inix-linux-python` | cold | 15 | 100.0% | 98.688 | 109.167 | 109.167 | 90.899 | 109.167 | 89.71 | 4.00x |
| `momc` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 394.334 | 394.334 | 394.334 | 394.334 | 394.334 | 60.57 | 1.00x |
| `scntool` | `inix-linux-go` | warm | 15 | 100.0% | 5.503 | 6.151 | 6.151 | 4.753 | 6.151 | 99.42 | 6.15x |
| `scntool` | `inix-linux-go` | cold | 15 | 100.0% | 6.440 | 19.625 | 19.625 | 5.594 | 19.625 | 98.83 | 5.26x |
| `scntool` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 33.859 | 33.859 | 33.859 | 33.859 | 33.859 | 96.61 | 1.00x |

> Note: The Apple M3 Max Xcode 27.3 baseline records 3-run warm medians including `xcrun` invocation overhead. Its `p95` and `p99` entries equal the published median because individual Mac iteration timings are not stored in the v1.1.6 hardware baseline fixture.

### CLI Startup (`category: "ci-workloads"`, ceiling `500 ms`, `N=15` cold + `N=15` warm)

| Suite | Provider | Warmth | N | Pass | p50 (ms) | p95 (ms) | p99 (ms) | Min (ms) | Max (ms) | Score (0-100) |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `inix-cli-version` | `inix-linux-go` | warm | 15 | 100.0% | 5.181 | 6.553 | 6.553 | 4.458 | 6.553 | 98.85 |
| `inix-cli-version` | `inix-linux-go` | cold | 15 | 100.0% | 5.468 | 7.340 | 7.340 | 4.989 | 7.340 | 98.76 |
| `inix-cli-tool-help` | `inix-linux-go` | warm | 15 | 100.0% | 5.239 | 6.288 | 6.288 | 4.767 | 6.288 | 98.87 |
| `inix-cli-tool-help` | `inix-linux-go` | cold | 15 | 100.0% | 6.036 | 8.668 | 8.668 | 5.617 | 8.668 | 98.58 |

### Parity Reliability Rollup (`category: "reliability"`, `180 / 180` verified runs)

All 6 resource compilers achieved `30 / 30` (`100.0%`) SHA-256 parity pass rate across 15 cold and 15 warm runs (`180 / 180` total verified compiler executions).

## Reproducing Locally

Run the offline self-test suite (validates percentiles, composite scoring, failure accounting, cold/warm separation, `dynacom.benchmark.v1` schema conformance, and checked-in oracle manifests):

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
