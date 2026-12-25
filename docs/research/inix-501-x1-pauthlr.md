# INIX-501: Linux arm64e.x1 code with pauth-lr returns and the apple-a20 feature set

Task: INIX-501 in `TASKS.md`, follow-up of `inix-494-x1-from-linux.md`. Date: 2026-10-28.

## Upstream check

LLVM main (e64bf58147e9, 2026-10-28) has the same hole as the pinned 23.1.3 (0d261d1ca552): `AUTH_TCRETURN` has patterns for no-BTI/no-PAuthLR (`TailCallAny`) and BTI (`TailCallX16X17`) only, none for `TailCallNotX16` (PAuthLR without BTI), so `-mbranch-protection=pac-ret+pc` on arm64e fails with `Cannot select ... AUTH_TC_RETURN`. Nothing upstream gives arm64e `pacibsppc`/`retabsppc` or an `apple-a20` CPU, and Apple's `swiftlang/llvm-project` was not reachable as a pinned commit that Swift 6.4 pairs with. So the pin is LLVM 23.1.3 plus a patch.

## The patch (`scripts/llvm-x1/x1.patch`, built by `scripts/llvm-x1/build.sh`, installed at `toolchains/llvm-x1`)

1. `AUTH_TCRETURN` pattern for `TailCallNotX16` (both operands out of x16 and x17).
2. `ptrauth-returns` on a `+pauth-lr` core selects the PAuthLR frame code (what Xcode 27 does for arm64e.x1, with no `-mbranch-protection`).
3. `-mcpu=apple-a20` with the 44 features of Xcode 27's cc1 line (`+cpa`, `+pauth-lr`, `+mte`, `+fpac`, SME and so on).
4. `addpt` (`-aarch64-use-featcpa-codegen`) is on by default, but a pointer addition that only feeds a load or store address is folded into the addressing mode, as Xcode 27 does.
5. No explicit LR check before authenticated tail calls on `+fpac` cores, and no `.cfi_negate_ra_state_with_pc` on Mach-O (Xcode 27 emits neither; it uses compact unwind).

Swift 6.4.1's LLVM cannot do PAuthLR, so `x1_objects.py` and `run.py` run `swiftc -emit-ir`, rewrite the `llvm.ptrauth` globals into upstream `ptrauth (...)` constants (`rewrite_ptrauth_ir`, selftest included) and compile the IR with the patched clang. `--x1-clang` / `INIX_X1_CLANG` switches it on; without it the 7.INIX-494 route is unchanged.

## Linux evidence

- `x1_objects.py`: `PASS objc`, `PASS c`, `PASS swift` (each: cpusubtype 0x8000000c, `addpt`, `pacibsppc` with `retabsppc` or `autibsppc`); `PASS x1_objects selftest`.
- `scripts/ios-lab/run.py --x1-clang ... --lld-arm64e ...`: `ALL OK`; `device-arm64e-x1-addpt: exit 0`, `device-arm64e-x1-pauthlr: exit 0`, 59 of 59 bundle checks. The image holds 2115 `addpt`, 983 `pacibsppc`, 709 `retabsppc`, 293 `autibsppc`. Evidence: `docs/research/evidence/inix-501-evidence.json`; objects and image under `docs/research/artifacts/inix-501/`.

## Xcode 27 comparison (run https://github.com/DynacomSolutions/iNIX/actions/runs/40732170072, `x1-xcode27`, success)

Same three sources compiled by Xcode 27 for `arm64e.x1-apple-ios27.0` against the Linux objects (`xcode27-compare-results.txt.gz`):

- `objc.o`: instruction text identical (0 of 18 lines differ), `pacibsppc`, `addpt`, `retabsppc`; the load commands and headers (`E.X1 USR00`) match.
- `swift.o`: identical except the mangled module name (the Linux file is named `s.swift`, Xcode's run `swift.swift`): `pacibsppc`, `addpt`, `retabsppc` in both.
- `c.o`: one residual difference: for `a[i + 3]` Xcode emits `lsl; add; ldr` (no `addpt`), the patched clang emits `addpt x8, x0, x1, lsl #3; ldr [x8, #24]`. All other lines, including the `pacibsppc`/`autibsppc` tail-call function, match.
- The Linux-linked IOSLab image reads as `E.X1 USR00 EXECUTE` with the same PAuthLR instructions.

## Gaps

- The `c.o` indexing difference above (an `addpt` that Xcode does not use for a scaled array index); executables are not byte-comparable anyway.
- The Linux Swift route depends on a text rewrite of Swift's IR; a Swift whose LLVM does PAuthLR would remove it.
- The dylib link of the C object in the comparison fails with an undefined `_ext` (the probe source calls an external function); the Linux objects were still read by `otool`.
- Nothing was run as an x1 process (owner 2026-10-21).
- The patched clang is a local build (about 3300 steps, `toolchains/llvm-x1`), not a download; CI does not run the x1 route.
