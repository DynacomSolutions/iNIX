# INIX-313: the lld-arm64e toolchain cells in self-hosted CI

Rescoped by the owner on 2026-10-22: the cells run on the organisation runner pool (`k3s-runners`), not on a GitHub-hosted runner. The "No GitHub-hosted runners" rule is unchanged.

## What runs

`.github/workflows/ci.yml` gains two jobs and extends `ci-gate`:

- `changes` selects by what changed. On a pull request it diffs against the base commit and matches `scripts/lld-arm64e/`, `scripts/sdk/`, `scripts/ci/`, `scripts/runner/` and `ci.yml` itself. On a push to `main` it always selects. There is no `schedule:` trigger.
- `lld-arm64e` restores or builds the inputs with `scripts/ci/lld-inputs.sh`, then runs `lld-arm64e-run`, `lld-arm64e-lit`, `lld-arm64e-selftest` and `lld-arm64e-lit-selftest` through `scripts/runner/run.py --strict`, so a skipped cell fails the job.
- `ci-gate` still runs `always()` on `k3s-guard`; it accepts `lld-arm64e` as `success` or `skipped`.

## Inputs and cache

The cells need an `INIX_DOWNLOADS` tree. The pod has none, so `lld-inputs.sh build` makes it in `$CI_SCRATCH`, with no sudo and no Docker:

| Input | Source |
|---|---|
| LLVM 23.1.3, Swift 6.4.1, zstd 1.5.7, libxml2 2.14.6, liblzfse 1.0, oras 1.3.4 | public release URLs, sha256 pinned in the script |
| cmake, ninja, lit, libfsapfs-python | pip `--target` (the image has no pip, so the pypa zipapp is fetched) |
| patched `ld64.lld`, `FileCheck` | `scripts/lld-arm64e/provision.sh` (static zstd and libxml2, because the pod has no `-dev` packages); `build.sh` now also builds `FileCheck` from the LLVM sources |
| iPhoneOS, AppleTVOS, WatchOS and XROS SDKs | `scripts/sdk/lazy_sdks.py` from the public Cirrus image `ghcr.io/cirruslabs/macos-tahoe-xcode`, manifest sha256 `71d9dc1d...6601` |

The bundle is one OCI artefact, `<registry>:5000/ci/inix-lld-arm64e-inputs:<key>`, pushed with `oras --plain-http` using the pod's `REGISTRY_USER` and `REGISTRY_PASSWORD`. The key is a hash of the build scripts, the pinned versions and the image digest, so the build runs about once per change of those, not once per pull request. A pull request pulls on a hit and builds on a miss.

## Lazy SDK reader

The disk of the Cirrus image is 140 GB of APFS in 144 distinct LZ4 layers (58.8 GB compressed). `lazy_sdks.py` exposes the layers as a file object for libfsapfs: a layer is downloaded when first read, checked against its blob digest and its uncompressed digest, decoded, and held in a six-layer LRU. Nothing is reassembled, and only the SDK files are written. The compressed blobs are kept in `INIX_LAYER_CACHE` (the APFS metadata is spread over many layers, and without the cache the same layers are downloaded again and again); CI removes that directory after the build.

Measured on <ci-node> (one cold run under `systemd-run --user --scope -p IOWeight=10`):

| Measure | Value |
|---|---|
| Bytes downloaded | 19,050,323,836 (42 to 45 of the 144 layers) |
| Bytes written | 19,931,731,302 (the layer cache plus the SDK files) |
| Peak RSS | 4.8 GB |
| Files extracted | 31,914 |
| Comparison with `downloads/xcode-27-cirrus/sdks` | 32,239 paths, 32,238 byte-identical (symlinks by target); the one difference is `iPhoneOS.platform/Info.plist`, where the local copy was edited after extraction (its `DefaultProperties` differs; every other plist matches) |

An earlier run without the on-disk layer cache read 90 GB over 2.5 hours and did not finish; that is why the cache exists.

## Limits

- The Xcode image is a third-party repackaging (see `inix-006-sdk-extraction.md` section 7).
- Drop the patch and the build step when llvm-project PR 188378 is in a pinned LLVM release (see INIX-210).
