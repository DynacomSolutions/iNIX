# 4.INIX-400: actool's exact tvOS radiosity filter

Row 4.INIX-400. Date 2026-10-23. x86-64 Linux only. The radiosity algorithm is verified against the `actool` reference cars captured in 7.INIX-239 and 4.INIX-018.

## 1. Result

**Verdict: done.** `scripts/assets/radiosity239.py` now writes the `ZZZZRadiosityImage` cells with the algorithm of `actool` (Xcode 26.0, 17A324, CoreUI 969), and they equal `actool`'s **bit for bit**:

| Check | Result |
|---|---|
| 99 `make_oracle_239.py` catalogues, tvOS stack at 1x and 2x (`docs/research/artifacts/inix-239/cells.json.gz`, 59 400 cell values per scale before) | all 198 grids equal (`radiosity239.py --golden`) |
| `actool` radiosity renditions of `examples/asset-oracle/tvos-r239` (`r_two`, `r_s180_100`, `r_hgrad`): 1x, 2x and the App Store stack (1280 x 768) | cells equal; the whole CSI block of each rendition is byte-identical to `actool`'s |
| `actool` flattened pixels of `tvos-whole` (4.INIX-018 fixture, real layer art) fed to `cells()`: 400 x 240 at 1x and 2x, and the App Store idiom with a 64 x 38 flattened image (plane 144 x 118, not a multiple of 32) | all three grids equal |
| `tvcar.py --self-test` | the former tolerance (4 % of full scale) is now equality on all three renditions of three catalogues |

The old fit (`radiosity239_data.py`, `fit_radiosity_239.py`, rms 0.2 %) is deleted. Writing a 1280 x 768 stack takes under 2 s in pure Python (standard library only).

## 2. Algorithm

The tvOS radiosity filter transforms a flattened layer-stack image into a grid of 32 x 32 weighted cells in three stages:

1. **Plane layout**: allocate a BGRA plane padded by margin `m = 40 * scale` pixels on each side (opaque when the source image is opaque, premultiplied alpha otherwise). Place the flattened image into the plane with a vertical flip relative to the plane height: in top-row-first memory, canvas row `y` maps to plane row `y - m` and canvas column `x` maps to plane column `x + m`, clipped to the translated `(0, 0, w, h)` box. Canvas rows above `2m` are clipped out. This matches the crop-and-shift behaviour measured in 7.INIX-239 and applies to the App Store stack as well (section 4).
2. **Separable Gaussian blur**: construct a 1D integer kernel of length `2n + 1` where `n = 40 * scale` and `sigma = n / 2`. Compute `g(i) = exp(-i^2 / (2 * sigma^2)) / (sigma * sqrt(2 * pi))` in double precision, scale by `f = 16384 / (g(0) + 2 * sum(g(1..n)))`, and truncate each tap to `int16(trunc(g(i) * f))`. Run two separable convolution passes over all four channels (including alpha) with zero padding outside the plane: first a `1 x (2n + 1)` horizontal pass into an 8-bit intermediate buffer, then a `(2n + 1) x 1` vertical pass back into the plane buffer. Each pass rounds with `(sum + 8192) >> 14` and clamps to `0..255`.
3. **Cell encoding**: convert plane channels to float32 in `0..255` and aggregate each 32 x 32 cell by rows then columns using float32 fused multiply-add. For plane index `i`, the weight is `+0.22497506439685822f` when `i mod 32` is in `8..23`, and `-0.16247506439685822f` otherwise (the 16 inner and 16 outer weights sum to 1). Quantise each cell sum as `trunc(64 * sum)` and store the low 16 bits. The header records the plane dimensions, cell size 32, and scale constant `0x3f39bdb7`.

This explains the earlier observations in 7.INIX-239: the intermediate quantisation comes from the 8-bit rounding between the two separable blur passes; the slight attenuation above threshold comes from the truncated integer taps summing slightly below 16384 (`16345` at 1x, `16300` at 2x); and the negative lobes come from the `-0.162 / +0.225 / -0.162` cell weighting over each 32-pixel span.

## 3. Implementation

`scripts/assets/radiosity239.py` (standard library only):

- `plane()` writes the premultiplied BGRA plane, `blur()` the two passes, `encode()` the cells, `cells()` and `payload()` combine them; `golden()` compares with the committed `actool` cells.
- Speed: the 8-bit convolutions run as one Python big-integer product per row and per column (Kronecker substitution, each 32 bit slot holds at most `255 x 16384`), all-zero rows and columns are skipped.
- float32: the fused multiply-add is computed in double and rounded once to float32 (`array('f')` for the row sums, `struct` for the cell sums). Double rounding can only differ when the exact sum needs more than 53 bits, which the operands rule out here; every checked grid is equal.
- Checks: `radiosity239.py --self-test` (kernel shape, the big-integer product against a direct sum, a white image against `actool`'s corner, edge and plateau cells, five catalogues against `actool`'s cells, the flattened pixels of six `actool` radiosity renditions, damaged payloads); `radiosity239.py --golden` (all 99 catalogues at both scales, about seven minutes; not in the CI manifest for that reason); `tvcar.py --self-test` (exact equality of all three renditions of three `actool` cars).
- `docs/research/artifacts/inix-239/{r_half,r_hgrad,r_s180_100,r_two}.car` (the Linux cars that the CoreUI step loads) are rewritten by the new writer; only their `ZZZZRadiosityImage` renditions changed.

## 4. The image shift rule on an App Store size stack

Confirmed on three `actool` cars with the 1280 x 768 stack (`tvos-r239`, a clear flat front layer over an orange back layer) and on `tvos-whole`, whose App Store idiom flattened image is 64 x 38 (plane 144 x 118): the Linux plane (canvas row `y` to plane row `y - 40`, nothing above plane row 40, column `x + 40`, the plane height as the flip) gives `actool`'s cells for all four. The App Store cars have a flat colour, so they pin the top edge and the margins; the 64 x 38 image has real content at an odd size. The plane layout and clip depend on the flattened image's width and height only.

## 5. What is not covered

- `usesGaussianBlur` false (`CoreUI_RADIOSITY_BLUR_METHOD=downscale`) and the 16 pixel cell form (quality 20.0): `actool` does not take them.
- Layers that CoreGraphics resamples or composites with partial alpha: the planes come from `tvcar.composite()`, as for the flattened image (7.INIX-162). The flattened image itself is checked elsewhere; a partially transparent layer over a transparent back layer is not a valid stack ("must exactly fill").
- Stacks whose back layer does not fill the canvas (`actool` reports an error and still writes a car): for the App Store idiom of `tvos-whole` `actool`'s flattened image is the 64 x 38 back layer, while `tvcar.py` writes it at 1280 x 768, so the renditions differ in size there. That is a flattened-image question, not a radiosity one; the cells for the same pixels are equal (section 1).
- Xcode 27 `actool`: verified against Xcode 26.0 reference fixtures; rerun `radiosity239.py --golden` against cars from an Xcode 27 runner when available.

## 6. Verification

All checks run offline on Linux with the Python standard library only (`python3 -I scripts/assets/radiosity239.py --self-test` and `--golden`, plus `python3 -I scripts/assets/tvcar.py --self-test`).
