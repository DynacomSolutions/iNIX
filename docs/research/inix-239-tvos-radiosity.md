# 7.INIX-239: tvOS ZZZZRadiosityImage (blurred) renditions

Row 7.INIX-239. Date 2026-10-22. x86-64 Linux plus the `mac-vm-apple` runner (macOS 26.0, Xcode 26.0 (17A324), `actool` 24127, CoreUI 969, platform `appletvos`).

## 1. Result

**Update 2026-10-23: 4.INIX-400 found the real algorithm (an 8-bit Gaussian vImage blur and a weighted cell encoder, `docs/research/inix-400-radiosity-filter.md`); the cells are now equal to `actool`'s bit for bit and the fit described in sections 4 and 5 (and `fit_radiosity_239.py`, `radiosity239_data.py`) is gone. The rest of this note is the record of the probes.**

**Verdict: partial.** `scripts/assets/tvcar.py` now writes the `ZZZZRadiosityImage-<scale>.0.0` rendition (part 209) next to every `ZZZZFlattenedImage`, and CoreUI loads the cars without an error. The rendition keys, sizes, headers, TLVs, MLEC wrapper and the cell grid equal `actool`'s. The cell values do not: they come from a fitted blur, not from `actool`'s algorithm, and differ by 0.2 % of full scale (rms) and at most 2.2 % (section 5).

| Part | Linux against `actool` | Evidence |
|---|---|---|
| Rendition keys, one per flattened image (tv 1x and 2x, App Store 1x), BITMAPKEYS masks | equal | `tvcar.py --self-test` on the 4.INIX-018 fixture and on three valid probe stacks |
| CSI header, TLVs 1001/1004/1006/1007, MLEC wrapper (data type 6, version 0, the header float), plane size, cell grid | byte for byte equal | `tvcar.py --self-test`, `docs/research/artifacts/inix-239-radiosity.json` |
| Cell values (B, G, R, A int16 per 32 x 32 cell) | **approximate**: rms 15 to 35, at most 394 counts of 16192 | section 5 |
| CoreUI | loads the Linux cars with 0 errors, same 14 or 16 named images as the `actool` car | section 6 |

## 2. What the rendition is

`TDRadiosityImageRenditionSpec` (CoreThemeDefinition, `createCSIRepresentationWithCompression:colorSpaceID:document:`) writes it. Per stack and per flattened image:

- Name `ZZZZRadiosityImage-<scale>.0.0`; key as the flattened image (same scale, idiom 3 for the 400x240 tvOS stack at 1x and 2x, idiom 6 for the 1280x768 App Store stack) with part 209 instead of 208. Layout 0, pixel format `BGRA`, colour space 1, flags 0, scale 100 or 200, TLVs 1001 `(1,0,0,0,0)`, 1004 `(0, 1.0f)`, 1006 `1`, 1007 row bytes (`4 x width`).
- Width and height of the CSI are those of the **plane**: the flattened image plus a margin of 40 x scale pixels on every side (480x320 for a 400x240 stack at 1x, 960x640 at 2x, 1360x848 for the 1280x768 stack). The 4.INIX-018 oracle shows the same rule for the broken stacks (64x38 flattened, 144x118 blurred).
- The payload is `MLEC`, version 0, data type 6, length, then plane width and height (u16), the cell size 32 (u32), the float `0x3f39bdb7` (0.72555), and `ceil(w/32) x ceil(h/32)` cells of four int16 in B, G, R, A order, row-major. assetutil reports "lzfse"; CoreUI decodes the cells into a smooth 8-bit BGRA picture of the plane size (a cubic upsampling that overshoots by the negative lobe).

## 3. Probes

`scripts/assets/make_oracle_239.py` writes 103 deterministic catalogues (flat colours, grey ramps, noise, squares at nine places, one-pixel lines at every phase, three layer positions) as brand assets with a 400x240 and a 1280x768 stack. `actool` refuses stacks of one layer ("must have at least 2 layers", the first attempt, run 39706176924), so every catalogue ends in a clear front layer. The workflow `actool-oracle.yml` has the scope `radiosity239` (input `groups` names the catalogues): it compiles them for `appletvos` 17.0, prints every car and its assetutil output between markers, and runs `coreui_check.m` over them. Runs: 39708316118 (40 catalogues), 39708860237, 39709632120 (line, colour and level probes), 39711785631 (per-phase lines), 39720470539 (layer position, Linux cars in CoreUI) and 39721998929 (decoded pixels of the Linux and actool cars).

## 4. What the probes show

- **Crop and shift.** The plane holds the rows from `2 x margin` down of the flattened image, moved up by one margin, and all columns shifted right by one margin: canvas row y (y >= 80 at 1x, 160 at 2x) lands in plane row y - 40 (y - 80). Lines and squares in the upper third produce no change in any cell (`r_s100_0`, `r_s0_0`), a square at y 100 to 140 gives rows 0 to 4, one at y 200 to 240 rows 3 to 7. The cell rows below the content (8 and 9 at 1x) are zero. The same at 2x and (checked on a plateau only) for the App Store stack.
- **Only the flattened result matters.** The same white square in the back, middle and front layer (`b_sq`, `m_sq`, `f_sq`, `s_sq`) gives identical cells, and identical to the stack with the square drawn in a single layer.
- **Linear in the premultiplied pixels** to the precision needed: grey 128 gives 0.505 of white, a red line only changes R, a translucent square (alpha 128) gives half of the opaque one.
- **Gain.** A flat value v gives `64 v` in the cell, but `64 (v - 2)` above a threshold: 211 at 1x (208 gives 208, 209 and 210 give 209 and 210, 211 gives 211, 212 and 213 give 210, 214 gives 212: not a lookup of the value alone), about 97 at 2x (94 gives 94, 100 gives 98). Alpha 255 always gives 253. The writer uses `v - 2` from 212 and 97.
- **Blur.** A one-pixel line moves into the cell at distance d (plane pixels) with a weight that is symmetric, positive within about 37 px (1x), negative up to 59 px and zero beyond; it is piecewise linear with kinks at 3.5, 9.5, 11, 16.5, 20, 24, 27, 35 and 40 px, and the vertical and horizontal tables differ (section 5). At 2x the kernel is wider and without a negative lobe (a step gives 256, 2808, 8094, 13332, 15930 over five rows).

## 5. The fit, and why it is not exact

`scripts/assets/fit_radiosity_239.py` fits one separable pair of kernels per scale by alternating least squares (`radiosity239_data.py`), with a second-difference penalty, over 99 catalogues, 59 400 cell values per scale. Residual, cells of 16192 for full scale (`fit_radiosity_239.py check`):

| Scale | rms over all catalogues | worst catalogue rms | worst single cell | median catalogue rms |
|---|---|---|---|---|
| 1x | 31.2 | 68.0 (`kv_05`, a column of one-pixel lines) | 394 (`r_noise`) | 25.4 |
| 2x | 28.8 | 47.9 (`kv_09`) | 357 (`kv_01`) | 26.0 |

For ordinary icons (`r_two`, `r_hgrad`, `r_s180_100` written by `tvcar.py` against the committed `actool` cars) the cells differ by rms 15 to 35 and at most 241 counts (1.5 % of full scale), see `docs/research/artifacts/inix-239-radiosity.json`.

Why more is not available from these probes: the best general shift-invariant 2D table on the same data has rms 24, a second and third separable term only 29 and 27, and the sum of the one-pixel-line responses does not equal the response of a solid (`kh` sums 11 358 against 11 566 at row 1), so the operator is not linear at pixel level: it has a quantised intermediate (8-bit stages of a decimation chain) or a data-dependent step. Cascades of two-tap filters over five halvings fitted the line table to rms 29 counts, no better. The real algorithm sits in `CoreThemeDefinition` (the class `TDRadiosityImageRenditionSpec` and a blur from `CUIShapeEffectBlur1`/`CUISmallBlurLocal` style filters) and was not disassembled. INIX-400 carries on.

## 6. CoreUI

`coreui_check.m` (workflow step `CoreUI`, run 39720470539) loads the Linux cars `docs/research/artifacts/inix-239/r_two.car`, `r_s180_100.car` and `r_hgrad.car` and the `actool` cars of the same catalogues: `DONE bad=0` and no `E` line for all six; the same 14 (16 for `r_two`) named images (names, sizes, scales) in each pair, including `Icon - Small 480x320` and `960x640`, the images CoreUI builds from the radiosity cells. `scripts/assets/compare_coreui_239.py RUN.log` repeats that and compares the decoded 480x320 pictures CoreUI builds from the cells of the two cars (run 39721998929, `COREUI_PIXELS=480x320`): the largest difference is **2 of 255 levels** in any channel (alpha 1), mean 0.03 to 0.26, for `r_two`, `r_hgrad`, `r_half` and `r_s180_100`; numbers in `inix-239-radiosity.json`. So the cell error of section 5 is below what a rendering shows. The `coreui_classes.m` step lists CoreUI classes (there is no radiosity class; `TDRadiosityImageRenditionSpec` and `TDFlattenedImageRenditionSpec` live in CoreThemeDefinition, which is where `actool` writes it).

Simulator, not device: nothing here needs a tvOS runtime, CoreUI on the macOS runner is the reader of record. Whether a tvOS 26 simulator draws the parallax icon from these cells was not run (7.INIX-240).

## 7. Follow-up

INIX-400 (done 2026-10-23): implemented the exact separable integer Gaussian radiosity filter and cell weighting in `scripts/assets/radiosity239.py`; all reference cells match bit for bit.

## 8. Flattened image size of stacks whose back layer does not fill the canvas (7.INIX-430)

`actool` reports "must exactly fill" for such a stack but exits 0 and writes the car. 30 probe catalogues (`p_*` in `make_oracle_239.py`, workflow run 39918937523, `actool-oracle.yml` scope `radiosity239`) vary the layer count (2 to 4), the back layer against the canvas (20x12, 64x38, 300x180, 399x239, 400x12, 20x240, odd sizes, larger than the canvas), a larger or smaller front layer, and 1x only against 1x and 2x, for the 400x240 stack (idiom tv) and the 1280x768 stack (idiom marketing). The rule:

- The tvOS stack (400x240, idiom tv) is flattened to its canvas, whatever its layers are. The radiosity plane is the canvas plane (480x320 at 1x).
- The App Store stack (1280x768, idiom marketing) is flattened to the size of its **back layer** (64x38 gives 64x38 and a 144x118 plane; a back layer of 1400x800 gives 1400x800). Layer count, 1x or 2x scales and the front layers do not matter. Layers are centred on the flattened image and clipped to it.
- Layer offsets are whole points (`(canvas - layer) // 2`), then multiplied by the scale (a 21 x 13 layer at 2x sits at 378, not 379).
- The blurred image sees layer rows below the flattened image: the picture drawn into the radiosity plane is the layers in flattened-image coordinates, w columns wide, rows from 2m down to the lowest layer row, capped at the plane height (`radiosity239.plane`, parameter `pic`; 500 x 300 layers on the 400 x 240 canvas reach row 270, a 400 x 240 front layer over a 64 x 38 back layer is capped at 118).

`tvcar.py --self-test` writes 11 of the probe catalogues and compares them with actool's cars (`examples/asset-oracle/tvos-p430`): same renditions by key, flattened pixels and blurred cells bit for bit. Not reproduced: actool stores a flattened image of about 1000 pixel bytes (the 20x12 back layer probes `p_l2_20`, `p_l3_20`) in a row-run form (MLEC type 1, header `4 20 12`, one offset per row, run records) that tvcar writes as LZVN; sizes, header fields and cells of those are equal. The probes use uniform layers, so where non-uniform art of an oversize front layer lands in the blurred image is verified only for its extent. Result: tvcar equals actool on 30 of 30 probe catalogues (renditions by key, cells, readable flattened pixels).
