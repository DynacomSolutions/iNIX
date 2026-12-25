# 4.INIX-414: Linux-written metallibs equal Xcode 26's bytes; pointer type against attribute encoding

Verdict: the Linux route writes Xcode 26's library bytes for all 56 oracle kernel and platform pairs. The attribute encoding of LLVM 22 (`memory(...)`, `captures(...)`) is what kills the Metal compiler service; opaque pointers alone are refused with an ordinary compile error. Kernels from Linux-written libraries ran on the `mac-vm-apple` runner and match Apple's output.

## Byte equality (proven offline)

Every Linux-written library for a kernel that has an Xcode 26 oracle is now the same file as Xcode's, byte for byte: 56 of 56 `.metallib` files (28 kernels, macosx and iphoneos; oracles in `docs/research/artifacts/inix-021` and `inix-127`). `scripts/appletools/bytes_414.py` compiles each kernel and compares whole files; its result is `docs/research/artifacts/inix-414/bytes-equal.json`. The three committed Linux fixtures (`shader-macosx.metallib`, `sub_arrays.metallib`, `scale_floats.metallib`) equal Xcode's libraries (`cmp`).

What differed after 4.INIX-246 (the writer, not the module text) and how each item was closed:

| Difference | Cause | Fix |
|---|---|---|
| `llvm.ident` "inix-127 prototype, not Apple metal" | our template string | the template carries Xcode 26.0's "Apple metal version 32023.830 (metalfe-32023.830.2)" |
| kind `air.function_groups` (32) missing, METADATA_KIND table | `metal-as` writes the kind table of an unlinked module | not edited by hand: Apple's own linker step (`metallib.exe --split-module`, run on the `metal-as` output) rewrites the module and writes Xcode's table |
| order of constants and metadata nodes, strtab | the front end (`metal-as`) order is not the linker's | same: the linker's rewrite has Xcode's order |
| string table "32023.850.1" (Windows Metal tools) against "32023.830.2" (Xcode 26.0) | version of the tool that wrote the module | same-length substitution of that one string in `metal.apple_link`; it must occur exactly once or the build fails |

So the Linux route is now: MSL subset -> Apple-dialect text -> `metal-as.exe` (the `.air`) -> `metallib.exe` (the library) -> our MTLB packer. The `.air` files are not byte-equal (0 of 56) and are not claimed to be: Xcode's `metal -c` front end writes the pre-link order. Only the linked library is what ships.

Limit: the `32023.850.1` to `32023.830.2` substitution is the single non-Apple step in the bitcode. With Xcode 26.0's own tools the string would be native; the Windows tools are 6.2 (build 32023.850), Xcode 26.0 is 32023.830.

## Pointer type against attribute encoding

`scripts/appletools/bisect_414.py` builds six libraries by bitstream edits that change one group of records, packed by the same MTLB packer (`examples/vm-runtime-fixtures/bisect414/`):

| Variant | Edit |
|---|---|
| `apple` | none (control) |
| `apple-opaque` | Apple's bitcode, `POINTER` type records turned into `OPAQUE_POINTER` |
| `apple-attr22` | Apple's bitcode, attribute groups written as LLVM 22 does (`argmemonly` becomes `memory(argmem: readwrite)`, `nocapture` becomes `captures(none)`); typed pointers kept |
| `apple-opaque-attr22` | both edits |
| `linux` | the old LLVM 22 library |
| `linux-attr-apple` | the LLVM 22 library with Apple's attribute groups; opaque pointers kept |

The attribute rule is not a guess: `--check` (and a registered self-test) asserts that it maps Apple's groups to exactly the groups LLVM 22 wrote for the same kernel, and back. It also asserts that the pointer edit leaves attributes unchanged, the attribute edit leaves the type table unchanged, every variant re-writes byte for byte, and the host LLVM 22 prints the same module for `apple`, `apple-opaque` and `apple-attr22` (it upgrades the old spellings; typed and opaque pointer records read alike because the load, store and getelementptr records carry their types).

Runner result, run [39903071528](https://github.com/DynacomSolutions/iNIX/actions/runs/39903071528) (`mac-vm-apple`, macOS 26.0, Xcode 26.0), pipeline state creation (`metalprobe`):

| Variant | Pipeline state |
|---|---|
| `apple` | OK, 1024 threads |
| `apple-opaque` (pointer type only) | FAIL, CompilerError 2 "Compilation failed" (a clean rejection) |
| `apple-attr22` (attribute encoding only) | FAIL, CompilerError 1 `XPC_ERROR_CONNECTION_INTERRUPTED` (the service dies) |
| `apple-opaque-attr22` | FAIL, `XPC_ERROR_CONNECTION_INTERRUPTED` |
| `linux` | FAIL, `XPC_ERROR_CONNECTION_INTERRUPTED` |
| `linux-attr-apple` (opaque pointers, Apple attributes) | FAIL, CompilerError 2 (clean) |

Reading: the XPC crash of 4.INIX-126 and 4.INIX-246 follows the attribute encoding. Changing only the attributes of Apple's own typed-pointer bitcode to LLVM 22's `memory(...)` and `captures(...)` records makes the service die; changing only the pointer type, or keeping the pointers opaque and restoring Apple's attributes, gives an ordinary compile error. Opaque pointers are also not accepted (error 2), so the LLVM 22 writer is wrong twice, but only the attribute records crash the service. Which of the two attributes is the crashing one is answered by 4.INIX-439 below.

Kernel dispatch on the same run (`metalrun`: 1024 floats, buffers a and b, output read back, compared with the CPU result bit for bit, and with the same kernel from Apple's own library):

| Kernel | Linux-built library | Apple's library | Equal |
|---|---|---|---|
| `add_arrays` | 0 mismatches, fnv `fad0ab5b00723841` | 0 mismatches, same | yes |
| `sub_arrays` | 0 mismatches, fnv `dd37f135c56a41e9` | 0 mismatches, same | yes |
| `scale_floats` (constant buffer) | 0 mismatches, fnv `82280a676adcca24` | 0 mismatches, same | yes |

Since the library files are byte-equal this is expected; the run proves the Linux-built files dispatch and produce the right data on a macOS 26 GPU device (not a simulator). Evidence: `docs/research/artifacts/inix-414/runner-log.txt`, `runner-results.json`.

## Which attribute crashes (4.INIX-439)

`bisect_414.py` also writes `apple-mem22` (Apple's library with only `argmemonly` turned into `memory(argmem: readwrite)`) and `apple-cap22` (only `nocapture` turned into `captures(none)`); `--check` asserts that each changes only its own attribute, that together they equal `apple-attr22`, and that host LLVM 22 prints the same module for both. Run [39911729207](https://github.com/DynacomSolutions/iNIX/actions/runs/39911729207) (`mac-vm-apple`, macOS 26.0, one dispatch of `vm-runtime.yml`):

| Variant | Pipeline state | Service log | Crash reports |
|---|---|---|---|
| `apple` | OK, 1024 threads | none | none |
| `apple-mem22` | FAIL, `XPC_ERROR_CONNECTION_INTERRUPTED` | 4 x `LLVM ERROR: <private>` (fault) | 4 |
| `apple-cap22` | FAIL, `XPC_ERROR_CONNECTION_INTERRUPTED` | 4 x `LLVM ERROR: <private>` (fault) | 4 |
| `apple-attr22` | FAIL, `XPC_ERROR_CONNECTION_INTERRUPTED` | 4 x `LLVM ERROR: <private>` (fault) | 4 |

Verdict: not one attribute but both. Either `memory(argmem: readwrite)` alone or `captures(none)` alone is enough to kill the service; restoring only one does not help. The service calls LLVM's fatal error handler (`LLVM ERROR`, message redacted as `<private>` by the unified log) and aborts: each report is `EXC_CRASH` / `SIGABRT`, `abort() called`, `MTLCompilerService` 370.63.1. The probe retries four times, so four service processes die per variant. The old Apple LLVM does not know the LLVM 22 attribute encodings for these attributes. The LLVM error text itself is not readable, so which check fires is not known. A log window also holds lines of the probes just before it; attribution is by process id (see the evidence). Evidence: `docs/research/artifacts/inix-439/runner-results.json`, `docs/research/artifacts/inix-439/runner-log.txt`.

## Tests

- `python3 -I scripts/appletools/selftest.py` with `INIX_WINE`, `INIX_METAL_CACHE`, `INIX_7Z` set: 41 tests OK, including byte equality of the three fixtures, of all 56 oracle libraries, and the Apple-writer comparison with Xcode's bytes. Without Wine: 41 OK, 1 skipped.
- `python3 -I scripts/appletools/bisect_414.py --check`, registered in `scripts/runner/manifest.json` as `appletools-bisect_414-selftest`.
- `python3 -I scripts/appletools/bitcode.py --self-test`, `python3 -I scripts/runner/selftest.py`.

## Not covered

- Render pipelines and textures were not dispatched; only the three float buffer kernels ran.
- The `.air` intermediate is not byte-equal to Xcode's.
- Libraries from kernels outside the MSL subset of `metal.py` are not produced by this route; Wine `metal.exe` (4.INIX-169) covers general MSL and already writes Apple's bitcode.
