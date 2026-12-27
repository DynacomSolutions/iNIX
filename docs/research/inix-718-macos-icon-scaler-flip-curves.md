# 10.INIX-718: macOS icon scaler, the fetch truncation rule and Core Image's RGB and 16-bit curves

Follows [inix-696-macos-icon-scaler-chains-forms.md](inix-696-macos-icon-scaler-chains-forms.md) section 8. Black-box only: every fact below comes
from feeding inputs to actool and to the public Core Image filter CILanczosScaleTransform (`ci_scale_669.swift`) on the macOS VM and comparing the
outputs, or from re-analysing the outputs of earlier rounds. No Apple binary was disassembled, decompiled, string-dumped, symbolicated or patched.

Round-8 probes: `scripts/assets/make_oracle_718.py`, run by `scripts/assets/vm_718.sh` through `xctest-oracle.yml` on branch `inix-718`.
Xcode 26: run 42192089187. Xcode 27: run 42192093724. The two Xcodes wrote byte-identical icns files and byte-identical Core Image renders.

## 1. Fetches between a negative and a positive input: a truncated sum

INIX-696 left the rule for fetches that round up just below a half-precision tie unknown, and marked every such fetch in a window as possibly
flipped. The c683 sweep (1.43 M fetches, Xcode 27) and the c672 pairs probe (295 k fetches) were re-analysed.

- The outcome depends only on the smaller product of the fetch `a (1 - f) + b f` and the exponent of the larger product. Grouped by those two
  values, 1101 groups held both flipped and unflipped fetches, and none contradicted a single threshold.
- The rule: keep the larger product exact. Truncate the smaller product towards zero to a multiple of `2^(E_I + E_W - 17)`, where E_I and E_W
  are the exponents of the larger product's input and weight. That is, the exponent before the product is normalised; the normalised product
  exponent leaves 892 of 8324 window fetches wrong. Add the two products, then round to half precision with ties away from zero.
- Checked on every fetch between a negative and a positive input: 1 277 952 in the sweep and 250 404 in the pairs probe. Every fetch whose
  truncated sum is off a tie rounds exactly as that sum does. Every flip seen (4810 and 781) is a fetch whose truncated sum lies exactly on the
  tie with non-zero bits dropped. An exact tie (no bits dropped) never flips: 11 312 such fetches, as ties away predicts.
- Round 9 (section 7) closed the last point: those fetches always round away from zero. The text above first read them as going either way, and counted 5184
  fetches as uncertain. That count was wrong, because the horizontal pass hides some of them (section 7).

`ciscale_669.trunc_fetch` holds the rule (`TRUNC`). A fetch with uncertain inputs keeps the INIX-696 window bound.

## 2. RGB sources take Core Image's 8-bit curve

INIX-696 bounded the decode of an 8-bit RGB source by `CURVE_EPS`, because actool's RGB path was not seen in an identity render. With Core Image's
own measured 8-bit curve (`CURVE8_STEPS`, read from grey identity renders in INIX-696) and no bound, these are byte-equal on Xcode 26 and 27:
c569 m_only1024 (an RGB 1024 px source, 2 to 6 stages; refused since INIX-669), c683 f_rgb and c_rgb, and c672 v_only1024_rgb. `icnsmac.SCALE_FORMS`
now decodes RGB as "exact".

## 3. Core Image's 16-bit curve

The round-8 identity renders (float) of 512 px and 1024 px 16-bit grey sources contain all 65 536 levels. Each level has one f32 value in every
pixel. The two renders, and Xcode 26 and 27, agree. The values are -11 to +7 f32 steps from the correctly rounded sRGB curve. The RGB, RGBA and
grey-alpha renders (512 px) fit the same table, with colour equal to f32(curve times f32(alpha)). `ciscale_669.curve16` reads the table from
`curve16_718.bin` (zlib-compressed int8 steps). The 16-bit decode is now exact, so `CURVE_EPS` no longer applies, and 16-bit scale sources go up to
1024 px.

The INIX-696 wrong pixels in 16-bit sources above 256 px were the curve: with the table, s_\*16 and c_\*16 have no wrong pixel. Their few uncertain
pixels (2 in s_grey16, 9 in c_grey16) are 8-bit writes within `TIE` of a rounding tie, with an error bound of zero.

## 4. All ten slots in 16-bit forms

Round 8's u_rgba16, u_grey16, u_greya16 and u_rgb16 (every mac slot 16-bit, the 1024 px slot included) give icns files byte-equal to actool's on
Xcode 26 and 27. Only the icns was compared, not a car.

## 5. Results

End to end (`icnsmac.compile_catalogues` against actool's icns, Xcode 26 and 27 alike); "before" is origin/main (INIX-696):

| Probe set | Cases | Equal before | Equal now | Refused now | WRONG |
|---|---|---|---|---|---|
| c718 round 8 | 4 | - | 4 | 0 | 0 |
| c696 round 7 | 36 | 5 | 10 | 26 | 0 |
| c683 round 6 | 15 | 7 | 9 | 6 | 0 |
| c672 round 5 | 9 | 0 | 1 | 8 | 0 |
| c669 | 18 | 17 | 17 | 1 | 0 |

- Newly equal: c696 f_grey16, f_greya16, f_grey16t, s_rgbt, c_rgbt; c683 f_rgb, c_rgb; c672 v_only1024_rgb; c569 m_only1024; c718 u_\*.
- compare_569, the full run: 52 equal, 34 refused, 43 skipped (no viraptor/actool on the host), 0 WRONG on both Xcode 26 and 27. It was 51, 35,
  43, 0. In the recorded artifacts (`inix-569-compare-xcode{26,27}.json`, made on a host with viraptor/actool) only m_only1024 changes, refused
  to equal, so they read 95 equal, 34 refused and 0 WRONG. Of the 34 refusals, only m_no128 is the icon scaler. The rest are tvOS, watchOS symbols, the marketing image set and two launch sets.

## 6. Still refused

- m_no128 (2 uncertain pixels at 128 px after round 9) and other noisy icons scaled from large sources (c672 v_\*, c683 o_edge1 and o_edge2, c696 e_\*):
  since round 9 no fetch is uncertain. What is left are 8-bit writes near a tie (next point).
- 8-bit writes within `TIE` (2.5e-5) of a rounding tie: Core Image's f32 sRGB encode is not known exactly, and actool was seen to disagree with
  the exact encode at 1.29e-5 (c672 v_no128). This is what still refuses c696 f_rgb16, f_rgb16t, s_\*16 and c_\*16.
- gAMA 1.0 on opaque grey, RGB and palette sources and on 16-bit RGB: no decode tried fits actool (INIX-696), and the identity renders show a
  linear decode actool does not use. The unscaled entry of a 16-bit gAMA 1.0 icon. gAMA 1.0 with tRNS on grey or RGB. Other gAMA forms.
- Outside the scaler, as before: the car side (`maccar.py`) refuses 16-bit icons other than RGBA, tRNS in 16-bit PNGs and near-grey 16-bit icons.

## 7. Round 9: a fetch on a tie with bits dropped rounds away

No new capture. The float renders of the c683 sweep (Xcode 26 run 42011115555, Xcode 27 run 42011120495) and of the c672 pairs probe (Xcode 27 run 41900093432)
are in the printed logs of those runs (GitHub keeps them 90 days, to about 3 Feb 2027). `make_fixture_718.py` reads them. The renders are not committed, so only the fixture is reproducible
from the repository: a new run of the inputs needs those logs or a new capture.

- The renders hold the value after the half store. One fetch is the unknown. For each fetch, the half values around the exact one were tried
  against the render, through the model of the pass that follows (the horizontal render goes through the half store with round-to-zero and a vertical identity
  pass; the vertical render is the last pass, so the fetch times its weight is the output). Every output matched one of the three half values; no output matched none of them.
- In the vertical pass, all 2592 fetches whose truncated sum lies on a half tie with bits dropped rounded away from zero. None rounded the other way.
- In the horizontal pass, 2218 of these 2592 rounded away. The other 374 are not "not flipped": the half store (round to zero) gives the same render for
  both neighbours. The INIX-718 first count (4810 of 5184) took those 374 as fetches that went the other way. No render shows one.
- The rule of section 1 with ties away from zero, which is what `h_ra` does, therefore gives every fetch: 712 704 of 712 704 in each pass of the sweep and 147 456
  of 147 456 in each pass of the pairs probe. Xcode 26 and 27 sweep renders are byte-equal.
- `ciscale_669._halve` no longer bounds a fetch of exact inputs whose result is 2^-14 or more. The measured tie fetches have results from 2^-11.4 up, larger inputs from 2^-9 to 2^3,
  and both signs for the larger input. Below 2^-14 (half subnormals) no tie was measured, so one half step stays possible there (review of round 9). `selftest_scaler_718.py` checks 4505 recorded fetches (`fetches_718.bin`: 3019 on a tie
  with bits dropped, 1486 of the INIX-696 window that never flip). It failed before the change (3019 uncertain) and passes now.

Effect end to end (`icnsmac.compile_catalogues` against actool's icns, Xcode 27 logs): the fetch bound no longer refuses any pixel of m_no128, f_greya, f_deep and f_gama. m_no128 has 2 uncertain
pixels left (3 before), both 8-bit writes within `TIE` of a rounding tie. Checked end to end against the icns of the Xcode 27 logs: c718 4 of 4 equal, c683 9 equal and 6 refused (as before), c696 the first 26 of 36 cases 8 equal and 18 refused (the run stopped there: the pod has 4 GiB), c672 not run. No case is WRONG. In f_greya, f_deep and f_gama
(1, 5 and 4 uncertain pixels) every uncertain pixel is a write near a tie, and the model equals actool at each of them.

Still refused, and what it needs:

- 8-bit writes near a tie: Core Image's f32 sRGB encode. The d2 renders hold only 16 samples within 1e-4 of a tie (no mismatch), too few to fit it. It needs a
  new capture: identity renders (rgba8) of f32 values around the tie of each of the 255 levels, one run on Xcode 26 and one on 27.
- gAMA 1.0 on opaque grey, RGB and palette: a table of 256 values fitted on the grey ramp of c696 f_grey_g (11 levels one step from GAMA_LINEAR) takes one row of each of
  ic11, ic04 and ic07 from 36 to 3 wrong values of 528. It raises the wrong pixels of ic11 on f_rgb_g (110 to 151) and does not fix f_pal_g (ic04 16 to 32). No table shared by the forms fits.
- gAMA 1.0 with 16-bit RGB, the unscaled 16-bit gAMA entry, tRNS with gAMA 1.0 on grey or RGB, and the car side (`maccar.py`): no new evidence.


## 8. Unscaled 16-bit linear RGB and RGBA

The round-7 actool logs from Xcode 26 (42090776035) and Xcode 27 (42090781998)
contain identical `f_rgb16_g` and `f_rgba16_g` files. The input for the
unscaled `ic13` entry (`src_png(form, 5, 256)` in `make_oracle_696.py`)
covers 65,535 sample values in RGB. The only missing sample, 50,650, lies
between two samples with the same byte value. Each measured sample maps to
one value across all colour channels. The map increases from 0 to 255.

The 255 measured thresholds also reproduce the RGBA entry. The alpha byte
uses `(v + 128) // 257`. The unscaled path then applies the existing 8-bit
premultiply and unpremultiply. The self-test checks both entry hashes and
the thresholds at 3,207, 17,053 and 43,837 where the standard sRGB formula
gives a different byte.

The scaled write now checks the output byte range after clipping and
integer unpremultiplication. A tie can still produce one byte when the
Lanczos result exceeds the maximum byte. The scaler still refuses an
interval that can change any final byte.

The paired float and RGBA8 renders in Xcode 26 run 41858027062 contain
432,896 pixels. Exact alpha rounding matches all of them, including 23
values within `TIE` of a half byte. Rounding the alpha product to f32
first disagrees on three. The tested sRGB encode formulas each disagree
with the capture on at least three colour samples. The capture has no
exact alpha tie.

The scaled entries of the opaque `f_rgb16_g` capture are fully transparent.
A wider capture is needed to establish when this occurs. Scaled opaque
8-bit grey, RGB and palette with gAMA 1.0, gAMA 1.0 with tRNS on grey or
RGB, and ties that change the final byte remain open.

## 9. Offline checks for row 10.395, pass 2

The fetch bound now covers both binary16 neighbours of a midpoint below
`2^-14`, including the midpoint that rounds to the smallest normal.
The test uses the exact tap fraction `206/256` for both signs.
It checks the zero-to-subnormal and subnormal-to-normal boundaries, one
subnormal value off a tie, and one normal midpoint for each sign.
The original 4,505 recorded fetches still match, with a zero bound.
Section 11 adds 50 measured subnormal midpoint choices and checks their bounds.

Tests check that the scaler refuses an unscaled 16-bit greyscale or
greyscale-alpha entry with gAMA 1.0, or grey or RGB with gAMA 1.0 and tRNS.
They also check that the scaler refuses scaling these grey and RGB
sources with tRNS, and opaque 8-bit grey, RGB and palette or 16-bit
RGB sources with gAMA 1.0.
These PNG forms need actool captures that establish an output rule.
Writes whose rounding interval can change a final byte still require
the Core Image capture described in section 7.

## 10. Linear PNG checks against the round-7 captures

The Xcode 26 and 27 logs contain identical entries for `f_grey_g`,
`f_rgb_g`, `f_pal_g` and `f_rgb16_g`. The Linux self-test now checks
the unscaled `ic13` hashes for the first three forms as well as the
previous 16-bit checks.

The table counts pixels that differ from the captured `ic11` entry
when the model scales each 64 px source to 32 px. Both columns use the
same scaler and writer. The second column applies the measured
unscaled byte conversion before the Core Image 8-bit decode.

| Source | Linear samples | Converted 8-bit samples |
|---|---:|---:|
| Grey | 224 | 32 |
| RGB | 451 | 110 |
| Palette | 288 | 224 |
| 16-bit RGB | 1024 | 1024 |

All three scaled entries of `f_rgb16_g` contain only transparent
black pixels. The logs contain one 16-bit linear RGB catalogue.
The round-7 input list has no 16-bit linear grey or grey-alpha and
no linear grey or RGB with tRNS. These cases still require captures.
The model continues to refuse the unverified forms.

The mac icon reader and scaler now check chunk boundaries, CRCs and
transparency keys before they select a conversion. The Linux self-test
checks malformed chunks for each open form and checks that 16-bit
transparency keys use the original samples before quantisation.

## 11. Recorded rounding checks and remaining linear PNG inputs

The round-5 pair renders give 50 distinct subnormal midpoints with mixed-sign
normal operands and no product bits dropped. All six tap fractions occur.
The vertical render resolves every midpoint towards the neighbour farther
from zero. The horizontal half store gives distinct outputs for the two
midpoint neighbours in 17 cases. In all 17 cases the recorded output matches
the neighbour farther from zero. Both neighbours give the same output in
the other 33 cases.

The original fetch recovery also tries a third half value, one step farther
from zero than the away neighbour. Five horizontal renders exclude both
alternatives. The other 45 also match at least one alternative.

| Horizontal sample excludes the towards neighbour | Excludes the third value | Samples |
|---|---|---:|
| Yes | Yes | 5 |
| Yes | No | 12 |
| No | Yes | 7 |
| No | No | 26 |

The Xcode 27 job log for run 41900093432 contains `ci.tgz` as base64
between the `BEGIN-FILE` and `END-FILE` markers.
Its SHA-256 is `d6ef437ccff2f1df834918ff03165d75a60dc0c7a4e0123e821ebf1efaafe082`.
The fixture `scripts/assets/pair_midpoints_718.tsv` stores the zero-based
f32 sample indices and the recorded bits from both software renders.
To regenerate it, extract `ci/pairs-rows.rgbaf` and `ci/pairs-cols.rgbaf`
from that archive and run the command below from the repository root.

```sh
python3 -I scripts/assets/make_fixture_718.py --pair-midpoints \
  ci/pairs-rows.rgbaf ci/pairs-cols.rgbaf scripts/assets/pair_midpoints_718.tsv
```

`selftest_scaler_718.py` regenerates the probe inputs from seed 6721,
checks that the vertical samples resolve to the same values as
`fetches_718.bin`, and recomputes the horizontal counts from the f32 samples.
The bounds still cover both neighbours for subnormal midpoints, including
cases with subnormal operands and cases at the zero and normal boundaries.
[Xcode 26 pairs](https://github.com/DynacomSolutions/iNIX/actions/runs/41900084071)
[Xcode 27 pairs job](https://github.com/DynacomSolutions/iNIX/actions/runs/41900093432/job/126819890203)

Five pixels in the paired RGBAf and RGBA8 renders differ from nominal sRGB
rounding and change the straight colour byte. The self-test checks that the
write guard refuses a disagreeing byte even when the scaler bounds have
zero width. An actool capture also shows a change from green 156 to 154
in `v_no128_0` `ic13` at (247, 98). The nominal premultiplied green is
106.5000129085, and the model marks the pixel uncertain.
In `v_no128_2` `ic13` at (28, 235), actool writes alpha 50 and the
model writes 51. The alpha bound marks this pixel uncertain too.
[Core Image](https://github.com/DynacomSolutions/iNIX/actions/runs/41858027062)
[actool](https://github.com/DynacomSolutions/iNIX/actions/runs/41900084071)

An alternate hypothesis applies the measured 16-bit conversion thresholds
to 8-bit input samples expanded by 257 before the Core Image 8-bit decode.
Against the round-7 `ic11` captures this gives 32 differing pixels for grey,
33 for RGB and 192 for palette. The 128 px `ic07` entries from separate
source images still differ at 1,024, 1,636 and 1,280 pixels, respectively.
These results leave the scaled opaque forms unresolved.
[Xcode 26 linear PNGs](https://github.com/DynacomSolutions/iNIX/actions/runs/42090776035)
[Xcode 27 linear PNGs](https://github.com/DynacomSolutions/iNIX/actions/runs/42090781998)

The remaining inputs are matched actool and Core Image captures for linear
grey and RGB with tRNS at both depths, unscaled linear 16-bit grey and
grey-alpha, and more scaled opaque linear grey, RGB and palette sources.
The RGB samples must include additional 16-bit sources to check when
actool writes transparent black. Byte-changing ties need f32 identity
renders on both sides of each 8-bit boundary, at opaque and partial alpha.

## 12. macOS 26.7.3 / Xcode 26.6 arm64 oracle check (mo-nqszv5)

A fresh capture of `make_oracle_718.py` on macOS 26.7.3 (25G342) / Xcode 26.6
(Build 17F113, arm64) checked all five Core Image float identity renders and all
four `u_*` actool cases (`AppIcon.icns`, `Assets.car`, and `partial.plist`).

- **Core Image 16-bit sRGB decode**: `dec-s_grey16-256-2` (512 px) and
  `dec-c_grey16-512-2` (1024 px) cover all 65,536 levels and agree on every
  level. In the linear region (`sample <= 2650`) and at `65535`, the f32 values
  match the earlier Xcode 26.0/27.0 table identically. Above `2650`, the arm64
  macOS 26.7.3 curve lies `-14` to `+5` f32 steps from the correctly rounded
  sRGB value (`-13` to `+8` steps from the earlier table, max relative delta
  `8.92e-7 < 2^-20`). Updating `curve16_718.bin` to this table reproduces all
  five uncompressed `dec-*.rgbaf` SHA-256 digests (`s_rgba16`, `s_grey16`,
  `s_greya16`, `s_rgb16`, `c_grey16`) with `f32(curve16[sample] * f32(alpha / 65535))`
  and zero differing pixels. `icnsmac._source()` passes `eps=ciscale_669.CURVE_EPS`
  (`2^-18`) to `decode_exact()` so strict mode refuses any pixel whose scaled
  rounding depends on this cross-macOS-version f32 curve drift.
- **`AppIcon.icns` (all 4 cases)**: `icnsmac.compile_catalogues` matches the
  macOS 26.7.3 `AppIcon.icns` output byte-for-byte for `u_rgba16` (132,925 B),
  `u_grey16` (12,819 B), `u_greya16` (87,479 B), and `u_rgb16` (18,250 B).
- **`Assets.car` (`unicar`)**: `u_rgba16` (13/13 renditions, 3,065,160 B),
  `u_grey16` (25/25 renditions, 1,906,952 B), and `u_rgb16` (13/13 renditions,
  2,510,568 B) match every rendition byte-for-byte, differing from the raw car
  only in the 29-byte CoreUI/Xcode 26.0 vs 26.6 version stamp. For `u_greya16`
  (6,613,848 B), 19/25 renditions match byte-for-byte (all 10 `GA8` renditions,
  both `GA8` packed sheets, the 1x `GA16` sheet, and the multisize `AppIcon`
  entry); the 6 translucent `GA16` renditions differ by 1 binary16 step at 174
  of 1,703,936 standalone pixels (0 alpha diffs) near half-float premultiply
  ties (max distance `6.86e-4`). `unicar.unsure` widens its tie guard from
  `2^-11` to `2^-10` (`9.77e-4`) for `GA16` (`ch == 2`) while keeping `2^-11`
  for `RGBA16` (`ch == 4`).
