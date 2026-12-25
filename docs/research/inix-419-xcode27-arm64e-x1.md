# INIX-419: real arm64e.x1 objects from Xcode 27, against the Linux slice

Task: INIX-419 in `TASKS.md`. Date: 2026-10-28. Run: https://github.com/DynacomSolutions/iNIX/actions/runs/40652091839 (`codesign verify`, scope `x1-inix-419`, ref `inix-419`, runner `[apple-builder, apple-xcode27]`, Xcode 27.0 27A266a, macOS 26.5, Apple clang 21.0.0, Swift 6.4, success). Full output: `docs/research/artifacts/inix-419/xcode27-results.txt.gz` (probe: `scripts/signing/vm_x1_compile.sh`). Nothing was executed as an arm64e.x1 process (owner 2026-10-21: no device).

## 1. What Xcode 27 does with arm64e.x1

`-target arm64e.x1-apple-ios27.0` (and `-arch arm64e.x1`) works in clang and swiftc; C, Objective-C and Swift objects and both link routes (`swiftc` driver, `clang -fuse-ld=ld`) succeed.

| Item | arm64e (control) | arm64e.x1 |
|---|---|---|
| object and image header words | `0100000c 80000002` | `0100000c 8000000c` |
| `lipo -info` | `arm64e` | `arm64e.x1` |
| `otool -hv` (objects and images) | `ARM64 E USR00` | `ARM64 E.X1 USR00` |
| `codesign -dvv` Format | `Mach-O thin (arm64e)` | `Mach-O thin ((16777228:12))` (codesign has no name for x1) |
| clang cc1 | `-fptrauth-abi-version=0`, ptrauth calls, returns, intrinsics, indirect gotos, auth traps, vtable discrimination, objc isa/class-ro/sel | the same flags, plus `-target-cpu apple-a20` with `+cpa`, `+pauth-lr`, `+mte`, `+fpac`, `+sme*`, `+v8.7a` |
| code | `add`, `pacibsp`, `retab`, `autibsp` | `addpt` (FEAT_CPA) for pointer arithmetic; `pacibsppc`, `autibsppc`, `retabsppc #off` (FEAT_PAuth_LR) |
| `__text` of the same C file | 0x68 bytes | 0x64 bytes (`addpt` replaces `add`+`mov`) |
| load commands of the linked image | 22 commands | the same 22 commands, same order and kinds |
| relocations (`otool -rv`) | PAGE21, PAGOF12, BR26, ADDEND, UNSIGND, 11 | the same kinds; only the number of entries shifts with the code |
| fixups (`dyld_info -fixups`) | `auth-rebase`, `auth-bind`, `__auth_got`, `__auth_stubs` | the same forms and diversifiers |

Everything outside the header subtype word and the code is identical between Xcode 27's arm64e and arm64e.x1 output. The ptrauth ABI version is 0 in both (flag 0x80000000, version bits 24 to 27 zero), matching section 1 of `inix-235-arm64e-x1-ioslab.md`.

## 2. Linux slice against Xcode 27

The 7.INIX-235 image (`IOSLab-arm64e-x1.app.zip`, read by the same Xcode 27 tools): header `0100000c 8000000c`, `otool -hv` `ARM64 E.X1 USR00`, `lipo -info` `arm64e.x1`, and `dyld_info -fixups` reads `auth-rebase`, `auth-bind` and `__auth_got` entries. So the header, cpusubtype, ABI bits, chained-fixup forms and auth sections of the Linux link match Xcode 27's output; the earlier "unknown name" of Xcode 26 (7.INIX-235 section 6) is gone with Xcode 27. Differences that are not defects: the Linux image links the full lab (many more dylibs, weak ones too), has the stand-in's ad hoc signature, and lld writes no `LC_SOURCE_VERSION`; Apple ld adds a source version load command.

## 3. Gaps

- Code: the Linux slice is arm64e code, so it has no `addpt` and no PAuth_LR sequences. Xcode 27 x1 images do. The slice therefore differs in `__text` from a real x1 build.
- Linux fix, partial: `scripts/ios-lab/x1_objects.py` compiles C and Swift for arm64e with `+cpa` and `-aarch64-use-featcpa-codegen` (clang: `-Xclang -target-feature -Xclang +cpa -mllvm ...`; swiftc: `-Xcc -Xclang -Xcc -target-feature -Xcc -Xclang -Xcc +cpa -Xllvm ...`), which emits `addpt`, and rewrites the object cpusubtype to 0x8000000c. Run: `PASS c` and `PASS swift`; `llvm-otool -hv` reads `ARM64 E.X1 PAC00`. The patched lld already accepts x1 objects (7.INIX-235), but the link of such objects was not run here (the patched linker is a local build, not on this host). `scripts/ios-lab/run.py` is unchanged; wiring the helper into the `device-arm64e-x1` target is the follow-up.
- LLVM 23.1.3 has no AArch64 codegen for `+pauth-lr` returns with the Darwin arm64e ABI (`-mbranch-protection=pac-ret+pc` fails with "Cannot select AUTH_TC_RETURN"), so `pacibsppc` and `retabsppc` cannot be produced on Linux. Needs a newer LLVM or Apple's fork.
- The Linux helper compiles C and Swift only; Objective-C was not run (the same clang flags should apply).
- Nothing executed, as before. Running x1 needs an A20-class core (or a simulator that accepts the slice; 7.INIX-206 and 7.INIX-429 cover what macOS allows).
- The upload of the probe objects as a workflow artefact found no files (cause not investigated); the text dump is the evidence, so the objects themselves were not compared byte for byte on Linux.
