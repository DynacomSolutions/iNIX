# INIX-051: x86-64 Linux scaffold runner and result collector

Task: 10.INIX-051 in `TASKS.md`. Date: 2026-10-18. Everything ran on x86-64 Linux (kernel 7.1.5); nothing ran on Apple hardware. Evidence: `docs/research/evidence/inix-051-evidence.json` (`evidence-v1`, from a clean commit), results: `docs/research/artifacts/inix-051-results.json` (`runner-results-v1`).

Verdict: **pass** for the offline path, **unexercised** for the toolchain cells. The runner, manifest, collector and CI hook work and are tested. No toolchain cell was run here (no SDK downloads configured in the run environment), so each skipped with a reason.

## 1. Pieces

| File | Role |
|---|---|
| `scripts/runner/run.py` | `run` executes cells and writes the results file; `check` is the collector; `evidence` derives an `evidence-v1` record. Python standard library only. |
| `scripts/runner/manifest.json` | One line per cell: `id`, `platform`, `arch`, `sdk`, `harness`, `kind` (`offline` or `toolchain`), `argv`, optional `needs`, `cwd`, `timeout_s`. |
| `scripts/runner/selftest.py` | Drives the runner against throw-away manifests; proves the negatives in section 4; fails if any `selftest*.py` under `scripts/` has no manifest cell. |
| `schemas/runner-results-v1.schema.json`, `schemas/runner_results_test.go` | New schema (evidence-v1 has no place for skips, duration or per-cell hashes, and stays untouched) and a Go test: committed results validate, seven mutants are rejected, the collector accepts the file. |

## 2. Manifest cells (57)

- 47 offline cells: every Python line formerly in `ci.yml` (41, same arguments) plus the five `unittest discover` directories and `runner-selftest`. Platform is the lab's platform (`ios-lab` is iOS, and so on) or `any`; SDK is `none`.
- 10 toolchain cells, all against the Xcode 27.0 SDKs: `ios-lab-run`, `tvos-lab-run`, `macos-lab-run`, `visionos-lab-run`, `watchos-lab-run` (its `build.py`), `persist-net-run`, `media-hw-run`, `system-caps-run`, `api-canaries-run`, plus `metal-wine-run` (Metal tools for Windows under Wine). They wrap the harness in the `systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M nice -n19` line each harness documents.
- `needs` entries are `env:NAME`, `tool:name` or `path:P`. Placeholders `{repo}`, `{tmp}`, `{work}` are computed; any other `{name}` comes from `INIX_NAME` (for example `INIX_DOWNLOADS`, `INIX_VIRAPTOR_ACTOOL`, `INIX_PLUGIN`, `INIX_METAL_TOOLS`, `INIX_WINE`, `INIX_WINEPREFIX`).

## 3. Behaviour

- `run --mode offline` selects only `offline` cells and is what CI runs, followed by `check`. `--mode all` adds toolchain cells. `--only ID,ID` narrows either. `--strict` makes a skipped cell fail the run.
- Per cell the record holds the command, status (`pass`, `fail`, `skipped`), exit code (`-1` when not run), start time, duration in ms and the SHA-256 of merged stdout and stderr (the hash of empty input for a skip). A skip always carries its reason (`environment variable INIX_DOWNLOADS is not set`). Logs go to `<out>.logs/<id>.log`; only hashes are committed.
- Per-cell timeout (default 1200 s); a timeout is a failure. Children get stdin from `/dev/null` and `INIX_TEST_TMPDIR` set.
- Exit codes: 0 all pass, 1 a cell failed (`FAIL cell <id>` on stderr), 2 manifest or harness error.
- Host provenance in the file: OS, architecture, kernel, git revision and whether the tree was dirty.
- Offline run on the clean tree: 47 pass, 0 fail, 0 skipped. Mode `all` (the committed file): 47 pass, 10 skipped, each with its reason. Slowest cells: `assets-selftest` 16 s, `bundle-selftest` 15 s, `assets-parity141` 7 s; the whole offline set takes about 70 s.

## 4. Negative tests (all in `runner-selftest`, 8 of 8)

| Id | Result |
|---|---|
| `neg-failing-harness` | Exit 1, `FAIL cell bad` names the cell. |
| `neg-missing-harness` | Exit 2, `missing harness for cell gone`, nothing runs. |
| `neg-skip-is-explicit` | Skipped with reason, exit 0; `--strict` exits 1 naming the cell; offline mode never selects the cell. |
| `neg-tampered-result` | Edited exit code: `digest mismatch`. |
| `neg-inconsistent-result` | Edited and re-digested: rejected because a pass cell has a non-zero exit code. |
| `neg-log-tamper` | Appending to a cell log: `log hash mismatch`. |
| `neg-unattested-result` | `check --attested-repo`: a consistent file with no attestation is rejected. |
| `neg-forged-digest` | Edited and re-digested file, internally consistent, but not the attested one: rejected. |

## 5. CI

`ci.yml` step "Python self-tests" now runs `run --mode offline` and `check` on the result. The 41 Python lines and the five-directory unittest loop moved into the manifest unchanged, so every check still runs; `runner-selftest` and the schema Go test are added. Go build, vet and test are unchanged.

## 6. Limits

- The digest detects edits and inconsistent files but is not a signature: someone who edits a cell and recomputes the digest must also make the cell internally consistent, and can. Authentication is section 7 (INIX-183).
- Toolchain cells are declared and skip correctly but were never executed by the runner, so their argument lists are checked against each harness's documented usage only. INIX-182.
- Harnesses not in the manifest (macos-cross, ios-xtool, tvos, watch-vision, binary-deps, metadata, guest-bootstrap, objc-stubs, the probe runners) are INIX-181.
- A host-tool check ("verify host provenance") is limited to OS, architecture, kernel and revision; tool versions are recorded by the harnesses themselves.

## 7. Authentication (INIX-183)

Choice: GitHub artifact attestation (`actions/attest-build-provenance`, pinned by SHA) over a detached signature from a CI-held key. The attestation is signed with a short-lived Sigstore certificate bound to the workflow identity, so there is no long-lived key to store, rotate or leak, and `gh attestation verify` is the verifier.

- `ci.yml` attests `runner-results.json` on pushes to main (pull requests from forks get no `id-token`), then runs `run.py check <file> --attested-repo $GITHUB_REPOSITORY`. That calls `gh attestation verify <file> --repo R --signer-workflow R/.github/workflows/ci.yml` before the file is parsed. The attestation binds the file's SHA-256, so an edit with a recomputed digest has no matching statement.
- Anyone downloading a results file runs the same command with `GH_TOKEN` set; `check` without `--attested-repo` stays offline and unchanged.
- The self-test uses a fake `gh` (accepts only listed file hashes), so it runs offline; the real verification has not been exercised against GitHub from this worktree.
- On the current plan (GitHub Team, private repository) artifact attestations are unavailable, so both CI steps are skipped (`!github.event.repository.private`) and CI results are NOT attested today. `check --attested-repo` works only where attestations exist. Enabling it is INIX-241.
- Cell logs are not attested separately; they are bound through `output_sha256` in the attested file.
- The committed `inix-051-evidence.json` and results file still list 6 negatives; regenerating them is part of INIX-241.
