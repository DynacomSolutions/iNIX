# 10.INIX-696: macOS icon scaler, long chains, a tighter guard and the remaining source forms

Follows [inix-683-macos-icon-scaler-forms.md](inix-683-macos-icon-scaler-forms.md) section 6. Black-box only: every fact below comes from feeding inputs to
actool and to the public Core Image filter CILanczosScaleTransform (`ci_scale_669.swift`) on the macOS VM and comparing the outputs, or from re-reading the
outputs of earlier rounds. No Apple binary was disassembled, decompiled, string-dumped or patched.

Round-7 probes: `scripts/assets/make_oracle_696.py`, run by `scripts/assets/vm_696.sh` through `xctest-oracle.yml` on branch `inix-696`.
Xcode 27.0: run 42090781998. Xcode 26.0: run 42090776035. The two Xcodes wrote byte-identical icns files for all 36 catalogues and byte-identical Core Image
outputs for all 84 jobs, so every measurement below holds on both.

## 1. The probes

- **f_\<form\>**: a 10-slot mac icon set with 16@1x, 16@2x and 128@1x missing (one 2x stage each, from 32, 64 and 256 px). Every present slot except
  512@2x is in the form, so ic13 (128@2x, unscaled) shows the direct decode as well. The forms: 16-bit grey, grey-alpha and RGB; tRNS on 8-bit and 16-bit
  grey and RGB; gAMA 1.0 alone on grey, grey-alpha, RGB, palette with and without tRNS, 16-bit RGBA and 16-bit RGB.
- **s_\<form\>**: 256@1x and 256@2x in the form, 512@1x and 512@2x 8-bit RGBA. ic13 and ic07 are one stage from 512 and 256 px; ic11 and ic04 four stages.
- **c_\<form\>**: only 512@2x, a smooth 1024 px source in the form: chains of 2 to 6 stages.
- **e_3..e_6**: only 512@2x, 1024 px with sharp stripes near every border and partial alpha (as c683 o_edge).
- **Core Image jobs**: identity renders (float) of the 32, 64 and 256 px sources; 2D float renders of 1024 px half noise to 32 and 16 px (5 and 6 stages,
  seeds 6961 and 6962) and to 256, 128 and 64 px (seed 6963); 2D renders of the 1024 px PNG sources to 128 and 32 px.

The round-6 float renders (`d2-n6831`, `d2-n6832`, recorded by INIX-683 and not analysed there), the c683 fetch sweep and the c672 pairs probe were
re-analysed for sections 2 and 3.

## 2. Chains from 1024 px: the y offset grows with the stages

INIX-672 fitted one actool y offset, in (14, 16], on 2-stage chains from 1024 px, and INIX-683 refused 3 or more stages because the error bound failed
beside the top border there. The round-6 2D float renders of 1024 px half noise show why: the offset depends on how many stages the chain has.

| Chain | Stages | y offsets with every value inside the bound |
|---|---|---|
| 1024 to 256 | 2 | (14, 16] |
| 1024 to 128 | 3 | (34, 36] |
| 1024 to 64 | 4 | (74, 76] |

That is `5 * 2^k - 4` for a stage followed by `k - 1` more (6, 16, 36, 76, 156, 316), the first stage of a chain using the largest. Only the first stage of a
chain from 1024 px reaches the f32 coordinate of 1024 at which the offset changes a fetch fraction (INIX-672 section 1), so only that stage's value is
measured; for the later stages and for sources of 512 px and below it changes nothing. The x offset stays in (0, 2] (checked at 3 stages).

`ciscale_669.y_offset` holds the rule. Checks:

- Round-7 renders at 5 and 6 stages (1024 to 32 and 16, seeds 6961 and 6962) and seed 6963 at 2 to 4 stages: every value inside the bound (5 of the
  4096 floats at 32 px differ from Core Image for seed 6961, none at 16 px; 94, 58 and 18 differ for seed 6963 at 256, 128 and 64 px).
- actool, Xcode 26 and 27: c683 o_edge0-2 and c_\* ic11 (5 stages), ic04 (6 stages) and ic07 (3 stages) have 0 wrong pixels among the certain ones, where
  the single offset left wrong pixels in the top rows (o_edge0 ic07, o_edge1 and o_edge2 ic11 and ic07). c672 `v_only1024_2` ic07, the case INIX-672 refused
  the 3-stage chain for, now has every differing pixel inside the bound.

`icnsmac.plan` no longer refuses a 1024 px source more than 2 steps above the slot.

## 3. Fetch flips: a tighter window, still no rule

The rule that decides whether Core Image rounds a bilinear fetch just below a half-precision tie up is still unknown. Three new facts narrow it:

- It is a function of the two inputs and the fraction alone. In the c683 sweep, 11 590 fetch pairs appear twice, mirrored, at different outputs and
  channels; all 11 590 agree. The rows and columns passes differ only because the column inputs pass through the horizontal pass first.
- Every flip lies at most 255/256 of `2^(E - 18)` below the tie, where E is the exponent of the larger of the two inputs (c683 sweep: 4810 flips, largest
  0.996; c672 pairs: 781 flips, largest 0.992). Together with the old fraction bound (at least 0.5 - 2^-7 = 0.4921875 into the half step; largest seen
  0.49222 in c683, exactly 0.4921875 in c672) and the opposite signs, the window holds 7720 fetches of the sweep instead of 16 180, with every flip inside.
- Inside the window the outcome is not a function of the distance to the tie. For B = 0.618 at fraction 206/256, a small input with mantissa 1034 lands
  0.012 of the window below the tie and does not flip, while one with mantissa 1675 lands 0.96 of the window below and does. Which side a fetch falls on
  follows the integer part of the small product in units of the result's half step, in a pattern with no period found.

Fitted and rejected on the window: the f32 lerp forms `x0 + t(x1 - x0)` and `x1 - (1 - t)(x1 - x0)`, the f32 product sum, half-precision arithmetic in each
of the steps, and rounding the inputs, the products, the difference or the sum to P bits below the larger input's exponent (P 8 to 24) by truncation,
floor, ceiling, nearest-even, nearest-away or away from zero. The best (truncating each product to 20 bits below that exponent) still mispredicts 2766 of
the 7720 window fetches.

`ciscale_669` now flags a fetch as possibly flipped only inside that window (`AMBIG` 0.4921875 and the new `NEAR_B` 18).

## 4. A tighter error bound

The certainty guard added a whole half step to a fetch's bound whenever an input was uncertain, and again at every half store. Both roundings are monotone
(round to nearest with ties away for a fetch, toward zero for a store), so the value Core Image stores lies between the roundings of the two ends of the
model value's range. `ciscale_669.TIGHT` bounds each fetch by the roundings of `x - d - w` and `x + d + w` (w: the flip window when the inputs have
opposite signs or are uncertain) and each store by the roundings of `o - d` and `o + d`. Smooth sources then keep a zero bound through most of a chain:
c683 c_rgb ic11 (1024 to 32) goes from 147 uncertain pixels to 2 (before the RGB curve bound of section 5).

Checked for soundness, with the guard of section 3 and the offsets of section 2:

- Core Image 2D float renders: c683 d2-n6831 and d2-n6832 (1024 to 256, 128, 64), c696 d2-n6961 and d2-n6962 (to 32 and 16) and d2-n6963 (to 256, 128, 64), c672 vnoise (256 to 128, 512 to 256): every model value
  that differs from Core Image's is inside its bound.
- actool: every certain pixel of every scaled entry of c669, c672 round 5, c683 round 6 and c696 round 7 equals actool's on Xcode 26 and 27, with the
  decode of section 5 (without it, c696 c_greya ic07 had one wrong certain pixel).

## 5. The remaining source forms

Identity renders and actool's entries (Xcode 26 and 27 alike):

| Source | Scaled entries (decode before the scale) | Unscaled ic13 |
|---|---|---|
| 16-bit grey, grey-alpha, RGB, and grey or RGB with tRNS | exact sRGB curve on v/65535, as 16-bit RGBA; tRNS colour alpha 0 | (v + 128) // 257, tRNS colour alpha 0 |
| 8-bit grey with tRNS | exact, as grey; tRNS colour alpha 0 | tRNS colour alpha 0 |
| 8-bit RGB with tRNS | 12-bit table, as RGBA (as palette with tRNS) | tRNS colour alpha 0 |
| gAMA 1.0 on grey-alpha, palette with tRNS, 16-bit RGBA | linear: v/255 or v/65535 | 8-bit: GAMA_LINEAR on the colour; 16-bit: no fit, refused |
| gAMA 1.0 on grey, RGB, palette without tRNS (opaque) | no fit (linear, GAMA_LINEAR then exact or table, 8-bit encodes: 32 to 7500 differing pixels) | GAMA_LINEAR on the colour |
| gAMA 1.0 on 16-bit RGB | no fit | no fit |

Source sizes:

- 16-bit sources above 256 px do not hold: one stage from 512 px leaves 1 to 16 wrong pixels per entry (s_rgba16, s_grey16, s_rgb16, s_greya16 ic13; s_rgb16 ic11)
  and 1024 px chains leave some too (c_grey16). The wrong pixels sit 0.05 or less from an 8-bit rounding tie, on the low side, as if a few source values were
  one half step lower than the model's. The identity renders, made from 256 px sources only, do not show how Core Image decodes the larger ones, so 16-bit
  sources stay limited to 256 px.
- gAMA 1.0 RGBA holds at 512 (s_rgba_g) and 1024 px (c_rgba_g): raised to 1024.
- RGB with tRNS holds at 1024 px (c_rgbt), grey with tRNS at 512 (s_greyt), palette with tRNS at 1024 (c_palt) and grey-alpha at 1024 (c_greya).

### Core Image's own sRGB curve

The first full check of the chains found one certain pixel wrong: c696 c_greya ic07 (1024 to 128 px, grey-alpha), pixel (19, 120), 137 where actool
wrote 138, with a zero error bound. Core Image's 2D float render of the same PNG (`d2-c_greya-128`), written through the model's 8-bit write, equals
actool's ic07 in every pixel, but 198 of its float values lay outside the model's bound (72 at 32 px), on two vertical lines. Flipping single roundings
in the model located the cause in the source: raising the decoded value of grey level 137 by one f32 step fixed 45 of the 48 differing pixels on one line.

The float-format identity renders (`dec-*`, working format RGBAf, so they show the decoded f32 values before any half store) then gave the curve
directly. For every 8-bit level (all 256 appear opaque in c683 dec-f_grey and c696 dec-f_greyt, dec-s_greyt) Core Image's value is one f32 number,
the same in every pixel, and differs from the correctly rounded f32 sRGB curve by -5 to +5 f32 steps (183 levels differ; 137 is +1). With that table,
colour = f32(curve times f32(alpha)) holds exactly in every pixel of dec-f_greya and dec-f_pal on Xcode 26 and 27, and the model reproduces
`d2-c_greya-128` bit for bit (32 px: 15 values differ, all inside the bound). No formula tried (powf, exp2/log2, exp/log, with and without a fused
multiply-add, v/255 or v times 1/255) gives the table. The other decodes in the identity renders are exact: the 12-bit table (dec-f_rgba, f_palt,
f_rgbt), linear samples (dec-f_gama, dec-\*\_g) and alpha everywhere.

Two curves stay unmeasured: the 8-bit RGB source as actool decodes it (the identity render of an RGB PNG takes the 12-bit table, actool the exact
curve, 10.INIX-672), and the 16-bit curve, whose 65536 levels deviate by up to 11 f32 steps from the correctly rounded value in the renders. For these
`ciscale_669.CURVE_EPS` (2^-18 relative, at least 32 f32 steps) bounds each decoded value: one within that distance of a half boundary may be stored
one half step either side, and its pixels become uncertain.

## 6. Decision

- `ciscale_669`: `y_offset` per chain length; `NEAR_B` and `AMBIG` = 0.4921875 for the flip window; `TIGHT` bounds; `CURVE8_STEPS`, Core Image's
  8-bit curve, for grey, grey-alpha and palette sources; `decode_bound` and `CURVE_EPS` for the RGB and 16-bit curves, passed to `scale_bounded` as
  the source's error bound.
- `icnsmac.SCALE_FORMS` adds 16-bit grey, grey-alpha and RGB and tRNS on 16-bit grey and RGB (deep, up to 256 px), tRNS on 8-bit grey (exact, 512) and RGB
  (table, 1024), and gAMA 1.0 on grey-alpha, palette with tRNS and 16-bit RGBA (linear, 256); gAMA 1.0 RGBA goes to 1024. `icnsmac.decode_mac_png` reads the
  unscaled 16-bit grey, grey-alpha and RGB forms, tRNS on grey and RGB, and gAMA 1.0 on every 8-bit form except grey or RGB with tRNS. `icnsmac.plan` no
  longer limits chains from 1024 px.
- Still refused: an icon with any uncertain pixel; 16-bit sources above 256 px; gAMA 1.0 on opaque sources and on 16-bit RGB; the unscaled entry of a
  16-bit gAMA 1.0 icon; gAMA 1.0 with tRNS on grey or RGB; interlaced and 1, 2 and 4-bit PNGs. The car side (`maccar.py`) still refuses 16-bit icons other
  than RGBA, tRNS in 16-bit PNGs and near-grey 16-bit icons, so a catalogue with such an icon in a present slot is refused as a whole.

## 7. Results

End to end (`icnsmac.compile_catalogues` against actool's icns), Xcode 26 and 27 alike; "before" is origin/main (INIX-683):

| Probe set | Cases | Equal before | Equal now | Refused now | WRONG |
|---|---|---|---|---|---|
| c696 round 7 | 36 | 0 | 5 | 31 | 0 |
| c683 round 6 | 15 | 5 | 7 | 8 | 0 |
| c672 round 5 | 9 | 0 | 0 | 9 | 0 |
| c669 | 18 | 14 | 17 | 1 | 0 |

- Newly equal: c696 f_greyt, f_rgbt, f_palt_g, s_greyt, c_palt; c683 c_grey, c_pal (2 to 6 stages from 1024 px) and o_edge0 (stripes along every
  border, 2 to 6 stages); c669 c_grey, c_alphaw and c_dota (1024 px sources).
- Newly refused: c683 f_rgb, equal before, now has RGB source values within `CURVE_EPS` of a half boundary. c696 f_grey16, f_greya16 and f_grey16t
  (equal before the curve bound) likewise for their 16-bit values. Their outputs did not change; the model can no longer vouch for them.
- compare_569, the full run: 51 equal, 35 refused, 43 skipped (no viraptor/actool on the host), 0 WRONG on both Xcode 26 and 27, as before. m_no128 and
  m_only1024 stay refused for uncertain pixels; m_only1024 now fails on the certainty of its 16 px entry instead of the chain rule.
- Pixel level (every entry the model scales, refused cases included): 165 scaled entries of 54 planned catalogues (c696 round 7, c683 round 6, c669),
  every certain pixel equal to actool's (0 WRONG), 6397 uncertain pixels in all; every ic04 (16 px ARGB) the model writes equals actool's. The icns
  files of both Xcodes are byte-identical, so this holds for both.

## 8. Still refused

- Any scaled icon with an uncertain pixel. The fetch flip rule is unknown (section 3), so noisy icons scaled from large sources (m_no128, m_only1024,
  c672 v_\*, the e_\* and o_edge stripes) keep uncertain pixels; so does an 8-bit write that lands on a rounding tie (f_greya ic07 at 16.5).
- 16-bit scale sources above 256 px (section 5). With a 2^-20 curve bound (a first try) their wrong pixels at 512 px were still not all uncertain (s_grey16 ic13 5,
  s_rgb16 ic13 6), so the cause is not only the curve.
- RGB and 16-bit sources with a value within `CURVE_EPS` of a half boundary that reaches an 8-bit write; measuring those curves (an identity render
  in actool's RGB path, or the full 16-bit table) would lift this.
- gAMA 1.0 on opaque grey, RGB and palette sources and on 16-bit RGB; the unscaled entry of a 16-bit icon with gAMA 1.0.
- Outside the scaler, as before: 16-bit icons in the car other than RGBA, near-grey 16-bit icons, other gAMA forms.
