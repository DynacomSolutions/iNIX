# 4.INIX-644: a cooperative-matrix lowering of simdgroup_matrix

Verdict: there is now a cooperative-matrix lowering of `simdgroup_matrix` multiply-accumulates with half inputs, using padded 16x16x16 `VK_KHR_cooperative_matrix` tiles. It is opt-in (`INIX_MTL_COOPMAT=1`).

- **Speed.** On RADV (RX 9070 XT, GFX1201) it is **2.07x** the scalar chain: 0.50 against 0.24 G 8x8x8 multiply-accumulates per second.
- **Rounding.** It is not Apple's. With a float accumulator, 51.22% of elements equal Apple's chain, and the worst near-cancellation case differs by 851968 ULP. With a half accumulator, 99.98% are equal and the largest difference is 5 ULP. On the Mac capture `fx_mma_hh` (with c), 2033 of 2048 are equal, up to 4 ULP.
- **Default.** The scalar chain stays the default, as the brief asked when the rounding is not equal.
- **Gates.** With `INIX_AIR_MMA` unset, the translator output is byte-identical to `origin/main` on all 470 gate and plan libraries (4.INIX-617, 532, 611 and 127). The runtime changes nothing unless `INIX_MTL_COOPMAT=1`. So gate598 and gate611 cannot change.

This is follow-up F1 of 4.INIX-617 (`inix-617-metal-last-refusals.md`).

## What the driver offers

RADV on GFX1201 offers cooperative matrices only at subgroup scope, as 16x16x16 tiles (`artifacts/inix-617/radv-coopmat-properties.txt`). The input types are f16, bf16, fp8 and int8, with an f16 or f32 accumulator. There is no 8x8 shape and no f32 input. So this lowering:

- pads Apple's 8x8 tile into a 16x16 one;
- serves only `half x half` multiplies, into a `float` or `half` accumulator.

In the corpus those are the llama.cpp flash-attention and `mul_mm` functions. All other multiplies keep the chain: MLX's `float x float`, and llama's `half x float` forms.

## The lowering (`scripts/metal-linux/air2spv.py`, `mma_coop`)

`INIX_AIR_MMA=coopmat` selects it per multiply-accumulate, when a and b are half and c and d are half or float.

- **Scratch.** Each simdgroup has its own scratch in threadgroup memory: A and B as 16x16 halves, and C as 16x16 floats. The array sizes are spec-constant expressions of the threadgroup size, `ceil(threads / 32) * 512` halves and `* 256` floats. The function prologue zeroes the scratch, then one subgroup barrier follows.
- **One multiply-accumulate**, in order:
  1. Lane `l` writes elements `2l` and `2l + 1` of a, b and c into the tile's 8x8 corner. Every lane already holds the whole matrices, so this needs no shuffles.
  2. Subgroup barrier.
  3. `OpCooperativeMatrixLoadKHR` loads A, B and C; `OpCooperativeMatrixMulAddKHR` multiplies; D is stored over C.
  4. Subgroup barrier.
  5. Every lane reads the 8x8 corner back into its whole-matrix copy.
  6. Subgroup barrier.
- **Padding.** The zero padding adds only exact zero products, and the corner stays inside the scratch, so outside the corner the result is not read.
- **Memory model.** SPIR-V requires the Vulkan memory model with `CooperativeMatrixKHR`. Only a function that uses a cooperative matrix gets `OpMemoryModel ... Vulkan` and `VulkanMemoryModelDeviceScope`; every other function's SPIR-V is unchanged.
- **New AIR form.** `simdgroup_matrix(x)` (`air.simdgroup_matrix_8x8_init_diag`) now translates too. The benchmark's `simdgroup_float8x8(0.0f)` needed it.

The runtime (`scripts/metal-linux/runtime/inixmtl.c`) enables `VK_KHR_cooperative_matrix` and the Vulkan memory model only when all of these hold:

- `INIX_MTL_COOPMAT=1`;
- the device has the extension;
- 32-wide subgroups (`subgroupSizeControl`);
- `vulkanMemoryModel` and `vulkanMemoryModelDeviceScope`;
- `shaderFloat16`;
- a 16x16x16 `f16 x f16 + f32` subgroup-scope tile in `vkGetPhysicalDeviceCooperativeMatrixPropertiesKHR`.

On such a device it passes `INIX_AIR_MMA=coopmat` to the translator. On any other device it turns a stray `INIX_AIR_MMA=coopmat` back into `chain`, so the translator never emits a tile the device was not created for. `im_device_has_coopmat()` reports the state.

All of the llama.cpp functions tried translate with the lowering and pass `spirv-val --target-env vulkan1.3`:

| Functions | Translated | Use the tile |
|---|---|---|
| flash attention (`kernel_flash_attn_ext_f16_*`) | 17 | 17 |
| `mul_mm` | 111 | 100 |
| flash-attention auxiliaries | 16 | 7 |

## Measurement (`scripts/metal-linux/bench644.c`, `run_bench644.sh`)

The harness is in C against the runtime, so no Swift toolchain is needed. Its kernels are `examples/vm-runtime-fixtures/src/fx644.metal`, built on Linux through the Wine Metal route into `artifacts/inix-644/fx644.metallib` (`pipeline.py --os macos --version 14.0`). The run is `artifacts/inix-644/radv-bench644.log`. It has three steps.

### APPLE: against the Mac capture

This step uses 4.INIX-617's `fx_mma_hh` from `fx617.metallib`, with the inputs filled exactly as the 4.INIX-611 corpus harness fills them. Both lowerings are compared with the Mac's bytes in `artifacts/inix-617/mac-xcode26.log`.

| Lowering | `d = a * b + c` | `e = a * b` |
|---|---|---|
| chain | 2048/2048 same | 2048/2048 same |
| cooperative matrix | 2033/2048 same, largest difference 4 ULP | 2048/2048 same |

### ROUND: rounding on 65536 random tiles

The tiles hold 4194304 elements. Half inputs have exponents −6 to 1, which includes a lot of cancellation. The results are compared with a CPU replica of Apple's chain (c, then `fmaf` per product) and with the exactly rounded sum.

| Kernel | Lowering | Equal to Apple's chain | Largest difference | Equal to the exactly rounded sum |
|---|---|---|---|---|
| `fx644_round_hf` (half, half, float) | chain | 100.00% | 0 | 53.34% |
| | cooperative matrix | 51.22% | 851968 ULP | 61.21% |
| `fx644_round_hh` (all half) | chain | 100.00% | 0 | 99.98% |
| | cooperative matrix | 99.98% | 5 ULP | 99.99% |

The scalar chain stays byte-exact against Apple. The tile is closer to the exact sum than Apple is, but it is not Apple. An offline analysis of the `round_hf` outputs found:

- its error is at most 6 ULP of the largest term (Apple's chain: 10.2);
- 44% of elements match truncation of the exact sum;
- 88% of its non-exact results lie below the exact value.

So the tile probably adds the products in a wider, truncating adder, which is the usual shape of a matrix unit. The huge ULP figures are near-cancellations, where the result is tiny next to the terms. No reordering of an fma chain reproduces this. A half-precision result rounds most of the difference away, which is why `round_hh` is 99.98% equal.

### BENCH: throughput

Each of 8192 simdgroups does n rounds of two dependent multiply-accumulates. The rate is the time at n = 4096 minus the time at n = 256, best of five.

| Lowering | n = 256 | n = 4096 | Rate |
|---|---|---|---|
| chain | 17.750 ms | 276.211 ms | 0.24 G/s |
| cooperative matrix | 8.930 ms | 134.075 ms | 0.50 G/s |

The speed-up is 2.07x. The padded tile spends three quarters of the matrix unit's work on zeros, plus three subgroup barriers and a threadgroup-memory round trip per multiply. A lowering that keeps 16x16 tiles in registers across several multiplies would need to see the shader's whole tiling. That is a different translator, not this row.

## Gates

`artifacts/inix-644/default-path-unchanged.txt` lists the 470 metallibs of `artifacts/inix-617`, `inix-532`, `inix-611` and `inix-127`. Each was translated with `origin/main`'s `air2spv.py` and with this one, with `INIX_AIR_MMA` unset, and every output directory is identical: all SPIR-V modules and `library.txt`.

The runtime only queries one more feature struct. It creates the device exactly as before unless `INIX_MTL_COOPMAT=1` and the tile exists. So gate598 (54 same, 1 within the ULP bound) and gate611 (`same 218, near 37, different 21`) are unchanged by construction. CI's lavapipe gates (`run_gate.sh`, `run_corpus617.sh`) run the default path. Lavapipe has no cooperative matrices, so it could not take the new path even with the variable set.

## Limits and follow-ups

- **Opt-in only.** Turn it on only where the speed matters more than Apple's bytes, for example LLM inference, whose results are already compared with tolerances.
- **Shapes served.** Only `half x half` multiplies. `float` inputs would need a driver with f32 or tf32 tiles, which RADV does not have.
- **Device requirements.** It needs 32-wide subgroups and full simdgroups, which Metal requires for `simdgroup_matrix` anyway. On narrower devices the runtime keeps the chain.
- **A driver with an 8x8 shape** would remove the padding. The scratch round trip stays, because a lane holds the whole matrix.
