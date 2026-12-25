# Binary dependency tools (3.INIX-015)

- `make_xcframework.py`: Linux replacement for `xcodebuild -create-xcframework` plus a minimal fat Mach-O writer (`lipo -create`). `--self-test` is offline and needs no SDK; it cross-checks with `llvm-lipo` when installed.
- `run.py`: builds `examples/binary-deps`, asserts Mach-O load commands and writes `docs/research/evidence/inix-015-evidence.json`. Needs the Swift 6.4.1 toolchain, LLVM 23.1.3 and the Xcode 27.0 SDKs (see `docs/research/inix-015-binary-deps.md`, section Reproduce).
