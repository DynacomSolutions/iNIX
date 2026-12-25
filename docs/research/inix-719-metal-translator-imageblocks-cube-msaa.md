# 10.INIX-719: Metal translator: imageblock predicates, cube reads, bicubic, attachment reads, softmtl MSAA and indirect work

Goal: take the CoreRE and MPSImage refusal buckets 10.INIX-717 left outside 10.INIX-715's scope (imageblocks, constexpr samplers with
unmeasured fields, render-target reads of other attachments, cube reads, `map_screen_to_physical_coordinates`, `unpack_snorm`, stencil
output). Carry multisampling and indirect dispatch and draws through the softmtl bridge and the Swift shim, add depth resolves, and measure
everything against the Mac. Keep the 598 gate at 53/53, the 692 RealityKit load at 2 EQ and the fx714 fixtures at 717's counts.

All of this is our own code (`air2spv.py`, `inixmtl.c`, softmtl, the shim), reading AIR bitcode with our own LLVM tools. No Apple binary was
disassembled, patched or symbolicated. Apple's behaviour comes only from the fx719 fixtures run on the Mac (black box).

10.INIX-715 owns indirect calls, stitchable results and function linking. This row keeps its changes in separate functions and hunks, and
leaves 717's refusal of linked functions as it is.

## Result

| Check | Before (origin/main after #860) | After |
|---|---|---|
| CoreRE `default.metallib`, functions translated (`census611.py`) | 394 of 834 (164 kernel, 76 vertex, 154 fragment) | **416** (172 kernel, 76 vertex, 168 fragment) |
| MPSImage `default.metallib`, functions translated | 1831 of 1837 | **1837 of 1837** (none refused) |
| 598 gate (`run710.sh`: Mac-built `metalrun598` under dxrun, softmtl, mtlhost on RADV) | 53 same | **53 same**, 0 ULP, 0 different (`artifacts/inix-719/gate598.txt`) |
| 692 RealityKit load (`reality692.py compare`), without and with the bridge | 2 EQ | **2 EQ, 0 DIFF** both ways (`artifacts/inix-719/reality692-compare.txt`) |
| fx714 fixtures (`gate611.py`, 717's Mac capture, run 42182817306) | 26 same, 2 near, 8 different, 1 Mac error | **26 same, 2 near, 8 different, 1 Mac error**. The bicubic pair now runs: 398 and 1251 bytes of 16384 differ, against 14576 and 14666 before (`artifacts/inix-719/gate611-fx714.txt`) |
| fx719 fixtures (`gate611.py`; Mac run 42215948096, Xcode 27, macOS 26.5; the same Mac-built `run719` under dxrun, softmtl, mtlhost) | none | **14 same, 6 near, 4 different** of 24 (`artifacts/inix-719/gate611.txt`) |

The census outputs are in `artifacts/inix-719/`: `census-before.txt` is 717's final census, and `census-after.txt` is this row's. The Mac
capture, the Mac-compiled libraries and the Linux log are `mac-capture-xcode27.txt`, `libs/fx719[ab].metallib` and `dxrun-run719.txt`.

## Translator

- Imageblock arguments under a function constant (`air.imageblock`, `imageblock_data`, `write_imageblock_slice_to_texture`). These are
  MPSImage's lossy-compression paths and CoreRE's `fs*ProgrammableBlending`. The predicate is one bit of a constant: `fc_bit` walks the
  static initialiser back through `and 1`, `lshr`, truncations, extensions and `normalize_function_constant_predicate`. MPSImage's
  `isLossyCompressed` is bit 8 of `kMPSUserConstant`. The function translates with the imageblock calls dead, and gets the reflection line
  `imageblockfc N B`. The runtime refuses the pipeline when that bit is set (`im_function_create`), because there is no tile memory.
- Bicubic constexpr samplers (`filter::bicubic`, state words `0x7bff0000081449` and `0x7bff0000089449`, the second with `coord::pixel`).
  These are CoreRE's immersion masks and MPSImage's guided filter. `apple_bicubic` reads the 4x4 texels with clamped coordinates
  (`OpImageFetch`, 2D or 2D array) and applies Catmull-Rom weights at the texel position rounded to 1/256, half up (as `apple_linear`).
  For 8-bit unorm textures the sum of the integer texels is rounded half up to 1/16 of a step and clamped. Single-axis weights match
  the Mac exactly on the impulse fixture (`fx_bicubic_imp`, row v = 7). The two-axis products and random textures still differ by one
  1/4080 step on about 5% of components. Weights rounded to 1/8192 fix half of the impulse misses but double the random-texture ones,
  so they were not kept.
- `render_target_input` for attachments 1-7: the runtime copies every attachment into its shadow (`attachment_copy_all`,
  `SLOT_RTREADALL`, `SPEC_RTREADALL`). Reads of `float2` and `half2` now shuffle to the argument's width, which fixes the old FConvert
  spirv-val errors. `fx_read1` is byte-equal to the Mac.
- A colour output indexed by a function constant (CoreRE's `fsLinearizedDepthAsColor*`: `[[color(LinearizeDepthColorOutputIndex)]]`).
  `fc_select` reads `is_function_constant_defined(C) ? C : D` from the static initialiser. The value goes to every location 0-7, and
  the reflection line `rtfc C D` makes the runtime turn off the colour writes of every attachment except the one the constant names.
  `fx_fcidx0` and `fx_fcidx1` are byte-equal to the Mac.
- Cube reads (`read_texture_cube`, 5 and 6 arguments): a sample at the texel centre of the face direction, lod explicit. Cube writes at
  level 0 use a storage cube image at (x, y, face).
- `unpack_unorm/snorm 4x8/2x16` (to float and half) and the `pack_*` calls: bitfield extracts and the exact divisions (in double under
  `INIX_AIR_DIV=wide`). `fx_unpack`, `fx_unpack_h`, `fx_pack` and `fx_pack_h` are byte-equal.
- `[[stencil]]` output: `FragStencilRefEXT` (VK_EXT_shader_stencil_export, reflection line `stencil`). The runtime refuses such a
  function on a device without the extension.
- `get_simdgroup_size` and `simd_shuffle_and_fill_down/up`, both used by MPSImage's `dogConvFused`.
- The unorm8 snap (`snap_unorm8`) rounds the exact product `x * 255`, not the float one. Apple gives 229 for 0.9f and 77 for 0.3f, where
  the float product is the tie 229.5 or 76.5. The snap computes `x * 256 - x` with Knuth's two-sum and sends a tie the way its exact
  error points. The 598 gate stays at 53/53.

## Runtime, bridge and shim

- Depth resolve: `im_cmd_render_set_depth_resolve` maps MTLMultisampleDepthResolveFilter (sample 0, min, max) to the Vulkan resolve modes
  (VkPhysicalDeviceDepthStencilResolveProperties). The `.depth` outputs of `fx_msaa4_dz0`, `fx_msaa4_dzmin` and `fx_msaa4_dzmax` are
  byte-equal to the Mac.
- Clear colours: Metal converts a clear as it converts a shader output, but RADV clears 0.1 to 25 and 0.3 to half `0x34cc`.
  `clear_value` therefore gives the attachment's own values: the exact product `saturate(x) * 255` rounded half up for 8-bit unorm,
  and round to nearest for half.
- softmtl and mtlhost (`mtlwire.h`: MR_RESOLVE, MR_DISPATCHIND, MR_DRAWIND, MR_DRAWIDXIND) now carry multisample textures, colour and
  depth resolves, and indirect dispatches and draws. A multisample texture has no content transfer. Resolve levels, slices and
  planes, views of multisample textures, alpha to coverage and alpha to one are refused.
- The shim (`Metal.swift`) adds sample counts, `rasterSampleCount`, resolve textures, depth resolve filters, indirect dispatch and draws,
  and colour attachments 1-7 of a pass.
- The harness (`metalcorpus611.swift`) adds the case lines `indirect`, `msaa N`, `depthresolve F`, `mrt N` (outputs printed as
  `.targetK`) and the `impulse` texture fill.

## fx719 against the Mac

| Case | Verdict |
|---|---|
| fx_unpack, fx_unpack_h, fx_pack, fx_pack_h, fx_cube_read, fx_cube_read_u, fx_gather_px (coord::pixel gathers), fx_indirect, fx_noaa, fx_draw_indirect, fx_fcidx0, fx_fcidx1, fx_read1, fx_linear_imp_h | SAME |
| fx_msaa4, fx_msaa4_dz0/dzmin/dzmax (colour), fx_msaa4_odd, fx_msaa4_sample | NEAR: 34 to 544 bytes, 1 step, on edge pixels only |
| fx_msaa4_h | DIFFERENT: 210 bytes, the half resolve 1 ULP low |
| fx_cube_read_h | DIFFERENT: 396 of 6144 halves, NaN payloads (`0xfe00` on RADV) and denormals (flushed): the sampled path, as 714's rgba16Float cases |
| fx_bicubic_imp, fx_bicubic_imp_h | DIFFERENT: 1 step on about 5% of components (above) |

Apple resolves 8-bit unorm samples by the mean of the integer values, rounded half up: (26 + 77 + 128 + 179) / 4 = 102.5 gives 103.
RADV's hardware resolve gives 102. Byte equality needs a shader resolve in place of `VK_RESOLVE_MODE_AVERAGE_BIT`.

## What remains

- CoreRE refusals in this row's area: `air.imageblock_data` and `air.imageblock` arguments that are always live (fsBreakthroughMesh*,
  kernelTiledVCADownsample4x, tiledDepthMitigationCalculateDepthDifference). Tile memory would be needed, and
  ColorPipeTiledCombinedKernel's predicate `kEnableAllAttachments` is not one bit of a constant. Other refusals:
  `map_screen_to_physical_coordinates` (3; needs rasterisation rate maps in the runtime), and a cube write at a level other than 0
  (fsCalculateBlendedSpecularIBL; needs storage views per level).
- A shader resolve for MSAA byte equality (unorm8 rounding, half).
- Half texel reads through the sampler (fx_cube_read_h, and the 8 fx714 DIFFs: rgba16Float NaN payloads, denormals, cube faces, between
  mip levels). A bit-exact read would need a uint view of the texture in the bindless table.
- The two-axis bicubic rounding.
