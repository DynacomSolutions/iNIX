# INIX-096: PR CI for Go and Python checks

Workflow: `.github/workflows/ci.yml`. Runs on every pull request and on pushes to `main`, on the self-hosted runner label `k3s-guard` (declared in `.github/actionlint.yaml`). There is no `schedule:` trigger and no Dependabot. `actions/checkout` is pinned by full commit SHA (same pin as `release.yml`).

## Jobs

- `test` (one job, kept cheap): `go build ./...`, `go vet ./...`, `go test ./...`, then the Python self-tests below, all with `python3 -I`.
- `ci-gate`: always runs (`if: always()`), needs `test`, and fails unless `test` succeeded. Use `ci-gate` as the single required status check, so the job list can change without editing branch protection.

## Python checks run

| Command | Needs |
|---|---|
| `scripts/coverage/validate.py` and `--self-test` | stdlib, repo files |
| `scripts/l10n/selftest.py` | stdlib, repo fixtures |
| `scripts/xcodeproj-ingest/selftest.py` | stdlib, repo fixtures |
| `scripts/ui-probes/validate_keys.py` and `selftest.py` | stdlib, repo fixtures |
| `unittest discover` in `scripts/probes`, `current-api-probes`, `swift-probes`, `app-probes`, `sdk-probes` | stdlib; `INIX_TEST_TMPDIR` is set to the runner temp dir |

All were run locally on 2026-10-17 and passed. `actionlint -config-file .github/actionlint.yaml` is clean.

## Not run in CI

- `scripts/*/run.py`, `cross_build.py`, `make_evidence.py` and the other build drivers: need Xcode SDKs, Swift and LLVM toolchains from `.data/` and minutes to hours of build time.
- `scripts/guest-bootstrap/*`, `scripts/swift-sdk/fix_clang_headers.py`: network or SDK access; they have no offline self-test flag.
- `swift test` on `examples/shared-core`: needs a Swift toolchain on the runner.
- `scripts/api-canaries/gate.py --self-test` (PR for 5.INIX-028): add to the step once that script is on `main`.

## Assumptions

The `k3s-guard` runner image provides `python3`, `go` access through `setup-go` and network for module download. Not verified here: no workflow run happened before this PR itself.

## Runner disk finding (2026-10-17)

On `k3s-guard` the work directory `/home/runner/_work` (including `_temp` and `_tool`) is a 512 MB tmpfs, while `/` (overlay) has terabytes free. `actions/setup-go` for Go 1.20 failed twice with `ENOSPC`, and overriding `RUNNER_TOOL_CACHE` in workflow `env` is ignored by the runner. The workflow therefore installs Go 1.26.5 from go.dev into `/tmp/ci` with a pinned SHA-256 and points `GOCACHE`, `GOMODCACHE` and `GOTMPDIR` there. Go is not preinstalled on the image; `python3` is (`/usr/bin/python3`). `go.mod` still declares `go 1.20`, which the newer toolchain accepts. `release.yml` has never run (it is `workflow_dispatch` only), so it is no evidence that `setup-go` works on this runner. Runner configuration is the owner's; if a larger `_work` is provided, `setup-go` could replace the manual install.

## Toolchain legs, change selection and the gate (10.INIX-431)

Implements the approved design in `docs/decisions/inix-056-ci-gates-and-sdk-upgrades.md`. All jobs run on `k3s-runners`. There is no `schedule:` trigger and no image build.

- `changes` runs `scripts/runner/run.py select`: on a pull request it reads `git diff --name-only <base> HEAD` and prints the legs as a JSON list; on a push to `main` it prints every leg. A cell's footprint is the top two components of its harness path (`scripts/<dir>/`), so the path map comes from `scripts/runner/manifest.json` and cannot go stale.
- Shared inputs select every leg: `scripts/runner/` (the runner and its manifest, so the manifest `sdk` field), `scripts/sdk/` (the Xcode image pin in `xcode_images.py`), `scripts/ci/` (the input recipes, including the pinned toolchain versions) and `.github/workflows/ci.yml`. A pin bump therefore runs every leg.
- Each toolchain cell has a `group` (`ios`, `tvos`, `macos`, `watchos`, `visionos`, `shared`; `selftest.py` fails if one is missing). A cell with a `ci` field names the input recipe `scripts/ci/<name>.sh` that can build its inputs inside a pod. Only cells with a `ci` field get a leg; `apple-runtime` cells never do and stay on `workflow_dispatch`.
- `inputs` restores the recipe's bundle from the cluster registry by content key (`lld-inputs.sh key`) and builds and pushes it on a miss. Building in one job keeps the parallel legs from each building the same bundle. Each leg then pulls the bundle and runs `run.py run --mode all --strict --group <leg>`.
- `ci-gate` stays the single required check. It needs `test`, `changes`, `inputs` and `toolchain`. A skipped `inputs` or `toolchain` job passes only when `changes` selected no leg; with any selected leg both must be `success`, so `failure` and `cancelled` never pass. It prints the per-group coverage and "runtime unverified" for the `apple-runtime` cells, never a pass.
- `xcode-newer` (pushes to `main` only, not in the gate) runs `scripts/ci/xcode_newer.py`: one anonymous GHCR tag-list request, a `::warning::` when a stable Cirrus Xcode tag is newer than the pin, always exit 0.

### Rolled out so far

Only the lld group has a recipe (INIX-313): `lld-arm64e-run` and `lld-arm64e-lit`, group `shared`. The other 63 non-runtime toolchain cells need inputs that no recipe builds in a pod yet (the full SDK trees, Wine, the Metal cache, the `actool` build), so their groups have no leg; `ci-gate` prints that gap. Adding a recipe and a `ci` field to a group's cells creates its leg, with no workflow change. The tvOS, visionOS and watchOS lab cells read `xcode-27-cirrus/meta/version.plist`, which the lld bundle does not carry (tried 2026-10-23: `tvos-run` fails on it), so the next step per group is an input recipe that adds the files that group needs.

An SDK bump must also regenerate `inix-201-sdk-availability.json` (`sdk_reconcile.py generate --sdks DIR`). That needs the full SDK tree, which no recipe provides, so it stays a manual step; the offline `inventory-sdk-check` cell runs on every pull request.
