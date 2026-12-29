# Full Apple ARM Regression Suite

This document describes the on-demand Apple ARM regression suite (`mo-ao6s0c`) implemented in `.github/workflows/arm-full-regression.yml`.

## Goals

- Keep PR and push CI (`.github/workflows/ci.yml`) fast with diff-selected checks and a single always-run gate.
- Provide an exhaustive on-demand (`workflow_dispatch` and `workflow_call`) suite covering:
  - All 5 Apple ARM targets: `iphone-ios-arm64`, `ipad-ipados-arm64`, `tvos-arm64`, `macos-arm64`, and `watchos-arm64` (`macos-x86_64` is explicitly excluded and deferred).
  - Large multi-modal and heavily modular app graphs (`scripts/ci/test_arm_modular_and_cache.py`).
  - Caching, clean-workspace reuse, cross-module invalidation, and parallel determinism (`scripts/ci/test_arm_cache_parallel.py`).
  - Resource compilers and bundle parity (`actool`, `ibtool`, `momc`, Metal, CoreML, `.xcstrings`, Icon Composer, sticker pack refusal, `pkgbuild`/`productbuild`, DMG).
  - Linux-side Gatekeeper, signing, entitlement, and DMG checks.
  - GUI, XCTest, Swift Testing, preview, and simulator self-tests.

## Runners and Public CI Policy

The workflow uses GitHub-hosted Linux runners only (`ubuntu-latest` and `ubuntu-24.04-arm`). It contains no `schedule:` triggers and no self-hosted runners.

When `INIX_GHCR_READ_TOKEN` and the corresponding repository variable (`INIX_MACOS_CI_IMAGE` or `INIX_IOS_CI_IMAGE`) are available, jobs pull the pre-baked private GHCR SDK CI images via `scripts/ci/use_private_sdk_image.sh`. On forks or when the token/variable is absent, jobs fall back cleanly to offline verification.

## Workflow Inputs

| Input | Type | Default | Description |
| --- | --- | --- | --- |
| `suite` | choice | `all` | One of `all`, `platforms`, `modular-cache`, `resources`, `gatekeeper`, `gui-sim`. |
| `run_macos_oracle` | boolean | `false` | Adds a reminder in the summary to run live macOS oracle / `spctl` verification outside Linux public CI. |

## Local Verification Commands

```bash
python3 -I scripts/ci/test_arm_modular_and_cache.py --self-test
python3 -I scripts/ci/test_arm_cache_parallel.py --self-test --jobs 8
python3 -I scripts/ci/check_oss_hygiene.py --tree --strict --public-ci
python3 -I scripts/ci/selftest_public_ci.py
```

## Manual Gatekeeper Check on macOS

After downloading a signed `.app` or `.dmg` artifact produced by the Gatekeeper workflow, validate it locally on Apple Silicon macOS:

```bash
spctl --assess --type execute --verbose=4 /path/to/App.app
```
