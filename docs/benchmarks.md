# iNIX Benchmarks: Standardised Apple/macOS/iOS Build Suite & ComputeSDK Structure

iNIX publishes reproducible Apple/macOS/iOS build, compiler parity, storage I/O, compute, and reliability benchmarks aligned with the [ComputeSDK benchmark methodology](https://www.computesdk.com/methodology) and the open-source [`computesdk/benchmarks`](https://github.com/computesdk/benchmarks/tree/master) repository (branch `master`).

Raw benchmark snapshots live beside this document in the unified `dynacom.benchmark.v1` JSON schema:

- Unified 17-suite snapshot: [`docs/benchmarks/inix-computesdk-latest.json`](benchmarks/inix-computesdk-latest.json)
- Focused Apple/macOS/iOS platforms snapshot (9 Apple suites + platform matrix): [`docs/benchmarks/inix-apple-platforms-latest.json`](benchmarks/inix-apple-platforms-latest.json)

## Headline Results (`2027-01-02T13:25:36Z`, Commit `d146223a7cfe`, `git_dirty=false`)

- **End-to-End Apple App & Mach-O Build (iNIX Linux vs GitHub macOS Xcode 26.6)**:
  - **GitHub-Hosted `ubuntu-latest` (iNIX x86-64)**: build+sign median `352.320 ms` (**3.37x faster** than GitHub `macos-26-arm64` Xcode `1,185.595 ms`); build+sign+execute median `396.090 ms` (**3.06x faster**, ComputeSDK score **91.96/100** vs **74.00/100**).
  - **GitHub-Hosted `ubuntu-24.04-arm` (iNIX ARM64, native `dxrun`)**: build+sign median `474.190 ms` (**2.50x faster**); build+sign+execute median `490.020 ms` (**2.48x faster**, score **90.11/100**); native ARM64 execute `15.831 ms` (**1.82x faster** than macOS loader `28.826 ms`).
  - **iNIX Local Linux (`x86_64`)**: warm build+sign `594.203 ms` (**2.00x faster** than GitHub macOS Xcode; total `666.529 ms`, score **86.41/100**); cold clean build+sign `1,029.575 ms` (**1.15x faster** than warm GitHub macOS Xcode).
  - **Apple `.app` Bundle Incremental Rebuild (single C edit)**: median `166.519 ms` (build+sign `94.811 ms`, score **96.63/100**) — **3.95x faster** than clean warm (`657.661 ms`) and **6.45x faster** than clean cold (`1,074.867 ms`).
- **Apple Resource Compilers (6/6 Native Compilers, Parity-Verified)**:
  - iNIX Local Linux (`x86_64`, N=15 warm): **3.87x–10.24x faster** than Apple M3 Max Xcode 27.3.
  - GitHub-Hosted `ubuntu-latest` Public CI (N=5 warm): **7.72x–18.23x faster** than Apple M3 Max Xcode 27.3.
- **macOS CI Platform Cost Savings (Published Rates, Retrieved `2027-01-02`)**:
  - GitHub `ubuntu-latest` 2-core private-repo SKU (`$6.00 / 1,000 mins`) vs GitHub `macos-latest` (`$62.00 / 1,000 mins`): **90.3% lower per-minute rate** (`10.33x`); `ubuntu-24.04-arm` 2-core private-repo SKU (`$5.00 / 1,000 mins`) is **91.9% lower** (`12.40x`). Note: measured run `52330388366` executed on a public repository, where GitHub standard Linux runners provide 4 vCPU / 16 GB rather than the 2 vCPU / 8 GB private-repo SKU.
  - GitHub `ubuntu-latest` (`$6.00 / 1,000 mins`) vs Codemagic Mac mini M4 (`$114.00 / 1,000 mins`) and CircleCI `m4pro.medium` (`$120.00 / 1,000 mins`): **94.7%–95.0% lower per-minute rate** (`19.0x–20.0x`), with zero 24-hour Apple Dedicated Host lock-in.
- **Reliability**: **415 / 415 (`100.0%`)** verified local runs across all 15 measured local suites (`0` failures, `0` parity mismatches).

## 1. End-to-End Apple App & Mach-O Build Pipeline (`inix-apple-app-e2e-build`, Ceiling `5,000 ms`)

Measures the same multi-language Apple ARM64 source workload (`scripts/benchmark/xcode-vs-inix/`, workload SHA-256 `ec55e090a4a4b641df08ef9eee9fb3ca4eb5cfe5b6aec78d3376b8e7734041bd`): C + Objective-C compile, Swift compile, Mach-O ARM64 link, `Assets.xcassets` to `Assets.car` resource compile, ad-hoc Mach-O `codesign` + strict verify, and ARM64 execution verifying pixel checksum `c39a48b70e223005` and `AccentColor #3366ccff`.

**Key comparison disclosures:**
- **Swift compilation mode:** Native macOS compiles standard Swift linking `libswiftCore` under Xcode 26.6 (`17F113`) and runs under the macOS loader; Linux compiles Embedded Swift (`-enable-experimental-feature Embedded`) into a freestanding ARM64 Mach-O executed under `dxrun` (QEMU user-mode on `x86_64`, native on `arm64`).
- **Runner hardware:** The runners use different hardware. Public-repository GitHub-hosted standard Linux runners (`ubuntu-latest`, `ubuntu-24.04-arm`) provide 4 vCPU / 16 GB per [GitHub's runner reference](https://docs.github.com/en/actions/reference/runners/github-hosted-runners) (run `52330388366` did not log CPU counts directly), whereas the paid per-minute rates in Section 3 are for GitHub's 2 vCPU / 8 GB private-repo SKUs.
- **Timestamps:** GitHub-hosted measurements come verbatim from live workflow run [52330388366](https://github.com/DynacomSolutions/iNIX/actions/runs/52330388366) (`benchmark-xcode-vs-inix.yml`, commit `bb8397b77ac7`, `N=5` clean builds after 1 warmup). Per-sample timestamps were not recorded in the uploaded run artefacts (`timestamp_utc: null`); `2026-12-28T15:52:52Z`–`2026-12-28T15:52:54Z` are the GitHub Actions job completion times. Local Linux measurements ran on `2027-01-02T13:25:36Z` at commit `d146223a7cfe` (`N=5` cold + `N=5` warm).

| Runner / Provider | Warmth | N | Pass | Clang (ms) | Swift (ms) | Link (ms) | Resources (ms) | Sign (ms) | Build+Sign (ms) | Execute (ms) | Total p50 (ms) | p95 (ms) | Score (0-100) | Build vs Xcode |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `github-ubuntu-latest-inix-x86_64` | warm | 5 | 100.0% | 37.586 | 229.249 | 7.648 | 41.726 | 36.539 | 352.320 | 43.761 | 396.090 | 411.459 | 91.96 | 3.37x |
| `github-ubuntu-24.04-arm-inix-arm64` | warm | 5 | 100.0% | 36.629 | 328.425 | 7.297 | 67.140 | 36.188 | 474.190 | 15.831 | 490.020 | 500.846 | 90.11 | 2.50x |
| `inix-local-linux-x86_64` | warm | 5 | 100.0% | 58.255 | 388.417 | 10.901 | 77.482 | 59.660 | 594.203 | 69.827 | 666.529 | 698.473 | 86.41 | 2.00x |
| `inix-local-linux-x86_64` | cold | 5 | 100.0% | 137.950 | 400.907 | 49.356 | 222.478 | 221.083 | 1029.575 | 81.516 | 1112.873 | 1154.357 | 77.41 | 1.15x |
| `github-macos-26-arm64-xcode` | warm | 5 | 100.0% | 72.944 | 496.450 | 100.208 | 463.851 | 35.222 | 1185.595 | 28.826 | 1212.991 | 1430.863 | 74.00 | 1.00x |

### Apple `.app` Bundle Assembly & Incremental Rebuild (`inix-apple-app-bundle-pipeline`, Ceiling `5,000 ms`)

Assembles a full `BenchmarkApp.app` bundle (`Contents/MacOS/BenchmarkApp`, `Contents/Info.plist`, `Contents/PkgInfo`, `Contents/Resources/Assets.car`), signs the Mach-O executable ad-hoc, verifies signature + `Assets.car` + bundle SHA-256, and executes the bundle binary under `dxrun`. Incremental rebuilds modify only `main.c` and reuse unchanged `pixel.o`, `palette.o`, `Assets.car`, `Info.plist`, and `PkgInfo`.

| Mode | Provider | Warmth | N | Pass | Build+Bundle+Sign (ms) | Execute (ms) | Total p50 (ms) | p95 (ms) | Score (0-100) | Speedup |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| Incremental rebuild (1 C edit) | `inix-local-linux-x86_64:incremental` | warm | 5 | 100.0% | 94.811 | 72.697 | 166.519 | 171.813 | 96.63 | 3.95x vs warm / 6.45x vs cold |
| Clean `.app` build | `inix-local-linux-x86_64` | warm | 5 | 100.0% | 583.759 | 70.855 | 657.661 | 669.031 | 86.76 | 1.00x clean warm |
| Clean `.app` build | `inix-local-linux-x86_64` | cold | 5 | 100.0% | 991.993 | 77.259 | 1074.867 | 1115.027 | 78.18 | Cold `POSIX_FADV_DONTNEED` |

## 2. Apple Resource Compilers (`category: "compilers"`, Ceiling `1,000 ms`, Multi-Provider)

Every local iteration verifies parity against the Xcode 27.3 oracle (`5/6` byte-for-byte SHA-256; `scntool` canonical-content SHA-256 on the empty-scene fixture `INIXSCN1`, not raw `.scn` bytes).

| Compiler | Provider | Warmth | N | Pass | p50 (ms) | p95 (ms) | p99 (ms) | Min (ms) | Max (ms) | Score (0-100) | vs M3 Max |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `actool` | `inix-linux-python` | warm | 15 | 100.0% | 75.900 | 77.218 | 77.218 | 72.088 | 77.218 | 92.36 | 3.87x |
| `actool` | `inix-linux-python` | cold | 15 | 100.0% | 217.245 | 234.633 | 234.633 | 211.347 | 234.633 | 77.58 | 1.35x |
| `actool` | `github-ubuntu-latest-ci` | warm | 5 | 100.0% | 38.095 | n/a | n/a | n/a | n/a | 96.19 (median-only) | 7.72x |
| `actool` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 293.955 | n/a | n/a | n/a | n/a | 70.60 (median-only) | 1.00x |
| `coremlc` | `inix-linux-go` | warm | 15 | 100.0% | 4.061 | 4.804 | 4.804 | 3.676 | 4.804 | 99.56 | 10.24x |
| `coremlc` | `inix-linux-go` | cold | 15 | 100.0% | 5.587 | 9.905 | 9.905 | 4.728 | 9.905 | 99.27 | 7.44x |
| `coremlc` | `github-ubuntu-latest-ci` | warm | 5 | 100.0% | 2.281 | n/a | n/a | n/a | n/a | 99.77 (median-only) | 18.23x |
| `coremlc` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 41.576 | n/a | n/a | n/a | n/a | 95.84 (median-only) | 1.00x |
| `ibtool` | `inix-linux-go` | warm | 15 | 100.0% | 4.000 | 5.080 | 5.080 | 3.625 | 5.080 | 99.56 | 4.75x |
| `ibtool` | `inix-linux-go` | cold | 15 | 100.0% | 4.844 | 5.909 | 5.909 | 4.403 | 5.909 | 99.47 | 3.92x |
| `ibtool` | `github-ubuntu-latest-ci` | warm | 5 | 100.0% | 2.309 | n/a | n/a | n/a | n/a | 99.77 (median-only) | 8.22x |
| `ibtool` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 18.983 | n/a | n/a | n/a | n/a | 98.10 (median-only) | 1.00x |
| `metal` | `inix-linux-go` | warm | 15 | 100.0% | 5.224 | 5.723 | 5.723 | 4.842 | 5.723 | 99.46 | 8.67x |
| `metal` | `inix-linux-go` | cold | 15 | 100.0% | 6.273 | 6.973 | 6.973 | 5.706 | 6.973 | 99.34 | 7.22x |
| `metal` | `github-ubuntu-latest-ci` | warm | 5 | 100.0% | 3.277 | n/a | n/a | n/a | n/a | 99.67 (median-only) | 13.82x |
| `metal` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 45.301 | n/a | n/a | n/a | n/a | 95.47 (median-only) | 1.00x |
| `momc` | `inix-linux-python` | warm | 15 | 100.0% | 76.281 | 83.445 | 83.445 | 72.855 | 83.445 | 92.09 | 5.17x |
| `momc` | `inix-linux-python` | cold | 15 | 100.0% | 163.527 | 173.714 | 173.714 | 155.744 | 173.714 | 83.24 | 2.41x |
| `momc` | `github-ubuntu-latest-ci` | warm | 5 | 100.0% | 40.824 | n/a | n/a | n/a | n/a | 95.92 (median-only) | 9.66x |
| `momc` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 394.334 | n/a | n/a | n/a | n/a | 60.57 (median-only) | 1.00x |
| `scntool` | `inix-linux-go` | warm | 15 | 100.0% | 4.915 | 10.185 | 10.185 | 3.752 | 10.185 | 99.30 | 6.89x |
| `scntool` | `inix-linux-go` | cold | 15 | 100.0% | 5.833 | 10.015 | 10.015 | 4.529 | 10.015 | 99.25 | 5.80x |
| `scntool` | `github-ubuntu-latest-ci` | warm | 5 | 100.0% | 2.236 | n/a | n/a | n/a | n/a | 99.78 (median-only) | 15.14x |
| `scntool` | `apple-m3max-xcode27.3` | warm | 3 | 100.0% | 33.859 | n/a | n/a | n/a | n/a | 96.61 (median-only) | 1.00x |

## 3. iNIX Anywhere vs macOS CI Platform Cost & Spec Matrix (`2027-01-02`)

**Honesty policy**: Platforms with live executed runs are tagged **`measured_live`** (exact run URL, commit SHA, capture timestamp, and raw timings). Platforms we did not execute on are tagged **`published_specs_and_pricing`** with verified official source URLs (retrieved `2027-01-02`) and explicit `latency_ms: null` (`n/a`) — latency is never invented for unmeasured platforms.

| Platform / SKU | OS | iNIX? | Status | Hardware Specs | USD / min | USD / 1,000 mins | Minimum Commitment / Billing Notes | Official Source |
| :--- | :--- | :--- | :--- | :--- | ---: | ---: | :--- | :--- |
| Self-Hosted Linux (Runwarden Ref) | Linux | Yes | `measured_live` (runner ref) | 4 vCPU / 4.0 GiB Linux k3s pod | $0.0000 | $0.00 | No metered SaaS CI surcharge; cluster compute/power only | Self-hosted reference |
| GitHub Actions `ubuntu-24.04-arm` | Linux | Yes | `measured_live` + Pricing | 2 vCPU ARM64, 8 GB RAM (private SKU; public repos get 4 vCPU / 16 GB) | $0.0050 | $5.00 | Per-minute (rounded up/job); free on public repos | [GitHub Actions Pricing](https://docs.github.com/en/billing/reference/actions-runner-pricing) |
| GitHub Actions `ubuntu-latest` | Linux | Yes | `measured_live` + Pricing | 2 vCPU x86_64, 8 GB RAM (private SKU; public repos get 4 vCPU / 16 GB) | $0.0060 | $6.00 | Per-minute (rounded up/job); free on public repos | [GitHub Actions Pricing](https://docs.github.com/en/billing/reference/actions-runner-pricing) |
| Bitrise `macOS Medium` | macOS | No | `published_specs_and_pricing` | M4 Medium (5 CPU, 6 GB) / M2 Pro Med (4 CPU, 6 GB) | $0.0072 | $7.20 | Published per-minute unit rate; Hobby free w/ PAYG cap, Starter $89–$99/mo | [Bitrise Pricing](https://bitrise.io/pricing) |
| Apple Xcode Cloud (Tier 1) | macOS | No | `published_specs_and_pricing` | Apple-managed cloud macOS (specs unpublished) | $0.0083 | $8.33 | $49.99/mo for 100 hrs (+$99/yr Dev Program); 25 hrs free | [Apple Xcode Cloud](https://developer.apple.com/xcode-cloud/) |
| AWS EC2 `mac2.metal` | macOS | No | `published_specs_and_pricing` | Apple M1 (8-core, 16 GiB RAM, 10 Gbps) | $0.0108 | $10.83 | **24-hr min allocation ($15.60)**; $0.650/hr us-east-1 (~$475/mo continuous, EBS extra) | [AWS EC2 Dedicated Hosts Pricing](https://aws.amazon.com/ec2/dedicated-hosts/pricing/) |
| Bitrise `macOS 4Large` (M4 Pro) | macOS | No | `published_specs_and_pricing` | M4 Pro Large (7 CPU @ 4.52 GHz, 27 GB RAM) | $0.0144 | $14.40 | Published per-minute rate (4X Large $0.0293/min); Pro $200–$218/mo | [Bitrise Pricing](https://bitrise.io/pricing) |
| AWS EC2 `mac2-m2.metal` | macOS | No | `published_specs_and_pricing` | Apple M2 (8-core, 24 GiB RAM, 10 Gbps) | $0.0146 | $14.63 | **24-hr min allocation ($21.07)**; $0.878/hr us-east-1 (~$641/mo continuous, EBS extra) | [AWS EC2 Dedicated Hosts Pricing](https://aws.amazon.com/ec2/dedicated-hosts/pricing/) |
| AWS EC2 `mac2-m2pro.metal` | macOS | No | `published_specs_and_pricing` | Apple M2 Pro (12-core, 32 GiB RAM, 10 Gbps) | $0.0260 | $26.00 | **24-hr min allocation ($37.44)**; $1.560/hr us-east-1 (~$1,139/mo continuous, EBS extra) | [AWS EC2 Dedicated Hosts Pricing](https://aws.amazon.com/ec2/dedicated-hosts/pricing/) |
| GitHub Actions `macos-latest` | macOS | No | `measured_live` + Pricing | 3–4 core Apple Silicon (M1/M2) or Intel, 7–14 GiB | $0.0620 | $62.00 | Per-minute (rounded up/job); free on public repos (10.33x `ubuntu-latest`) | [GitHub Actions Pricing](https://docs.github.com/en/billing/reference/actions-runner-pricing) |
| GitHub Actions `macos_l` (12-core) | macOS | No | `published_specs_and_pricing` | 12-core Intel macOS larger runner, 30 GiB RAM | $0.0770 | $77.00 | Per-minute; no free tier for larger runners | [GitHub Actions Pricing](https://docs.github.com/en/billing/reference/actions-runner-pricing) |
| Codemagic Mac mini M2 (PAYG) | macOS | No | `published_specs_and_pricing` | Apple M2 Mac mini (fixed unlimited $3,990/yr) | $0.0950 | $95.00 | PAYG per-minute (250 free M2 mins/mo); extra concurrency $49/mo | [Codemagic Pricing](https://codemagic.io/pricing/) |
| GitHub Actions `macos_xl` (M2 Pro) | macOS | No | `published_specs_and_pricing` | 5-core Apple M2 Pro larger runner, 14 GiB RAM | $0.1020 | $102.00 | Per-minute; no free tier for larger runners (17.00x `ubuntu-latest`) | [GitHub Actions Pricing](https://docs.github.com/en/billing/reference/actions-runner-pricing) |
| Codemagic Mac mini M4 (PAYG) | macOS | No | `published_specs_and_pricing` | Apple M4 Mac mini (fixed $5,400/yr; M4 Max $9,000/yr) | $0.1140 | $114.00 | PAYG per-minute; extra concurrency $49/mo (19.00x `ubuntu-latest`) | [Codemagic Pricing](https://codemagic.io/pricing/) |
| CircleCI `m4pro.medium` | macOS | No | `published_specs_and_pricing` | Apple M4 Pro VM (6 vCPU, 28 GB RAM) | $0.1200 | $120.00 | 200 credits/min @ $0.0006/credit (30k free credits/mo, per-second billing) | [CircleCI Price List](https://circleci.com/pricing/price-list/) |
| CircleCI `m4pro.large` | macOS | No | `published_specs_and_pricing` | Apple M4 Pro VM (12 vCPU, 56 GB RAM) | $0.2400 | $240.00 | 400 credits/min @ $0.0006/credit (30k free credits/mo, per-second billing) | [CircleCI Price List](https://circleci.com/pricing/price-list/) |

## 4. Methodology & Scoring Disclosures

Each suite uses ComputeSDK's absolute latency-ceiling formula so scores never shift when providers are added or removed:

```text
score(v)        = max(0.0, 100.0 * (1.0 - v / ceiling_ms))
timing_score    = 0.60 * score(median_ms) + 0.25 * score(p95_ms) + 0.15 * score(p99_ms)
composite_score = round(timing_score * success_rate * 100.0) / 100.0
```

- **Weights**: `60%` median (`p50`), `25%` `p95`, `15%` `p99`.
- **Ceilings**:
  - `500 ms`: `inix-cli-version`, `inix-cli-tool-help`, `inix-compute-cmd-spawn`.
  - `1,000 ms`: 6 Apple resource compilers, `inix-fs-sequential-io`, `inix-fs-small-files`, `inix-compute-concurrent-burst`, `inix-compute-cpu-throughput`, `inix-compiler-reliability`.
  - `5,000 ms`: `inix-apple-app-e2e-build`, `inix-apple-app-bundle-pipeline`, Runwarden `runner-cpu-compute`.
  - `15,000 ms`: Runwarden `runner-filesystem-io`, `runner-build-warm-cold`.
  - `inix-suite-reliability` rollup: `methodology.ceiling_ms: null` (`ceiling_mode: "mixed"`), with every row carrying its source `ceiling_ms` (`500`, `1000`, or `5000`).
- **Percentile methods**: Local iNIX and Apple E2E suites use untrimmed nearest-rank (`ceil((p/100)*N)-1`, midpoint for median). Runwarden uses untrimmed linear interpolation (R type 7 / `PERCENTILE.INC`). Upstream ComputeSDK's shared helper uses nearest-rank with 5% end-trimming.
- **Cold cache separation**: Cold runs flush binaries/fixtures with `fsync`, advise unprivileged `posix_fadvise(POSIX_FADV_DONTNEED)` (verified with Linux `mincore(2)` on sequential I/O), and pass `python3 -B -X pycache_prefix=<empty-dir> -I` for Python tools. Warm storage writes omit `fsync` (`warm_write_fsync: false`).
- **Multi-provider timestamps & median-only disclosures**:
  - **iNIX Local Linux (`x86_64`)**: live capture `2027-01-02T13:25:36Z`, commit `d146223a7cfe`, `git_dirty=false`, `inix_bin_external=false`, Linux 7.2.15, AMD Ryzen Threadripper PRO 5995WX (128 logical CPUs), 251.5 GiB RAM, `xfs`, Go 1.27.5, Python 3.14.10.
  - **GitHub Actions Run 52330388366 (E2E Xcode vs iNIX)**: `2026-12-28T15:52:52Z`–`15:52:54Z`, commit `bb8397b77ac7`, full `N=5` raw samples for `macos-26-arm64`, `ubuntu-latest`, and `ubuntu-24.04-arm`.
  - **GitHub Actions Run 53188468551 (Public CI Compilers)**: `2027-01-01T19:34:13Z`, commit `3766dc293f1a`, 5-run warm medians (`min`/`max`/`mean`/`p95`/`p99` are `null`, rendered `n/a`, score labelled `median-only`).
  - **Apple M3 Max (Xcode 27.3 `27C47`)**: checked-in 3-run warm medians ([`m3max-xcode27.3-baseline.json`](../apps/inix-parity-runner/Resources/fixtures/m3max-xcode27.3-baseline.json)), `captured_at: null` (capture date not recorded in baseline fixture), `median-only` (`n/a` tail stats); Mac `actool` also writes a partial `Info.plist`.
  - **Runwarden Controlled Execution (4 vCPU / 4.0 GiB)**: `2027-01-02T10:45:42Z`, cgroup-verified Linux k3s runner pod (`dynacom.benchmark.v1`).

## 5. Local CLI, Storage I/O, Compute & Reliability Suites (415 / 415 Passed)

### CLI Startup & Compute / Command Execution (`category: "ci-workloads"`)

| Suite | Provider | Warmth | Ceiling (ms) | N | Pass | p50 (ms) | p95 (ms) | Min (ms) | Max (ms) | Score (0-100) | Throughput / Notes |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| `inix-cli-version` | `inix-linux-go` | warm | 500 | 15 | 100.0% | 3.883 | 4.253 | 3.421 | 4.253 | 99.19 | `inix version --json` (exit code + JSON check) |
| `inix-cli-version` | `inix-linux-go` | cold | 500 | 15 | 100.0% | 5.168 | 5.828 | 3.970 | 5.828 | 98.91 | `POSIX_FADV_DONTNEED` advised before each run |
| `inix-cli-tool-help` | `inix-linux-go` | warm | 500 | 15 | 100.0% | 4.051 | 5.561 | 3.613 | 5.561 | 99.07 | `inix tool --help` (exit code + output check) |
| `inix-cli-tool-help` | `inix-linux-go` | cold | 500 | 15 | 100.0% | 4.791 | 6.297 | 4.429 | 6.297 | 98.92 | `POSIX_FADV_DONTNEED` advised before each run |
| `inix-compute-cmd-spawn` | `inix-linux-go` | warm | 500 | 15 | 100.0% | 43.860 | 75.281 | 35.967 | 75.281 | 88.71 | 228.00 cmds/s (10 spawns/iter, exit code + JSON check) |
| `inix-compute-cmd-spawn` | `inix-linux-go` | cold | 500 | 15 | 100.0% | 48.647 | 66.089 | 45.177 | 66.089 | 88.88 | 205.56 cmds/s (`POSIX_FADV_DONTNEED` before every spawn) |
| `inix-compute-concurrent-burst` | `inix-linux-mixed` | warm | 1000 | 15 | 100.0% | 82.613 | 89.125 | 79.516 | 89.125 | 91.48 | All 6 compilers in parallel + 6/6 SHA-256 parity |
| `inix-compute-concurrent-burst` | `inix-linux-mixed` | cold | 1000 | 15 | 100.0% | 226.605 | 241.988 | 215.779 | 241.988 | 76.72 | Cold 6-compiler parallel burst + 6/6 SHA-256 parity |
| `inix-compute-cpu-throughput` | `inix-linux-cpu` | warm | 1000 | 15 | 100.0% | 46.194 | 47.181 | 45.604 | 47.181 | 95.34 | 1,835.28 MiB/s 1T SHA-256, 203.14 MiB/s zlib, 14,128.04 MiB/s 8T |
| `inix-compute-cpu-throughput` | `inix-linux-cpu` | cold | 1000 | 15 | 100.0% | 56.178 | 72.663 | 55.078 | 72.663 | 93.72 | Cold disk reload + 1,829.83 MiB/s 1T SHA-256, 203.41 MiB/s zlib, 13,775.29 MiB/s 8T |

### Filesystem & Storage I/O (`category: "storage-cache"`, Ceiling `1,000 ms`, Detected `xfs`)

| Suite | Provider | Warmth | N | Pass | p50 (ms) | p95 (ms) | Min (ms) | Max (ms) | Score (0-100) | Throughput / Notes |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| `inix-fs-sequential-io` | `inix-linux-fs` | warm | 15 | 100.0% | 11.188 | 11.471 | 10.654 | 11.471 | 98.87 | 16 MiB buffered write (8,134.21 MiB/s) / raw read (1,779.76 MiB/s; SHA-256 timed separately) |
| `inix-fs-sequential-io` | `inix-linux-fs` | cold | 15 | 100.0% | 16.165 | 18.334 | 15.444 | 18.334 | 98.30 | `fsync` + double `POSIX_FADV_DONTNEED` (`mincore` verified; write 4,259.85 MiB/s, raw read 1,381.33 MiB/s) |
| `inix-fs-small-files` | `inix-linux-fs` | warm | 15 | 100.0% | 17.258 | 17.874 | 15.933 | 17.874 | 98.25 | 200x4 KiB create/stat/read/unlink (46,355.31 ops/s, all 200 files SHA-256 verified) |
| `inix-fs-small-files` | `inix-linux-fs` | cold | 15 | 100.0% | 99.486 | 112.238 | 94.007 | 112.238 | 89.54 | Per-file `fsync` + `POSIX_FADV_DONTNEED` (8,041.33 ops/s, all 200 files SHA-256 verified) |

### Runwarden Controlled Execution Baselines (4 vCPU / 4.0 GiB Runner Pod)

| Suite | Ceiling (ms) | N | Pass | p50 (ms) | p95 (ms) | p99 (ms) | Min (ms) | Max (ms) | Score (0-100) | Notes |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| `runner-cpu-compute` | 5,000 | 10 | 100.0% | 170.863 | 263.1683 | 315.8097 | 167.208 | 328.970 | 95.69 | 561.85 MB/s multi-worker SHA-256 + zlib |
| `runner-filesystem-io` | 15,000 | 10 | 100.0% | 989.579 | 1,055.4337 | 1,069.9395 | 883.271 | 1,073.566 | 93.21 | 129.35 MB/s (64 MiB write/fsync/evict/read + 500 small files) |
| `runner-build-warm-cold` (cold) | 15,000 | 5 | 100.0% | 318.553 | 334.6410 | 336.1578 | 316.432 | 336.537 | 97.83 | Cold build, archive/extract, and unittest |
| `runner-build-warm-cold` (warm) | 15,000 | 5 | 100.0% | 12.662 | 12.8828 | 12.9102 | 12.183 | 12.917 | 99.91 | 25.16x speedup vs cold |

### ComputeSDK Upstream Reference Classification (46 / 46 Tests, 100% Classified)

All 46 upstream `benchmarks/**/*.bench.ts` tests on [`github.com/computesdk/benchmarks`](https://github.com/computesdk/benchmarks/tree/master) (`master`, audited `2027-01-02`) are classified in [`docs/benchmarks/inix-computesdk-latest.json`](benchmarks/inix-computesdk-latest.json):

- **2 / 46 (`4.35%`) `measured_equivalent`**: `cpu.bench.ts`, `rootfs.bench.ts`
- **12 / 46 (`26.09%`) `measured_partial_analogue`**: `dax`, `sandbox-cpu-burst`, `sandbox-fs-io`, `sandbox-fs-api`, `sandbox-reliability`, `sandbox-ci-capabilities`, `os-capabilities`, `storage`, `storage-cold-start`, `storage-concurrency`, `storage-range-reads`, `provider-weekly-composite`
- **16 / 46 (`34.78%`) `runwarden_scope_not_measured`**: runner/orchestration lifecycle tests (CRIU, snapshots, pause/resume, volume fork, fleet burst TTI, soak) not currently measured
- **16 / 46 (`34.78%`) `non_applicable`**: cloud headless browser, web scraping, and third-party LLM gateway benchmarks

## Reproducing Locally

Run offline self-tests (validates ComputeSDK scoring, score recomputation across all suites, Runwarden & mixed-ceiling reliability rows, run `52330388366` raw samples, `platform_comparisons` honesty & pricing math, 46/46 classification, and checked-in JSON snapshots):

```sh
python3 -I scripts/bench/computesdk_bench.py --self-test
python3 -I scripts/bench/apple_platform_bench.py --self-test
python3 -I scripts/benchmark/xcode-vs-inix/selftest.py
```

Run the unified 17-suite benchmark against `inix` built from `HEAD` (pass `--toolchain-dir <dir>` if Swift/clang/QEMU are staged outside `PATH`, or `--skip-local-apple-e2e` to include verified CI run `52330388366` without running local Swift builds):

```sh
python3 -I scripts/bench/computesdk_bench.py \
  --samples 15 \
  --apple-e2e-samples 5 \
  --output docs/benchmarks/inix-computesdk-latest.json
```

Run the M3 Max Xcode 27.3 CI parity and `>= 1.0x` performance gate:

```sh
python3 -I scripts/ci/verify_m3max_oracle_parity.py --samples 5 --perf-gate
```
