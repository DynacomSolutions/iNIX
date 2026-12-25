# SDK-backed framework canaries

`run_sdk_probes.py` is a separate, SDK-backed probe. Give it a read-only root containing an extracted `Xcode.app` or SDK directories and an empty external output directory. It discovers SDKs by their `SDKSettings.json`, captures each SDK version and settings hash, then compiles and links Objective-C framework canaries on x86_64 Linux. It records each command, timeout, diagnostic, raw Mach-O inspection output and successful output hash. One target failure does not prevent attempts on the remaining targets.

Each matrix target runs two independent canaries: a Foundation `NSDate` baseline, then a target framework class call (UIKit for iOS, tvOS and visionOS; WatchKit for watchOS; AppKit for macOS). Targets include simulator variants and both macOS architectures. The finite inventory is [canary-inventory.json](../../scripts/sdk-probes/canary-inventory.json); matching source examples are in [examples/sdk-probes](../../examples/sdk-probes/). It lists only the APIs actually compiled by these canaries. Each result captures raw `llvm-readobj` and `llvm-objdump` output, SDK version and `SDKSettings.json` hash. A pass establishes only that the selected SDK headers and framework stubs supported those specific compile/link canaries with the recorded toolchain. It does not build an app or bundle, compile Swift, generate resources, sign, execute on Apple hardware, or establish broad API coverage. Build outputs are dylibs and are never run.

The default is **diagnostic mode**: the runner reports whether canaries build, without claiming the SDK is current. This keeps older SDK inputs useful for toolchain diagnostics. To enforce the current stable SDK floor checked against Apple's system-requirements table on 16 October 2026, pass `--require-current-sdk`. The profile requires iOS and iOS Simulator 27.1, and tvOS, watchOS, visionOS and macOS 27.0. Add or override an SDK-specific floor with repeatable `--minimum-sdk SDK=VERSION` arguments, for example `--minimum-sdk iPhoneOS=27.1`. Version acceptance is reported separately from compile/link status. With `--continue-on-failure`, old SDK inputs still run every canary and write diagnostics, but the overall result remains failed and the strict gate rejects it.

Example host invocation:

```sh
python3 scripts/sdk-probes/run_sdk_probes.py \
  --sdk-root /path/to/extracted/Xcode.app \
  --output-dir /path/outside/the/repository/sdk-probe-results \
  --sdk-input-sha256 <source-archive-sha256> \
  --continue-on-failure
```

For current stable SDK acceptance, add `--require-current-sdk`. An Xcode 26 input remains diagnostic by default and fails this explicit current-SDK acceptance profile.

`Dockerfile.sdk-probes` expects an amd64 toolchain image containing Clang, `ld64.lld`, `llvm-readobj`, `llvm-objdump`, and Python 3. It accepts a named BuildKit context called `sdk-input` containing the extracted vendor SDK input. The `evidence` target preserves per-target failures in its JSON export. The `strict` target exits unsuccessfully unless every target passes. Set `REQUIRE_CURRENT_SDK=1` to apply the current stable SDK profile in either target; with the evidence target this records a failing acceptance result while preserving diagnostic output, and with the strict target it exits unsuccessfully. No Docker socket, privileged container, KVM, or Apple hardware is used inside the build.

BuildKit export examples (run from the repository root with Buildx connected to the approved remote builder):

```sh
docker buildx build --platform linux/amd64 --file Dockerfile.probes \
  --target evidence --output type=local,dest=/path/to/probe-evidence .

docker buildx build --platform linux/amd64 --file Dockerfile.sdk-probes \
  --build-arg PROBE_IMAGE=example/toolchain:tag \
  --build-arg SDK_INPUT_SHA256=sha256-of-source-archive \
  --build-arg REQUIRE_CURRENT_SDK=1 \
  --build-context sdk-input=/path/to/extracted/Xcode.app \
  --target evidence --output type=local,dest=/path/to/sdk-evidence .
```

For a strict SDK gate, use `--target strict` without the local evidence exporter. The default final stage in `Dockerfile.sdk-probes` is `strict`; choose `--target evidence` explicitly to export a manifest even when individual canaries fail. The paths, image reference and digest are caller-supplied inputs, not repository defaults.
