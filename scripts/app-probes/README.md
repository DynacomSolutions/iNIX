# Linux GUI app probes

`run_app_probes.py` builds a small Objective-C app for iOS and tvOS arm64 device and simulator, and macOS arm64 (no macOS x86_64: iNIX makes arm64 macOS apps only, 10.INIX-919). It writes app bundle layouts and a resource, ad-hoc signs each bundle with pinned `rcodesign` 0.29.0, validates Mach-O headers and load commands, independently checks explicit `CodeResources` file digests and the CodeDirectory SHA-256 special slots for Info.plist and CodeResources, packages mobile `.ipa` and macOS `.zip` files with executable modes preserved, and re-verifies the packaged executable. A controlled post-signature byte modification must be rejected by the signature verifier. The app binaries are never executed. By default, all five targets run; repeat `--target` to select targets such as `--target macos-arm64 --target ios-arm64` for an isolated diagnostic.

The signer input must be the Linux x86_64 `rcodesign` 0.29.0 binary with SHA-256 `dab9a7465f96aba3c81e793775510f745b91a46b6418e89f7317b5d8fc7bcea2`. Its upstream archive was separately verified against release SHA-256 `dbe85cedd8ee4217b64e9a0e4c2aef92ab8bcaaa41f20bde99781ff02e600002`. This only checks the ad-hoc signature and selected bundle resource hashes. It does not establish Apple platform trust, distribution signing, installability or runtime behaviour.

Diagnostic mode reports compilation/package evidence separately from current-SDK acceptance. `--require-current-sdk` enforces the 16 October 2026 profile: iPhoneOS 27.1, AppleTVOS and MacOSX 27.0. Xcode 26 inputs can be used to test the toolchain path, but must report acceptance failure. This probe's compile and package result does not broaden the finite API inventory in `../../examples/app-probes/canary-inventory.json`.

Buildx invocation with operator-supplied input paths (the signer context must contain the pinned binary at its root as `rcodesign`):

```sh
docker buildx build --platform linux/amd64 --file Dockerfile.app-probes \
  --build-arg PROBE_IMAGE='<pinned-linux-amd64-probe-image>' \
  --build-arg SDK_INPUT_SHA256='<sdk-input-sha256>' \
  --build-arg REQUIRE_CURRENT_SDK=0 \
  --build-context app-sdk-input='<directory-containing-Xcode.app>' \
  --build-context app-signer-input='<directory-containing-rcodesign>' \
  --target evidence --output type=local,dest='<empty-output-directory>' .
```

Set `--build-arg APP_PROBE_TARGETS='macos-arm64 ios-arm64'` to run only those targets in the container. Leave it empty to run all five. The result records requested targets, and any strict acceptance result from a targeted run applies only to those targets, not the full matrix.

Use `REQUIRE_CURRENT_SDK=1` for the strict stage. It fails unless all app builds pass and all SDK versions meet the current profile.
