# examples/binary-deps

Fixtures for 3.INIX-015, driven by `scripts/binary-deps/run.py` (see `docs/research/inix-015-binary-deps.md`).

- `MixedLang`: SwiftPM package. Swift calls C, Objective-C (hand-written module map) and C++ (Swift C++ interoperability).
- `BridgingApp`: Swift plus Objective-C through a bridging header, built with `swiftc` and `clang` (SwiftPM cannot).
- `NativeLibs`: static library `StatLib` and dynamic framework `DynKit` consumed by an app; checks install name, rpath and load commands.
- `Xcf`: static library `BinKit` built per platform slice, packed with `scripts/binary-deps/make_xcframework.py`, consumed by `Consumer` through `.binaryTarget(path:)`. `BinKit.xcframework` is generated and not committed.
- `Negative`: packages that must fail (bridging header in a package, mixed-language target, system library without module map).

Nothing here is executed; binaries are only built and inspected.
