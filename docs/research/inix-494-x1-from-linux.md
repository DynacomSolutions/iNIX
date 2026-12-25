# INIX-494: the Linux arm64e.x1 slice with CPA code, linked by the patched lld, read by Xcode 27

Task: INIX-494 in `TASKS.md`, follow-up of `inix-419-xcode27-arm64e-x1.md`. Date: 2026-10-28.

## What changed

- `scripts/ios-lab/run.py` (target `device-arm64e-x1`) now compiles the whole lab (ShareCore, IOSLab, shim, Swift and ObjC canaries) as arm64e with `+cpa` and `-aarch64-use-featcpa-codegen` (flags in `scripts/ios-lab/x1_objects.py`: `CLANG_CPA`, `SWIFT_CPA`), retags every object to cpusubtype 0x8000000c, links with the patched `ld64.lld -arch arm64e.x1`, and checks that the image contains `addpt`.
- The patched lld was built from the pinned recipe (`scripts/lld-arm64e/build.sh`, LLVM 23.1.3 commit 0d261d1ca552, under `/var/tmp/inix-494`, IOWeight=10).
- Linux run (patched lld, Xcode 27.0 SDK): all five targets build and pass; the x1 target has `device-arm64e-x1-addpt: exit 0` (2222 `addpt` in the image), 59 of 59 per-slice checks, and 92 of 92 negatives pass. Evidence: `docs/research/evidence/inix-494-evidence.json`.
- `x1_objects.py` also builds an Objective-C object (`PASS objc`, `PASS c`, `PASS swift`; selftest `PASS x1_objects selftest`).

## Xcode 27 reading (run https://github.com/DynacomSolutions/iNIX/actions/runs/40679288539, scope `x1-inix-419`, Xcode 27.0, `x1-xcode27` job, success)

Output: `docs/research/artifacts/inix-494/xcode27-linux-x1-results.txt.gz`.

- The three Linux objects (`c.o`, `objc.o`, `swift.o`): header words `0100000c 8000000c`, `lipo -info` `arm64e.x1`, `otool -hv` `ARM64 E.X1 USR00`; `otool -tv` shows `addpt`.
- Apple's ld (via `swiftc -emit-library`, target `arm64e.x1-apple-ios27.0`) links the Linux objects into a dylib: `rc=0`, `otool -hv` `ARM64 E.X1 USR00 DYLIB`, `lipo -info` `arm64e.x1`, `addpt` still in `__text`.
- The Linux-linked IOSLab image: `lipo -info` `arm64e.x1`, `otool -hv` `ARM64 E.X1 USR00 EXECUTE` (47 load commands), `dyld_info -fixups` reads `auth-rebase`, `auth-bind` (`__auth_got`, `__objc_data`), `vtool` reads iOS 27.0, `codesign -s -` signs it and `codesign -dvv` reads `Mach-O thin ((16777228:12))`. `otool -tv` shows `addpt`.

So the open code gap of 7.INIX-419 for FEAT_CPA is closed: a Linux-built x1 slice has the same header, fixups and `addpt` code as Xcode 27 output.

## Why the upload found no files (7.INIX-419 item)

It did find them: `upload-artifact` logged "13 files uploaded" and finalised the artefact, but the REST listing and `gh run download` return nothing. The runner's artefact service does not register uploads on this repository (the same finding as `perf-report` in `inix-295-perf-labs.md`). Fix: the `x1-xcode27` job no longer uploads; `scripts/signing/vm_x1_compile.sh` prints the objects and images as a base64 tar between `=====INIX-419-TAR-BEGIN` and `=====INIX-419-TAR-END` (works: the tar from run 40679288539 decodes).

## Gaps

- `+pauth-lr` returns (`pacibsppc`, `autibsppc`, `retabsppc`) are not produced: LLVM 23.1.3 cannot select `AUTH_TC_RETURN` with `-mbranch-protection=pac-ret+pc`. Linux x1 code keeps `pacibsp` and `retab`. Needs a newer LLVM or Apple's fork.
- Nothing was run as an x1 process (owner 2026-10-21: no device).
- `target-cpu apple-a20` and the other Xcode 27 feature flags are not set; only `+cpa` is.
