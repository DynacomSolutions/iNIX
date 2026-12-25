# INIX-056: CI job matrix, change-based selection and SDK upgrade gates

Draft for owner approval. Date: 2026-10-23. Row: 10.INIX-056 in `TASKS.md`.

## Question

How should CI run the 180 runner cells and gate an SDK upgrade, with no `schedule:` trigger and on the one org pool (`k3s-runners`)?

## Evidence

- `scripts/runner/manifest.json`: 180 cells. 116 are offline and run in the `test` job of `.github/workflows/ci.yml` on every pull request. 64 are toolchain cells, 8 of them `class: apple-runtime` (they need an Apple platform, so they cannot run on Linux).
- Of the 64, 39 need an `INIX_DOWNLOADS` tree and 8 need Wine. Only the four lld cells have a CI recipe (`scripts/ci/lld-inputs.sh`, `docs/research/inix-313-lld-ci.md`): 19 GB downloaded cold, cached as one OCI artefact keyed by the pinned versions.
- Timeouts run up to 5400 s a cell (`macos-lab-run`); the lld job alone allows 240 minutes.
- `ci.yml` already has the pattern: a `changes` job diffs against the base, shared inputs (`scripts/runner/`, `scripts/sdk/`, `scripts/ci/`, `ci.yml`) select every group, except that a manifest change selects only the groups of the cells it adds or changes, and `shard-weights.json` and `scripts/ci/selftest_*.py` select none (10.INIX-893), a push to `main` always selects, and `ci-gate` accepts `success` or `skipped`.
- The pinned SDK is Xcode 27.0, but 27.1 is stable and 27.2 is in beta (`inix-002-platform-matrix.md` section 2.1). Row 5.INIX-335 is waiting on exactly that gap.
- `TASKS.md` requires stable and beta to be tracked separately.

## Options

1. **Run every cell on every pull request.** No selection logic to get wrong. Not viable: it implies 19 GB of inputs and hours of serial work per push, and 8 cells cannot run on Linux at all.
2. **Grouped legs, selected by change.** One matrix leg per platform group (iOS, tvOS, macOS, watchOS, visionOS, shared), each running `run.py --strict --only <ids>`. A leg runs when its harness paths change, when a shared input changes, and always on a push to `main`. Costs a path map that can go stale.
3. **Leave toolchain cells manual (status quo).** Cheapest, but nothing gates a regression in 63 cells, and row 313 shows the owner wants these in CI.

## Recommendation

Option 2, rolled out one group at a time as each group's inputs can be built from public sources (the lld group is done). It needs owner judgement on one point only: with no cron, nobody is told that a new Xcode shipped. Accept that detection is by pull request or manual dispatch, plus an advisory freshness warning (below). The rest follows from existing policy.

## What implementing it changes

- `scripts/runner/manifest.json`: each toolchain cell gains a `group` and a `paths` list; `run.py` gains `--group`. `selftest.py` fails if a cell has no group, as it already does for a `selftest*.py` with no cell.
- `.github/workflows/ci.yml`: the `changes` job emits one output per group. A `toolchain` matrix job (`runs-on: k3s-runners`, `fail-fast: false`) runs the selected legs. Shared inputs force every leg. No `schedule:`, no new pool, no image build (inputs stay an OCI artefact of files, as in 313).
- `ci-gate` needs the matrix and fails on `failure` or `cancelled`; `skipped` passes only for a leg that was not selected. It stays the single required check.
- `apple-runtime` cells and the `mac-vm-apple` oracles stay `workflow_dispatch`. The gate summary prints them as "runtime unverified", never as a pass.
- SDK upgrade gate: the SDK pin (image digest and version in `scripts/ci/lld-inputs.sh`, `sdk` field in the manifest) is a shared input, so a bump pull request runs every leg plus `inventory-sdk-verify`. It must also regenerate `inix-201-sdk-availability.json`.
- Lanes: the stable lane is required. A beta lane is a separate `workflow_dispatch` workflow, not in `ci-gate`, with results labelled beta. Nothing pins an old SDK to claim latest (see 11.INIX-060).
- Freshness: a `main`-push step compares the pinned SDK with the Apple releases feed (the source `inix-002` used) and writes a warning annotation. It never fails the build.
- Docs: a new section in `docs/research/inix-096-pr-ci.md`.

## Not checked

Whether the non-lld groups can build their inputs in a pod (Wine, the Metal cache and the viraptor `actool` are owner-held inputs today). Run times per group on `k3s-runners`.
