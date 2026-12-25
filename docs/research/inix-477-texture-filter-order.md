# 7.INIX-477: float32 emulation of actool's mip filter (accumulation order)

> Superseded by 7.INIX-479 (`inix-479-vimage-weights.md`): the exact weights, phases and accumulation were read from vImage in the macOS dyld shared cache; 9 384 157 of 9 384 168 bytes equal. The follow-up of section 5 is done.

Row 7.INIX-477. Date 2026-10-26. Linux only (no `mac-vm-apple` dispatch): everything is fitted on the committed oracle cars `examples/asset-oracle/t460` and `t471` (actool 24127, Xcode 26.0 (17A324)). Follows `inix-467-texture-conversion.md` section 6. Evidence: `docs/research/artifacts/inix-477-textures-t460.json` and `-t471.json` (made by `scripts/assets/make_evidence_460.py --oracle ...`); the counts below by `python3 scripts/assets/texture_counts.py`.

## 1. Result, gaps first

**Not solved.** Apple's float32 kernel weights are reproduced to about 1 ulp, not bit for bit, so three things stay off:

| Gap | Before | Now |
|---|---|---|
| Opaque alpha 254 vs 255 (`opx`, `opy`; 1 550 row flags, 775 per axis) | 1 090 right at best (64 sum variants); predicting no 254 at all gives 1 352 | 1 425 right (x 730, y 695); of the 198 Apple rows with 254 it finds 169 and adds 96 false ones. Bytes: 9 645 alpha bytes of the macOS cars (before 12 000+) |
| Sample phase ties, `phx` (x) and `phy` (y), 2 997 decisions each, colour bytes equal | 2 770 of 2 982 at best | x 2 990 of 2 997 (rule found, section 3.4); y 2 769 of 2 997 (no rule found) |
| iOS data with alpha, distinct (premultiplied byte, alpha) pairs | 87 of 32 639 wrong | **0 of 32 639**; the mip levels of the iOS data interpretation are now filtered from the right source (section 3.3) |
| Data interpretation on macOS, `lutdata--macosx` (ramps whose filtered values are exact ties) | 25 527 of 349 524 bytes off | 5 735 off; the rest is the same weight error |

Why the weights block the rest: an opaque level has alpha 254 exactly where the float32 sum of the 20 to 2 500 weights of a row is below 1, and a ramp rounds the wrong way at an exact tie when one weight is one ulp off. Section 3.2 shows that 10 free weights per scale reproduce all 512 tie bits of the 2:1 case, but that no formula of the 4 000 tried reproduces those weights. The follow-up in section 5 reads them from Apple's code.

**Counts** (RGBA8 level bytes equal to actool, 471 method, `texture_counts.py`):

| | before (7.INIX-471) | now |
|---|---|---|
| `t460` (6 385 976 bytes) | 6 356 287 | **6 367 293** (99.71 %) |
| `t471` (2 998 192 bytes) | 2 923 982 | **2 983 974** (99.53 %) |
| both (9 384 168 bytes) | 9 280 269 (98.89 %; `inix-467` section 6 prints 99.889 %, a slip) | **9 351 267** (99.65 %) |

The bytes that differ fell from 103 899 to 32 901 (by 68 %). The writer is deterministic: the count is the same on every run.

`python3 scripts/assets/texturecar.py --self-test` and `test_actool_texture_sets` pass (the self-test now also compares all 65 536 (value, alpha) pairs of the iOS data car: level 0 byte for byte, the mip levels within 0.6 %). The writer is as fast as before in practice (2048 by 2048 level 1 in 1 s; the filter works in cache sized blocks).

## 2. What `texturecar.py` does now

`Resampler` (7.INIX-460 and 467 had float64 matrices):

1. float32 throughout, **vertical pass, then horizontal pass**, the intermediate stored as float32;
2. each output is a **sequential fused multiply-add sum over the taps in source order** (`acc = fma(w, s, acc)`, start 0), edge taps one by one (clamped positions, not merged);
3. weights: `t = (p - c) * float32(1 / scale)`, `px = float32(pi) * t`, `py = px / 5` (all float32), `w = sin(px) / px * (sin(py) / py)` with the sines of the double sine rounded to float32, `w = 0` for `|t| >= 5`, the row scaled by `float32(1 / its float32 sum)`;
4. phase: section 3.4. Data interpretation: byte times `float32(1 / 255)`, result `floor(x * 255 + 0.5)` in float32.

`Tex` (iOS family data interpretation): the unpremultiply of 7.INIX-471 becomes `floor(((p * c) * R(alpha)) * 255 + .5)` with `c = float32(1/255)` and `R(alpha)` the **NEON reciprocal** of `alpha * c` (`recip_nr`: FRECPE, then two fused Newton steps `r = r * (2 - x * r)`); the mip levels are filtered from the **unrounded** float `(p * c) * R(alpha)` (1 for opaque texels), not from the stored bytes.

## 3. How it was found

### 3.1 Which pass order and which accumulation

`lutdata` (`t471`, interpretation data, 256 by 256, red/green/blue ramp along x, alpha ramp along y) is a tie machine: every 2:1 output of a linear ramp is `k + 0.5` up to float noise, so each byte says on which side of the tie Apple's float sum fell (87 380 bytes, about 30 % of them decided by the noise). The float64 model left 25 527 bytes off. With the weights fixed to the current ones, on the alpha and red lines of levels 1 to 3 (the 1-D analysis; both passes included, the trivial one on constant data):

| model | wrong of 896 bits |
|---|---|
| exact sum (double), either pass order | 65 to 81 |
| sequential float32 sum, plain multiply and add, vertical pass first | 69 |
| **sequential float32 fused multiply-add, vertical pass first** | **43** |
| the same, horizontal pass first | 92 |
| 2, 4, 8, 16 interleaved accumulators with sequential, pairwise or folded reduction, or descending order | 62 or more |

Byte to float is `v * float32(1/255)` (the division `v / 255`: 5 688 against 5 724 wrong bytes, `1/255` from the NEON estimate: 11 202), the last step `floor(x * 255 + 0.5)` in float32 (double: 85 instead of 48 wrong on levels 1 to 4; round half even: 122).

### 3.2 The weights (what is not exact)

Coordinate descent on the 10 distinct weights of the 2:1 case (symmetric, taps at `t = +-0.25 ... +-4.75`) against the 512 tie bits of levels 1 (alpha, red, green, blue lines) reaches **0 wrong** at

```
tap t    4.75        4.25        3.75         3.25         2.75        2.25        1.75         1.25         0.75        0.25
hex      3aa2e170    3b939db1    bc13a86e     bc77b67e     3cbfc29e    3d0f3a7c    bd5596cd     bda61d7e     3e1420e4    3ee5afed
```

Moving any single weight of 3 to 10 by one ulp brings errors back (4 to 60 wrong bits); the weight of `t = 4.75` may be 1 ulp lower to 2 higher. The writer's weights differ from them by -1, 0, +1, +2, 0, 0, -2, 0, +1, 0 ulp; the closest formula found differs by 5 in the sum (`sin` rounding, argument rounding and division order variants: about 4 000 combinations of constant `pi`, argument of the second sine, sine rounded or numpy float32, 20 ways to arrange `sin(px) sin(py) / (px py)`, division by IEEE or by NEON reciprocal, normalisation by division, by float32 or double reciprocal, sum in 10 orders). The deviations sit on `t = 3.75, 3.25, 1.75`, the large arguments of the sine, so Apple's float sine (or its argument reduction) is probably not correctly rounded. Cheaper alternatives tried and rejected: weights in float64 (rounded), merged edge taps, the normalisation sum in double, kernel evaluated from `t` in double (distance 27 ulp).

Opaque alpha: the float32 sum of a row of weights is below 1 (alpha 254) in 169 of the 198 Apple rows with this model, with 96 false positives; the x flags depend on the sample phase only (194 of 194 phases consistent, edge pixels included, so the clamped taps do not change the sum), the y flags depend on the row (rows that touch the bottom edge of the stored image differ from interior rows with the same phase; not explained).

### 3.3 The NEON reciprocal and the iOS data interpretation

The 87 wrong pairs of 7.INIX-471 are not rounding noise of a product: with `R(a)` the **FRECPE estimate plus two FRECPS Newton steps** instead of the exact reciprocal of `a * (1/255)`, all 32 639 distinct (premultiplied byte, alpha) pairs of `lutdata--iphoneos` are equal (the other float32 forms tried (about 650, with the exact reciprocal, with divisions, with fused or separate last steps, rounded or truncated) and the fixed point reciprocals of 8 to 40 bits leave 87 to 220). So the Accelerate code on arm64 divides with the estimate instruction and refines it. The same instruction might be in the weights code of the filter (section 5); in the sine quotients of the kernel it makes the match worse (9 348 498 against 9 351 267 equal bytes), in the normalisation slightly worse (9 350 910).

The mip levels of the iOS data interpretation: filtering the stored bytes (the roundtrip result) left 1 936 bytes off in `noisedata--iphoneos` and 20 % of the colour bytes of `lutdata--iphoneos`; filtering the **premultiplied** floats and unpremultiplying afterwards is right on the ramps (4 246 against 13 059 wrong) and 98 % wrong on noise; filtering the **unrounded unpremultiplied floats** `(p * c) * R(alpha)` is right on both: noise 0 of 5 376 and 4 of 9 632, `lutdata` 1 897 of 86 016 (macOS data textures keep the plain `v * c` source, 5 645 wrong there only because of the weights).

### 3.4 The sample phase

`phx` and `phy` give, per output pixel, which of the quantised phases reproduces the three colour bytes (the alpha byte is left out: it is the 254 gap). Rules, measured over 2 997 pixels per axis:

- **x** (round): `c = (i + 0.5) / ratio - 0.5` in **double** with `ratio` the float32 `dst / src`, grid `N = 64 / 2^floor(log2 scale)` (7.INIX-460 had `round(log2 scale)`: 2 981 pixels), `k = floor(x + 0.5)`: **2 990 of 2 997**. The exact ties (`x` a half integer; 111 pixels) are decided by the sign of the rounding error of `ratio`: round up exactly when the float32 ratio is below the true one (108 of 111; the other three are the 1 and 2 output levels of `n = 46`, `47` and `64`). That is why `n = 65` goes down at every size and `n = 67` up.
- **y** (floor, rows stored bottom up): the old float32 form with the new `N` reproduces 2 769 pixels (the writer); about 40 other forms (float32 reciprocal, NEON reciprocal, fused, mirrored natural-orientation, double) stay at 2 777 at best. The failures are `x` exactly an integer (the truth is then `k - 1` in a tenth of them, with no feature of `n`, `nd`, the ratio error or the scale error that separates them) and `x` a few ulp below an integer (the truth is the integer).

## 4. Not done

- Bit exact weights (section 3.2) and with them the 254 flags, the ties of the data interpretation on macOS, and the y phase ties (the y phase may be decided by the same float noise).
- Colour interpretation on iOS: the roundtrip keeps the exact division of 7.INIX-467; with the NEON reciprocal the pairs of the colour lut were not rechecked.
- `origin--*` got 6 bytes worse (30 to 36 on macOS): 8 by 6 textures whose 2 by 1 and 1 by 1 levels sum all weights, i.e. the weight noise again.

## 5. Follow-up rows

1. **Read the weights from Apple's code**: the table builder is in CoreGraphics/vImage (`CGImageTextureDataCreate` of CoreUI's `CUIConvertImageToPixelFormat`, TextureIO), which live in the macOS dyld shared cache, not in the Xcode disk image (`inix-400-radiosity-filter.md` section 2 read only CoreUI and CoreThemeDefinition). The shared cache of the public Cirrus `macos-tahoe-xcode` image has them; disassembling the Lanczos table builder and `sinf` gives the weights and the sine, which should turn the 10 ulp pinned weights above into an equality (the checks are `texture_counts.py` and the tie bits of `lutdata`).
2. If that is not possible: probe the weights directly with impulse images of 1 by n pixels and values chosen so that the encode threshold falls on the ulp (`alx`/`aly` need a ramp of impulse heights; one dispatch).
