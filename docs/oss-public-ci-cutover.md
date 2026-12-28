# Public CI Cutover Runbook

This runbook explains how to switch `DynacomSolutions/iNIX` from private workflows to GitHub-hosted public workflows right before flipping repository visibility to public.

## Why Workflows Are Staged Separately

While the repository remains private, `.github/workflows/` runs the internal test suite on private runners.
Public GitHub-hosted workflows are staged in `.github/public-workflows/` so they do not run on private pull requests before cutover.

## Pre-Cutover Validation

Run the offline validation checks from the repository root:

```sh
python3 -I scripts/ci/selftest_public_ci.py
sh scripts/ci/switch-to-public-ci.sh --dry-run
```

Confirm that:

- Public workflows use GitHub-hosted `ubuntu-latest` or `ubuntu-24.04-arm`. The native ARM64 check uses only freestanding test programs.
- Every workflow declares explicit top-level `permissions:`.
- No workflow references private runner labels, private registries, internal IP ranges, `pull_request_target`, or `schedule:` triggers.
- `SECURITY.md` and `CONTRIBUTING.md` pass hygiene checks.

## Cutover Steps

Perform these steps immediately before changing the repository visibility to public:

1. Create a cutover branch from `main`.
2. Swap the workflow files and remove the other files that only the private repository has:

   ```sh
   sh scripts/ci/switch-to-public-ci.sh --apply
   ```

   Then `python3 -I scripts/ci/check_oss_hygiene.py --tree --strict --public-ci` must report nothing. Public CI runs the same check.

3. Inspect the diff with `git status` and `git diff --stat`.
4. Commit the change on the cutover branch and merge it to `main`.
5. Change the repository visibility to public in GitHub repository settings.
6. Confirm the first `Public CI` run on `main` passes its selected jobs and `ci-gate`.

## Rollback

If cutover must be postponed before the visibility change, revert the cutover commit on `main`.
The private workflows in `.github/workflows/` are restored immediately.
