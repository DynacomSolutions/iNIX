# 4.INIX-542: a CPU port of RenderBox's rim passes

Date 2026-10-30. Verdict: **partly done.** The lit rim of the light picture is now computed (not looked up) for Xcode 26, from the display list that IconRendering hands RenderBox, and it replaces the 7 MB level table there: 99 percent or more of the rim pixels within one level, 87 to 99 percent exact, and the colour residue of 4.INIX-527 falls out (rim at the measured fills within one level in 99 to 100 percent instead of 92). The layer passes (SDF, glass highlight, glow, shadow blur, translucency), Xcode 27's rim, the dither and the hardware filter weights are not ported; gaps first.

## 1. Gaps first

1. **Layer passes are not ported.** `two-layers` (a coloured 512 px disc over a white square): light 70 percent exact, mean error 6.3, largest 111 (unchanged by this row; `eval_render_542.py DIR`). The display list of `sq-base` is recorded (section 2) and the shaders are decoded (4.INIX-509 section 3), but the host values (SDF generation, translucency ramp, shadow offsets) are in the Swift code of IconRendering, and the car of Xcode 26 differs from ictool's picture in tone, so ictool's list is only a proxy for the car's.
2. **Xcode 27 has no model.** ictool 27 prints a different, four stroke rim (section 4), which fits ictool's own PNG to rms 1.1, but the car of Xcode 27 does not follow it (left edge of a black fill: car 136, ictool darker than the fill), and the car's own list could not be captured: `RB_PRINT_TREE` set for actool (launchctl setenv, SIMCTL_CHILD_*) printed nothing because the render runs in an XPC agent inside the simulator or AssetRuntime. Xcode 27 keeps the tables. Result of `probe_542.py variants` (run 40929221362, ictool 27 with `--design-generation 26|27`): the Xcode 27 car's light picture of `fillonly-blue` is close to ictool's `--design-generation 26` Default (mean abs difference 2.0 levels over the opaque pixels) and far from generation 27 (18.2). So actool 27 renders the generation 26 look, as 4.INIX-509 found for dark. The generation 26 list printed by ictool 27 is in `docs/research/artifacts/inix-542/ictool27-tree-gen26-fillonly.txt`; porting it to rbcpu (parameters may differ from Xcode 26's, the car 27 table differs from the 26 one by the dither) is the next step.
3. **Dither is not modelled.** Structure measured, values not reproduced (section 5). It is why exact is 87 to 99 percent and not 100.
4. **Hardware linear filtering and float16**: the rim passes have none (no texture is sampled, the result is at the 8 bit rounding limit in float32), so the fixed point weights only matter for the blur and distance passes of the layers (gap 1). The probe `probe_542.py filter` (Swift, Metal) measures the weight of a bilinear sample on the runner's GPU; result in section 6.
5. **Pure white fills** (all channels 254 or 255) darken at the rim (255 gives 235 in the car); the model does not know why, so those rows keep the table (`iconcar.render`).
6. The corner of the stroke's outer edge (the first 11 px outside the squircle in the four canvas corners) is off by up to 11 levels (1450 pixels of a 1024 px picture; anti-aliasing of the outer edge).

## 2. What was recorded (`RB_PRINT_TREE=1 ictool`)

RenderBox ships its shaders precompiled (`rb.metallib`, 109 functions) next to IconRendering's `default.metallib` (14); there is no Metal source text to extract. The display list is printed by RenderBox itself: `docs/research/artifacts/inix-542/ictool-tree-xcode26.txt` (fillonly-blue and sq-base), `ictool-tree-xcode27-fillonly.txt`, with ictool's PNGs (`ictool26-fillonly-blue.png`, `ictool27-fillonly-blue.png`). Xcode 26, layerless: clip `continuous` corner radius 266.24; axial gradient in display-p3; a `plus_lighter` white stroke (width 44, inner distance 22, alpha 0.08); two conic gradient strokes (colour 1.09961, alpha 0.6 from -2.35619 rad and 0.4 from 0.785398 rad, 33 and 29 stops). For a layer: SDF by a distance filter (204.8), the shadow as a blur (radius 10.5 at scale 0.46875) with an alpha-multiply matrix, shader draws `simplifiedShapeAwareGradientMask`, `glow`, two `glassHighlight`, and a `plus_darker` black draw of the device noise texture at alpha 0.05. Pass kinds and texture formats (RGBA16Float, RGB10A2Unorm, RGB10A8_2P_XR10) are in the `RB_PRINT_TASKS` output of the run.

## 3. The model (`scripts/assets/rbcpu.py`, numpy)

- **Geometry.** Apple's continuous corner (three Beziers, extent 1.528665 r). Against ictool's silhouette (r = 266.24) within 1 px. **The car does not use 266.24: its rim follows r = 230.4 (0.225 x 1024)**, found by fitting the contour of the 256 level table; the stroke is not clipped to the shape in the car, so the band covers the 22 px outside the squircle too.
- **Rim.** `cov = clip(1 - d/22, 0, 1)` inside (d = inner distance of the pixel centre), 1 outside, anti-aliased at the outer edge; `v = c + 0.0800171 cov` (plus_lighter), then for the two strokes `v = v (1 - a) + 1.09961 a` with `a = alpha x conic(angle) x cov`; all in the gamma encoded values, clamped and rounded to 8 bits.
- **Interior.** The fill is not the input: it goes through an 8 bit display-P3 buffer (sRGB to P3, quantised to 8 bits, back): 90.8 percent of 1500 measured channels (81.2 for the identity). This is the cross channel residue of 4.INIX-527 (blue of 255 green gives red 3).
- `iconcar.render` uses the model for the light picture of Xcode 26 (numpy present); the dark and tinted pictures and all of Xcode 27 stay on the tables.

## 4. Xcode 27's list

Four `draw-layer` strokes: plus_lighter widths 20 (inner 10, clip alpha 0.75) and 80 (inner 40) twice, and a plus_darker one of width 20; conic gradients of 257 stops in display-p3 (`smooth`), each followed by a `gradient-effect` that maps the alpha through a 65 stop curve (identity for the 20 px strokes, an ease-in for the 80 px strokes: 0, .012, .028, .05, .08, .127, .207, .378, 1 at eighths), and a final `color-clamp` in linear display-p3. Fitted to ictool's PNG with linear ramps (1 - d/L, L about 11.3 and 42): rms 1.1 against a dither floor of 0.5. Not used (gap 2).

## 5. The dither

In ictool 26's PNG the flat interior is exactly periodic with period 32 px in x and y (folding 16 x 16 tiles leaves residual 0), a different tile per channel (tile mean 29.93, 89.95, 159.87; std 1.5, 0.9, 0.9; R and G correlation -0.27). With the model as the base, a per-cell additive offset reproduces the picture: 96 to 99 percent exact on held-out edges (fit on top and bottom, test on left and right). The car's 256 level table shows a tile of std 0.08 only, so the car's pipeline at Xcode 26 barely dithers where the 8 bit P3 buffer already quantises; the `plus_darker` noise draw (alpha 0.05, a 1024 px texture) is in the layer lists only. Xcode 27 adds noise of one level everywhere (684 thousand of 1 million pixels differ for some fill). Not shipped: the tile is fill dependent in the encoded space.

## 6. Gate (`scripts/assets/eval_render_542.py`, test class `RimModel`)

Xcode 26, before = the tables of 4.INIX-509/527, after = the model:

- 256 level table, 102 697 rim pixels, eight grey fills (c = 0 to 250): exact 87 to 99 percent, within one 99.5 to 100 percent, rms 0.27 to 0.47, largest 12 (before: exact by construction, 7.3 MB).
- 500 measured fills x six pixels, rim points: exact 62 to 73 percent (before 65 to 73), **within one 99.2 / 99.9 / 99.5 / 100 percent (before 92 / 92 / 99.5 / 92), rms 0.5 to 0.6 (before 5.5 to 6.4, largest 24 now 2)**; interior points exact 90.8 percent (before 81.2).
- Cars of the probes (run 40926433989), light picture, before then after: `fillonly-blue` 4.4 then 94.4 percent exact (largest 2 then 11); `base` and `blur` 94 percent exact, `glass-off` 93.8, `shadow-none` 94.4, `transl-off` 93.8 (the 4.4 percent before is the interior being one level off); `two-layers` 70.1 (gap 1). Dark and tinted unchanged.
- ictool 26's own PNG of fillonly-blue: rim rms 1.29 against 1.14 for the dither alone.
- Xcode 27: tables, `ColourPipeline` 57.5 percent as in 4.INIX-527.
- `selftest_icon503.py`: 15 tests OK (12 plus `RimModel`).

## 7. Hardware linear filter (run 40929455724, Xcode 26 runner, device "Apple Paravirtual device")

`probe_542.py filter` samples a 2 x 1 texture (0, 1) at 8192 positions between the texel centres. Result, identical for r8Unorm, rgba8Unorm, rgba16Float and at another texel position (4 x 1 texture): **257 distinct weights, `w = round(frac x 256) / 256`**, the step from k-1 to k at frac = (k - 0.5)/256 (steps at sample 16, 48, 80, ...). So the weight has 8 fractional bits and rounds to nearest; for rgba16Float the result is exactly k/256. A CPU port of a blur or distance pass must therefore use `w = round(256 f)/256` for every bilinear tap. Nearest sampling is exact. The 2D grid result (`GRID2D`) is in the run log. This runner's GPU is a paravirtual device (the VM's), the Xcode 27 run (40929461614) was still queued at the time of writing; whether a real Apple GPU gives the same 8 bit weights is not shown by this run (gap).

Pending at the time of writing: the Xcode 27 filter run, the ictool variants run (40929221362) and the Xcode 27 pictures run (40926439224).
