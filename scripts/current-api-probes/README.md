# Current macOS API canary

The runner checks a finite Objective-C canary: `NSViewCornerRadius` and two factory methods. It must compile and link against the macOS 27.0 SDK. The same source must fail against the macOS 26.0 SDK with Clang's `unknown type name 'NSViewCornerRadius'` diagnostic; an unrelated failure is rejected. The JSON records commands, tool versions, SDK settings hashes, source hash and linked output hash.

The offline container uses LLVM 23 in `linux/amd64` and two BuildKit named contexts containing extracted SDK trees. The runner locates the SDKs by their `SDKSettings.json` version, not by path alone. It does not execute the linked Mach-O or claim coverage beyond this API canary.

```sh
docker buildx build --platform linux/amd64 --file Dockerfile.current-api-probes \
  --build-arg PROBE_IMAGE='<pinned-linux-amd64-LLVM-23-probe-image>' \
  --build-context current-sdk-input='<directory-containing-macOS-27-SDK-tree>' \
  --build-context diagnostic-sdk-input='<directory-containing-macOS-26-SDK-tree>' \
  --target evidence --output type=local,dest='<empty-evidence-directory>' .
```

Evidence is exported from the `evidence` target. The default final `strict` target returns failure if the positive compile/link or expected negative compile does not meet the check.
