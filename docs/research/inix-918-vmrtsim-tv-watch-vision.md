# 10.INIX-918: vm-runtime-sim-run on the tvOS, watchOS and visionOS simulators

This row finishes 10.INIX-772. The harness `scripts/darwinuser/vmrtsim772.py run` runs `tvos`, `watchos` and `xros` on Linux under dxrun against the 27.0 simulator runtimes from the public Cirrus Xcode 27.1 image. All three platforms passed on `main` (commit `41acf819ad`, CI run `47247125302`, job `144763318021`), and `vm-runtime-sim-run` is retired from `.github/workflows/runtime-sim.yml` and `RETAINED`.

## Runtimes in the CI inputs

`scripts/ci/simrt-inputs.sh` is a recipe with its own artefact for each platform (`ci/inix-simrt-PLATFORM-inputs`), built in parallel by the
matrix job `simrt` of `.github/workflows/consumer-setup.yml`. The iOS recipe `scripts/ci/simroot-inputs.sh` is unchanged, so its key and
artefact stay. The runtimes come from the public Cirrus Xcode 27.1 image through `fetchsim.sh`, with no Apple login.

| Platform | Asset | dmg | Bytes | SHA-256 |
|---|---|---|---|---|
| tvOS 27.0 (24J360) | `com_apple_MobileAsset_appleTVOSSimulatorRuntime/f6a3a9321156c52c0d245f50953d9867b2b139ab.asset` | `043-16887-522.dmg` | 3697822545 | `273a25b0...2865` |
| watchOS 27.0 (24R362) | `com_apple_MobileAsset_watchOSSimulatorRuntime/3f39f470a745ea5cc62fc1967054b0dcf8fb0875.asset` | `043-15869-561.dmg` | 3814435665 | `efa0ed26...9798` |
| visionOS 27.0 (24M362) | `com_apple_MobileAsset_xrOSSimulatorRuntime/870e651c5b56773428623ecc15e770d0886a390b.asset` | `043-16907-552.dmg` | 7480076129 | `afb1f311...93c2` |

- Asset ids and sizes come from the asset catalogue (`docs/research/artifacts/inix-441-runtime-slices.json`, images/27.1) and the 673 and 674 docs.
  The self-test checks them against the catalogue and against the builds in `vmrtsim772.py`.
- The build checks the byte size and, where pinned, the SHA-256 before it unpacks. For tvOS and visionOS the SHA-256 was never read on a
  host. The first build prints `simrt: WARNING ... sha256 <value> is not pinned yet`. Pin that value in the script (the key then changes and
  the runtime builds again, once).
- The shared cache stays as Apple ships it (`FETCHSIM_NO_PATCH=1`), as in 10.INIX-674.
- A pull puts each root in the `.simruntime` layout (`scripts/ci/simroot-layout.sh`) and prints `VMRTSIM_ROOTS`.
- `simrt-inputs.sh protect` gives each artefact the `0.0.0-KEY` tag in the `protect` job. It is not in `setup.sh`, because that file is in the springboard seed key.

## CI cell

Cell `darwinuser-vmrtsim918-run` runs `vmrtsim772.py run OUT tvos watchos xros --llvm SWIFT_BIN` and compares each result with the Mac record
(`docs/research/artifacts/inix-245/run-39728130146.json`). The exit code is 1 when a section differs, so the job `vmrtsim` fails and the
difference stays visible. The job runs only when a changed file is one of its inputs (`VMRTSIM_PATHS` in `scripts/ci/consumer-setup-scope.py`, job `scope`):
the runtime recipe and its key inputs, `vmrtsim772.py`, its fixtures, `scripts/darwinuser/dxrun/**`, `scripts/sdk/**` and the workflow. Its limit is 90 minutes. The record is kept as a CI artefact for 14 days.

## Result

- Pinned tvOS (`273a25b0...2865`) and visionOS (`afb1f311...93c2`) SHA-256 values from PR #1087 run `46155792551` (PR #1132).
- `main` (`41acf819ad`, CI run `47247125302`, job `144763318021`) passed `darwinuser-vmrtsim918-run` for tvOS, watchOS, and visionOS.
- Committed `dxrun-tvossim-arm64.json`, `dxrun-watchossim-arm64.json`, and `dxrun-xrossim-arm64.json` under `docs/research/artifacts/inix-772/` (5 of 5 EQ each against the Mac record) with offline compare cells `darwinuser-vmrtsim918-compare-tvos`, `darwinuser-vmrtsim918-compare-watchos`, and `darwinuser-vmrtsim918-compare-xros`.
- Removed `vm-runtime-sim-run` from `.github/workflows/runtime-sim.yml` (and `MAC_RUNTIME_DEFAULT` in `scripts/ci/dispatch_contract.py`) and updated `RETAINED["runtime-sim.yml"]` in `scripts/ci/no_mac_runners.py`. `runtime-sim.yml` itself stays in `RETAINED` for its remaining Mac-only lanes (lifecycle, XCUITest, diag466).
