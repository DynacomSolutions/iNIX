# 4.INIX-617: Metal on Linux, the last refusals and Apple's blend arithmetic

Verdict: the AIR to SPIR-V translator now translates every function of the 4.INIX-540 public corpus: 8571 of 8571 in the census (8566 corpus functions and the 5 of `fx611.metallib`), up from 8136 with 435 refused at the end of 4.INIX-611. The two libraries that hold no functions at all are still counted as failed libraries, as before. The refusals the brief named are closed: `simdgroup_matrix` (395 functions), the 34 Inferno `[[stitchable]]` functions, `vertex_input`, `render_target`, `patch` and `point_coord` (11) and the `ushort2` function constants (4). Blending is now done in the fragment shader, in the arithmetic Apple's GPU uses, which was measured from the Mac captures. The blend-state cases went from 24 same and 12 near to 35 same and 1 near.

On RADV (RX 9070 XT) against a fresh Mac capture of the 279-case plan: `gate611: 279 cases: same 218, near 37, different 21, linux-error 0, mac-error 1, no-output 2, missing 0`. The 21 different cases are 3 MetalPetal cases that were already different in 4.INIX-611, 16 Inferno cases and 2 maths fixtures. The Inferno cases and the fixtures depend on Apple's float functions and float divide, which are not correctly rounded and are not reproduced (follow-up F3), or are small differences that are probably the linear filter (F4); the sorting of the Inferno cases below says which. `gate598` stays at 54 same, 1 within the documented ULP bound, 0 different or missing.

metal2vulkan was not built or run (that waits for the owner).

## What was done

### simdgroup_matrix (395 functions, llama.cpp and MLX)

AIR holds an 8x8 matrix as `<64 x T>`. Each lane of the 32-wide simdgroup owns two elements, which `thread_elements()` exposes. The translator gives every lane a copy of the whole matrix, as a 64-element array:

- `init_filled`, `load` and `multiply_accumulate` need no communication: every lane computes the whole result.
- `store` writes only the lane's own two elements.
- A write through `thread_elements()` changes the lane's own elements in its own copy. Before a use that needs the whole matrix, the copies are made equal: by subgroup shuffles on 32-wide subgroups, or through threadgroup memory and barriers when the device's subgroups are narrower (lavapipe; the runtime sets `INIX_AIR_MATSYNC=scratch`).
- The runtime now asks for 32-wide compute subgroups where the device allows it (`subgroupSizeControl`, RADV), and `threadExecutionWidth` reports 32.

All of this was measured on the Mac with `examples/vm-runtime-fixtures/src/fx617.metal` (built by `scripts/metal-linux/capture617.sh`, printed in the log and run on Linux from those bytes):

- **Lane layout** (`fx_mat_layout`). Lane `l` owns row `r = (q >> 1) * 4 + ((l >> 1) & 3)` and columns `c, c + 1` with `c = (q & 1) * 4 + (l & 1) * 2`, where `q = l >> 3`. `threads_per_simdgroup` is 32. The self-test holds the measured table.
- **Load and store arguments**, in both AIR forms. Before Metal 4 the call takes `(ptr, i64 stride, <2 x i64> origin, i1 transpose)`: element (r, c) is at `origin.y * stride + origin.x + r * stride + c`, or `+ r + c * stride` when transposed, with the origin in source coordinates. The Metal 4 headers give `(ptr, <2 x i64> extent, <2 x i64> steps, <2 x i64> origin)`, and the element is at `(origin.x + c) * steps.x + (origin.y + r) * steps.y`. A transposed load swaps the steps and the origin. The `fx` cases measure the first form and the `fxb` cases (the same source built with `-std=metal4.0`) measure the second. All of them are byte-equal on RADV.
- **Multiply-accumulate order** (`fx_mma_ff`, `_hh`, `_hf`, `_fh`). For each element the result is `acc = c`, then `acc = fma(a[r][k], b[k][c], acc)` for k = 0..7, in float, with half inputs converted exactly. This fits all 128 elements of each kernel, with and without `c`. All four kernels are byte-equal on RADV.

**Deviation from the brief, which asked for VK_KHR_cooperative_matrix where RADV has it.** RADV on the RX 9070 XT offers cooperative matrices only as 16x16x16 tiles at subgroup scope; there is no 8x8 shape (`artifacts/inix-617/radv-coopmat-properties.txt`). An 8x8 tile padded into 16x16 needs staging through memory for every load, store and `thread_elements()` access. Its arithmetic order would also have to be measured against Apple's chain above, and a hardware matrix unit does not promise that order. The scalar lowering is byte-exact against Apple on every fixture kernel, so it is used on RADV too. A cooperative-matrix path is worth having only for speed, on a driver that offers 8x8 or with a padded lowering whose rounding has been checked. That is follow-up row F1.

### Inferno stitchable functions (34)

A `[[stitchable]]` function is a visible function with no stage. SwiftUI calls it per pixel with `(position, color, args...)` or `(position, SwiftUI::Layer, args...)`. For each one, the translator appends a kernel `inix_stitch` that calls it with SwiftUI's arguments:

- texture 0 is the source and texture 1 the half4 result;
- buffer 0 holds the arguments, buffer 1 the five `float2` of the layer's sampling information and buffer 3 a `float2` result (distortion effects);
- `position = float2(gid) + 0.5`, and `color` is the source at `gid`;
- a `SwiftUI::Layer` samples the source at `p.x * info0 + p.y * info1 + info2`, clamped to `[info3, info4]`;
- a texture argument (`variableBlur`) gets the source again.

On the Mac, `scripts/metal-linux/stitch617.py` writes a wrapper kernel `<name>_inix` with the same contract, and `capture617.sh` links it with the corpus AIR at `-std=metal4.0`. Because the stitchable function is `[[visible]]`, the harness links it into the wrapper's pipeline (`MTLLinkedFunctions`).

### vertex_input, render_target, patch, point_coord, ushort2 (15)

- `vertex_input` (sample-metal vertex descriptors): `Input` variables at the attribute locations, Vulkan vertex input state from `MTLVertexDescriptor` (new classes in `Metal.swift`), and `setVertexBuffer` binding the buffer as a vertex buffer as well.
- `render_target` reads (MetalPetal programmable blending): the fragment function reads table slot `SLOT_RTREAD`. The runtime fills that slot with a copy of the attachment, which it makes before the draw by ending the rendering, copying and resuming with a load. The function says it needs this through specialisation constant `SPEC_RTREAD`, so the reflection code is unchanged. Limitation: a draw that covers a pixel twice reads the value from before the draw.
- `patch` (sample-metal tessellation): a post-tessellation vertex function becomes a Vulkan tessellation evaluation shader. `ControlPoint(i)` reads one input array per attribute, `position_in_patch` is `TessCoord` (`.xy` for a quad patch) and `patch_id` is `PrimitiveId`. The runtime does not draw patches yet: it refuses the pipeline with a clear message. A tessellation pipeline needs a generated vertex and control shader (the control shader reads Metal's factor buffer), the pipeline's partition mode and winding instead of Metal's defaults, `drawPatches`, and a library stage of its own. That touches the library and reflection code 4.INIX-613 owns, so it was follow-up row F2. 4.INIX-645 has since added it: see `docs/research/artifacts/inix-645/`. On RADV the 17 coverage cases (which pixels the tessellated patches cover, every partition mode, both windings, a maximum factor, several patches) equal the Mac's byte for byte (`gate-radv.txt`). The 17 coloured cases differ: the sample's fragment function reads a flat colour, and which vertex of each tessellated triangle provokes it depends on the order the tessellator emits primitives in, which Vulkan leaves to the implementation. RADV's tessellation coordinates also round to a different half in places (0x2b against the Mac's 0x2a for 1/6).
- `point_coord`: the `PointCoord` built-in.
- `ushort2`, `short2`, `char4` and `uchar4` function constants: one 32-bit specialisation constant, bitcast to the vector.
- Also: `discard_fragment` as demote-to-helper, `usub.sat` and `uadd.sat`, `any` and `all`, `fmin3` and `fmax3`, and `coord::pixel` on 2D arrays.

### Blending in the shader, in Apple's arithmetic

Apple's GPUs blend in the fragment shader. The blend equation is compiled with the function and computed in the precision of its output. It was measured from the 36 blend-state cases (each one draws a random texture over the clear colour (0.25, 0.5, 0.75, 0.5) with one Metal blend state):

- A **float** output blends in float. The result is exact: any order of the products matches, provided the conversion to 8 bits rounds the exact value. A float product can land on a half-way point that the exact value is beside, so the shader rounds `x * 255` with an exact error term (`unorm8_exact`).
- A **half** output blends in half. Each factor is rounded to half, and so is `1 - x`. Then comes one fused multiply-add: `fma(D, df, half(S * sf))`, or `fma(S, sf, D)` when the destination factor is one. Apple's compiler simplifies the equation first: a blend colour with its complement becomes a mix, `fma(K, half(S - D), D)`, and a factor equal to the other term's colour is taken out, `D * (S + Y)`. Each of these rules was checked against every byte of the cases it covers.

The fixed-function blend of a Vulkan GPU cannot do this arithmetic. So for a blended 8-bit unorm attachment, on a device with fragment shader pixel interlock (RADV has it), the runtime turns the hardware's colour writes off. The fragment shader then reads the attachment as a storage image, blends and writes back, inside the interlock. That keeps overlapping draws in order:

- The blend state is a specialisation constant (`SPEC_SHBLEND`). The blend colour and the attachment's index are in two table slots (`SLOT_BLENDK` and `SLOT_BLENDIMG`, texture slots 125 and 126). A shader that uses those texture slots would lose them while it blends.
- The translator puts the interlock in every fragment function that has a float4 or half4 output at location 0. The runtime keeps it only in a pipeline that blends in the shader (`strip_interlock`), so other pipelines pay nothing for it.
- Hardware writes (the pass's clear, unblended draws) and shader-blend writes are separated by ending the rendering and resuming it with a barrier.
- The hardware still blends when a depth test or depth output is active (the shader writes before the late depth test), when the attachment is not 8-bit unorm, and on devices without pixel interlock. `INIX_MTL_SHADER_BLEND=0` forces the hardware blend.

One state case is still near: `alpha` over GPUImage3's `colorInversionFragment` (55 bytes). There Apple's compiler also folds the shader's `1 - colour` into the blend. That depends on the function's code and cannot be reproduced from the blend state alone.

### Apple's half and float arithmetic, for the near cases

Three fixture kernels measure Apple's arithmetic directly: `fx_h16_fn` runs every half function on all 65536 half bit patterns, `fx_h16_ops` runs the half operators on random inputs, and `fx_f32_fn` does the same for float functions. What was found, and what the translator now does:

- **Contraction.** Apple's compiler fuses `a * b + c` and `c - a * b` only when the product has no other use. A product with a second use stays rounded, and if the other side of the sum is a single-use product, that one is fused instead: `fma(-z, w, x * y)`. A use by a `select` on a function constant does not count, because it folds when the pipeline is made (this kept `fconst.scaled` of 4.INIX-598 same). `(a * b + c) + v` with the inner sum used once becomes `fma(a, b, c + v)`: all 1024 velocities of MetalPetal's `bouncingBallCompute` match this, against 71% for `fma(a, b, c) + v`. The translator's fused results are decorated `NoContraction`, because otherwise RADV's compiler merges a pair of them into a lerp of its own.
- **mix**, half and float, is `fma(y, t, fma(-x, t, x))`. All 4096 elements match in both precisions.
- **Half functions** are the float function rounded to half, to within a handful of the 65536 inputs: exp, exp2, sqrt, rsqrt and the reciprocal are equal on all of them, log on all but 3, log2 1, sin 2, cos 4 and pow 3. The translator computes them in float and rounds. One quirk is not followed: Apple's half `tan` returns `x` itself for small `|x|` (2282 inputs, each 1 ULP).
- **Half texels.** RADV folds an image read followed by a float-to-half conversion into a 16-bit load, which truncates. Apple rounds to nearest (Inferno's `passthrough`: the Mac equals the rounded value on all 16384 halves, RADV on 8564). The translator now converts in integer arithmetic, which the driver cannot fold, and `passthrough` is same. Sampled reads were already right.
- **Float sin and cos**, on devices with float64 (RADV), are computed in double: a two-part reduction by pi/2 and a Taylor series. That brings them to within 2 ULP of Apple on `fx_f32_fn`.
- **Float functions are not correctly rounded on Apple's GPU, and the error is not reproducible from first principles.** On `fx_f32_fn` RADV differs from the Mac by 1 ULP on 38% of exp results and 39% of exp2, up to 3 ULP on log and log2, 2 on sqrt and 35 on pow. Apple's float reciprocal equals the correctly rounded value on only 91% of inputs, and its fast divide `y / x` equals the correctly rounded quotient on 74% and `y * rcp(x)` (with a correctly rounded reciprocal) on 91%. Every Mac quotient is within 1.4 ULP of the exact value. Apple's own reciprocal and transcendental approximations would have to be measured over their whole input range and stored as tables to be reproduced. That is follow-up F3.

- **Half conversions join the sum.** `half(a) - half(b)`, where `a` and `b` are floats converted with `air.convert`, is done in float and then narrowed; so is `half(a) + K` with a half constant. At least one conversion must lose its only use, and the rule holds per lane: if another instruction reads one lane of the conversion, that lane stays in half (`crosswarpRTLTransition`). The same pattern written with two `fptrunc` stays in half (`windTransition` is same that way and different when they are joined). This was found by fitting the Mac's sample position pixel by pixel on `simpleLoupe`. It took the largest difference from the Mac from 0.043 to 0.0044 on `simpleLoupe`, 0.038 to 0.0054 on `warpingLoupe`, 0.26 to 0.0020 on `swirl` and 0.027 to 0.0034 on `crosswarpRTLTransition`.

What remains near was sorted by the operations each function uses. This is an inference from the code, not a measurement of each case:

- **Float divide, reciprocal or fast functions** (most MetalPetal and the sample-metal `SecondPass` cases, GPUImage3's `bulgeDistortion`, `chromaKeyBlend`, `gamma`, `highlightShadow`, Forge's `depthwiseConv3x3`, Inferno's `pixellate`): probably the F3 rounding above.
- **Only sampling and half arithmetic** (GPUImage3's `colorMatrix`, `monochrome`, `vibrance`, `whiteBalance`, `hardLight`, `overlay`, `softLight`, `normalBlend`, MetalPetal's `rgbToneCurveAdjust`, `second_zoom`, Forge's `preprocess`): 2 to 109 bytes off by 1. Apple's filter weights have not been measured, and an unmeasured compiler rule like the ones above could also be the cause. That is follow-up F4.
- **The state case** `alpha` over `colorInversionFragment`, explained above.
- **Inferno's `circleWave`**: every output is NaN on both sides, with a different sign bit. The gate now accepts two half NaNs as near, so this case is near rather than different.

The 16 Inferno cases still counted as different fall into two groups (largest difference from the Mac, values in 0 to 1 unless noted):

- **Large.** `lightGrid` (0.23), `rainbowNoise` (0.99), `whiteNoise` (0.94), `sinebow` (19 on values near 10, otherwise under 0.005) and `shimmer` (0.035). All five call float `fast_sin` or `fast_fmod`, and `lightGrid` and the noise functions multiply the result of a sine by a large number. A 1 ULP difference in that sine changes the value completely. The cause is inferred from the code; only `sin` itself was measured.
- **Small.** `simpleLoupe`, `warpingLoupe`, `swirl`, `crosswarpLTR`, `crosswarpRTL`, `animatedGradientFill` and `radial` are under 0.006, `relativeWave` is 0.002 on values near 32, `genie` is 0.0008 on values near 180, and `water` and `wave` are under 0.00001. They are counted as different because the gate allows only 1 ULP per value. The numpy model of `simpleLoupe` with an exact linear filter has the same size of error against the Mac (at most 0.0024) as RADV has, so the filter is the likely remainder (F4), together with float divide (F3).

The lesson for these rows: before this rule was found, the loupes and `swirl` looked like F3 noise. Differences above about 0.01 in a case with no large multiplier should be fitted, not assumed.

## Evidence

All under `docs/research/artifacts/inix-617/`:

- `mac-xcode26.log`: the Mac capture of `plan.txt`, from run 41189986780 of `xctest-oracle.yml` (script `scripts/metal-linux/capture617.sh`, runner `xcode26`). Earlier runs, in order: 41182685834 (the fixture library was not written), 41183262814, 41184359333 (Inferno wrappers not linked), 41184680058 (the fixtures before their buffers were enlarged).
- `gate-radv.txt`: `scripts/metal-linux/gate611.py` on that log and the RADV run (RX 9070 XT, Mesa 26.1.6), through the guarded driver `scripts/metal-linux/run617.py`: chunks of 5 cases, a fence timeout per submit, a deny list for hangs, a kernel-log check and a stop after 3 device losses. There was one device loss in all the runs: in an earlier version of the plan, `fx_f32_fn` and `fx_h16_ops` read 8 bytes past their input buffers (the dot product reads `a[j + 2]`), and RADV reported a page fault on that chunk. The buffers were enlarged and no run lost the device after that.
- `census1.txt`, `census3.txt`, `census4.txt` (the last on the final translator): `scripts/metal-linux/census611.py` on the whole corpus.
- `linux-radv-summary.txt`: the device and the error count of the RADV run.
- `radv-coopmat-properties.txt`: RADV's cooperative-matrix shapes.
- `libs/`: the 4.INIX-611 libraries, the Inferno libraries, `fx617.metallib` and `fx617b.metallib`, the last two taken from the FXLIB and FXLIBB lines of the Mac log. `libs/mac` (the linked stitch wrappers) exists only on the Mac.
- `stitch/`: the generated wrapper sources.
- `plan.txt`: 279 cases: the 208 of 4.INIX-611, 20 more for functions this task opened (4 Forge convolution kernels, 4 MetalPetal render-target reads, 12 sample-metal vertex-descriptor draws and second passes), 10 `fx` cases, 7 `fxb` cases and 34 Inferno cases.

## Translation census (whole corpus, with fx611)

| Step | Translated | Refused | Change |
|---|---|---|---|
| end of 4.INIX-611 | 8136 | 435 | |
| census1 | 8523 | 48 | simdgroup_matrix, ushort2 constants, discard |
| census3 | 8571 | 0 | stitchable functions, vertex descriptors, render-target reads, point sprites, usub.sat, fmin3/fmax3, tessellation evaluation |
| census4 | 8571 | 0 | after the arithmetic changes (contraction rule, mix, half functions, trigonometry, half texels) |

## GPU gate (RADV against the Mac)

near = RGBA8 within 1 per channel, buffers within 1 ULP per 32-bit word, or `rgba16Float` textures within 1 ULP per half (two NaNs count as near).

| Step | Mac log | Same | Near | Different | linux-error | mac-error | no-output | missing |
|---|---|---|---|---|---|---|---|---|
| first full run, hardware blend (276 cases) | 41183262814 | 163 | 64 | 3 | 0 | 37 | 0 | 9 |
| shader blending, Inferno wrappers not yet linked on the Mac | 41184359333 | 183 | 53 | 3 | 0 | 35 | 2 | 3 |
| maths fixtures added; one device loss (fixture read past its buffers) | 41184680058 | 197 | 55 | 23 | 1 | 1 | 2 | 0 |
| fixture buffers enlarged | 41184680058 | 210 | 43 | 23 | 0 | 1 | 2 | 0 |
| contraction rule, mix, half functions, trigonometry, half texels, `(a * b + c) + v` | 41184680058 | 217 | 37 | 22 | 0 | 1 | 2 | 0 |
| fresh Mac capture | 41189986780 | 218 | 37 | 21 | 0 | 1 | 2 | 0 |
| final, half conversions joined in float (no case changes column; the Inferno differences shrink) | 41189986780 | 218 | 37 | 21 | 0 | 1 | 2 | 0 |

By project, final: Forge 9 same and 2 near; GPUImage3 62 and 13; Inferno 16 same, 2 near and 16 different; MetalPetal 65 same, 13 near, 3 different; `fx` 13 same and 2 different; `fxb` 7 same; sample-metal 11 same and 6 near; state 35 same and 1 near. The mac-error is MetalPetal's `CLAHERGB2Lightness`, which Apple's compiler rejects with this plan's render target (as in 4.INIX-611). The two no-output cases write nothing on either side.

`gate598` (the lab programs of 4.INIX-598, `scripts/metal-linux/run_gate.sh`): 54 same, 1 within the documented ULP bound, 0 different or missing, on RADV after all the changes of this task.

## Limitations

- Render-target reads use a copy made before the draw: a draw that covers a pixel twice reads the value from before the draw. Shader blending has no such limit, because it uses the interlock.
- Shader blending is off with a depth test or a depth output, for formats other than 8-bit unorm, and on devices without pixel interlock. There the hardware blends, within 1 per channel.
- The threadgroup-memory route for `simdgroup_matrix` on narrow subgroups (lavapipe) is checked only in CI. No lavapipe was available on the build machine.
- Tessellation translates; the runtime draws patches since 4.INIX-645 (F2).

## Follow-up rows

- F1: a cooperative-matrix lowering of `simdgroup_matrix`, for speed, on a driver with 8x8 shapes or with padded 16x16 tiles, with its rounding measured against Apple's chain.
- F2: tessellation pipelines in the runtime: a generated vertex and control shader, the pipeline's partition mode and winding, `drawPatches`, and a library stage for post-tessellation vertex functions. Done in 4.INIX-645.
- F3: Apple's float reciprocal, divide and transcendental functions, measured over their whole input range (a fixture per function with one output per float input, 64 MB each), and a table-driven or bit-exact polynomial lowering if the error turns out to follow a pattern. This would take the float-function near cases and the Inferno noise functions to same.
- F4: Apple's linear filtering weights and arithmetic, measured with a fixture that samples a known texture at sub-texel positions, for the small Inferno differences and the GPUImage3 near cases that only sample and blend. If the filter is not the cause, those cases should be fitted as `simpleLoupe` was.
