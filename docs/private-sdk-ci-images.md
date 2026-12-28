# Private SDK CI images

iNIX builds two lean, private-only OCI images from `Dockerfile.sdk-ci`:

- `macos-ci`: `MacOSX` SDK, stripped LLVM 23.1.3, `rcodesign` 0.29.0, and `hfs-tools` (`newfs_hfs`, `hfsplus`, `dmg`).
- `ios-ci`: `iPhoneOS` and `iPhoneSimulator` SDKs, stripped LLVM 23.1.3, and `rcodesign` 0.29.0.

These images contain extracted Apple SDK files. Store them only in a private GHCR package. Never push them to a public registry and never add Apple SDKs to the public `ghcr.io/dynacomsolutions/inix` image.

## Image tags and validation

`scripts/ci/sdk_ci_tag.py` computes deterministic tags from the pinned inputs in `scripts/sdk/xcode_images.py`, `scripts/ci/linux-host.sh`, `scripts/ci/pip-fsapfs.txt`, and `Dockerfile.sdk-ci`.

```sh
python3 -I scripts/ci/sdk_ci_tag.py validate
python3 -I scripts/ci/sdk_ci_tag.py tag --target macos-ci
python3 -I scripts/ci/sdk_ci_tag.py image --target macos-ci
python3 -I scripts/ci/sdk_ci_tag.py image --target ios-ci
```

## Build with BuildKit

Do not build these images with a public workflow or publish them to a public registry. Build them on a private builder with `buildx` or BuildKit:

```sh
MAC_TAG="$(python3 -I scripts/ci/sdk_ci_tag.py tag --target macos-ci)"
docker buildx build --platform linux/amd64 -f Dockerfile.sdk-ci --target macos-ci \
  -t "ghcr.io/dynacomsolutions/inix-macos-ci:${MAC_TAG}" --push .

IOS_TAG="$(python3 -I scripts/ci/sdk_ci_tag.py tag --target ios-ci)"
docker buildx build --platform linux/amd64 -f Dockerfile.sdk-ci --target ios-ci \
  -t "ghcr.io/dynacomsolutions/inix-ios-ci:${IOS_TAG}" --push .
```

The final runtime images carry the label `org.inix.visibility="private-only"` and omit build dependencies (`build-essential`, `cmake`, and `-dev` headers).

## Use in public GitHub Actions workflows

Public repositories on `ubuntu-latest` can pull the private image in trusted runs (`main`, tags, and same-repo pull requests) when `INIX_GHCR_READ_TOKEN` is set. On untrusted fork pull requests, GitHub hides repository secrets. `scripts/ci/use_private_sdk_image.sh` writes `INIX_SDK_IMAGE_USED=false` to `$GITHUB_OUTPUT` and exits with status `10` so the workflow can fall back safely to `scripts/sdk/lazy_sdks.py extract` or skip the job.

### macOS CI snippet

```yaml
- name: Try pre-baked private macOS SDK CI image
  id: private-sdk
  shell: bash
  env:
    INIX_GHCR_READ_TOKEN: ${{ secrets.INIX_GHCR_READ_TOKEN }}
    INIX_SDK_IMAGE: ${{ vars.INIX_MACOS_CI_IMAGE || 'ghcr.io/dynacomsolutions/inix-macos-ci:<pin>' }}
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
- name: Try pre-baked private iOS SDK CI image
  id: private-sdk
  shell: bash
  env:
    INIX_GHCR_READ_TOKEN: ${{ secrets.INIX_GHCR_READ_TOKEN }}
    INIX_SDK_IMAGE: ${{ vars.INIX_IOS_CI_IMAGE || 'ghcr.io/dynacomsolutions/inix-ios-ci:<pin>' }}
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

Runwarden runners can pass `INIX_REGISTRY_TOKEN` (or `INIX_GHCR_READ_TOKEN`) and `INIX_SDK_IMAGE` to `scripts/ci/use_private_sdk_image.sh`, or pull the private image directly as a job container image. Keep `INIX_GHCR_READ_TOKEN` scoped to `read:packages` only. Never print the token or pass it on the command line. `use_private_sdk_image.sh` reads the token from standard input via `docker login --password-stdin`.

## Security boundary

- Grant only `read:packages` to `INIX_GHCR_READ_TOKEN`.
- Never expose `INIX_GHCR_READ_TOKEN` to `pull_request_target` jobs that execute untrusted fork code.
- Fork pull requests receive exit code `10` and `INIX_SDK_IMAGE_USED=false` without calling `docker login`.
