# INIX-669: how actool scales a macOS app icon set that is incomplete or the wrong size

Task: 11.INIX-669, follow-up of 4.INIX-569. Date 2026-11-04. Gate: the Linux actool stand-in (`watchcar.py`, `maccar.py`, `icnsmac.py`) is byte-equal to Xcode 26.0 (actool 24127) and Xcode 27.0 (actool 25098) for `m_no16`, `m_no128`, `m_only1024` and `m_wrong`, or those cases stay refused with a stated reason.

Result: the scaler is identified and modelled, including its f32 arithmetic. **`m_no16` and `m_wrong` are byte-equal on both Xcodes** (icns, car and the compile output with its warnings). The stand-in reaches that by construction: it scales only one 2x stage from a small 8-bit image, and it refuses any image with a pixel whose rounding the model cannot settle. **`m_no128` and `m_only1024` stay refused.** Sections 4 and 5 give the reasons.

## 1. Method

The work was black-box only:

- No Apple binary was disassembled, traced or patched.
- Probe inputs were crafted by `scripts/assets/make_oracle_669.py`: flat colour per slot, blocks, single dots, alpha edges, half-float noise, single lines, and unit impulses for the filter matrices.
- The inputs were compiled with `xcrun actool` and rendered with public Core Image filters by `scripts/assets/ci_scale_669.swift`. Both steps ran on the Mac oracle runners through `xctest-oracle.yml` (`scripts/assets/vm_669.sh`).
- The kernel and the rounding were recovered from the outputs.

Oracle runs:

| Run | Xcode | Contents |
|---|---|---|
| 41856144382 | 26 | round 1: catalogues and Core Image renders |
| 41856151439 | 27 | round 1 |
| 41858027062 | 26 | Lanczos matrices, half noise, 8-bit write |
| 41859538286 | 26 | single horizontal and vertical passes |
| 41864027886 | 26 | round 4 (inix-669b): impulses at many magnitudes, 2D half noise per pass, top-row crops of two-stage chains |

The four refused cases were taken from INIX-569 run 41823319182. Xcode 26 and 27 write identical icns files for every probe.

## 2. What actool does

### 2.1 Which image is scaled

A missing slot (point size, scale) is filled from the **next larger point size at the same scale** that is present. A slot that holds another slot's pixel size is not used for this. If no slot at that scale is present, actool uses 512@2x.

Probes, with flat colours per slot:

| Probe | Result |
|---|---|
| `t_512` | 128@2x (256 px) comes from 256@2x, not 512@1x (also 256 px) |
| `t_eq` | 128@2x comes from 256@2x even though 256@1x is 256 px |
| `t_64` | 16@1x comes from 128@1x when 32@1x is missing too |
| `t_16b` | 16@1x comes from 32@1x, not from the 32 px 16@2x |
| `m_only1024` | everything comes from 512@2x |

A **wrong-size image counts as missing**. Its slot is filled by the same rule, and actool prints this warning three times:

```
<catalogue>:./AppIcon.appiconset/[][mac][16x16][][][1x][][][][]: warning: AppIcon.appiconset/icon_16x16.png is 20x20 but should be 16x16.
```

`ciscale_669.source_slot` encodes the rule.

### 2.2 The filter

The scaled icns entries match a public filter exactly: **Core Image `CILanczosScaleTransform`** under these settings.

| Setting | Value |
|---|---|
| Working colour space | `extendedLinearSRGB` |
| Working format | `RGBAh` (half float) |
| Source | `clampedToExtent` |
| Render | RGBA8 sRGB, premultiplied |

With those settings it matched 100% on every round-1 probe on both Xcodes. The software and GPU renderers give the same bytes. A direct scale gives the same bytes as an explicit chain of 0.5 scales.

The filter itself:

- **Structure.** Each 2x stage is separable: a horizontal pass, then a vertical pass. Each output pixel `i` is centred on input `2i+1`. Its Lanczos-3 support runs from `2i-5` to `2i+6`.
- **Fetches.** The support is read as **six bilinear fetches**. Each fetch has a fraction quantised to 1/256: 206, 170, 196, 60, 86 and 50, in tap order.
- **Pair weights.** These were fitted from the impulse matrices: 0.0187453, -0.1006360, 0.5818910, 0.5818910, -0.1006360, 0.0187453. They sum to 1.0000006, not exactly 1. Flat colours still come out exactly.
- **Larger factors.** A 4x reduction is two stages and 64x is six. There is no direct wide kernel.

### 2.3 Precision and rounding

| Step | Behaviour |
|---|---|
| PNG decode | 8-bit sRGB goes to linear through a 12-bit table: `f32(round(srgb_to_linear(k) * 4095) / 4095)`. Alpha is `f32(a / 255)`. The source is the premultiplied value rounded toward zero to half. |
| Each bilinear fetch | Rounded to half, to nearest, ties away from zero. |
| Between the H and V passes, and between stages | Stored as half, **rounded toward zero**. |
| Last pass | Kept as float until the write. |
| 8-bit write | `a8 = round(clamp(a) * 255)`; `p = clamp(round(srgb_encode(clamp(c / a)) * a * 255), 0, 255)`. Alpha is **not** clamped in the colour product, so an overshoot above 1 brightens the colour before the 255 clamp. |
| icns PNG / ARGB | Unpremultiplied as `min(255, (p * 510 + a8) // (2 * a8))`. |

### 2.4 The f32 arithmetic of a pass

Single impulses at many input magnitudes, in both directions, fix the order and precision of each pass:

1. Each of the six fetches is a half value `f_q`, held in f32.
2. The symmetric pairs are summed in f32: `s0 = f0 + f5`, `s1 = f1 + f4`, `s2 = f2 + f3`.
3. Two fused multiply-adds run from the centre pair outwards: `o = fma(fma(f32(W2 * s2), W1, s1), W0, s0)`.
4. The f32 weights are `W0 = 0.0187452994287014`, `W1 = -0.10063599795103073`, `W2 = 0.5818910002708435`.

With this the impulse responses are exact: 100% of the row probes and 99.997% of the column probes. On 2D half noise the horizontal pass is exact on every probe.

`scripts/assets/ciscale_669.py` implements sections 2.2 to 2.4. `icnsmac.py` calls it for one 2x stage (section 5).

## 3. How close the model is

### 3.1 Half-float noise against the Core Image render

| Path | Stages | Float values that differ | Wrong 8-bit pixels |
|---|---|---|---|
| 64 to 32 | 1 | 4 | 0 |
| 256 to 128 | 1 | 21 | 2 |
| 512 to 256 | 1 | 94 | not compared |
| 1024 to 256 and smaller | 2 to 6 | the top 5 to 7 rows and columns | tens |

Every float difference in a single stage is in the vertical pass. It is a fetch whose exact value lies just below a half-precision tie (0.492 to 0.5 of a half step) and that Core Image rounds up, not down. All 119 of them read between a negative and a positive input. In the same probes, about 15,000 fetches as near a tie read between inputs of one sign, and none of them flipped. What decides the direction is not known (section 4).

### 3.2 The guard

Because the flips are rare and confined, the model bounds them instead of guessing. `ciscale_669.scale_bounded` returns each output value with a bound on its error:

- a vertical-pass fetch that is at least 0.485 of a half step into the step, below the tie, and between a negative and a positive input, may be one half step off;
- the bound is the sum of those steps times the absolute tap weight, plus four f32 spacings.

`ciscale_669.certain` then marks a pixel certain when its 8-bit write (colour and alpha) is the same at both ends of the bound, with a further margin of 1e-5 in 8-bit units. That margin covers Core Image's own f32 sRGB encode, which was seen to round ties the other way at up to 4e-6.

Checked on the noise probes:

| Path | Float flips outside the bound | Wrong pixels marked certain | Pixels certain |
|---|---|---|---|
| 64 to 32 | 0 of 4 | 0 of 0 | 100% |
| 256 to 128 | 0 of 21 | 0 of 2 | 99.97% |
| 512 to 256 | 0 of 94 | not compared | not compared |

The guard is only as good as the mechanism it bounds. It covers every flip seen. A flip of another kind, if Core Image has one, would not be caught.

### 3.3 The cases against actool

| Case | Entry | Path | Result |
|---|---|---|---|
| `m_no16` | ic04 (16@1x, ARGB) | 32 to 16 | bytes equal, every pixel certain |
| `m_no16` | ic11 (16@2x) | 64 to 32 | bytes equal, every pixel certain |
| `m_wrong` | ic04 | 32 to 16 | bytes equal, every pixel certain |
| `m_no128` | ic07 (128@1x) | 256 to 128 | 1 of 16,384 pixels off by 2 |
| `m_no128` | ic13 (128@2x) | 512 to 256, flat | pixels equal |
| `m_only1024` | ic13 | 1024 to 256 | 5,564 of 65,536 pixels off by 1 |
| `m_only1024` | ic07 | 1024 to 128 | 1,290 of 16,384 pixels off by 1 |
| `m_only1024` | ic11 | 1024 to 32 | 45 of 1,024 pixels off by 1 |
| `m_only1024` | ic04 | 1024 to 16 | 4 bytes differ |

### 3.4 The car and the compile output

- The car of an incomplete or wrong-size set holds only the images that are present and the right size. Actool does not write a scaled rendition into the car. The kept images are renumbered (`dimension2`) and written as in a complete set.
- With the LZVN hash key fix of 11.INIX-667, the noise-icon cars of these cases are byte-equal.
- The compile output starts with `/* com.apple.actool.document.warnings */` and then the wrong-size warning of section 2.1, three times per image.

## 4. What is still unknown

**1. The direction of a vertical fetch near a tie.**

- In the vertical pass, a fetch just below a half-precision tie is sometimes rounded up (section 3.1).
- Every such case read between a negative and a positive input, but most fetches between mixed-sign inputs that are as near a tie do not flip.
- No rule found from the outputs separates the fetches that flip from those that do not.
- The guard (section 3.2) refuses any image this could reach, rather than guess.

**2. The top edge of a chain from a 1024-pixel source.**

- In a render of a 1024-pixel source whose output rectangle starts at y = 0, the first 5 to 7 rows and columns are wrong, with errors up to 6e-4. 256- and 512-pixel sources are right.
- The single-column probes show the same: one stage is exact, and two or more stages are wrong only at that edge.
- These did not fix it:
  - clamping or zeroing the intermediate at any distance from either edge
  - rounding those rows to nearest or keeping them as float
  - shifting or reversing the fetch fractions at that edge
  - flipping the image
- Renders of crops whose rectangle starts below the top are exact with the same model. Only a rectangle that starts at y = 0 shows the error. Actool's icns entries are full renders, so they show it.
- It is most likely how Core Image sizes the intermediate texture's region of interest at that edge for a large source. That was not found from outputs.

## 5. Decision

> 10.INIX-672 lifts the 64-pixel gate to 1024 and chains stages; see [inix-672-macos-icon-scaler-remainder.md](inix-672-macos-icon-scaler-remainder.md).

The stand-in now scales an icon only on the one path the model settles:

- `icnsmac.plan` picks the source by the rule of section 2.1. It refuses unless that source is exactly twice the slot size, at most 64 pixels, 8-bit and not gAMA 1.0. It also refuses more than one wrong-size image.
- `icnsmac._scaled` runs `ciscale_669.scale_bounded` and refuses unless every pixel is certain (section 3.2).
- `maccar._appicon` writes the present, right-size images, and `actool.py` prints the warnings.

Results in `compare_569.py` on Xcode 26.0 and 27.0:

| Case | Result | Reason |
|---|---|---|
| `m_no16` | **equal** | two one-stage scales (32 to 16, 64 to 32), every pixel certain |
| `m_wrong` | **equal** | one-stage scale 32 to 16, every pixel certain, three warnings |
| `m_no128` | refused | ic07 needs 256 to 128, above the 64-pixel gate. The model is off by one pixel there (a vertical flip, section 4 item 1). |
| `m_only1024` | refused | every entry needs a chain from 1024 pixels (section 4 item 2) |

The capability matrix row (`11.INIX-669 icon scaler`) moves `m_no16` and `m_wrong` to byte-equal and keeps the other two refused.

To close the rest, the next probes are:

- a 2D probe that holds the vertical fetch fraction fixed and sweeps the two input signs and magnitudes near a tie, to find what decides the direction;
- two-stage chains from sources between 512 and 1024 pixels, rendered from y = 0, to find the size at which the top-edge effect starts.
