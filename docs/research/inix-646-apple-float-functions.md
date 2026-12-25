# 4.INIX-646: Apple's float reciprocal, divide and transcendental functions

Verdict: Apple's GPU float reciprocal, reciprocal square root, `exp2` and `log2` follow a pattern: each one reads a table indexed by the input's mantissa. Everything else that was measured is built from them in float: the fast divide, `sqrt`, `exp`, `log`, `pow`, `powr` and `fmod`. The translator now gives Apple's bits for all of them. Over every one of the 2^32 float inputs, RADV (RX 9070 XT) equals the Mac on all 64 hash groups of `rcp`, a divide by a constant, `exp`, `exp2`, `log`, `log2`, `sqrt` and `rsqrt`. On 3 × 2^22 sampled pairs, it equals the Mac on the hash of the fast divide, `pow`, `powr` and `fmod`.

The trigonometric functions do not follow a pattern that was found. Their errors stay within 3.4 ULP (`tan` 5.7) for arguments up to about 7.5 × 10^6, with no table structure. Above that, Apple's `sin` and `cos` return nonsense, mostly +0. They keep the double-precision lowering of 4.INIX-617, with two exact rules added to `sinpi` and `cospi`.

`gate598` goes from 54 same and 1 within the ULP bound to 55 same. The corpus gate result is in [Gates](#gates).

## The fixture

`examples/vm-runtime-fixtures/src/fx646.metal` and `fx646.swift` (`scripts/metal-linux/capture646.sh` on the Mac CI runner).

- **Unary kernels.** One kernel per function, each with one output per float input, run over all 2^32 bit patterns in chunks of 2^22. The functions are `rcp` (`1.0f / x`), `divk` (`x / k`), `exp`, `exp2`, `log`, `log2`, `sqrt`, `rsqrt`, `sin`, `cos`, `tan`, `sinpi` and `cospi`, all fast maths as Metal compiles by default.
- **Hash.** Each output is mixed into an FNV-style hash (`h = (h ^ v) * 0x100000001B3`) in blocks of 2^16 inputs, 64 blocks per chunk and 16 chunks per group. That gives 64 group hashes per function, where group g covers the bit patterns g << 26: groups 0 to 31 are positive, 32 to 63 negative. The Linux run prints the same hashes, so a whole-range comparison needs only 64 numbers per function.
- **Statistics.** Each output is classified against the correctly rounded result, `float` of the double function: equal, ±1, ±2, 3 to 15 or 16 and more ULP, subnormal, NaN payload, or special (sign, infinity or NaN mismatch). The fixture also counts these per input binade.
- **Dumps.** A dump is the difference from the correctly rounded result, as signed bytes, one per input over a binade. With `FX646_DUMP_STRIDE=1` and `FX646_DUMP_ONLY=<fn>`, a dump holds a whole table (`capture646-tables.sh`, `capture646-log2.sh`). On Linux, `INIX_646_RAW=DIR` writes the dumps uncompressed, together with the sampled pairs and every binary result.
- **Binary kernels** on 2^22 sampled pairs from three sets: bit-uniform, log-uniform magnitudes in [2^-8, 2^8), and pow's usual range (x in (0, 4), y in (-8, 8)). The kernels are `b_div` (`x / y`), `b_rcp`, `b_mul` (x times Apple's reciprocal of y), `b_pow`, `b_powr`, `b_fmod` and the composites `c_pow_a` (`exp2(y * log2(x))`), `c_fmod_a` (`x - y * trunc(x / y)`) and `c_fmod_b` (`fma(-y, trunc(x / y), x)`).

The Mac runs (Xcode 26 compiler, Apple M-series runner) are `xctest oracle` runs 41496094694, 41496140236 and 41497096845 (eight slices of 128 chunks), 41494171099 (the tables) and 41506105611 (`log2` over eight binades). The committed evidence, in `docs/research/artifacts/inix-646/`:

- `fx646.metallib` is the library the Mac built and Linux ran.
- `mac-hashes.txt` holds the 64 group hashes per function.
- `mac-runs.txt` holds the statistics, binade counts and pair hashes of the eight slices.
- `linux-radv.log` holds the full Linux run.

## Apple's results against the correctly rounded value

Counts over all 2^32 inputs, from the Mac slices. "Subnormal" counts results that differ only because Apple flushes subnormals. "NaN" counts NaN results whose payload differs from the reference: Apple returns 0x7FC00000.

| function | equal | ±1 ULP | ±2 ULP | 3+ ULP | subnormal | NaN | special | max ULP |
|---|---|---|---|---|---|---|---|---|
| rcp, x / k | 88.35% | 437 559 696 | 0 | 0 | 46 137 340 | 16 777 213 | 0 | 1 |
| rsqrt | 97.07% | 92 179 267 | 0 | 0 | 16 777 214 | 16 777 213 | 0 | 1 |
| sqrt | 85.12% | 605 423 605 | 313 563 | 0 | 16 777 214 | 16 777 213 | 0 | 2 |
| exp2 | 95.59% | 170 987 559 | 41 025 | 0 | 1 703 935 | 16 777 213 | 0 | 2 |
| exp | 94.48% | 156 929 711 | 12 673 733 | 48 332 960 | 2 180 453 | 16 777 213 | 0 | 64 |
| log2 | 74.41% | 1 065 509 114 | 208 478 | 6 992 | 16 777 214 | 16 777 213 | 0 | 3 |
| log | 76.87% | 918 168 094 | 41 656 867 | 49 271 | 16 777 214 | 16 777 213 | 0 | 4 |
| sin | 52.33% | 245 317 930 | 16 584 870 | 884 451 042 | 0 | 0 | 901 181 476 | huge |
| cos | 52.10% | 253 048 454 | 18 467 736 | 884 407 996 | 0 | 0 | 901 181 454 | huge |
| tan | 50.69% | 287 016 223 | 66 012 675 | 12 335 606 | 0 | 8 388 606 | 1 744 290 656 | huge |
| sinpi | 59.55% | 822 182 596 | 862 502 | 8 388 608 | 16 777 214 | 0 | 889 192 448 | huge |
| cospi | 95.01% | 201 933 928 | 12 377 550 | 0 | 0 | 0 | 0 | 2 |

`exp`'s large errors are for large arguments, where `x * log2(e)` in float loses the fraction. For the divide, on the bit-uniform pairs, the result is within 1.74 ULP of the exact quotient, and the divide is exactly `x * rcp(y)`: `b_div` equals `b_mul` on every pair. `pow` reaches 182 ULP for large `y * log2(x)`.

## The patterns

All of these were first modelled in C over all 2^32 inputs (bit-exact against the Mac's 64 group hashes), then lowered in `scripts/metal-linux/air2spv.py` (`apple_*`).

- **rcp.** `rcp(x) = T_rcp[m] × 2^-e`, where `m` is the 23-bit mantissa, `e` the unbiased exponent, and `T_rcp` 2^23 entries for 1/1.m.
  - A zero or subnormal input gives ±inf, ±inf gives ±0, and NaN gives 0x7FC00000.
  - A subnormal result is flushed to a zero of its sign.
  - A divide by a constant compiles to the same thing.
- **Fast divide.** `x / y = x * rcp(y)` in float, with subnormal inputs and results flushed and a NaN canonical (`b_div` = `b_mul` on every pair).
- **rsqrt.** A table over [1, 4) indexed by exponent parity and mantissa (2^24 entries), with the result exponent `texp - ((e - p) >> 1)`.
  - A zero or subnormal input gives ±inf.
  - A negative input gives NaN.
  - +inf gives +0.
  - NaN gives 0x7FC00000.
- **sqrt.** `x * rsqrt(x)` in float.
  - A zero or subnormal input gives a zero of its sign.
  - +inf gives +inf.
  - A NaN result is canonical.
- **exp2.** The input is truncated to 23 fraction bits: `q = floor(x × 2^23)`, `n = floor(q / 2^23)`, `k = q - n × 2^23`. The result is `E[k] × 2^n`, with `E` 2^23 entries for 2^(k / 2^23). The fraction of an input with fewer than 23 fraction bits is exact, so a large argument picks a coarse entry.
  - A result exponent of 0 or below gives 0, and of 255 or above gives inf. `x ≥ 128` gives inf.
  - `x` in (-2^-23, 0) gives 1.
  - NaN gives 0x7FC00000.
- **exp.** `exp2(x * float(log2 e))`. The multiply rounds `x * log2(e)` to float, which is where the large errors come from.
- **log2.** Three tables, all indexed by the mantissa `m`: `T0` for `e = 0` (results for [1, 2)), `Tm1` for `e = -1` ([0.5, 1)), and `T1` for [2, 2 + 2^-5), the first 2^18 entries of `e = 1`. Let `G = floor((T1[m] - 1) × 2^24)` when `m < 2^18`, otherwise `floor(T0[m] × 2^24)`.
  - For `e ≥ 1` the result is `e + G / 2^24`, rounded toward zero.
  - For `e ≤ -2` it is `e + (G + 1) / 2^24`, rounded toward zero. A mantissa of 0 gives `e` exactly.
  - A zero or subnormal input gives -inf, a negative input NaN, and +inf gives +inf.
- **log.** `log2(x) * float(ln 2)`, with a NaN canonical.
- **powr.** `exp2(y * log2(x))` in float, which is the composite `c_pow_a` (equal on every pair).
- **pow.** It starts from `exp2(y * log2(|x|))`, with subnormal inputs read as zeros, and then:
  - A negative `x` with an integer `y` gives that result with the sign of `x^y`. A negative `x` with any other `y` gives NaN.
  - A zero `x` follows IEEE: ±0 or ±inf, signed for an odd integer `y`.
  - `y = 0` gives 1, and `y = 1` gives `x`.
  - A NaN result is canonical.

  These special cases were fitted by testing hypotheses on the Linux results against the Mac's hashes of the three pair sets.
- **fmod.** `fma(-y, trunc(x / y), x)`, with the divide as above, subnormals flushed and a NaN canonical. Apple's compiler fuses it: `b_fmod` equals `c_fmod_b`, and also `c_fmod_a`, because the product has a single use and Apple contracts it (4.INIX-617).
- **sinpi** below 2^-31 is `x * float(pi)` in float, bit-exact on all such inputs (groups 0 to 11 and 33 to 43). `sinpi` of any integer, -0 and negative subnormals included, is +0, and `cospi` of an integer plus a half is +0.

### How the tables reach the GPU

A table of results would be 2^23 floats per function, about 160 MB in all. Instead, each entry is stored as Apple's result bits minus the bits of a fixed reference that the translator computes in double with additions and multiplications only. Those operations are correctly rounded on every Vulkan device, so the reference is the same everywhere. The references are:

- **rcp:** a linear seed `24/17 - 8/17·v`, then 5 Newton steps.
- **rsqrt:** a seed `1.2 - 0.18·v`, then 7 Newton steps.
- **exp2:** a degree-14 Taylor series around 1/2, times √2.
- **log2:** a reciprocal by 5 Newton steps, then the atanh series.

The differences are small:

| table | entries | difference range | bits per entry |
|---|---|---|---|
| rcp | 2^23 | {-1, 0, 1} | 2 |
| rsqrt | 2^24 | {-1, 0, 1} | 2 |
| exp2 | 2^23 | {0, 1} | 2 |
| log2 e = 0 | 2^23 | -3 to 3 | 4 |
| log2 e = -1 | 2^23 | -3 to 3 | 4 |
| log2 [2, 2 + 2^-5) | 2^18 | {-1, 0} | 4 |

Packed, the tables take 0x1020000 bytes (16.1 MB), and 632 012 bytes compressed with zlib: `scripts/metal-linux/runtime/applef32.bin.z`. `scripts/metal-linux/applef32_tables.py DUMPDIR` rebuilds the file from the Mac dumps, byte for byte.

The runtime (`inixmtl.c`, `load_math`) inflates the file once per device into a GPU buffer, and puts its address in slot 177 of every stage's table (`SLOT_MATH`). A shader reads its 32-bit word through the physical-storage-buffer path. The lowering applies when the device has `float64` (`INIX_AIR_DIV=wide`, as the double divide of 4.INIX-617 already required). Without the file, the runtime warns and uses a zeroed table, which makes the functions the correctly rounded reference, within Apple's error bound but not equal to it. `INIX_MTL_MATH` overrides the path. Half functions use the Apple float function and round to half (see Gates).

## Linux against the Mac

These results are for RADV, with the lowering, over all 2^32 inputs (`docs/research/artifacts/inix-646/linux-radv.log`, 64 group hashes per function against `mac-hashes.txt`):

| function | groups equal to the Mac |
|---|---|
| rcp, x / k, exp, exp2, log, log2, sqrt, rsqrt | 64 of 64 (bit-exact on every input) |
| sinpi | 48 of 64 |
| cospi | 52 of 64 |
| sin | 26 of 64 |
| cos | 28 of 64 |
| tan | 26 of 64 |

For the trigonometric functions, the equal groups are those where the result is exact: tiny arguments, where `sin x = x`, and the integers `sinpi` and `cospi` see above 2^25.

On the sampled pairs (`BHASH` against the Mac, all three sets), `b_div`, `b_rcp`, `b_pow`, `b_powr`, `b_fmod`, `c_pow_a` and `c_fmod_*` are equal on the log-uniform and pow-range sets. On the bit-uniform set, everything is equal except `b_mul` and `c_fmod_a`/`c_fmod_b`. Those three are plain multiplications and fused multiply-adds written in the shader. Apple canonicalises a NaN and flushes subnormals on every float operation. RADV keeps the NaN payload, which only matters for NaN inputs. The translator does not canonicalise ordinary arithmetic. The Apple functions above do.

## The trigonometric functions: no pattern found

What was tried:

- Group hashes and dumps of [0.25, 0.5), [1, 2) and [4, 8) against quantised-phase models: a table by a fixed-point argument, as for `exp2`.
- Float range reductions by π/2 with float or split constants.
- Float polynomials evaluated in Horner and fused forms, and Apple's own `sin(x) = sinpi(x / π)` (the composite `c_sin_a`).

None of them reproduces the bits. The composite agrees with `cos` on the small binades only.

The errors in the measured binades look like an accurate polynomial in float, with no structure by mantissa:

- `sinpi` [0.125, 0.25): differences -1 to 1, at most 1.39 ULP.
- `sinpi` [0.25, 0.5): -2 to 2, at most 2.24 ULP.
- `cospi` [0.25, 0.5): -1 to 1, at most 1.34 ULP.
- From the whole-range statistics: `sin` 3.4, `cos` 3.38 and `tan` 5.66 ULP for moderate arguments.

`tan` is `sin(x) / cos(x)`: it equals the composite `c_tan_a` on all large inputs.

Large arguments are not reduced. From the binade counts, every `sin` and `cos` result is wrong for |x| from about 7 488 503 upward (binade 2^22 partly, everything above), most of them +0. `sin` of an infinity or NaN is 0, and `cos` of |x| ≥ 2^65 is 0.

The noise functions of the Inferno corpus (`fract(sin(dot(p, k)) * 43758.5453)`) have arguments below 100, where Apple's `sin` is within 3.4 ULP and its bits are not reproduced. Those cases stay different. The pattern for moderate arguments was not found with the data captured here. It would need whole-binade dumps of `sin` with a model search beyond the polynomial forms above.

`sinpi`, `cospi` (new in this task), `sin`, `cos` and `tan` keep the double-precision lowering of 4.INIX-617, so they stay within Apple's error of the true value. Two exact rules were added to `sinpi` and `cospi`:

- the tiny-argument rule;
- the exact zeros.

## Gates

On RADV, after all the changes:

- `gate598` (`scripts/metal-linux/run_gate.sh`): 55 same, 0 within the documented ULP bound, 0 different or missing. Before this task: 54 same and 1 within the bound.
- The corpus (`scripts/metal-linux/run_corpus617.sh`, 279 cases): 220 same, 36 near, 20 different, 1 Mac error, 2 without output (PASS). Before this task: 218 same, 37 near, 21 different. Inferno `water` moved from different to same, and MetalPetal `colorBlend` from near to same. The 15 Inferno cases still different are the `sin` noise functions above and the texture filter (4.INIX-647). `fx_f32_fn` differs only in `sin` and `cos` (before: also `pow`, `1 / x` and others).
- `fx_h16_fn` (every half input): `exp`, `exp2`, `log`, `log2`, `sqrt`, `rsqrt`, `1.0h / x` and `pow` are bit-exact (before: all eleven outputs differed). `sin` differs on 2 inputs and `cos` on 4, each by 1 ULP, where Apple's float result crosses a half rounding midpoint. `tan` differs on 2 282 inputs by 1 ULP: Apple's float `tan` error (up to 5.7 ULP) shows after rounding to half.

Half functions: Apple's half `exp`, `exp2`, `log`, `log2`, `sqrt`, `rsqrt` and `pow` are its fast float function rounded to half, so the translator lowers them with the Apple float lowering and converts. A half `pow` of -inf follows IEEE like -0 (Apple: `pow(-inf, y)` is +inf for a positive y that is not an odd integer). Half `sin`, `cos`, `tan` and the half divide return the one NaN 0x7E00 for any NaN result.

## Follow-ups

- The trigonometric functions for moderate arguments. Whole-binade dumps of `sin` and `cos` over [1, 2), [2, 4) and [32, 64), with a search over float reduction and polynomial forms, would show whether a pattern exists.
- NaN canonicalisation and subnormal flushing on every float operation, which Apple does. It would matter only for shaders fed NaN or subnormal data.
