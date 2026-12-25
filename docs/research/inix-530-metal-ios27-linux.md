# 4.INIX-530: iOS 27 Metal output from Linux (air64_v29, AIR 2.9, Metal 4.1)

Verdict: the Linux route of 4.INIX-414 now writes Xcode 27.0's libraries byte for byte for all 54 wide-kernel pairs (27 kernels, macOS and iOS 27), with no Windows Metal 27 tools. Evidence: `docs/research/artifacts/inix-530/` (`bytes-equal.json`, `compare-linux-vs-xcode27.json`, `compare-wine-vs-xcode27-library.json`, `oracle-xcode27/`). Oracle: the coordinator's `docs/research/artifacts/inix-519/oracle-xcode27/appletools/wide/metal` (Xcode 27.0, 27A266a, metal 32023.921.6) and Mac run 40831463938 (Xcode 27.0, lab, pipeline and corpus samples; run 40831467027 was Xcode 26.0 and is kept in `oracle-xcode26-samples/`).

## What differs in Xcode 27.0 (from 4.INIX-525)

| Platform | Xcode 26.0 | Xcode 27.0 |
|---|---|---|
| macOS (host macOS 26.5) | `air64_v28-apple-macosx26.0.0`, AIR 2.8, Metal 4.0, SDK 26 | same triple, AIR and language; `SDK Version [27, 0]`, ident `32023.921.6` |
| iOS | `air64_v28-apple-ios26.0.0`, AIR 2.8, Metal 4.0 | `air64_v29-apple-ios27.0.0`, AIR 2.9, Metal 4.1, library OS version 27; vector access tags under their scalar (`!"float"`), e.g. `float4` |

Only the vector tag shape changed in the body (`add_float4s`); the other 26 kernels differ only in the header fields.

## Writer (scripts/appletools)

- `metal.PLATFORM` is a table per platform and release (`macosx`, `iphoneos` = Xcode 26.0 as before; `macosx27`, `iphoneos27`): triple, AIR and language versions, OS version, SDK flag, compiler ident, the linked string-table version and the scalar-TBAA switch. The templates take these values; nothing else about the 26.0 route changed.
- AIR 2.9: Apple's `metal-as.exe` accepts 2.9 text but `metallib.exe` (32023.850) refuses to link it ("air version set to 2.9.0 ... but expecting 2.8"). The module is linked as 2.8 and `airv29.bump()` rewrites the linked bitcode into what Xcode 27's linker writes: one new i32 9 constant, one new metadata value, every value and metadata id above them shifted, relative operand ids in the function bodies adjusted for the references that cross the new constant, the `air.version` node pointed at the new value, and the metadata index and module offsets recomputed (`bitcode.write` now reports record positions for that). Other shapes (variadic calls, forward references, unseen instruction records) raise `Unsupported`; the 27 wide kernels all pass.
- `metal.parse` reads libraries with several functions: top-level fields as before, plus `functions` (name, type, versions, hash check, slice and bitcode of each). `verify.compare_oracle` compares such libraries function by function. All 8 lab and corpus samples now compare at library level.

## Results

| Check | Result |
|---|---|
| `bytes_530.py`: Linux `.metallib` against Xcode 27.0, macOS and iOS 27, 27 kernels | 54 of 54 byte-equal |
| the same for `.air` (the metal-as output before the link step) | 0 of 54 byte-equal, 54 of 54 canonically equal (as in 4.INIX-414: Xcode's front end writes the pre-link order; only the library ships) |
| header, bitcode canonical form | 54 of 54 |
| Windows 6.2 under Wine against Xcode 27.0 on 8 lab, pipeline and corpus samples, library level | 8 of 8 header and bitcode canonically equal, 0 of 8 byte-equal (path, ident 850 against 921.6, SDK flag; `-std` Metal 4.0 only) |

Source path, ident and SDK flag are native in the Linux route: the string table carries `32023.921.6` (the Windows tool's `32023.850.1` is replaced, same length), the ident and SDK flag are in the module text, and the linker drops the source path.

## Limits and gaps

- The Linux front end handles the MSL subset of 4.INIX-021/127 (one-statement buffer kernels, `copy_texture`). The lab, pipeline and corpus shaders (vertex, fragment, mesh, argument buffers) have no Linux front end: for them iOS 27 output still needs Xcode 27's compiler or a newer Windows release. This row does not extend the front end.
- `bump()` is validated against 27 kernels; a module with other constant shapes could place the new constant differently.
- No library was loaded on a device (4.INIX-126 style load test on the iOS 27 runtime is a follow-up).
- Metal 4.1 language features are not covered; only the version fields and the vector tag.
