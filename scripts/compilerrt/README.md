# Darwin compiler-rt and Swift back-deployment libraries on Linux (INIX-090)

See `docs/research/inix-090-compiler-rt.md`. Pins are in `pins.env`; sources are cloned shallow into the work directory, never committed.

- `build_compiler_rt.sh DATA WORK`: CMake/ninja cross-build of compiler-rt (builtins, sanitizers, profile) from swiftlang/llvm-project `swift-6.4.1-RELEASE` against the Xcode 27.0 SDKs.
- `build_swift_compat.py --data DATA --work WORK`: `libswiftCompatibility50/51/56/Concurrency/DynamicReplacements/Packs.a` from swiftlang/swift `swift-6.4.1-RELEASE`, compiled directly with the toolchain clang.
- `../swiftbuild/make_compat_sdk.py`: installs both into a copy of a Swift resource directory or Swift SDK bundle.
- `prove.py`: link proofs and negative tests, writes the evidence record. `compare_symbols.py`: symbol comparison with a reference tree.
- Self-tests: `python3 -I build_swift_compat.py --self-test`, `python3 -I prove.py --self-test`, `python3 -I ../swiftbuild/make_compat_sdk.py --self-test`.

INIX-116: `build_compiler_rt.sh` now also builds the watchOS arm64_32 builtins (`patches/0001-builtins-add-arm64_32.patch`, applied to the checkout) and the tvOS/watchOS sanitizer and profile runtimes (`sdk-shim/AvailabilityInternal.h` plus empty `__TVOS_PROHIBITED` / `__WATCHOS_PROHIBITED`, because the 27 SDKs mark `fork`, `posix_spawn*` and others unavailable). `prove.py --set 116` runs the tvOS and watchOS cells. See `docs/research/inix-116-compilerrt-rest.md`.

INIX-152: `patches/0002-profile-add-arm64_32.patch` adds the watchOS arm64_32 slice to `libclang_rt.profile_watchos.a`; `prove.py --set 152` proves the link and the decision on `___chkstk_darwin` and `___llvm_orderfile_*`. See `docs/research/inix-152-profile-arm64-32.md`.
