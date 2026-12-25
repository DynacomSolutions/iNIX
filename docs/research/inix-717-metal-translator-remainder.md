# 10.INIX-717: Metal translator remainder (depth textures, quad and simdgroup votes, linked visible calls, barycentrics, MSAA, indirect work)

Goal: take the refusal buckets 10.INIX-714 left on CoreRE and MPSImage (Xcode 27) that need no new Mac data, add multisample passes and
indirect dispatch and draws to the Vulkan runtime, then translate the depth-texture calls once the fx714f Mac capture lands. Keep the 598
gate at 53/53 and the 692 RealityKit load at 2 EQ.

All of this is our own code (`air2spv.py`, `inixmtl.c`) reading AIR bitcode with our own LLVM tools, as before. No Apple binary was
disassembled, patched or symbolicated.

The 10.INIX-715 worker owns indirect calls through linked functions (`indirect call %N`), `thread_index_in_quadgroup` and void stitchable
results; this row leaves them alone.

## Result

| Check | Before (origin/main after #853) | After |
|---|---|---|
| CoreRE `default.metallib`, functions translated (`census611.py`) | 349 of 834 (158 kernel, 74 vertex, 117 fragment) | **394** (164 kernel, 76 vertex, 154 fragment) |
| MPSImage `default.metallib`, functions translated | 1753 of 1837 | **1831** (all kernels; 6 refused) |
| 598 gate: Mac-built `metalrun598` under dxrun, softmtl, mtlhost on RADV (`run710.sh`) | 53 same | **53 same**, 0 ULP, 0 different (`artifacts/inix-717/gate598.txt`) |
| 692 RealityKit load (`reality692.py compare`), without and with the bridge | 2 EQ | **2 EQ, 0 DIFF** both ways (`artifacts/inix-717/reality692-compare.txt`) |
| fx714 fixtures (`gate611.py`; Mac run 42182817306, Xcode 27, the same Mac-built `run714` under dxrun, softmtl, mtlhost) | 24 same of 33 Mac cases, 8 different; fx714f not captured | **26 same** of 36 Mac cases, **2 near** (1 ULP in one word each), 8 different (unchanged: below), 1 Mac error |
| `runtime717.c` on RADV: indirect and indexed-indirect draws, 4x MSAA with resolve, barycentrics, indirect dispatch | none | **all pass** (`artifacts/inix-717/runtime717-radv.txt`) |

The census outputs are `artifacts/inix-717/census-before.txt` (714's final census) and `census-after.txt`.

## Translator

- `quad_shuffle`, `quad_shuffle_xor`, `quad_shuffle_down`, `quad_shuffle_up`, `quad_broadcast` and the rotate forms: subgroup shuffles
  with the source lane worked out in the shader (the quad is lanes 4k to 4k+3). Down and up leave the lanes whose source is outside the
  quad unchanged. MPSImage: 6 reductions and `new_distance_transform_refRight`.
- `is_uniform`: `OpGroupNonUniformAllEqual`. `simd_ballot` (the low 64 bits of the subgroup ballot), `simd_is_first` (`Elect`),
  `simd_any`, `simd_all`. Calls without a type suffix (`air.simd_is_first`) now reach the simdgroup lowering.
- `ctz`, `clz` and `popcount` on 32-bit integers (`ctz(0)` and `clz(0)` are 32).
- `texture.fence()` (`air.fence_texture_*`): a workgroup-scope image memory barrier.
- `gather` with a `coord::pixel` constexpr sampler: the coordinates are divided by the level-0 size, as `sample` already did. Not yet
  measured on the Mac.
- **Calls to linked `[[visible]]` functions** (`NAME.MTL_VISIBLE_FN_REF`, declared in section `air.externally_defined`): the call gives
  an undefined value and the function's reflection gets `external NAME`. Metal builds a pipeline with such a call only when the call is
  dead under the pipeline's function constants (MPS: `MPSImageLinkingEnabled` false) or when `MTLLinkedFunctions` supplies the function.
  The first case is right as translated. The runtime does not link functions, so a pipeline that links one of
  the `external` names is refused: `im_compute_create_linked` and `im_render_create_linked` (`im_function_check_linked`) fail with
  "F calls the linked visible function NAME; linking functions into a pipeline is not supported". The softmtl bridge refuses any
  pipeline descriptor with `linkedFunctions` (compute) or `vertexLinkedFunctions`/`fragmentLinkedFunctions` (render), so such a pipeline
  is not executed rather than run without its function. MPSImage's 55 histogram and equalisation kernels, CoreRE's `vsCustomCALayer` and the three
  `performStitchedDeformerTier*` kernels. A pointer to private memory stored into memory (CoreRE passes a struct to the linked function
  this way) is kept, widened to 64 bits, only in functions with such a call; elsewhere it is still refused.
- `[[barycentric_coord]]` (with `center`, `centroid`, `sample`, `perspective`, `no_perspective`): `BaryCoordKHR` or
  `BaryCoordNoPerspKHR` from `SPV_KHR_fragment_shader_barycentric`. CoreRE: 12 fragment functions. Reflection line `barycentric`.
- `[[sample_mask]]` fragment output, also under a function constant (without the constant: every sample kept). CoreRE: 5 functions.
- `texture2d_ms`: `read` (`OpImageFetch` with `Sample`), `get_width`, `get_height`, `get_num_samples` (`OpImageQuerySamples`).
  Fragment `get_num_samples()`: spec constant `SPEC_SAMPLES` (0x40000063), set by the runtime to the pass's sample count.
- `[[threads_per_grid]]` adds the reflection line `gridsize` (see indirect dispatch).
- LLVM packed-struct constants `<{ ... }>` (`llparse.py`; 9 CoreRE fragment and vertex functions).
- Fixes found on the way: spirv-as takes only letters, digits and `_` in an ID, so LLVM names with `.`, `-` or `$` (MPS's inlined
  `..._j.exit` blocks) are renamed (`spv_ids`); a `trunc` of a vector to `<N x i1>` built its constants in the wrong type.

`selftest.py` `Lowering717` checks these constructs (K717, FS717, both through spirv-val).

## Runtime (`inixmtl.c`)

- **MSAA.** Multisample textures already existed (10.INIX-714). A render pipeline now takes its sample count from the pass's first
  attachment (part of the variant key) and sets `SPEC_SAMPLES`. `im_cmd_render_set_resolve(c, index, texture)` gives the resolve texture
  of colour attachment 0-7 for the next pass: Vulkan's average resolve, sample 0 for integer formats (Metal's default resolve for colour).
  The multisample attachment is always stored, because a pass resumed after an attachment copy loads it again. Depth resolve is not done.
- **Indirect draws.** `im_cmd_draw_indirect` and `im_cmd_draw_indexed_indirect`. Metal's `MTLDrawPrimitivesIndirectArguments` and
  `MTLDrawIndexedPrimitivesIndirectArguments` have the layout of `VkDrawIndirectCommand` and `VkDrawIndexedIndirectCommand`, so the GPU
  reads the arguments in place. Buffers get `VK_BUFFER_USAGE_INDIRECT_BUFFER_BIT`.
- **Indirect dispatch.** `im_cmd_dispatch_indirect` (`MTLDispatchThreadgroupsIndirectArguments` is `VkDispatchIndirectCommand`). The grid
  push constant is all ones, so the `dispatchThreads` guard passes every thread. A kernel that reads `threads_per_grid` (`gridsize`) is
  refused, because that value would have to be read from the GPU's copy of the arguments.
- **Barycentrics.** `VK_KHR_fragment_shader_barycentric` is enabled when the device has it (RADV does).

`scripts/metal-linux/runtime717.py` builds a small AIR library (a half-screen triangle from `vertex_id`, a fragment function that returns
its barycentrics, a kernel that writes `threadgroups_per_grid`); `runtime717.c` runs it. On RADV: the direct, indirect and
indexed-indirect draws give the same 8x8 image, 28 pixels covered, every barycentric sum 255 ± 2; the 4x pass resolves to 28 covered and
8 half-covered pixels on the diagonal (alpha 128); an indirect dispatch of 3 threadgroups of 4 runs 12 threads, each seeing
`threadgroups_per_grid` 3; a kernel that calls the visible function `lin` gets a pipeline that links other names and is refused one
that links `lin`. Its `--self-test` (manifest cell `metal-linux-runtime717-selftest`) checks that the library translates.

Not done here: the softmtl bridge still refuses multisample textures, `rasterSampleCount > 1` and indirect encoder calls (softmtl is
shared with 10.INIX-715); the Swift shim (`Metal.swift`) has no MSAA or indirect API yet.

## Depth textures (Mac run 42182817306)

Run 42162785710 could not check out its ref (`inix-714`, deleted when #853 merged); the same job ran again on `inix-717` as run
42182817306 (`script=scripts/metal-linux/capture714.sh`, `runner=xcode27`). The capture is `artifacts/inix-717/mac-capture-xcode27.txt`,
the library the Mac compiled `artifacts/inix-717/libs/fx714f.metallib`, the Linux run `dxrun-run714.txt` and the gate `gate611.txt`.
The AIR words were read from our own fixture's bitcode with our own tools.

- Every depth call has an `i32 1` after the sampler (after the texture for `read`); the rest is the colour call's arguments. A compare
  call puts its reference after the coordinates (and slice); a gather has no component. A read of a read-access depth texture has the
  long form `(tex, ptr, i32 1, coord, [slice], offset, lod, access)` (CoreRE).
- Sampler word bits 16-19 are the compare function in MSL's order: 1 less, 2 less_equal, 3 greater, and 8 never, the default. That is why
  bit 19 is set in every other sampler: 10.INIX-714 read it as part of the anisotropy field, which is bits 20-23 (max_anisotropy - 1).
  Compare functions other than the three measured are refused. The runtime makes a Vulkan sampler with that compare op (`csampler`'s
  ninth field, `im_sampler_create_cmp`).
- `sample`, `read` and `gather` are the colour calls on the same view (component 0; a gather: the four depths). `sample_compare` and
  `gather_compare` are `OpImageSampleDref*` and `OpImageDrefGather` on a `Depth 1` image type that aliases the same binding.
- Apple's linear compare (percentage-closer filtering) is its unorm8 linear filter (`apple_linear`) over the four 0-or-1 compare
  results: the values are multiples of 1/4080. Modelled with `OpImageDrefGather` at the footprint centre: fx_dcmp byte-equal.
- Apple's linear filter of depth32Float: the weights of `apple_linear` (position rounded to 1/256), the weighted sum of the float depths
  rounded once to float (here in double; `apple_linear_depth`). In a model over the harness's own inputs (`Rng` and `fill` of
  `metalcorpus611.swift` replayed in Python; nearest samples 1024 of 1024) it matches 1020 of 1024 linear samples, against 630 of 642
  in-range samples for RADV's filter. On the GPU fx_dsmp and fx_darr are each one word, 1 ULP, from the Mac; those samples have a
  neighbour clamped at the edge.

| Case | Result |
|---|---|
| fx_dsmp (nearest, linear, read, offset) | NEAR: 1 word, 1 ULP |
| fx_dcmp (less linear, less_equal nearest, greater linear, offset) | SAME |
| fx_dgather (gather, gather_compare) | SAME |
| fx_darr (2D array: nearest, linear, read, compare) | NEAR: 1 word, 1 ULP |

CoreRE's 15 depth functions now translate, except one that has an unmeasured constexpr sampler field.

The 8 fx714 differences are 10.INIX-714's, unchanged: half denormals and NaN payloads in RADV's rgba16Float fetch (`fx_gather_h`,
`fx_off_h`), cube faces and filtering between mip levels (`fx_cube`, `fx_cube_n`, `fx_cube_a`, `fx_lod_h`), bicubic refused
(`fx_smp_bicubic`, `fx_smp_bicubic_px`).

## Remainder (functions refused after this row)

- CoreRE: stitchable API functions (surface and geometry-modifier API, about 100; not stage functions) and void or pointer stitchable
  results (10.INIX-715); `indirect call %N` 9 (10.INIX-715); imageblocks 6; constexpr samplers with unmeasured fields 4; `render_target` reads of attachments other than 0: 4; cube texture reads 4 (a cube descriptor cannot be
  fetched from as a 2D array); `map_screen_to_physical_coordinates` 3 (rasterisation rate maps); `unpack_snorm` 3; stencil output 2.
- MPSImage: imageblocks 4; constexpr samplers with unmeasured fields 2.
- Apple's filter arithmetic for rgba16Float, for cube textures and between mip levels (the 8 fx714 DIFFs) is still unmodelled.
