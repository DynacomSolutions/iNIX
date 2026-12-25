# 4.INIX-246: why the Metal compiler service rejected the Linux-built metallib

Verdict: cause found and fixed. The Linux libraries were rejected because their bitcode was written by LLVM 22, which uses opaque pointers. Apple's bitcode reader is typed-pointer LLVM. The fix assembles the same module text, written in Apple's typed-pointer dialect, with Apple's own `metal-as.exe` (the Wine Metal tools of 4.INIX-168 and 4.INIX-169). The three Linux-built libraries now load with `newLibraryWithURL` and create compute pipeline states on the `mac-vm-apple` runner. Run: [39726678215](https://github.com/DynacomSolutions/iNIX/actions/runs/39726678215), success.

## Correction of 4.INIX-126

The runner has a Metal device (`MTLCreateSystemDefaultDevice` is not nil: "Apple Paravirtual device"), so no offline substitute was needed. The 4.INIX-126 loader reported the failure under "makeLibrary(data:)", but that call and `newLibraryWithURL` accept every file in this note, including the rejected ones; both only read the MTLB container. The compiler service runs when a pipeline state is made. `XPC_ERROR_CONNECTION_INTERRUPTED` is the error of `makeComputePipelineState`. (The 4.INIX-117 run recorded the whole sequence as one rejection.)

## Bisect

`scripts/appletools/bitcode.py` reads and writes the LLVM bitstream (it round-trips all five committed Apple libraries and AIR files byte for byte). `scripts/appletools/bisect_246.py` builds one-difference variants from Apple's library and the old Linux library, all packed by the same MTLB packer, so the container is not a variable. Files: `examples/vm-runtime-fixtures/bisect/`.

| Variant | Difference from the old Linux library | Pipeline state |
|---|---|---|
| `linux` | none (LLVM 22 `llvm-as`) | FAIL, `XPC_ERROR_CONNECTION_INTERRUPTED` |
| `linux-ident` | identification string "LLVM22.1.8" removed, as Apple's is empty | FAIL, same |
| `linux-kinds` | Apple's METADATA_KIND and OPERAND_BUNDLE_TAGS blocks (LLVM 22 writes longer tables) | FAIL, same |
| `linux-ident-kinds` | both | FAIL, same |
| `apple-opaque` | Apple's bitcode, only the pointer type records changed to opaque | FAIL, `CompilerError 2 Compilation failed` |
| `apple` | Apple's library | OK, 1024 threads |

The identification block, the metadata kind table and the bundle tag table are not the cause. The MTLB container is not the cause (the `apple` variant and the fixed library use the same packer). What stays is the instruction and type encoding, where the only structural change between the writers is the pointer type: Apple's type table has `POINTER` records (code 8) and typed `getelementptr`, `load` and `store`; LLVM 22 has `OPAQUE_POINTER` (code 25), plus `captures(none)` and `memory(...)` attribute encodings that Apple's reader does not know (`nocapture`, `argmemonly`). `apple-opaque` is a crude edit (the instructions still carry typed-pointer operands), so its different error code only shows that Apple's reader does not accept opaque pointer types either; it is not a clean proof by itself. The proof is the next section.

The compiler service log on the runner shows the service accepting the fixed library ("MTLCompiler upgrade pass forced to use air version 2.7", "Compilation SUCCESS"). The failing libraries left no service line in the last 60 lines of `log show`, consistent with the service dying; no crash report was found in `DiagnosticReports`.

## Fix

`scripts/appletools/metal.py` writes Apple-dialect text (`float addrspace(1)*` pointers, `argmemonly`, `nocapture`, `%struct._texture_2d_t = type opaque` for textures; the attribute spellings are what Apple's `metal-opt -S` prints for the oracle modules) and `compile` assembles it with `metal-as.exe` from the Wine Metal cache (`INIX_WINE`, `INIX_METAL_CACHE`, `INIX_7Z`; offline namespace as in 4.INIX-169). The old route stays as `--llvm-as` for the structure tests; its libraries do not run. `make_linux_outputs.py` and `examples/vm-runtime-fixtures/build.sh` use the new route. The same module logic, new writer:

| Library (Linux-built) | Pipeline state on the runner |
|---|---|
| `examples/vm-runtime-fixtures/files/shader-macosx.metallib` (`add_arrays`) | OK, 1024 threads |
| `examples/appletools-wide-fixtures/linux/metal/sub_arrays.metallib` | OK, 1024 threads |
| `examples/appletools-wide-fixtures/linux/metal/scale_floats.metallib` | OK, 1024 threads |
| Wine `metal.exe` libraries (4.INIX-169: `probe-macos`, `maclab`) | OK for their kernels (first time these were loaded by Metal) |

## Bytes against Xcode 26's metallib for the same shader

Same container fields (platform word, library 2.9, OS byte 0x81, OS 26, function record, AIR 2.8, language Metal 4.0). The bitcode differs (3448 bytes against Apple's 3496) in three ways, none of which the Metal service cares about: the identification string and `llvm.ident` ("inix-127 prototype, not Apple metal" against "Apple metal version 32023.830"), one more metadata kind in Apple's table (`air.function_groups`, kind 32), and the order of constants and metadata nodes (the template's order is not Apple's). The module text is equal after the canonical form of `selftest.py` (types, instructions, attributes, metadata). Byte equality with Apple's output is follow-up INIX-414.

## Not covered

- Kernel dispatch: pipeline states were made, no kernel ran and no output was read back.
- Only the template front end (`metal.py`, a subset of MSL) was fixed. Libraries from `metal.exe` under Wine (4.INIX-169) were already Apple's writer.
- Render pipeline states: no vertex and fragment pair in the committed libraries was available to the probe.
- Which LLVM 22 construct kills the service (opaque pointer type, attribute encoding or both) is not separated; a bitstream edit that changed only attributes was not built.
- `xcrun metal-objdump` and `xcrun metallib` exist on the runner, but the options tried (`--macho`, `--print-info`) do not apply to a metallib; they gave no verdict, and the workflow output does not prove anything about offline validation.
- No crash report was available (see above).

## Tests

`python3 -I scripts/appletools/selftest.py` (with `INIX_WINE`, `INIX_METAL_CACHE` and `INIX_7Z` set it also runs the Apple writer against the oracle: 37 tests OK; without Wine, 37 OK with the Apple-writer parts skipped), `python3 -I scripts/appletools/bitcode.py --self-test`. New checks: no committed Linux library contains an opaque pointer type; the typed text has no `ptr`, `captures(` or `memory(`; the host route still does (so the check can fail).

## Evidence

`docs/research/artifacts/inix-246/runner-results.json` (summary) and `runner-log.txt` (probe output of run 39726678215 for the bisect variants and the fixed libraries). The row is not an `evidence-v1` record: no Linux build stage ran under the evidence harness.
