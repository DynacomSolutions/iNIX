# 7.INIX-486: float32 sRGB product removes the macOS texture byte errors

Follows `inix-479-vimage-weights.md`. Linux only. Counts by `python3 scripts/assets/texture_counts.py --jobs 2`.

## Result, gaps first

**Gap.** 6 of 9 384 168 RGBA8 bytes still differ: `lutdata--iphoneos`, green of 3 pixels (85,19), (85,36), (85,118) of mip level 1, in both renditions. Our float32 filter value there is 0.49999994 to 0.49999997 (1 to 2 ulp under 0.5, so byte 127); actool stores 128. Not found; see "Tried".

| | 7.INIX-479 | now |
|---|---|---|
| bytes equal | 9 384 157 | **9 384 162** of 9 384 168 |
| `chunks--macosx` / `photo--macosx` | 3 / 2 off | 0 / 0 |
| `lutdata--iphoneos` | 6 off | 6 off |

## sRGB encoding (fixed)

`srgb8` is now `floor(float32(float32(encode(l)) * float32(255)))`, no epsilon. The 5 macOS bytes had encoded values 82.99999482 and 43.9999977 times 255: the float32 product rounds them down to 82.99999 and 43.999996, so the byte is one lower. The old EPS (2e-6 to 7e-6) was a stand-in for this rounding; an alpha one ulp below 1 still gives 255 because the float32 product rounds to 255. All other bytes stay equal (0 off in every other car).

## Tried for the 6 iOS bytes (none helps)

* `recip_nr` with 1, 3 steps or the exact reciprocal: 5342, 2328, 2262 bytes off. 2 steps is right.
* Other forms of the unpremultiply (`p*rec*c`, `p*(rec*c)`, double product): 124 or more off; the fused-double product gives the same 6.
* Filter normalisation by division or by `recip_nr` of the sum: thousands off (`recip_nr` of the sum: same 6 on lutdata, 821 off on chunks).
* Non-fused float32 accumulation: 4980 off. Exact (longdouble) accumulation: unchanged, so the `fma` in `Resampler.axis` is already exact.
* Rounding the level to 12 bit, or adding an epsilon before the byte rounding on iOS data: 1420 or more off.
* The `fma` steps in `_sinf` as true fused operations were not tried.

## Follow-up

The 3 iOS pixels: probably the unpremultiplied source values of the neighbouring rows (alpha 217, 182, 19); needs the vImage/Accelerate unpremultiply disassembly from the dyld cache.
