# 9.INIX-679: the vm-runtime.yml checks under dxrun on Linux

.github/workflows/vm-runtime.yml (4.INIX-117, 4.INIX-126, later 246, 414 and 439) is the last workflow that runs Linux-built binaries on a
Mac (`mac-vm-apple`, macOS 26.0). The checks were moved to dxrun (4.INIX-596): every step that checks a binary or a file now has a Linux
cell, compared line by line with the Mac's own log. What is left on the Mac lane is the Metal compiler-service investigations, which are
answered and guarded by byte equality on Linux (below).

## Result

`python3 -I scripts/darwinuser/vmrt679.py run` under dxrun (macOS 26.6.2 root, 25G83), compared with the Mac log of vm-runtime.yml run
39911729207 (macOS 26.0, 25A354; the latest run, the fixtures have not changed since apart from the metallib):

| Mac step | Linux cell | verdict |
|---|---|---|
| signatures as committed (`codesign -dv`) | `darwinuser-vmrt679-signatures` (offline): the CodeDirectory of each arm64 slice parsed, every page hash recomputed | 14 of 14 lines equal; page hashes all valid |
| asan (`otool -L`, run, abort) | `darwinuser-vmrt679-run` | EQ: heap-buffer-overflow, WRITE of size 1, 1 byte after an 8-byte region, frames `main` asan+0x100000938, `malloc` dylib+0x3e568, `main` asan+0x1000008d4, summary, exit 134; `otool -L` lines equal |
| ubsan | same | EQ: the report line, the summary, `-2147483648`, exit 0 |
| coverage-c | same | EQ: `few`, exit 0, raw profile 224 bytes; the profile merges and reports (cov.c: 75% regions, 100% functions and lines, 50% branches) |
| coverage-swift | same | EQ: `1 24`, exit 0, raw profile 616 bytes; backdeploy.swift 100% regions, functions and lines |
| backdeploy (LC_BUILD_VERSION minos 11.0, `otool -L`, run) | same | EQ: the five LC_BUILD_VERSION lines, the `otool -L` lines (12 dylibs, weak flags included), `1 24`, exit 0 |
| asan from another directory (negative) | same | EQ: dyld refuses `@rpath/libclang_rt.asan_osx_dynamic.dylib` for image `4C4C4404-5555-3144-A1AF-54EF9E0422D8`, the same paths tried, exit 134 |
| load Linux-built: Core Data `.mom` | same | EQ: `ACCEPT entities=["Author", "Book"]` |
| load Linux-built: Core ML `.mlmodelc` | same | EQ: `ACCEPT inputs=["x"] outputs=["y"]` |
| load Apple-built control: `.mom`, `.mlmodelc` | same | EQ, the same two lines |
| load negative control (new; the Mac had none) | same | a C source as the model and a source directory as the compiled model: both REJECT |
| load: metallib | metal-linux cells (4.INIX-598) and appletools-selftest (`ByteEqual414`) | METAL-ELSEWHERE: dxrun has no Metal device (`REJECT Failed(what: "no Metal device")`). The library bytes equal Xcode's, and loading and dispatching on Linux is 4.INIX-598 |
| Metal bisect 246, 414 (variants, fixed libraries, Wine-pipeline libraries, offline validators, dispatch) and 439 (attribute bisect and compiler-service logs) | none on purpose | answered investigations about Apple's MTLCompilerService (docs/research/inix-246-metallib-reject.md, inix-414-metallib-bytes.md, which also holds the 439 attribute bisect). Their regression guard is byte equality with Xcode's output (appletools-selftest, `scripts/appletools/bisect_414.py --check`); dispatch is 4.INIX-598. They need a GPU compiler service that does not exist on Linux and are not a check of a Linux-built binary |

11 of 11 compared sections are EQ or METAL-ELSEWHERE, 0 differ (docs/research/artifacts/inix-679/compare.txt).

Evidence:
- docs/research/artifacts/inix-679/mac-39911729207.txt: the Mac sections of run 39911729207 (timestamps and the runner's echo lines dropped,
  nothing else changed).
- docs/research/artifacts/inix-679/dxrun.log: the dxrun log (`$W`, `$REPO`, `$DXRUN` stand for the scratch, checkout and dxrun paths).
- docs/research/artifacts/inix-679/compare.txt: the verdicts.

Cells (scripts/runner/manifest.json):
- `darwinuser-vmrt679-selftest` (offline): the parsers and comparison rules, with negatives (another access, no abort, a refused mom, a
  changed byte in a signed page), and the committed dxrun log against the Mac log.
- `darwinuser-vmrt679-compare` (offline): the committed dxrun log against the Mac log.
- `darwinuser-vmrt679-signatures` (offline): the signatures of the eight committed binaries.
- `darwinuser-vmrt679-run` (toolchain; needs `INIX_DXRUN`, `INIX_DXROOT`, qemu-aarch64): the live run and comparison.

## dxrun change

AddressSanitizer calls `task_set_exc_guard_behavior` at start. dxrun's MIG server did not know task.defs routines 52 and 53 (message
ids 3452 `task_get_exc_guard_behavior`, 3453 `task_set_exc_guard_behavior`) and answered MIG_BAD_ID, so every ASan run printed
`task_set_exc_guard_behavior returned -303`, a line the Mac does not print. scripts/darwinuser/dxrun/mach.c now keeps the behaviour and
reads it back; nothing raises guard exceptions under dxrun. Found with `DXRUN_TRACE`; no Apple binary was read.

## Differences that are not failures

- **Symboliser format.** The Mac prints `in main+0x90 (asan:arm64+0x100000938)` (atos); dxrun prints `in main
  (/path/asan:arm64+0x100000938)` (the dladdr fallback, there is no atos). The comparison takes function, module base name and module
  offset, which are equal. dyld frames are left out: the dyld build differs (26.0 against 26.6.2).
- **One shadow byte** of a neighbouring allocation (`06` on the Mac, `04` here) belongs to another, earlier allocation of the runtime, not to
  the fixture's buffer; the bytes around the bad address are equal.
- **Signatures are not enforced by dxrun.** The Mac step re-signed and ran; dxrun does not check code signatures. The signature cell
  instead verifies every page hash of each committed CodeDirectory against the file's bytes, which is what the kernel checks on a Mac.
- **llvm-profdata version.** The raw profiles are version 10; LLVM 23.1.3's llvm-profdata wants 11. Swift 6.4.1's llvm-profdata and
  llvm-cov (the compiler that built them) read them; `run --llvm DIR` adds that report.
- **Coverage mapping path.** The committed cov-c and cov-swift name their source as the 4.INIX-117 build checkout's absolute path in the
  coverage mapping (build.sh compiles relative paths, but the mapping records the compilation directory). The report is shown with the
  prefix removed; rebuilding the fixtures with `-fcoverage-compilation-dir=.` would remove it from the binaries (not done here: the Mac log
  was taken from these exact binaries).

## Still not covered

- **Old OS runtimes.** The row title says "back-deploy on old OS". The Mac lane never ran an old OS either: every vm-runtime.yml run was
  on macOS 26.0, and the back-deploy check is that a minos 11.0 binary with the force-loaded compatibility libraries loads and runs on a
  current system. That is what dxrun reproduces. Running it on macOS 11 to 15 needs a Darwin root of each, from an older Cirrus image
  (multi-day, the root assembly of 4.INIX-616 for each version); this is a gap of both lanes, not a regression. A follow-up row could add
  roots for 13 and 15.
- **Metal on the loader path.** As above, Metal is 4.INIX-598, not dxrun.

## Linux-built loader

examples/vm-runtime-fixtures/bin/loader is new: src/loader.swift compiled on Linux by build.sh (Swift 6.4.1, MacOSX27.0.sdk, target
macos14.0, no host path in the binary; rebuilt twice, byte-identical). Swift's Linux resource directory carries CoreFoundation, Block,
dispatch and os modules that shadow the SDK's, so build.sh links a resource directory without them (the approach of
scripts/macos-cross/run.py). The Mac step compiled the loader with the Mac's swiftc; on Linux there is none.

## RETAINED

The RETAINED list of scripts/ci/no_mac_runners.py exists only on the 9.INIX-595 branch (PR #743, open), not on main, where this row
started. With this row every vm-runtime.yml check of a binary or file has a Linux cell, so the entry `"vm-runtime.yml"` can go together
with the workflow itself. That is a two-line change on top of #743 (drop the entry, delete the workflow) and is left to the branch that
carries the list: deleting the workflow here would make #743's check fail on a RETAINED file that no longer exists.
