# 4.INIX-117 and 4.INIX-126: Linux-built binaries and files on the macOS VM

Date: 2026-10-18. Verdict: partial. Linux-built macOS arm64 sanitizer, coverage and Swift binaries run correctly on the VM, and Core Data and Core ML accept the Linux-built model files. Metal rejects the Linux-built metallib. No iOS, watchOS or tvOS code ran (INIX-245).

Workflow: `.github/workflows/vm-runtime.yml` (`workflow_dispatch` only, runner `mac-vm-apple`). Final run: [39076750083](https://github.com/DynacomSolutions/iNIX/actions/runs/39076750083), success, macOS 26.0 (25A354), Xcode 26.0, arm64. The run was dispatched through a temporary branch that carried the same job under an existing workflow name, because GitHub refuses to dispatch a workflow file that is not on the default branch yet. An earlier dispatch (39072199626) was cancelled by someone else while queued; 39074134868 passed with the first fixture build (it embedded build host paths, which are now removed).

## Inputs (`examples/vm-runtime-fixtures/`)

Built on Linux by `build.sh` from committed sources: C programs `asan.c` (heap overflow), `ubsan.c` (signed overflow), `cov.c`, and `backdeploy.swift` (actor and parameter pack, deployment target macOS 11.0, from INIX-090) built with Swift 6.4.1 and ld64.lld against the Xcode 27.0 macOS SDK. `loader.swift` is compiled on the VM. The metallib, `.mom` and `.mlmodelc` come from `scripts/appletools/` (INIX-021).

Sanitizer dylibs (`libclang_rt.asan_osx_dynamic.dylib`, `libclang_rt.ubsan_osx_dynamic.dylib`): LLVM compiler-rt, built by `scripts/compilerrt/build_compiler_rt.sh` from swiftlang/llvm-project `swift-6.4.1-RELEASE` (commit in `scripts/compilerrt/pins.env`) with the Swift 6.4.1 toolchain clang cross-compiling for arm64 macOS. They are not Apple's Xcode copies. Licence: Apache-2.0 with LLVM Exceptions (compiler-rt is also available under the legacy UIUC licence); keep this notice when redistributing. Host paths are removed by file-prefix maps in the build script and `llvm-strip -S`. The sanitizer binaries were linked with `@executable_path` as an rpath entry; the build-host rpath was deleted, so each sanitizer binary needs its dylib beside it.

## Results (run 39076750083)

| Fixture | Result |
|---|---|
| `asan` | dylib loads from `@executable_path`; AddressSanitizer reports `heap-buffer-overflow` (WRITE of size 1, 1 byte after an 8-byte region), summary `asan:arm64+0x100000938 in main+0x90`, exit 134 |
| `asan` copied to another directory | `dyld: Library not loaded: @rpath/libclang_rt.asan_osx_dynamic.dylib`, exit 134 (negative, as expected) |
| `ubsan` | `src/ubsan.c:6:7: runtime error: signed integer overflow: 2147483647 + 1 cannot be represented in type 'int'`, program continues, prints `-2147483648`, exit 0 |
| `cov-c` | runs, prints `few`, writes `cov-c.profraw` (224 bytes) |
| `cov-swift` | runs, prints `1 24`, writes `cov-swift.profraw` (616 bytes; 704 bytes in the first run, whose binary embedded host paths) |
| `backdeploy` | `LC_BUILD_VERSION` minos 11.0, sdk 27.0; starts, prints `1 24`, exit 0. It links `@rpath/libswift_Concurrency.dylib` weakly. On macOS 26 the system runtime provides concurrency, so this shows the binary starts, not that the compatibility libraries were needed |
| metallib (Linux-built) | REJECT: `CompilerError Code=1 "Compilation failed due to an interrupted connection: XPC_ERROR_CONNECTION_INTERRUPTED. This error occurred after multiple retries."` |
| metallib (Apple-built control) | ACCEPT: device Apple Paravirtual device, function `add_arrays`, pipeline state created, 1024 threads |
| `.mom` (Linux-built, `Fixture 2.mom`) | ACCEPT: entities Author, Book |
| `.mlmodelc` (Linux-built) | ACCEPT: input `x`, output `y` |
| `.mom`, `.mlmodelc` (Apple-built control) | ACCEPT, same descriptions |

Reading of the Metal result: `makeLibrary(data:)` hands the bitcode to the Metal compiler service, which dies. The container is identical in structure to Apple's (INIX-021 rebuilt Apple's files byte for byte), so the likely cause is the bitcode itself, written by LLVM 22 `llvm-as`, which Apple's reader (older LLVM) does not accept. This is inferred, not proven: no log from the compiler service was available. Linux therefore cannot yet produce a metallib the system loads; INIX-246 follows this up.

## Limits

- The committed signatures were reported as `adhoc, linker-signed` on the VM before the job re-signed everything with `codesign -f -s -`; whether the unsigned-after-edit state would run was not tested.
- Only arm64 macOS ran. x86_64 (Rosetta), iOS, iPadOS, tvOS, watchOS and visionOS were not run: these need an Apple device or simulator host (INIX-245).
- The ASan test checks one error class, UBSan one check; leak, thread and other sanitizers were not run.
- The iOS-family sanitizer runtimes (`ios`, `iossim`) were not loaded anywhere.
