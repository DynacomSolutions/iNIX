# 7.INIX-467: texture colour conversion and mixed catalogues

Row 7.INIX-467. Date 2026-10-25. Follows 7.INIX-460 (`inix-460-texture-sets.md`). No `mac-vm-apple` dispatch was made (the Mac was on hold); everything below is measured on the committed oracle cars (`examples/asset-oracle/t460`, actool 24127, Xcode 26.0 (17A324)). Evidence: `docs/research/artifacts/inix-467-textures.json` (made by `scripts/assets/make_evidence_460.py`).

## 1. Result

| | 7.INIX-460 | now |
|---|---|---|
| RGBA8 level bytes equal to actool (6.39 million) | 98.5 % | 99.53 % (29 929 bytes off, of which 3 610 colour bytes) |
| RGBA8 levels with equal pixels (1 655 renditions) | 840 | 968 |
| colour bytes (red, green, blue) equal | not counted | 99.94 % |
| level 0 of a colour texture | table of 65 536 pairs (`texture_tables.py`) | formula, 65 536 of 65 536 pairs (table deleted) |
| mixed catalogue (texture, image, colour set) | refused | written for macOS, iOS and the iOS simulator, BOM, keys, image and colour renditions byte for byte |

The pixel code is numpy now (`texturecar.py`, the row asked for numpy; the stand-in therefore needs python3 numpy). The CI runner image has no numpy: `texturecar.py --self-test` and `test_actool_texture_sets` skip themselves there (exit 0 with a notice) and run wherever numpy is installed. CI installs a hash-pinned numpy wheel in the `test` job (7.INIX-472) and the skip fails there.

## 2. The colour conversion (what actool does)

Found by fitting the 65 536 (value, alpha) pairs of level 0 and then the mip levels:

- **8 bit samples go through 12 bit fixed point.** The sRGB decode of a byte is rounded to a multiple of 1/4096 (`DEC12`, a lookup table in actool, not float32 noise), and so is alpha (`round(a / 255 * 4096) / 4096`). Premultiplication, the filter and the encode are exact beyond that. The encode is `floor(encode(x) * 255 + 5e-6)`: any epsilon from 2e-6 to 1e-5 gives all 65 536 pairs of the colour format, the linear format (`round`) and alpha equal; plain float64 or float32 arithmetic leaves 1 to 3 pairs off. The old tables were this quantisation (2.8 % of the pairs).
- **16 bit PNG samples are not quantised** (decode of `v / 65535` exact): the 16 bit RGBA probe is equal at every level. **gAMA 1.0 PNGs** (linear values) are exact too (`v / 255`, alpha still 12 bit).
- **iOS and visionOS, 8 bit RGBA PNG with alpha below 255:** the source goes through an 8 bit premultiply and unpremultiply before the conversion, for colour (new; 7.INIX-460 had it for the data interpretation only). tvOS does not do it for colour (`noise--appletvos` is equal to macOS). Grey+alpha and 16 bit sources skip it. The roundtrip is `floor(floor(v * a / 255 + .5) * 255 / a + .5)`; see the gap in 3.3.
- The mip filter (7.INIX-460, section 2) is unchanged, now in float64 matrices (`numpy`); its output is quantised only by the encode. The filtered colour channels are equal to actool wherever the phase is not a tie (3.2).

## 3. What is still off (and what was tried)

**3.1 Alpha of opaque textures (about 20 000 of the 29 929 bytes).** actool stores 254 instead of 255 in some rows (some pixels at small sizes) of the generated levels of an opaque texture: the sum of its float32 filter weights is below 1 there. The pattern is per axis and geometry only (N64o 64 to 32: rows 27 and 29 of 32; 64 to 4: rows 0, 2, 3; Flat256 256 to 16: 15 of 16 rows; 16 to 8, 4, 1 of the mixed texture: rows 3 and 5, row 1, the pixel). Tried against 29 axis cases (oracle row sets): float32 weights from f64, `sinc` products or the closed form, kernel argument `t = x / scale` or `x * (1 / scale)`, edge taps merged or one by one, normalisation by a float32 sum (divide or reciprocal), accumulation sequential, pairwise or exact, ascending or descending, with the x pass before or after the y pass, weights rounded to nearest, down or up, Q8 to Q24 fixed point weights, 4 to 8 interleaved accumulators. No variant reproduces more than a few cases; row sets of 2:1 reductions (identical weights in every interior row) differ at the clamped edge rows only, so the edge handling of Apple's filter is not the one modelled here. The follow-up needs a probe that isolates it: a 1 pixel wide opaque image scaled in y only, then the same with alpha varying, which gives the weights directly (one dispatch).

**3.2 Sample phase at ties (3 000 colour bytes).** The sample centre is `c = (i + .5) / ratio - .5` in float32, its fraction quantised to 1/N and cut with `floor` (y) or `round` (x). Where the exact fraction is a grid point (a tie), actool goes either way: 33 to 16, 33 to 8, 37 to 4, 37 to 18, 75 to 37, 72 to 2 and others take `floor(x) - 1`, 17 to 8, 9 to 4, 2:1 and 3:1 take `floor(x)`. 6 611 phase decisions were fitted per row and column (`min error 0` cases) against 30 formulas for `c` and the rounding (`ratio` rounded to nearest, down or up, `1 / ratio` rounded three ways, FMA, `(i + .5) / ratio`, scale from the division, half-even `rint(x - .5)`); 65 (y) and 10 (x) decisions stay wrong with the best (the present) form, half-even breaks the N = 2 cases. The odd-size given level `E1` (row 13 of 18, level 2) and `C31x33`, `C41x25`, `P300` levels are these ties.

**3.3 iOS data interpretation with alpha (169 of 19 117 pairs).** The roundtrip above is exact except at exact `.5` ties of `p * 255 / a` (481 pairs, 312 go up, 169 go down in a pattern that depends on `p` and `a` in bands, for example `a = 102`: down for `p` 1 to 45 and 81 to 95, up between). Float32 division, reciprocal and multiply forms, round half even and 12 bit alpha did not reproduce it.

## 4. One writer for texture sets, image sets and colour sets

`texturecar.compile_catalogues` now also takes `.imageset` and `.colorset` on macOS, iOS and the iOS simulator and writes them into the same BOM (`texturecar.py`, using the BOM writer, bitmap CSI and name hash of `watchcar.py` as before):

- Facets: a texture facet has element and identifier, an image or colour facet also the part (181 or 217); the key format and the BITMAPKEYS masks (scale, idiom, dimension2, graphics class) are those of the union of the renditions.
- iOS cars with such an asset hold the `APPEARANCEKEYS` table (`UIAppearanceAny`), macOS cars do not (both measured in `mixed--*`).
- Images: layout 12 with `watchcar.bitmap_csi`; actool keeps an image of up to 256 pixel bytes out of the raw type 0 form of `watchcar.mlec`: it takes the smallest deepmap2 form and falls back to the uncompressed `dmp2 1 1 10 4` form, as in the 8 by 8 image of the mixed cars (`texturecar.image_csi`; one image measured, grey images stay on `watchcar`). Colours: `RLOC` data as `visioncar.colour_csi`.
- Supported: universal PNG images, one per scale (1x to 3x), one universal sRGB colour. The scale mask of 2x and 3x images is assumed (`1 << scale`). Everything else is refused as before (appearances, slicing, other idioms, other colour spaces).
- watchOS, tvOS and visionOS catalogues that mix texture sets with image sets or colours are still refused (`unsupported asset type '.imageset'`): there is no mixed oracle car for them and their image renditions are atlases written by `watchcar`/`visioncar`/`tvcar`. Follow-up: one mixed run per platform.
- The stand-in `actool` (`scripts/swiftbuild/standins/actool.py`) sends a catalogue with a texture set to `texturecar` and no longer refuses the mix on macOS and iOS (`test_actool_texture_sets`).

Against `mixed--macosx` and `mixed--iphoneos`: the BOM blocks, rendition keys, the image and the colour rendition are equal byte for byte, as are the texture metadata and the level headers. The two cars still differ in the alpha byte of the generated levels of the opaque 16 by 16 texture (21 bytes, 3.1), so `whole_equal` is false for them.

## 5. Not done

- Loading a texture rendition with `MTKTextureLoader` or CoreUI on the Mac (4.INIX-126): no dispatch was made while the Mac was on hold; the row asked for it only if it fitted the one post-hold dispatch, and the alpha probe of 3.1 is the better use of that dispatch.
- A 16 bit sweep of the encode curve (not needed: the formula in 2 is exact for all 8 bit pairs, and 16 bit sources are exact without it).
- Texture sets with `appearances`, other idioms and the platforms listed in 4 in mixed catalogues.

## 6. 7.INIX-471: Mac probes (actool 24127, Xcode 26.0, macOS 26.5) and what changed

One Mac dispatch that counted (run 40236687000, scope `texture460`; the first, 40235648153, compiled the same cars but failed in the print step, which expected a TextureConverter directory, so nothing came back). The catalogues are in `make_oracle_460.py`: `opx`/`opy` (opaque 1 pixel high or wide images, 4 to 256), `alx`/`aly` (one opaque white pixel on transparent black, 32/33/64), `phx`/`phy` (noise rows and columns of 3 to 80, 2 997 phase decisions per axis), `lutdata` (all 65 536 value/alpha pairs as data), and `mixed` on watchOS, tvOS and visionOS. Cars: `examples/asset-oracle/t471/` (21 cars, all exit 0).

| bytes equal to actool (RGBA8 levels) | before | after |
|---|---|---|
| committed cars `t460` (6 385 976 bytes) | 6 356 047 (99.531 %) | 6 356 287 (99.535 %) |
| new cars `t471` (2 991 372 bytes before; 2 998 192 after, which adds the three mixed cars) | 2 914 607 | 2 923 982 |
| both | 9 270 654 of 9 377 348 | 9 280 269 of 9 384 168 (99.889 %) |

Changed in `texturecar.py`: (a) image sets and colour sets now join texture sets on watchOS, tvOS and visionOS. The oracle cars show plain 8 by 8 deepmap2 image renditions (no atlas) and the `APPEARANCEKEYS` table on every platform except macOS; BOM blocks, keys, image and colour renditions are equal byte for byte (`whole_equal` is still false because of the alpha 254 of 3.1, 21 or 42 bytes); (b) the data interpretation's unpremultiply is a float32 product with the reciprocal of alpha (`p * (1/255) * (1 / (a * (1/255))) * 255`, round half up), which is wrong for 87 of 32 639 distinct (p, alpha) pairs where the exact division was wrong for 220 (`lutdata--iphoneos`: 45 296 to 42 636 bytes off). The same form is worse for colour (the colour roundtrip stays the exact division).

Not solved (the probes are committed so the next attempt needs no Mac):

- **Opaque alpha 254 (3.1).** The 1-pixel probes show the pattern per axis cleanly: every 1 pixel level is 254; x-only images are 254 across whole rows at 4:1 and 8:1 reductions while y-only images are 254 in a few rows only. Float32 weight sums, with 64 variants (weights in float32 or float64, edge taps merged or not, ascending or descending sum, divide or reciprocal), predict at best 1 090 of 1 550 pixel flags. The impulse probes (`alx`, `aly`) are equal at every size for x and for y except 64 to 1 (6 bytes) and 33 to 2, 4, 8, 16 in y: the weights themselves are right, the difference is float32 noise of the sum. The 254 comes from `floor(encode(x) * 255 + 5e-6)` with x one float32 ulp below 1; a bit exact emulation needs the order of Apple's accumulation.
- **Sample phase ties (3.2).** `phy` (2 997 decisions, 1 623 exact ties): y takes the `floor` side in 1 247 ties and the lower one in 193 with no rule in n, ratio, parity or index that I found (c is exactly representable in float32 in those cases, so float32 rounding of c cannot explain it; 30 formulas for c and 8 roundings tried, best 2 770 of 2 982 decisions). `phx` x row decisions prefer round-half-down (2 931 against 2 925 for half-up on the one-row probes) but half-down is worse on the 2-D cars (+ 178 bytes), so the 2-D x rule differs from the 1-row one and the model keeps half-up. The phase may depend on the other dimension.
- **iOS data with alpha ties (3.3):** see (b); the remaining ties are not a function of float32 forms tried (24 forms; the reciprocal product is the best).
- Loading with MTKTextureLoader or CoreUI (4.INIX-126) was not part of the dispatch.

Follow-up row: bit exact float32 emulation of Apple's separable filter (accumulation order), using `t471/opx`, `opy`, `phx`, `phy`. Done in part by 7.INIX-477 (`inix-477-texture-filter-order.md`): float32 fused multiply-add filter, vertical pass first, NEON reciprocal for the iOS data unpremultiply, the x phase rule; 9 351 267 of 9 384 168 bytes; the weights are still about 1 ulp off.
