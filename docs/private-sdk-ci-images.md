# Private SDK CI images

iNIX builds two lean, private-only OCI images from `Dockerfile.sdk-ci`:

- `macos-ci`: `MacOSX` SDK, stripped LLVM 23.1.3, `rcodesign` 0.29.0, and `hfs-tools` (`newfs_hfs`, `hfsplus`, `dmg`).
- `ios-ci`: `iPhoneOS` and `iPhoneSimulator` SDKs, stripped LLVM 23.1.3, and `rcodesign` 0.29.0.

These images contain extracted Apple SDK files. Store them only in a private GHCR package. Never push them to a public registry and never add Apple SDKs to the public `ghcr.io/dynacomsolutions/inix` image.

## Image tags and validation

`scripts/ci/sdk_ci_tag.py` computes deterministic tags from the pinned inputs in `scripts/sdk/xcode_images.py`, `scripts/ci/linux-host.sh`, `scripts/ci/pip-fsapfs.txt`, `scripts/sdk/*.py`, and `Dockerfile.sdk-ci`.

```sh
python3 -I scripts/ci/sdk_ci_tag.py validate
python3 -I scripts/ci/sdk_ci_tag.py tag --target macos-ci
python3 -I scripts/ci/sdk_ci_tag.py image --target macos-ci
python3 -I scripts/ci/sdk_ci_tag.py image --target ios-ci
```

## Build and publish

Do not build or publish these images with ad-hoc `--push` commands or public workflows. Publish them through the private `DynacomSolutions/Runwarden` publisher workflow, which runs pre-push and post-push visibility gates so packages stay private.

The final runtime images carry the label `org.inix.visibility="private-only"` and omit build dependencies (`build-essential`, `cmake`, and `-dev` headers).

## Use in public GitHub Actions workflows

Public repositories on `ubuntu-latest` can pull the private image in trusted runs (`main`, tags, and same-repo pull requests) when `INIX_GHCR_READ_TOKEN` is set, or via `github.token` fallback on same-org trusted refs when the job declares `packages: read` and the GHCR package grants read access to the repository. Pass `INIX_REGISTRY_USER: ${{ github.actor }}` when authenticating with `github.token`. Always pass an immutable `@sha256:...` digest reference. `scripts/ci/use_private_sdk_image.sh` rejects any registry, repository, or mutable tag that does not match `^ghcr.io/dynacomsolutions/inix-(macos|ios)-ci@sha256:[0-9a-f]{64}$` before it calls `docker login`.

On untrusted fork pull requests, gate the private SDK step to trusted same-repo refs (`github.event_name != 'pull_request' || github.event.pull_request.head.repo.full_name == github.repository`). When no token is present, or when `INIX_GHCR_FALLBACK_ON_AUTH_ERROR=1` is set and `docker login` or `docker pull` fails (for example, when a package ACL is not linked), `scripts/ci/use_private_sdk_image.sh` writes `INIX_SDK_IMAGE_USED=false` to `$GITHUB_OUTPUT` and exits with status `10` so the workflow can fall back safely to `scripts/sdk/lazy_sdks.py extract` or skip the job.

### macOS CI snippet

```yaml
permissions:
  contents: read
  packages: read

steps:
  - name: Try pre-baked private macOS SDK CI image
    id: private-sdk
    if: github.event_name != 'pull_request' || github.event.pull_request.head.repo.full_name == github.repository
    shell: bash
    env:
      INIX_GHCR_READ_TOKEN: ${{ secrets.INIX_GHCR_READ_TOKEN || github.token }}
      INIX_REGISTRY_USER: ${{ github.actor }}
      INIX_GHCR_FALLBACK_ON_AUTH_ERROR: '1'
      INIX_SDK_IMAGE: ${{ vars.INIX_MACOS_CI_IMAGE || 'ghcr.io/dynacomsolutions/inix-macos-ci@sha256:<64-hex-digest>' }}
    run: |
      set -euo pipefail
      rc=0
      sh scripts/ci/use_private_sdk_image.sh || rc=$?
      if [ "$rc" -ne 0 ] && [ "$rc" -ne 10 ]; then
        exit "$rc"
      fi

  - name: Fallback cold SDK extraction
    if: steps.private-sdk.outputs.INIX_SDK_IMAGE_USED != 'true'
    shell: bash
    run: |
      echo "Run lazy_sdks.py extract for MacOSX here"
```

### iOS CI snippet

```yaml
permissions:
  contents: read
  packages: read

steps:
  - name: Try pre-baked private iOS SDK CI image
    id: private-sdk
    if: github.event_name != 'pull_request' || github.event.pull_request.head.repo.full_name == github.repository
    shell: bash
    env:
      INIX_GHCR_READ_TOKEN: ${{ secrets.INIX_GHCR_READ_TOKEN || github.token }}
      INIX_REGISTRY_USER: ${{ github.actor }}
      INIX_GHCR_FALLBACK_ON_AUTH_ERROR: '1'
      INIX_SDK_IMAGE: ${{ vars.INIX_IOS_CI_IMAGE || 'ghcr.io/dynacomsolutions/inix-ios-ci@sha256:<64-hex-digest>' }}
    run: |
      set -euo pipefail
      rc=0
      sh scripts/ci/use_private_sdk_image.sh || rc=$?
      if [ "$rc" -ne 0 ] && [ "$rc" -ne 10 ]; then
        exit "$rc"
      fi
```

When the pull succeeds, the helper exports these variables to `$GITHUB_ENV`:

- `INIX_LLVM_BIN` (`/opt/inix/llvm/bin` or `$INIX_SDK_DEST/llvm/bin`)
- `INIX_RCODESIGN` (`/opt/inix/bin/rcodesign`)
- `INIX_MACOS_SDK` (when the image contains `MacOSX.sdk`)
- `INIX_HFS_TOOLS` (when the image contains `hfs-tools`)
- `INIX_IOS_SDK` (when the image contains `iPhoneOS.sdk`)
- `INIX_IOS_SIMULATOR_SDK` (when the image contains `iPhoneSimulator.sdk`)

## Runwarden usage notes

Runwarden runners can pass `INIX_REGISTRY_TOKEN` (or `INIX_GHCR_READ_TOKEN`) and a digest-pinned `INIX_SDK_IMAGE` to `scripts/ci/use_private_sdk_image.sh`, or pull the private image directly as a job container image. Keep `INIX_GHCR_READ_TOKEN` scoped to `read:packages` only. Never print the token or pass it on the command line.

## Security boundary

- Grant only `read:packages` to `INIX_GHCR_READ_TOKEN`.
- Require immutable `@sha256:...` digests on `ghcr.io/dynacomsolutions/inix-macos-ci` or `ghcr.io/dynacomsolutions/inix-ios-ci`.
- `use_private_sdk_image.sh` uses an isolated temporary `DOCKER_CONFIG` directory (`0700`), passes the token via `docker login --password-stdin`, unsets token variables immediately after login, and removes both the container and `DOCKER_CONFIG` on exit.
- In `macos27-gatekeeper-test-app.yml`, `mode=real` always uses the SHA-256-verified public toolchain and never uses the private SDK image shortcut.
- Never expose `INIX_GHCR_READ_TOKEN` to `pull_request_target` jobs that execute untrusted fork code.
- Fork pull requests receive exit code `10` and `INIX_SDK_IMAGE_USED=false` without calling `docker login`.
