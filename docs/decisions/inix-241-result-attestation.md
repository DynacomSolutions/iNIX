# INIX-241: enable result attestation

Draft for owner approval. Date: 2026-10-23. Row: 10.INIX-241 in `TASKS.md`.

## Question

How does CI authenticate `runner-results.json`, given that GitHub artefact attestations are unavailable on this private repository (GitHub Team plan)?

## Evidence

- `.github/workflows/ci.yml` (`test` job): the attest and verify steps are skipped by `!github.event.repository.private`, so CI results are not authenticated today.
- `scripts/runner/run.py` `verify_attestation` calls `gh attestation verify`. `scripts/runner/selftest.py` tests it with a fake `gh`; it has never run against real GitHub (`inix-051-runner.md` section 7).
- `gh repo view` reports the repository as `PRIVATE`.
- Policy: public repositories use GitHub-hosted runners only, and there is one org pool. Every Linux job here runs on `k3s-runners` and the lld inputs are 19 GB (`inix-313-lld-ci.md`), which a hosted runner cannot hold.
- The evidence files still list 6 negatives; the runner defines 8 (`inix-051-runner.md` sections 4 and 7).

## Options

1. **GitHub Enterprise Cloud.** The code and self-test already exist; implementing is deleting the `!private` guard. Costs a recurring plan upgrade, depends on the GitHub API at verify time, and the pod image needs `gh`, which `ci.yml` never checks for.
2. **Make the repository public.** Ruled out by policy, not by judgement: the jobs would have to move to hosted runners and could not run. Publishing the repository is also a separate owner decision, because it holds the Apple signing and ASC upload tooling.
3. **Self-managed signing key.** CI holds an Ed25519 private key as an Actions secret; the public key is committed. CI signs the results file on a push to `main`; anyone verifies offline with `openssl pkeyutl -verify`. No cost and no network at verify time. The price is one long-lived key to guard and rotate. A keyless cosign variant avoids the key, but writes the private repository's name and file hash to the public Rekor log and adds a new pinned binary, so it is not recommended.

## Recommendation

Option 3. Option 2 needs no judgement (policy rules it out). The choice between 1 and 3 is the owner's: it trades a recurring fee for key custody. Option 3 is cheaper and keeps verification offline. It deviates from the row text, which says "against real GitHub": the real check becomes a signed and verified push-to-`main` run.

## What implementing it changes

- Owner, once: `openssl genpkey -algorithm ed25519`, store the private key as secret `INIX_RESULTS_SIGNING_KEY`, hand over the public key. Never print or commit the private key.
- `scripts/runner/results-signing.pub` (new): the public key. Consumers must take it from `main`, not from a branch under test.
- `.github/workflows/ci.yml`: replace the two attest steps with "Sign" (push to `main` only, `openssl pkeyutl -sign -rawin`) and "Verify" (the same command a consumer runs). Remove `id-token: write`, `attestations: write` and the `!private` guards. Upload the results file and its `.sig` as a workflow artefact so there is something to verify.
- `scripts/runner/run.py`: `verify_attestation` becomes `verify_signature` (`openssl` instead of `gh`); the flag `--attested-repo` becomes `--signature FILE --pubkey FILE`. Without them `check` stays offline and unchanged.
- `scripts/runner/selftest.py`: swap the fake `gh` for a throwaway key made in the test. `neg-unattested-result` and `neg-forged-digest` keep their meaning, so there are still 8 negatives.
- Regenerate `docs/research/evidence/inix-051-evidence.json` and `docs/research/artifacts/inix-051-results.json` to list 8 negatives. Rewrite section 7 of `docs/research/inix-051-runner.md`.
- Residual risk to state in that section: anyone who can change `ci.yml` on `main` can read the secret. `CODEOWNERS` and branch protection on `.github/` are the control. Fork pull requests never receive the secret.

## Not checked

Whether the pod image has OpenSSL 3 (this host has 3.6.3; eight toolchain cells already declare `tool:openssl`). No key was generated and no run was made.
