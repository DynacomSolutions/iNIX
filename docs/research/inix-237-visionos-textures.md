# 7.INIX-237: visionOS icon texture renditions (signed distance field and normals)

Row 7.INIX-237. Date 2026-10-22. x86-64 Linux plus the `mac-vm-apple` runner (macOS 26.0, Xcode 26.0 (17A324), `actool` 24127, CoreUI 969).

## 1. Result

**Verdict: partial.** `scripts/assets/visioncar.py` now writes the four texture renditions per layer that `actool` writes (layouts 1007 and 1008, dimension1 1 and 2) and the BITMAPKEYS dimension mask 7.

| Part | Linux against `actool` | Evidence |
|---|---|---|
| Rendition keys, layout 1007 (`RTXT`) rendition, layout 1008 headers and TLVs, BITMAPKEYS block | byte for byte equal on `v149-lab` and `v149-two` | `visioncar.py --self-test` |
| Distance field (dimension1 1, R32Float) | **bit for bit equal** on all 71 layers measured (5 layers of the two committed oracle cars, 66 probe layers) | `docs/research/artifacts/inix-237-textures.json` |
| Normal field (dimension1 2, RG8Snorm) | **not exact.** On the oracle cars 4.6 % of the bytes differ, 0.005 % by more than one level, at most 19 levels. On the probe layers 6.1 %, 0.03 %, at most 48. | same file |
| `assetutil --info` and CoreUI on the runner | accept the Linux car: same six texture items as the `actool` car, CoreUI reads all six renditions | section 5 |

So the "equals `actool`" half of the row is met for everything except the pixel values of the normal field. The rule behind those is only approximated; follow-up row 7.INIX-389 (section 7) carries on.

## 2. What the renditions are

A stack of N layers has 4N texture renditions. For each layer, both with scale 2, idiom 8, element 41 (layer facet) and the layer's CoreUI name identifier:

| Rendition | Key (dimension1, part) | Layout | Content |
|---|---|---|---|
| metadata | 1, 0 and 2, 0 | 1007, 60 bytes `RTXT` data | pixel format code 55 (R32Float) or 32 (RG8Snorm), then the key of the data rendition as (attribute, value) pairs |
| data | 1, 181 and 2, 181 | 1008, MLEC version 1, LZFSE chunks of 341 rows | 1024 x 1024 x 4 bytes of float32, or 1024 x 1024 x 2 bytes of signed bytes |

Header details (all from the oracle): the 1007 CSI has scale 0 and colour space 1, name `AppIcon/<layer>/Content`, TLVs 1004, 1006 and 1014 (the last holds 1 in the bottom layer, 0 in the others); the 1008 CSI has scale 200, colour space 0, the PNG file name, TLVs 1004, 1006 and 1007 (row bytes 4096 or 2048). Pixel format string `BGRA` in both. The MLEC version word is 1, not the 3 of the flattened image. The BITMAPKEYS descriptor of a layer facet holds 7 where the stack holds 1 (dimension1 0, 1 and 2).

## 3. Distance field (exact)

`scripts/assets/vtexture.py distance_field` reproduces the field. Reading of the oracle: the field is a chamfer distance transform of the layer alpha.

- A pixel with alpha > 0 and at least one 8-neighbour with alpha 0, or a side on the image border, is an edge pixel and holds `alpha/255 - 0.5` computed in float32 as `0.5f - (1.0f - a / 255.0f)`. (The simpler `a/255 - 0.5` is wrong for 54 of 220 alpha values.)
- Other pixels with alpha > 0 are inside and positive, pixels with alpha 0 outside and negative. They start at +FLT_MAX or -FLT_MAX and take `min(f + w)` (inside) or `max(f - w)` (outside) over already visited neighbours, with w 1 for the four axis neighbours and float32 sqrt 2 for the diagonals. Edge pixels are never changed, and an inside pixel never reads an outside neighbour and the other way round.
- One forward and one backward sweep in the order of Gustavson's `edtaa3`, with plain chamfer weights and without its repeat loop: forward over rows 1 to N-1 (columns 1 to N-2 from W, NW, N, NE, then columns N-2 down to 0 from E); backward over rows N-2 down to 0 (columns N-2 down to 0 from E, SE, S, SW, then columns 1 to N-1 from W). A second pair of sweeps changed 6 of the 24 layers compared at the time, so the oracle runs exactly one pair.
- Quirks kept because the oracle has them: the sweeps run over flat indexes, so the SW neighbour of column 0 in the backward pass is the last pixel of its own row; row 0 is not visited by the forward pass and the last row not by the backward pass. Outside pixels that no sweep reaches stay at -FLT_MAX, which gives the whole field of an empty layer and the last pixel of most layers.
- Earlier claims of 7.INIX-149 corrected: the field is not "an anti-aliased Euclidean transform within 0.5". It is the chamfer field above; for a disc it has octagonal facets (gradient (1, 0.4142)), which is what the normals show.

Found by decoding the 17 renditions of `v149-lab` and then 66 layers of probe catalogues (section 4) until a C implementation matched every float. The pure Python port equals it (about 3 s per layer).

## 4. Probe catalogues and the normal field

`scripts/assets/make_oracle_237.py` writes 22 deterministic catalogues of three 1024 px layers whose alpha planes are probe shapes (hard and anti-aliased edges, one-pixel features, the image border, corners, stripes, discs and rings, slanted edges at two slopes, random dots, noise, a checker, sawtooth alpha ramps). The workflow `actool-oracle.yml` gained the scope `texture237` (input `groups` names the catalogues, for example `t1 t2`), which compiles them with `actool` and prints each car and its `assetutil` output between markers. Runs: 39679779088 (t1 to t11), 39682422763 (t7, t10, t12 to t20), 39691732177 (t21 to t23). Catalogue t11 has a translucent back layer and `actool` refuses it ("must be a fully opaque bitmap"); it is not used.

What the oracle shows for the normal field `n` (dimension1 2), found with those probes:

- Far from edges `n` is `-127 * u` where `u` is a unit vector along the gradient of the distance field, blurred. The vector is the direction of steepest ascent of the chamfer field, so inside a facet it is (1, 0.4142)/1.082 and so on, and `n` points away from the interior: -127 at the left edge of a layer, +127 on its right.
- The first two rows and columns and the last row and column carry no gradient (u is zero there); the blur treats the outside of the image as zero. Visible as the ramp -28, -51, -76, -99, -114, -122, -126, -127 from the left border.
- The blur is a Gaussian with sigma 2: the profile of every step edge fits an 11 tap kernel to within rounding, and a 2D kernel that is not a pure outer product fits the diagonal creases a little better (section 6).
- The gradient is taken from one-sided differences: with f = s[x+1] - s[x] and b = s[x] - s[x-1], the one of smaller magnitude (the other when one is zero). That reproduces the position of ridges: a one pixel wide stripe, a stripe with soft edges and the apex of a cone flip the sign of `u` at the same pixel as the oracle. Central differences, the larger of the two differences, Sobel and Scharr stencils all leave more pixels wrong.
- The directions are not quite the true ones. A facet with gradient (1, 0.4142) shows (118, 48) where the exact unit vector is (117.3, 48.6); (1, 0.5) shows (115, 54) instead of (113.6, 56.8); a pixel with gradient (1, 0.0549) shows (127, 6). The model truncates the gradient components to multiples of 1/200, which pulls the angle towards the axes by about the observed amount. Any step from 1/130 to 1/210 fits about equally, so this is an empirical fit and not a finding.

`vtexture.normal_field` implements exactly that. Measured over the 71 layers: 6.1 % of the bytes differ from `actool`, 0.03 % by more than one level, the largest difference is 48 levels (probe t23, a sawtooth alpha edge). On `v149-lab`: Front 6.5 %, Middle 8.4 %, Back 0.8 % of the bytes; the largest difference 19 levels (162 bytes of each of Front and Middle differ by more than one).

## 5. Apple's tools on the Linux car

Runs 39692080340 (head e4b036ce) and 39695074568 (head 0be69ee9, the final code), both success, same results (workflow `actool-oracle.yml`, scope `payload234`): `assetutil --info` and CoreUI over `docs/research/artifacts/inix-237/visionos-lab-textures.car`, the lab icon written by `visioncar.py`, plus the `actool` car for comparison.

- `assetutil --info` lists 12 items for the Linux car and for the `actool` car. The six `Texture Rendition` items are equal apart from digests and sizes (dimensions `1024,1024,1`, mip level, row bytes 4096 and 2048, pixel format `R32 Float` and `RG8 Snorm`, interpretation `Data`, compression `lzfse`). The one other difference is the grey layer, which `actool` stores as `Gray`/deepmap2 and the writer as `ARGB`/LZFSE (7.INIX-238).
- `scripts/assets/coreui_texture.m` asks `CUIStructuredThemeStore` for the rendition of every layer texture. For all six, on both cars, the answer is a `_CUIThemeTextureImageRendition` of type 1008 whose `srcData` is exactly the rendition bytes of the car (length and SHA-256), and no call fails. `scripts/assets/compare_coreui_237.py RUN.log` repeats that comparison from the run log.
- The other cars of 4.INIX-234 and the three layer bitmaps of the new car are still decoded to the same pixels by CoreUI (`compare_coreui_234.py` over the same log: every expected rendition matched, no CoreUI error).

Not shown: CoreUI exposes no readable form of the texture (`CSITextureHelper` has no public method), so decoding of the LZFSE texture payload by CoreUI was not observed. The payload is the same container as the `actool` one (MLEC, LZFSE chunks of 341 rows) and `assetutil` reports its pixel format, size and row bytes, but that is all.

## 6. Tried and not understood

The residual of the normal field is about 0.1 to 0.4 of a level near rounding boundaries, plus larger errors at the places where the field of directions jumps (the second pixel of a ridge, corners of the image). Hypotheses that were tested against the oracle and did not give a bit-exact result: other kernels (separable and circular Gaussians of radius 5 to 9, normalised or not, box-filter approximations, sampled and integrated taps), intermediate quantisation to 8 bits (snorm, unorm, trunc, round) between the passes, gradient quantisation to other step sizes and to 8 bit unorm, central, forward, backward, Sobel, Scharr and 4 tap stencils, a table of angle corrections fitted to the oracle (reduces the error by half, not to zero), fp16 intermediates, and zero or replicated padding. A best fit with a circular kernel (radius 6) reproduces the diagonal creases of a layer-sized pyramid to within 0.04 of a level but loses on other shapes. The one fact that no model explains: the step response next to a one-pixel ridge needs a kernel whose summed weight at offsets 5 and above is 0.0099 to 0.0118 and at offset 6 and above at most 0.002; no truncated Gaussian meets all the intervals of the step profiles (the best, sigma 1.99 and radius 6, misses one by 0.0002).

## 7. Files, tests and rows

- `scripts/assets/vtexture.py` (new): `distance_field`, `normal_field`, `--self-test` (manifest cell `assets-vtexture-selftest`: an empty layer, an opaque layer, a single anti-aliased pixel with its float32 value and neighbours, the byte order, a size refusal, normals of a strip).
- `scripts/assets/visioncar.py`: the renditions, the BITMAPKEYS mask, `compile_catalogues(..., textures=False)`; `--self-test` now compares the full car with `v149-lab` and `v149-two`: same rendition set, BITMAPKEYS block, stack and 1007 renditions byte for byte, the three layers' distance fields bit for bit and the normals within 15 % of the bytes and 40 levels (it takes about 110 s).
- `scripts/assets/make_oracle_237.py`, `make_evidence_237.py`, `make_payload_cars_237.py`, `compare_coreui_237.py`, `coreui_texture.m`, `print_cars.sh` and the workflow changes: probe catalogues, the evidence, the Linux car, the Apple-side comparison.
- `docs/research/artifacts/inix-237/visionos-lab-textures.car` (5.2 MB) and `visionos-lab-textures.json` (the digests of its decoded textures next to the `actool` ones). `docs/research/artifacts/inix-237-textures.json`: the 71 layers.

Second deepmap2 form (body header `2 1 10 4`) of 4.INIX-234: the layers of `v149-lab` and `v149-two` use it, but the texture renditions do not (they are plain LZFSE), and the Linux writer keeps the layer bitmaps in LZFSE, so nothing here needs it. It stays with 7.INIX-238, which matches the layer bitmap encoding.

Follow-up: 7.INIX-389 reverses the exact rule of the normal field (section 6).

Update 2026-10-23: 4.INIX-389 found the rule and `vtexture.normal_field` now equals `actool` byte for byte (`docs/research/inix-389-normal-field.md`); the statements above that the normals are only approximate describe the state of 7.INIX-237.
