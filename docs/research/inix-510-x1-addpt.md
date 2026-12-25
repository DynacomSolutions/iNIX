# INIX-510: Xcode 27's `addpt` rules for arm64e.x1, and the x1 route in CI

Task: INIX-510 in `TASKS.md`, follow-up of `inix-501-x1-pauthlr.md`. Date: 2026-10-29.

## When Xcode 27 uses `addpt`

Probe: `scripts/ios-lab/x1_probe/addpt.c` (21 pointer-arithmetic shapes) compiled by Xcode 27.0 at -O0, -O1, -O2 and -Os on the `x1-xcode27` runner (run https://github.com/DynacomSolutions/iNIX/actions/runs/40761058832; output `docs/research/artifacts/inix-510/xcode27-addpt-O*.txt`). Rules read off it:

1. A pointer addition whose result is a value (returned, stored, passed, compared, selected, or the base of a further addition) is `addpt Xd, Xn, Xm{, lsl #n}`.
2. A constant offset is a plain `add Xd, Xn, #imm` (addpt has no immediate form): `&s->c` is `add x0, x0, #16`.
3. A pointer addition that only forms a load or store address is folded into the register addressing mode: `a[i]` is `ldr x0, [x0, x1, lsl #3]`, `p[n]` bytes `ldrsb w0, [x0, x1]`.
4. `(gep p, x+y)` stays one addition: `a[i + 3]` is `lsl x8, x1, #3; add x8, x8, #0x18; ldr x0, [x0, x8]`, not `addpt` plus a displacement.
5. Pointer induction variables are not strength-reduced into post-increment addressing: `sum` keeps `ldr x10, [x0, x9, lsl #3]` with an index, and vector loops use `addpt` for the block address.

## The patch (`scripts/llvm-x1/x1.patch`)

Besides the 7.INIX-501 changes: a constant `ptradd` selects `ADDXri`/`SUBXri`; the register addressing-mode selectors (`SelectAddrModeWRO`, `SelectAddrModeXRO`) accept `PTRADD` like `ADD`; InstCombine does not split `gep p, x+y` in `+cpa` functions; LoopStrengthReduce skips `+cpa` functions.

## Result (`scripts/ios-lab/x1_probe/compare.py`, patched clang against Xcode's `otool -tv`, normalised)

75 of 84 function bodies are identical across the four levels; the `x1-addpt-compare` cell requires 18 shapes to match (`p_ret`, `p_ret_idx`, `ld_idx_c`, `ld_idx`, `st_idx`, `ld_char`, `arg_idx`, `arg_field`, `arg_field_idx`, `ld_field_idx`, `ld_twice`, `ld_ret_both`, `ld_2d`, `cmp_end`, `diff`, `st_ptr`, `ld_mixed`, `mem_call`) at every level. The same three sources as in 7.INIX-501, compiled by Xcode 27 and by the Linux route (run https://github.com/DynacomSolutions/iNIX/actions/runs/40770843270): `c.o` 0 of 16 instruction lines differ (was 5), `objc.o` 0 of 18, `swift.o` 0 of 20 (was 6, the module name; the probe is now `swift.swift`). Apple's ld links the Linux objects into a dylib (`-undefined dynamic_lookup` for the probe's `_ext`): `E.X1 USR00 DYLIB`.

## Remaining differences (9 of 84, all in vectorised loops or compare selection)

- `sum` and `fill` (loops): at -O1 the loop exit is `subs x1, x1, #1; b.ne` in Xcode and `cmp x9, x1; b.ne` here (a different induction-variable choice); at -O2 and -Os the vectorised bodies differ in register allocation and in how the induction value is kept. Same data, same `addpt` blocks.
- `sel` at -O0: `cbz` against `cbnz` (branch polarity of the unoptimised select).

## CI (no new runner pool, no long rebuild per run)

- `scripts/ci/x1-inputs.sh`: the patched clang as one registry artefact `ci/inix-x1-inputs:<key>`, key = hash of the script, `common.sh`, `scripts/llvm-x1/build.sh` and `x1.patch`. Built once on a miss in the `toolchain inputs` job (LLVM 23.1.3 sha256-pinned as host compiler; cmake and ninja from pip; AArch64-only clang), pushed, and restored by `pull`, which checks `bin/clang` against the `SHA256SUMS` written at build time. The host build of this PR is `0a5ec5b12e7d71b46e8f179064cd3d4584eca0e9ee4bcb6b480b63641debf2a8  bin/clang` (`toolchains/llvm-x1`); a pod build is not byte-identical, so the pin enforced in CI is the artefact's own sum, and the sources are pinned by LLVM commit 0d261d1ca552 plus the patch hash in the key.
- Cells (group `ios`, recipes `xcode-inputs,x1-inputs`): `x1-objects-run` (`x1_objects.py --x1-clang`: C, ObjC and Swift objects with `addpt`, PAuthLR returns and the x1 subtype), `x1-addpt-compare` (`compare.py`), and the offline `x1-objects-selftest`.
