# 10.INIX-714: air2spv takes more of CoreRE and MPSImage; the softmtl bridge takes mips, cube/1D, views and MRT

Goal: close the translator's refusal buckets on the two libraries the 10.INIX-710 RealityKit render loads (CoreRE and MPSImage, Xcode 27).
Then lift the softmtl bridge limits those functions need, while keeping the 598 gate at 53/53 and the 692 RealityKit load at 2 EQ.

All of this is our own code (`air2spv.py`, `llparse.py`, `inixmtl.c`, softmtl, mtlhost) reading AIR bitcode out of the metallibs, as the
translator always has. No Apple binary was disassembled, patched or symbolicated.

## Result

| Check | Before (origin/inix-710) | After |
|---|---|---|
| CoreRE `default.metallib`, functions translated (`census611.py`) | 71 of 834 (54 kernel, 10 vertex, 7 fragment) | **349** (158 kernel, 74 vertex, 117 fragment) |
| MPSImage `default.metallib`, functions translated | 426 of 1837 | **1753** (all kernels) |
| fx714 fixtures (`gate611.py`, Mac run 42155321653 on Xcode 27 against the same Mac-built `run714` under dxrun, softmtl, mtlhost) | none | **24 same** of 33 Mac cases, 0 near, 8 different (below), 1 Mac error (`fx_lod` does not compile on the Mac's paravirtual device) |
| 598 gate: Mac-built `metalrun598` under dxrun, softmtl, mtlhost on RADV | 53 same | **53 same**, 0 ULP, 0 different (`artifacts/inix-714/gate598.txt`) |
| 692 RealityKit load (`reality692.py compare`), without and with the bridge | 2 EQ | **2 EQ, 0 DIFF** both ways (`artifacts/inix-714/reality692-compare.txt`) |
| `render710` | REFUSED: MPS asserts "texture format 81 must be writable" | unchanged: the same MPS assertion, not a shader problem |

The full census outputs are `artifacts/inix-714/census-before.txt` and `census-after.txt`.

## Translator: what was added

`llparse.py`:

- LLVM 23 float literals (`f0x<bits of the type>`, `+inf`, `-qnan`, `+snan(0x..)`, `splat (float +qnan)`), next to the LLVM 17-22
  64-bit hex and `0xH`/`0xR` forms. This also fixes `test_fixture_and_stitchable_libraries_are_valid_spirv` on host LLVM 23.1.4. It still
  passes with LLVM 20's `llvm-dis`; CI uses Ubuntu noble's LLVM 18.
- Return attributes (`align`, `dereferenceable`, `nonnull`, `noalias`, `nofpclass`, `range`, `fastcc` and others) on definitions and
  calls, and `addrspacecast` and `bitcast` constant expressions between pointers.

`air2spv.py`:

- Texel offsets on `sample` and `gather`. A constant offset becomes `ConstOffset`. A dynamic offset on a gather becomes `Offset` (with
  `ImageGatherExtended`); on a sample, the coordinates move by offset / size. `apple_linear` takes the offset in texels.
- `gather` with every component.
- Textures: 1D, 1D array, cube and cube array (`sample`, `read`, `write` and the size queries), `get_num_mip_levels`, int32 and int16
  texels, and null textures (`get_null_texture`, `is_null_texture`; bindless index 0 is reserved).
- Function constants: arguments under `air.function_constant`, `is_function_constant_defined` (spec constant `SPEC_FCDEF + index`, set by
  the runtime for every constant it is given), `normalize_function_constant_predicate`, and texture/buffer slots given by a
  function-constant expression.
- `array_ref` arguments (texture and buffer arrays).
- Vertex outputs: `viewport_array_index`, `render_target_array_index` and `clip_distance`, each also under a function constant.
- Fragment inputs: `primitive_id`, `sample_id`, `amplification_id`/`amplification_count`, `viewport_array_index`,
  `render_target_array_index` and `sample_mask_in`.
- Colour outputs under a function constant. They are written either way: without the constant there is no attachment there, or one whose
  contents the function leaves undefined.
- A render target index from a function-constant expression is refused. Before, that one function made the whole library fail.
- `dfdx`, `dfdy`, `fwidth`, `sincos` and `reverse_bits`.
- Colour attachments 1-7 snap to unorm8 on their own: spec id `SPEC_UNORM8X + i`, set by the runtime when attachment i is 8-bit unorm.

The new constructs have fixtures in `scripts/metal-linux/selftest.py` (`Lowering714`: the K714 kernel, the VS714 vertex function and
the FS714 fragment function, all checked with spirv-val). They also have Metal fixtures for the Mac, `fx714[a-e].metal`, with
`artifacts/inix-714/plan.txt` and `scripts/metal-linux/capture714.sh`.

## Bridge: limits lifted

| Limit (10.INIX-710) | Now |
|---|---|
| Textures 2D, 2D array and 3D only, level 0 only | Every `MTLTextureType` except multisample and texture buffers, every mip level (`im_texture_create_mip`). `MR_TEX` carries every level of every slice. |
| A view ran as its parent only if it kept the parent's format and type | `im_texture_view` / `MW_NEWTEX` with a parent: a real Vulkan view over the root's memory, with any same-size format, any type, and level and slice ranges. It has its own bindless index. softmtl views index their own levels and slices of the root's planes. |
| One colour attachment | Colour attachments 1-7 (`MR_RCOLOR`, `im_cmd_render_set_color`). Each pipeline variant is keyed on the pass's attachment formats. Attachment 0 may be absent. |
| A render pass into a level or slice other than 0 was refused | A 2D host view of that level and slice is the attachment. |
| Pixel formats | RGBA16 unorm/uint/sint (110, 113, 114) and RGBA32 uint/sint (123, 124) added. |

The runtime paths were also checked directly on RADV with a small C program: level round-trips, a view of levels 2-3 in another format,
a view of one cube face, a cube array, a 1D texture, a 1D array, and a 3D level written with depth 4. The device now enables
multiview, viewport and layer output, geometry shaders (for primitive id), clip distances, cube arrays and extended gathers.

## The Mac measurements (run 42155321653)

The capture is `artifacts/inix-714/mac-capture-xcode27.txt`, the libraries the Mac compiled are `artifacts/inix-714/libs/`, the Linux run is
`dxrun-run714.txt` and the gate is `gate611.txt`. The Mac compiled our own fixture sources, so each AIR word is known from the source line
that made it. The words were read with our own `air2spv.disasm`.

Constexpr sampler words (`fx714c`, one kernel per sampler):

| Field | Bits | Values |
|---|---|---|
| address s, t, r | 0-2, 3-5, 6-8 | 0 clamp_to_zero, 1 clamp_to_edge, 2 repeat, 3 mirrored_repeat |
| mag, min filter | 9-10, 11-12 | 0 nearest, 1 linear, 2 bicubic (`fx714d`) |
| mip filter | 13-14 | 0 none, 1 nearest, 2 linear |
| coord::pixel | 15 | 1 |
| max_anisotropy | 19-23 | 2a - 1 (1 by default, 15 for 8, 31 for 16) |
| lod max (half 65504) | 40-55 | 0x7bff |

All 12 of these kernels are byte-equal on Linux: repeat, mirrored repeat, clamp to zero, nearest and linear mip filters, and
anisotropy 8 and 16. Apple's linear filter model (`apple_linear`) needs no change for these address modes, because its gathers are made at
the centre of the footprint. Bicubic is refused: Vulkan has it only as an extension.

Sample arguments (`fx714e`): after the offset (a cube has none), `i1 true, float L` is `level(L)`, and `i1 false, float B` is
`bias(B)` (fragment only). The next float is `min_lod_clamp` (0: none), and the last `i32` was 0 everywhere. `gradient2d` is a separate
`sample_texture_2d_grad(tex, smp, coord, dPdx, dPdy, min_lod, i1, offset, i32)`. A read of a sample-access texture has a short form
`(tex, coord, [slice], lod, i32 0)` with no second pointer and no offset. These are now translated: Lod, Bias, Grad and MinLod
operands. With an explicit level, min_lod_clamp raises the level (Vulkan has no MinLod with Lod).

Further fixes the gate found:

- `fx_1d`: Apple's linear filter on a 1D unorm8 texture follows the same model as 2D (1/256 position and weights, the sum rounded to
  1/16 of a step). The two texels are read by sampling their centres. Byte-equal.
- `fx_consts`: `float(half(x) * HALF_MAX)`, a `fmul fast half` used only by an `fpext`, is the float product on the Mac, not rounded
  to half. Byte-equal.
- Modules with halves get `DenormPreserve 16` (and 64, which RADV ties to 16).

The 8 differences:

- `fx_gather_h`: every differing word is a half denormal (the Mac keeps it, Linux gives 0) or a NaN payload (the Mac keeps it, Linux
  canonicalises it to 0x7e00/0xfe00). The texture is random bytes in rgba16Float, and the gather is unfiltered, so this is RADV's texture
  fetch, not the translator.
- `fx_off_h`: the same, plus 1-3 ULP differences in linear filtering of rgba16Float. Apple's filter arithmetic is modelled only for 8-bit
  unorm.
- `fx_cube`, `fx_cube_n`, `fx_cube_a`, `fx_lod_h`: cube faces and filtering between mip levels use the hardware filter. Apple's cube
  coordinate arithmetic and its blend between levels are not modelled.
- `fx_smp_bicubic`, `fx_smp_bicubic_px`: refused (bicubic).

## Remainder

- Depth textures: `fx714f.metal` (sample, linear sample, read, offset; sample_compare less, less_equal and greater; gather and
  gather_compare; 2D array) and depth32Float textures in the 611 harness, filled by a blit. They are in the plan as 4 more cases
  (`gate611`: no-output until they run). Mac run 42162785710 is queued. Its AIR gives the extra `i32` argument of the depth calls and
  the compare-function field of the sampler word. After that, translate them (15 CoreRE functions).
- Apple's filter arithmetic for rgba16Float, for cube textures and between mip levels (see the 8 differences above).
- Not started: MSAA textures and resolve, and indirect dispatch and draws. The grid size is a push constant, so indirect dispatch needs it
  read on the GPU.
- Translator buckets left (functions, after): constexpr samplers 5 (bicubic and unmeasured fields); a sample mask output under a function
  constant 5; visible function pointers `MTL_VISIBLE_FN_REF` 55 (MPSImage); CoreRE stitchable API
  functions (surface and geometry-modifier API, about 100; these are not stage functions); `barycentric_coord` 12; indirect calls 9;
  imageblocks 7; `quad_shuffle_down` 6; `is_uniform` 5; attachment reads other than 0: 4; depth textures 15 functions
  (`sample_depth_2d[_array]`, `sample_compare_depth_2d`, `read_depth_2d_array`, `gather_depth_2d`; their extra `i32` argument and the
  compare function need a Mac fixture); gather with a `coord::pixel` sampler 4.
