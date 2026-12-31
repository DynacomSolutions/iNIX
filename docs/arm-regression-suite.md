# Full Apple ARM Regression Suite

This document describes the on-demand Apple ARM regression suite (`mo-ao6s0c`) implemented in `.github/workflows/arm-full-regression.yml`.

All work in this suite is bound by the [Zero-Gaps and Performance Parity Invariant](PARITY-INVARIANT.md). This workflow currently covers 5 targets and passes `--skip-visionos`. visionOS (`xrOS arm64`) is in scope under the zero-gaps invariant, and adding the visionOS regression leg is active work (tracked in Momento `mo-5l6mu6`), not deferred.

## Goals

- Keep PR and push CI (`.github/workflows/ci.yml`) fast with diff-selected checks and a single always-run gate.
- Provide an exhaustive on-demand (`workflow_dispatch` and `workflow_call`) suite covering:
  - Currently 5 Apple ARM targets: `iphone-ios-arm64`, `ipad-ipados-arm64`, `tvos-arm64`, `macos-arm64`, and `watchos-arm64` (`macos-x86_64` is explicitly excluded and deferred; visionOS `xrOS arm64` is in scope and adding its regression leg is active work tracked in Momento `mo-5l6mu6`, not deferred).
  - Large multi-modal and heavily modular app graphs (`scripts/ci/test_arm_modular_and_cache.py`), driving real `scripts/xcodeproj-ingest/ingest.py`, `scripts/l10n/l10n.py`, and host `c++` compilation.
  - Real-compiler caching, clean-workspace reuse, cross-module invalidation, and parallel determinism (`scripts/ci/test_arm_cache_parallel.py`), using host `cc` and `ar` plus iNIX `dxrun_cache_test.sh` and `lazy_sdks.py --self-test`.
  - Resource compilers and bundle parity (`actool`, `ibtool`, `momc`, Metal, CoreML, `.xcstrings`, Icon Composer, sticker pack refusal, `pkgbuild`/`productbuild`, DMG).
  - Linux-side Gatekeeper, signing, entitlement, and DMG verification (uploads a JSON verification report; signed `.app`/`.dmg` artifacts are produced by `.github/workflows/macos27-gatekeeper-test-app.yml`).
  - GUI, XCTest, Swift Testing, preview, and simulator self-tests.

## Runners and Public CI Policy

The workflow uses GitHub-hosted Linux runners only (`ubuntu-latest` and `ubuntu-24.04-arm`). It contains no `schedule:` triggers and no self-hosted runners.

Jobs that pull the pre-baked `linux/amd64` private GHCR SDK CI images (`INIX_MACOS_CI_IMAGE` or `INIX_IOS_CI_IMAGE`) run on `ubuntu-latest` via `scripts/ci/use_private_sdk_image.sh`. On forks or when `INIX_GHCR_READ_TOKEN`/variables are absent, they fall back cleanly to offline verification. `tvos-arm64` and `watchos-arm64` run offline-only on `ubuntu-24.04-arm` until dedicated SDK images exist.

## Workflow Inputs

| Input | Type | Default | Description |
| --- | --- | --- | --- |
| `suite` | choice | `all` | One of `all`, `platforms`, `modular-cache`, `resources`, `gatekeeper`, `gui-sim`. Invalid values fail `validate-inputs`. |
| `run_macos_oracle` | boolean | `false` | Adds a reminder in the summary to run live macOS oracle / `spctl` verification outside Linux public CI. |

## Local Verification Commands

```bash
python3 -I scripts/ci/test_arm_modular_and_cache.py --self-test
python3 -I scripts/ci/test_arm_cache_parallel.py --self-test --jobs 8 --with-inix-cache
python3 -I scripts/ci/check_oss_hygiene.py --tree --strict --public-ci
python3 -I scripts/ci/selftest_public_ci.py
```

## Manual Gatekeeper Check on macOS

The `gatekeeper` job in `arm-full-regression.yml` runs Linux-side verification and uploads a JSON report (`arm-regression-gatekeeper`). To build and download a signed `.app`/`.dmg` artifact for local Apple Silicon macOS Gatekeeper testing, dispatch `.github/workflows/macos27-gatekeeper-test-app.yml` and run:

```bash
spctl --assess --type execute --verbose=4 /path/to/App.app
```
