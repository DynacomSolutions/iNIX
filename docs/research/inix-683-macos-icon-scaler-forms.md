# 10.INIX-683: macOS icon scaler, the remaining source forms

Follows [inix-672-macos-icon-scaler-remainder.md](inix-672-macos-icon-scaler-remainder.md) section 6. Black-box only: every fact below comes from feeding
inputs to actool and to the public Core Image filter CILanczosScaleTransform (`ci_scale_669.swift`) on the macOS VM and comparing the outputs.
No Apple binary was disassembled, decompiled, string-dumped or patched.

Round-6 probes: `scripts/assets/make_oracle_683.py`, run by `scripts/assets/vm_683.sh` through `xctest-oracle.yml`. Xcode 26.0 (run 41925248077)
and Xcode 27.0 (run 41925254310) wrote byte-identical icns files for all 15 catalogues. In the first Xcode 26 run the log lost lines inside the one large
`ci.tgz`. `vm_683.sh` now prints each Core Image output as its own gzipped file. The rerun (Xcode 26 run 42011115555, Xcode 27 run 42011120495) delivered
all 57 Core Image outputs intact; they are byte-identical between the two Xcodes, and the icns are identical to round 6. So every measurement below holds on both.

## 1. The probes

- **f_\<form\>**: a 10-slot mac icon set with 16@1x, 16@2x and 128@1x missing. ic04 is scaled from 32 px, ic11 from 64 px and ic07 from 256 px,
  one 2x stage each. The sources are smooth ramps with a smooth alpha. The forms are grey, grey-alpha, palette, palette with tRNS,
  16-bit RGBA, 8-bit RGBA with only gAMA 1.0, RGBA and RGB.
- **c_\<form\>**: only 512@2x, a smooth 1024 px grey, palette, RGBA or RGB source. That gives chains of 2 to 6 stages.
- **o_edge0..2**: only 512@2x, a 1024 px source with sharp stripes in a band along every border, to measure actool's fetch offset.
- **Core Image jobs**: identity renders of every source PNG (`dec-*`, float); 2D renders of the 1024 px sources (`d2-*`); and a fetch-rounding sweep
  (`sweep-rows`, `sweep-cols`): 1.4 M isolated bilinear fetches. Each pairs a large half value B with a small S of the opposite sign (and some of the same
  sign), running S over every half mantissa at 13 exponents below B, in both orders and on both axes.

## 2. Decode of each source form

These are measured from the Core Image identity renders and confirmed against actool's scaled entries. In each case the matching decode gives 0 differing pixels.

| Source | Decode before the scale | actool check |
|---|---|---|
| RGBA 8-bit (type 6) | 12-bit table (unchanged from INIX-669) | f_rgba: equal |
| RGB 8-bit (type 2), no tRNS | exact sRGB curve, f32 (unchanged from INIX-672) | f_rgb: equal |
| grey 8-bit (type 0), no tRNS | exact, as RGB | f_grey: equal |
| grey-alpha 8-bit (type 4) | exact, as RGB, alpha v/255 | f_greya: ic11, ic04 and ic07 0 differing; refused end to end for 1 uncertain pixel |
| palette 8-bit (type 3), no tRNS | exact, as RGB | f_pal: equal |
| palette 8-bit with tRNS | 12-bit table, as RGBA | f_palt: equal |
| RGBA 16-bit | exact sRGB curve on v/65535 and alpha a/65535, with no 8-bit step and no table | f_deep: ic11 and ic07 0 differing |
| RGBA 8-bit with only gAMA 1.0 | linear: v/255 with no curve and no table, alpha v/255 | f_gama: ic11 and ic07 0 differing |

The 16-bit and gAMA 1.0 decodes were tested against these alternatives, and each gave hundreds of differing pixels or more: the 12-bit table, a /65535 table,
a 4095-step alpha, the earlier `(v+128)//257` 8-bit reduction, and `GAMA_LINEAR` (the unscaled gAMA path).

The palette result reads as follows. Without tRNS the palette expands to RGB and follows the RGB path; with tRNS it expands to RGBA and follows the RGBA path.
Grey without alpha behaves like RGB. Grey with alpha uses the exact curve, not the table, unlike RGBA.

## 3. Fetch-flip rule

The sweep confirms the guard and does not give a rule:

- 4810 of the 1.4 M fetches flip (2218 in the rows pass, 2592 in the cols pass). Every flip is one half step, and every one is explained by taking the other
  half value.
- Every flip is between inputs of opposite sign, rounds up (|v| grows), and has a half-step fraction of at least 0.4922. Same-sign pairs never flip.
  `AMBIG` (0.485) and `OPPOSITE` stay as they are.
- Every flip lies within 2^(E(big) - 17) of the tie, where E(big) is the exponent of the larger product. Non-flips lie in that window too, with no
  separating threshold.
- Fitted candidates: rounding the f32 sum, or each product, to P bits below E(big) (P from 10 to 25), by nearest, toward zero or away. The best
  (P = 17, nearest, on the sum) still mispredicts 884 of the 23 344 fetches in the window.

The rule therefore stays unknown, and every pixel whose fetch falls in the window stays uncertain and is refused.

## 4. Chains from 1024 px and the border offset

- Smooth 1024 px sources are certain and byte-equal on every entry checked, at 2 to 6 stages: c_grey ic13, ic07 and ic04; c_pal ic07 and ic04;
  c_rgb ic13 and ic04; c_rgba ic11, ic04 and ic07.
- The two channels outside the bound in round 5 (`v_only1024_2` ic07, 1024 to 128) are both in row 3, beside the top border.
  This points to actool's y offset (14 to 16, against 4 to 6 in the 1-D Core Image probes) rather than to chain length.
- The o_edge entries and the `d2-*` float renders were recorded but not analysed in this row, so the offset is not pinned. `icnsmac.plan` still refuses a
  1024 px source more than 2 steps above the slot.

## 5. Decision

- `icnsmac.SCALE_FORMS` lists the scale sources that were compared, keyed by (colour type, tRNS, bit depth, gAMA 1.0 alone), each with its decode and
  the largest source size compared:
  - 8-bit RGBA, RGB, grey, grey-alpha, and palette with or without tRNS: up to 1024 px;
  - 16-bit RGBA and gAMA 1.0 RGBA: up to 256 px, the largest probed.

  Every other form is refused.
- `icnsmac._source` decodes the source per form. `ciscale_669.decode_exact` holds the 16-bit and gAMA 1.0 decodes. The certainty guard is unchanged.
- End to end (`icnsmac.compile_catalogues`), round 6 on Xcode 26 and 27:
  - Equal (5): f_grey, f_pal, f_palt, f_rgba, f_rgb.
  - Refused (10): f_greya, f_deep and f_gama for uncertain pixels; c_\* and o_edge\* by the 2-step rule from 1024.
  - WRONG: 0.
- compare_569, the full run: 51 equal, 35 refused, 43 skipped (no viraptor/actool on the host), 0 WRONG on both Xcode 26 and 27. m_no128 and m_only1024 stay refused. The artefacts `docs/research/artifacts/inix-569-compare-xcode2{6,7}.json` are not regenerated here; only m_only1024's refusal text differs from them.

## 6. Still refused

- Any scaled icon with an uncertain pixel. The fetch-flip rule is unknown, so noisy scaled icons such as m_no128 and m_only1024 are refused.
- 1024 px sources more than 2 steps above the slot. actool's border offset is not pinned.
- 16-bit grey, grey-alpha and RGB scale sources; tRNS on grey or RGB; gAMA 1.0 on anything other than 8-bit RGBA; and 16-bit or gAMA 1.0 scale sources
  above 256 px.
- Everything refused before INIX-683 outside the scaler: 16-bit icons in the 1024 px slot, near-grey 16-bit icons, other gAMA forms.
