# 7.INIX-487: the last 6 texture bytes were a clamp

Follows `inix-486-last-texture-bytes.md`. Linux only. Counts by `python3 scripts/assets/texture_counts.py --jobs 2`.

## Result, gaps first

**Gap.** The vImage/Accelerate disassembly asked for in the row was not done: the cause was found from the data, so the 7 GB `os.dmg` was never fetched. The unpremultiply order and reciprocal (`(p * (1/255)) * recip_nr(alpha * (1/255))`, two Newton steps) are fitted, not read from code; they reproduce all 9 384 168 bytes. The `fma` steps in `_sinf` remain plain double (no byte depends on them).

| | 7.INIX-486 | now |
|---|---|---|
| bytes equal | 9 384 162 | **9 384 168** of 9 384 168 |
| `lutdata--iphoneos` | 6 off | 0 |

## Cause

`Tex.prep` clamped the unpremultiplied float to 1 before the mip filter. The float product `(p * c) * rec[alpha]` is 1.0000001 for some pixels with p equal to alpha; actool keeps it. The three pixels (85,19), (85,36), (85,118) of level 1 sit on a 1.0 / 0 edge that falls exactly on a 2:1 tap centre, so the filter value is 0.5 within 1 ulp and one source ulp decides byte 127 or 128. A search over single-ulp changes of the 400 taps of each pixel found only the tap values at p = alpha going up; removing the clamp gives 0 differing bytes. The final byte conversion (`lin8_f32`) still clips to 255. Other forms of the unpremultiply (`rec` with 1 or 3 steps, exact reciprocal, division, other products) all give 36 or more bytes off on the same level.
