# 4.INIX-647: Apple's linear filtering weights and arithmetic

Verdict: Apple's linear filter on an 8-bit unorm texture is now measured exactly and emulated on Linux. The model matches every value the Mac returned (16384 of 16384 in each of 6 outputs). With it, the 279-case plan of 4.INIX-617 on RADV (RX 9070 XT) gives `gate611: 279 cases: same 235, near 25, different 16, linux-error 0, mac-error 1, no-output 2, missing 0`. 4.INIX-617 ended at 218 / 37 / 21. No case got worse. gate598 passes.

## The fixture

`examples/vm-runtime-fixtures/src/fx647.metal` samples a 16x16 `rgba8Unorm` texture of random texels with a linear, clamp-to-edge sampler. Each kernel also writes the coordinate it sampled at, so the model is fitted to the exact float input.

| Kernel | What it samples |
|---|---|
| `fx_filt_x` | x from 2.5 to 6.5 texels in steps of 1/1024 texel (one weight only) |
| `fx_filt_y` | The same, along y |
| `fx_filt_r` | Random positions, slightly beyond the edges |
| `fx_filt_rh` | The same, through a `texture2d<half>` |
| `fx_filt_n` | constexpr samplers: the default (nearest) at random positions and within 1/256 texel of an edge, and `filter::linear` |
| `fx_vary` | The interpolated coordinate and position of GPUImage's quad |

`scripts/metal-linux/capture647.sh` builds the library on the Mac and runs `docs/research/artifacts/inix-647/plan.txt` through the existing oracle workflow (xctest oracle, run 41499682725, uncapped). The device is the "Apple Paravirtual device" of a macOS 26.5 VM with Xcode 26.0 (17A324). Linux runs the library the Mac built, kept in `libs/fx647.metallib`. The capture is `mac-xcode26.log`.

## The model

For a normalised coordinate `p` on a texture of `size` texels:

1. `u = float32(p * size) - 0.5`, in float.
2. `q = floor(u * 256 + 0.5)`: the position in 1/256 texel, rounded half up.
3. `i0 = floor(q / 256)`. The weights are the integers `w = q - 256 * i0`, from 0 to 255.
4. With integer texels `t` (0 to 255), `S = (256-a)(256-b) t00 + a(256-b) t10 + (256-a) b t01 + a b t11`. Addresses clamp to the edge.
5. `k = floor(S / 4096 + 0.5)`: the sum in 1/16 of a unorm step, rounded half up.
6. The result is the float32 nearest to `k / 4080`. Through a half texture, that float is then rounded to half (to nearest even).

Nearest filtering is `floor(float32(p * size))`, with no bias at the edge. A fragment's position is the pixel centre, and GPUImage's coordinate is exactly `centre / 32`.

`docs/research/artifacts/inix-647/fit_filter.py LOG` checks the model against a capture. On the Mac log, every output gives 16384 of 16384.

### RADV's hardware filter

RADV's own filter differs. It rounds the weights to nearest even, not half up, and keeps about 1/256 of a unorm step; that model gives 16371 of RADV's 16384 values on `fx_filt_x`. Apple's model gives only 3068 of RADV's values on `fx_filt_x`, 2160 on `fx_filt_y` and 2185 on `fx_filt_r`. The small sampling differences in 4.INIX-617 came from this.

## The emulation

The runtime (`scripts/metal-linux/runtime/inixmtl.c`) records which textures are 2D 8-bit unorm (formats 10, 30, 70 and 80). It also records which samplers are linear, normalised and not mipmapped. Both flags go into bit 32 of the bindless handle; the shader truncates the handle to 32 bits for the index.

For a 2D, non-arrayed float sample, the translator (`scripts/metal-linux/air2spv.py`, `apple_linear`) emits the model next to the hardware sample. It selects the model when the bit is set on both the texture and a runtime sampler. With a constexpr sampler, linearity is known when translating.

How the model is emitted:
- 4 `OpImageGather` calls read the texels.
- Each is recovered as `floor(g * 255 + 0.5)`.
- Each channel is a dot product with the integer weights.
- The weights and position use `NoContraction`.
- The texture size comes from `OpImageQuerySizeLod`.

Any other texture or sampler keeps the hardware sample.

A default `constexpr sampler` has bit 63 set in its state word. The translator read that word as signed and refused it. It now reads it as unsigned and accepts the bit.

## Arithmetic changes that came with it

Fitting the GPUImage3 near cases also showed three things about how Apple's compiler orders and narrows arithmetic:

- **Only widening conversions are exact.** A widening conversion no longer splits a fused sum.
- **A fast sum keeps the front end's order unless two products share a factor.** Then it is ordered by rank, which matches `hardLightBlend` and `overlayBlend`. Reordering every sum broke `divideBlend`, `exclusionBlend` and `yuvConversion`.
- **A half difference against a half local is narrowed after the float subtraction.**

`softLightBlend` is still near, at 91 bytes, as before.

## Results

Cases that moved to same, from 4.INIX-617 (218 / 37 / 21):

| Change | Cases moved to same |
|---|---|
| Arithmetic changes | `hardLightBlend`, `overlayBlend`, `monochrome` and `vibrance` (222 / 33 / 21) |
| The filter | Inferno: `simpleLoupe`, `swirl`, `crosswarpLTR`, `crosswarpRTL` and `pixellate` |
| The filter | GPUImage3: `bulgeDistortion` |
| The filter | MetalPetal: `colorHalftone`, `highPassSkinSmoothingMaskProcessAndComposite`, `colorLookup2DSquare`, `colorLookup2DHorizontalStrip`, `colorLookup2DVerticalStrip`, `colorLookup512x512Blend` and `rgbToneCurveAdjust` |

These Inferno cases are still different:

| Case | Difference |
|---|---|
| `warpingLoupe`, `animatedGradientFill`, `radial` | Under 0.006 |
| `relativeWave` | 0.002 |
| `genie` | 0.0008 |
| `water`, `wave` | Under 0.00001 |

These depend on Apple's float functions and float divide (4.INIX-646), not on the filter. They stay different with the emulation.

The run gate is in `docs/research/artifacts/inix-647/gate-radv.txt`. gate598 gives `run_gate: PASS` (54 same, 1 within the ULP bound). The fx647 plan gives 6 of 6 same on Linux; with the old runtime, 5 of the 6 differ.
