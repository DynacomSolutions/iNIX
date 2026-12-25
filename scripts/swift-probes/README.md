# Swift compile/link probes

`run_swift_probes.py` tests direct Swift compiler target support on x86_64 Linux. It compiles and links three targets: iOS arm64, tvOS arm64 and macOS arm64 (no macOS x86_64: iNIX makes arm64 macOS apps only, 10.INIX-919). It never runs produced Mach-O files and does not package applications.

The runner needs extracted Apple SDK inputs, the Swift runtime/modules generated for the Apple SDK, Linux Clang resource headers and builtin headers, `swiftc`, and `llvm-readobj`. Supply an empty output directory. For example:

```sh
python3 scripts/swift-probes/run_swift_probes.py \
  --sdk-root /path/to/extracted/SDKs \
  --resource-dir /path/to/swift/usr/lib/clang/21 \
  --clang-include-dir /path/to/swift/usr/lib/clang/21/include \
  --swift-resource-dir /path/to/darwin.xtoolsdk/Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib/swift \
  --tools-directory /path/to/llvm/bin \
  --output-dir /path/to/empty/output
```

Before a longer UIKit build, isolate Swift module import with this bounded compile-only command against the matching generated macOS 26 SDK (replace the paths with the extracted inputs). It does not link or run a target binary:

```sh
timeout --signal=TERM 120s swiftc \
  -target arm64-apple-macosx12.0 \
  -sdk /path/to/darwin.xtoolsdk/Developer/Platforms/MacOSX.platform/Developer/SDKs/MacOSX26.0.sdk \
  -resource-dir /path/to/darwin.xtoolsdk/Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib/swift \
  -Xcc -resource-dir -Xcc /path/to/swift/usr/lib/clang/21 \
  -Xcc -isystem -Xcc /path/to/swift/usr/lib/clang/21/include \
  -module-cache-path /path/to/scratch/module-cache \
  -Xcc -fmodules-cache-path=/path/to/scratch/clang-module-cache \
  -c examples/swift-app-probes/foundation-import/main.swift \
  -o /path/to/scratch/foundation-import.o
```

The runner uses distinct `-resource-dir` values for Swift's Apple target modules and Linux Clang, plus the explicit Linux Clang header directory. `--tools-directory` lets Swift select a newer external `ld64.lld` for SDK stubs unsupported by the toolchain-bundled linker.

`--target` can be repeated to isolate a target. SDK discovery accepts an unversioned SDK directory or exactly one versioned SDK directory, and rejects ambiguous multiple versions. Results preserve compile and link status separately in `swift-probe-results.json`.

The fixtures do not prove SwiftPM project ingestion, full application packaging, signing, runtime behaviour, or general API coverage. The SDK API canaries under `examples/current-api-probes/` are a separate finite check.
