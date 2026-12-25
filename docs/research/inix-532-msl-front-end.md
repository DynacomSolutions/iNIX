# 4.INIX-532: Linux MSL front end for vertex, fragment, mesh, object and argument-buffer shaders

Verdict: the 10 shader sources of the lab apps, the pipeline and probe fixtures and the Wine corpus (kernel, vertex, fragment, mesh, argument-buffer, function-constant and threadgroup-reduction functions) are compiled to AIR on Linux without running Apple's compiler, and the libraries are byte-equal to Xcode's: 140 of 140 `.metallib` files (Xcode 26.0 and 27.0; macOS, iOS, tvOS and visionOS, devices and simulators). Anything else is refused with the reason. Object shaders and the rest of MSL are not covered (gaps below).

Evidence: `docs/research/artifacts/inix-532/` (Mac runs 40853757071 and 40863234890 = Xcode 26.0, 40853762209 and 40863239422 = Xcode 27.0 of `scripts/metal-wine/oracle532.sh`; `oracle-xcode26/`, `oracle-xcode27/` hold their `.air` and `.metallib` files; `text-xcode26/`, `text-xcode27/` hold `metal-opt -S` text of the `.air`; `bytes-equal-xcode26.json`, `bytes-equal-xcode27.json`).

## What "no Wine" means here

`msl.py` parses MSL and writes the AIR text. It never runs `metal.exe`, the Windows front end. Assembling and linking that text still uses Apple's `metal-as.exe` and `metallib.exe` from the Windows tools under Wine, as in 4.INIX-414: their bitcode writer and linker rewrite are what make the library bytes equal to Xcode's, and no Linux bitcode writer for the typed-pointer LLVM 14 dialect exists. A Wine-free assembler (a module builder on top of `bitcode.py`, plus the linker's constant and metadata order) is a follow-up row. The offline-stand-in route (`scripts/metal-wine/standin.py`) is unchanged.

## Method

1. `mslparse.py`: a lexer and parser for the subset (structs, `using` of `mesh<...>`, `constant T x [[function_constant(n)]]`, kernel, vertex, fragment and `[[mesh]]` functions, declarations, assignments, `if`, `for`, calls, `return`). `#include <metal_stdlib>` is the only preprocessor line allowed.
2. `msl.py` classifies the parameters by attribute (`buffer`, `threadgroup`, `texture`, `sampler`, `stage_in`, `vertex_id`, the thread ids, mesh) and matches each body against a shape written as an MSL snippet (identifiers `P_x` and literals `N_x` bind). A match yields the instructions, attributes and metadata Xcode's front end and optimiser leave for that shape, with the names, indices, types and literals of the source filled in. No match: `Unsupported` naming the shapes tried.
3. The module text (typed pointers, Apple's attribute spellings, function and call-site attribute groups in the order of the oracle) is assembled with `metal-as`, linked with `metallib --split-module`, and each function's module is packed by `metal.pack_multi` (several functions, per-function offsets, the public metadata of function constants). For AIR 2.9 (iOS, tvOS and visionOS 27) the module is linked as 2.8 and `airv29.bump()` rewrites it into Xcode 27's form (4.INIX-530), now for every instruction the oracle shows: relative operands, absolute aggregate and alloca ids, global initialiser ids, the aggregate abbreviation width, and the irsymtab flags of the function-constant initialisers, which Xcode 27's linker makes `internal unnamed_addr`.

Covered shapes (all parameterised by names and literals):

| Shape | Source in the oracle |
|---|---|
| kernel `out[tid] = expr`, float buffers, constant references, `+ - * /` | `Shader.metal`, Lab.metal `lab_fill`, Shaders.metal `scale_add`, Probe.metal `add_arrays`, `compute.metal` `add_arrays` |
| threadgroup tree reduction (`for (s = n / 2; s > 0; s >>= 1)`, two barriers) | `compute.metal` `reduce_sum` |
| function constants (`bool`, `float`) with a device buffer | `fconst.metal` |
| `device Struct &` with buffer, constant and `texture2d<float, access::read>` members | `argbuf.metal` |
| vertex: `const float2 p[N] = {...}` by vertex_id, float4 or struct (`float4 position`, `float2 = p[vid] * K + B`) | Lab.metal, Shaders.metal |
| vertex: struct from `constant float4 *` (`.xy` and `.zw`) | `render.metal` |
| fragment: `tex.sample(s, in.uv)`; `constant float4 &` returned; `float4(c)` | Shaders.metal, `render.metal`, Probe.metal, `mesh.metal` |
| mesh: `set_vertex`, `set_index`, `set_primitive_count` under `tid < n` and `tid == 0` | `mesh.metal` |

## Results

| Check | Result |
|---|---|
| text against `metal-opt -S` text of Xcode's `.air`, canonical form (metadata resolved to trees; source path, ident and SDK flag ignored) | Xcode 26.0: 40 of 40 (10 sources, 4 platforms); Xcode 27.0 macOS: 10 of 10 |
| `.metallib` byte equality (`bytes_532.py`) | Xcode 26.0: 70 of 70; Xcode 27.0: 70 of 70 (10 sources on macOS, iOS, tvOS, visionOS and the iOS, tvOS and visionOS simulators) |
| `pack_multi` reproduces Apple's containers from their own bitcode | 126 of 126 (all except the function-constant libraries, which need the CNST table) |
| `selftest.py` with Wine | 77 tests, OK (includes 4.INIX-414's 56 and 4.INIX-530's 54 libraries) |

The `.air` files (the `metal-as` output before the link) are not byte-equal to Xcode's, as in 4.INIX-414: only the library ships.

Differences between Xcode 26.0 and 27.0 that the front end now models: SDK flag 26/27 and ident `32023.830.2`/`32023.921.6`; iOS, tvOS and visionOS 27: `air64_v29`, AIR 2.9, Metal 4.1, OS version 27, vector access tags under `float`, `air.wg.barrier(i32 2, i32 5, i32 1)`; macOS 27 keeps `air64_v28`, 2.8, 4.0 (the host OS is 26.5).

## Gaps

- Object shaders (`[[object]]`), mesh shaders other than the oracle's, geometry or tessellation, general arithmetic (integers, `half`, `if` outside the shapes, loops other than the reduction), texture writes, `sample` options, derivatives, structs in buffers other than the argument-buffer shape, atomics, `half`, address spaces other than 1, 2, 3, 7: no oracle, refused. The object shader has no oracle at all in this repository; it needs a corpus file and a Mac run first.
- Literals are parameters, but the structure of each shape was seen once; a variant with a different structure that Xcode optimises differently would not be refused if it matches the snippet. The snippets are strict (`P_x` for names, `N_x` for numbers only).
- Assembly and linking use Wine (above). The Windows tools are 6.2 (32023.850); the 2.9 rewrite is validated against Xcode 27.0 on these 10 sources.
- Nothing was run on a device (INIX-533).
