# 4.INIX-611: Metal on Linux, the public-shader corpus

Verdict: the AIR to SPIR-V translator of 4.INIX-598 now translates 8131 of the 8566 functions in the 4.INIX-540 public corpus (176 Xcode 26 metallibs from MetalPetal, GPUImage3, Inferno, sample-metal, Forge, llama.cpp, MLX and Apple's templates), up from 6350 at the start of the row. Every refusal class the brief named is handled: switch, loops with several exits, short-circuit joins, atomics, simdgroup reductions and shuffles, 2D-array, 3D and integer textures, blit encoders, depth and blending. Against Apple's GPU (Xcode 26.0, macOS 26.5, Apple Paravirtual device), RADV runs 208 planned cases: 145 byte-equal, 57 within 1 per channel (RGBA8) or 1 ULP (buffers), 3 different, no Linux failures. All 5 fixture kernels for what the gate cannot drive from the corpus (simdgroup operations, atomics with compare-exchange, bfloat16, multi-exit loops with a switch, sub-word threadgroup stores) are byte-equal. The largest gap left is `simdgroup_matrix` (386 llama.cpp kernels).

metal2vulkan was not built or run (that waits for the owner).

## Evidence

All under `docs/research/artifacts/inix-611/`:

- `mac-xcode26.log`: the Mac capture of `plan.txt`, from run 41174794340 of `xctest-oracle.yml` (script `scripts/metal-linux/capture611.sh`, runner `xcode26`). Earlier Mac runs, in order: 41159920838, 41162286043, 41171647257, 41174102928.
- `gate-radv.txt`: `scripts/metal-linux/gate611.py` on that log and the RADV run (RX 9070 XT). `linux-radv-summary.txt` holds the device line and summary.
- `census*.txt`: `scripts/metal-linux/census611.py` on the whole corpus, one file per step (table below).
- `libs/`: the image-project metallibs (copied from the 4.INIX-540 oracle; sha256 match with `docs/research/artifacts/inix-540/oracle-sha256.txt`) and `fx611.metallib`. The Mac builds `fx611.metallib` from `examples/vm-runtime-fixtures/src/fx611.metal` and prints it in the log; Linux runs those exact bytes.
- `plan.txt`: made by `scripts/metal-linux/plan611.py` from AIR metadata alone. It holds 203 corpus and state cases, 3 blit cases and 5 fixture cases, plus 25 skips with reasons.

## Translation census, per step (whole corpus, 8566 functions)

| Step | Translated | Refused | Change |
|---|---|---|---|
| start (598 translator) | 6350 | 2216 | |
| census4 | 6672 | 1894 | switch lowering, helper inlining, constexpr samplers, 2D-array, 3D and integer textures, dot, saturate, fmod, bool conversions |
| census5 | 7328 | 1238 | bfloat16, sub-word threadgroup stores (atomic xor), memcpy and memset, byte-string initialisers, simdgroup reductions, scans and shuffles, atomics |
| census6 | 7484 | 1082 | null pointers in 32-bit pointer selects, under-aligned device loads and stores |
| census8 | 7578 | 546 | non-nested joins through a flag (first version; 8 libraries timed out) |
| census10 | 8125 | 441 | post-dominators that drop returning, breaking and continuing paths and stop at enclosing merges; a lone join as merge when every path leaves |
| census12 | 8131 | 435 | joins processed latest first (MLX arg_reduce); loops with several exits; compare-exchange |

What is left (census12): `simdgroup_matrix` 8x8 types (`<64 x float>`), 386 in llama.cpp and 9 in MLX; Inferno's 34 `[[stitchable]]` SwiftUI functions (visible functions, not pipeline stages); `ushort2` function constants (4, Forge); `render_target` reads (4, MetalPetal programmable blending); `vertex_input` (4, sample-metal vertex descriptors); tessellation patch inputs (2); `point_coord` (1).

## GPU gate, per step (RADV against the Mac)

near = RGBA8 within 1 per channel, or buffers within 1 ULP per 32-bit word.

| Step | Cases | Same | Near | Different | Linux error | Mac error | Notes |
|---|---|---|---|---|---|---|---|
| gate1 | 159 | 50 | 57 | 2 | 7 | 38 | first plan; two Mac chunks aborted on unset function constants |
| gate2 | 159 | 56 | 57 | 2 | 1 | 38 | Apple's dot (ordered fused chain); buffers sized for every grid thread |
| gate3 | 159 | 56 | 57 | 2 | 1 | 38 | `c - a*b` is not fused on Apple's GPU |
| gate4 | 167 | 65 | 90 | 4 | 1 | 1 | function constants in the plan; second Mac run |
| g7 | 167 | 111 | 48 | 4 | 1 | 1 | Apple's float to unorm8 rounding in the shader |
| g8 | 203 | 116 | 45 | 3 | 0 | 37 | with two products, the first is fused; DivideBlend translates; state cases not yet captured |
| final | 208 | 145 | 57 | 3 | 0 | 1 | Mac run 41174794340: state, blit and fixture cases |

Final counts per project: Forge 5 same, 2 near; GPUImage3 46 same, 29 near; MetalPetal 60 same, 14 near, 3 different; sample-metal 5 same; state (blending, depth, blit) 24 same, 12 near; fixtures 5 same. Two cases write nothing the harness reads (MetalPetal's `mti_haveColorArguments` and sample-metal's empty kernel). The Mac rejects one case itself (CLAHE writes one channel to an RGBA8 target).

## Apple's arithmetic, as measured

- dot: `x0*y0`, then one fused multiply-add per further component, in order (GPUImage3 luminance, 100%).
- `a*b + c` fuses. With two products (`a*b + c*d`), the first one is fused: this choice made 5 more GPUImage3 cases equal than any other order. `a*b - c` fuses; `c - a*b` does not (AddBlend alpha).
- Lanes of a vector sum that cancel to 1 (`(1 - v.a) + v` in lane a) are folded, lane by lane, before fusing (MultiplyBlend alpha: 100% after the fold).
- Float to unorm8 on a colour attachment is `round_to_nearest_even(saturate(x) * 255)` in float. The Mac matches this model on 100% of MetalPetal's premultiplyAlpha bytes. RADV is 1 low on about 2% of them. The translator therefore rounds in the shader and writes `k/255`, which every conversion takes to k. A specialisation constant turns this on only for unblended 8-bit unorm attachments.
- Halves divide exactly. Float fast division is within 1 ULP (598).

Where near remains: half-precision fragment chains whose intermediate rounding Apple's compiler orders in ways not yet modelled (GPUImage3 blends, gamma, white balance), and hardware blending (alpha, constant, destination colour and saturate factors; 12 state cases: the blend unit's internal precision differs). Additive, subtract, min/max, write masks, all depth cases and all blit cases are byte-equal.

The 3 different cases:

- `rgToMonochrome`: the plan's random channel index reaches 3, so `1 - index` indexes a vector out of range. The result is undefined on both sides, so this is a bad input, not a translator fault.
- `colorHalftone`: 1 byte.
- `hexagonalBokehBlurBravoCharlie`: 42 bytes.

The last two are long half-precision blur and halftone chains: the same ordering question as the near cases.

## What changed

Translator (`scripts/metal-linux/air2spv.py`, `llparse.py`):

- `switch` becomes compare-and-branch chains.
- Helper functions are inlined into the stage function.
- Control flow:
  - A block entered from several depths of a selection (`if (a || b) T`) gets a join block with a flag, so every selection has a structured exit.
  - Post-dominators drop paths that return, break or continue, and stop at enclosing merges.
  - A loop that leaves to several blocks records which one in a variable, and its single merge dispatches on it.
- Data types:
  - bfloat16 is held in float registers, rounded to nearest even after every operation, and stored as 16 bits.
  - Sub-word threadgroup stores use one atomic xor per field.
  - Under-aligned device accesses are split.
  - memcpy and memset use constant lengths.
- Simdgroup and atomic operations:
  - `simd_sum`, `product`, `min`, `max`, `and`, `or` and `xor`, their inclusive and exclusive scans, `shuffle`, `shuffle_xor`, `shuffle_up`, `shuffle_down`, `broadcast` and `broadcast_first` map to GroupNonUniform operations.
  - Device and threadgroup atomics are supported, compare-exchange included, as are MLX's system-coherent loads, stores and fences.
- Textures and samplers:
  - Texture calls cover 2D arrays and 3D textures, with half and integer texels.
  - Constexpr samplers are decoded from the AIR state word into runtime samplers.

Runtime (`scripts/metal-linux/runtime`):

- Textures: 2D-array, 3D, `rgba8Uint`/`rgba8Sint` and `depth32Float` textures, and region and slice copies.
- Render state: depth attachments and depth-stencil state (compare and write), and colour blending (factors, operations, write mask, blend colour).
- Blit encoder: buffer copy and fill, buffer to texture, texture to buffer, and texture to texture.

Gate tooling:

- `plan611.py`, `metalcorpus611.swift` (the same source runs on the Mac and on Linux) and `capture611.sh`. The capture runs in chunks of 5 cases, so a Metal validation abort loses 5 cases only. It fetches Apple's public Metal toolchain component when the runner lacks it.
- `gate611.py`.
- `run_corpus611.sh`, now a step of `metal-linux.yml` on lavapipe. The step fails on a Linux error or a missing case, and counts rounding differences.

## Gaps and follow-up rows

1. `simdgroup_matrix` (llama.cpp mul_mm, mul_mv_mma and flash attention; 386 functions): emulate 8x8 tiles with subgroup shuffles, or use `VK_KHR_cooperative_matrix` where present. This is the largest remaining class.
2. The near cases. Model Apple's half-precision ordering in long fragment chains, and the blend unit's rounding. A fixture that isolates one operation per case would measure each rule separately.
3. Kernel inputs for llama.cpp and MLX: their kernels translate but are not in the GPU gate. They need real parameter structs (shapes and strides) instead of random bytes.
4. Smaller refusals: vertex descriptors (`vertex_input`), programmable blending (`render_target` reads), `ushort2` function constants, `point_coord`, tessellation, and Inferno's stitchable functions (Core Image and SwiftUI glue).
5. The plan's random channel index for `rgToMonochrome` should be limited to the shader's contract (0 or 1).
