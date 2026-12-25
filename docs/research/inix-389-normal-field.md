# 4.INIX-389: actool's exact normal field of the visionOS icon textures

Row 4.INIX-389. Date 2026-10-23. x86-64 Linux plus the `mac-vm-apple` runner (macOS 26.0, Xcode 26.0 (17A324), `actool` 24127, CoreUI 969). Follows 7.INIX-237 (`docs/research/inix-237-visionos-textures.md`).

## 1. Result

**Verdict: done.** `scripts/assets/vtexture.py normal_field` now equals `actool`'s RG8Snorm normal texture **byte for byte** on every layer measured (before: 6 % of the bytes differ, at most 48 levels).

| Check | Result |
|---|---|
| 5 layers of the committed oracle cars `v149-lab` and `v149-two` | all 5 equal (`make_evidence_237.py --oracle`) |
| 66 probe layers of the 22 catalogues of 7.INIX-237 (t1 to t23 without t11), recaptured with `actool` in run 39899762217 | all 66 equal (`docs/research/artifacts/inix-389-normals.json`; the distance field stays equal on all 71) |
| `visioncar.py --self-test` | demands equality of both texture renditions (it allowed 15 % and 40 levels) |
| `vtexture.py --self-test` | unchanged cell `assets-vtexture-selftest`, plus checks of `FRSQRTE`, the Newton step and the convolution sum |
| `docs/research/artifacts/inix-237/visionos-lab-textures.car` | rewritten: all six texture digests now equal the `actool` ones (`equal: true` in the json) |

Cost: about 4 s per layer in pure Python (standard library only; before about 3 s).

## 2. Algorithm

The normal-field pipeline operates on each 1024 x 1024 layer alpha mask and produces two textures: an R32Float signed distance field (pixel format 55) and an RG8Snorm normal field (pixel format 32).

1. **Signed distance field**: construct the 8-bit alpha mask, classify edge pixels, and run the 8SSEDT chamfer sweep with a negated outside copy to produce the combined signed distance field `s`.
2. **Unit gradient**: for interior pixels `2 <= x < N-1` and `2 <= y < N-1` (zero elsewhere), compute backward difference `b = s[x] - s[x-1]` and forward difference `f = s[x+1] - s[x]` (and similarly in `y`). Select `b` when `|b| < |f|` and `f` otherwise, choosing the non-zero difference if one is zero. Negate the gradient vector and normalise it in float32 using the ARM64 reciprocal square root estimate (`FRSQRTE(g.x^2 + g.y^2)`) refined by two Newton steps (`frsqrts` / `fmul`). This accounts for values such as `(118, 48)` for a `(1, 0.4142)` gradient, which differ slightly from exact double-precision normalisation.
3. **Gaussian blur**: convolve each gradient component with an unnormalised 13 x 13 float32 Gaussian kernel (`sigma = 2`), where each tap is `float32(exp(-r^2 / 8) * (1 / (8 * pi)))` (taps sum to approximately `0.998`), with zero background padding outside the image bounds.
4. **Quantisation**: encode each blurred component `v` as an unclamped signed 8-bit integer `trunc(128 * v)` and interleave `x` and `y`.

## 3. The last 0.0004 %: the summation order of vImage

A double precision convolution of the float32 unit gradient and taps (what a straightforward port does) gives 59 of the 66 probe layers equal and leaves 1 to 8 bytes in each of the others: where `128 v` lies a few ulp from an integer, `trunc` depends on how the float32 sum is rounded. Two probes on the macOS runner (workflow `actool-oracle.yml`, scope `vimage389`, `scripts/assets/vimage389.c`) settled it:

1. `vImageConvolve_PlanarF` fed with the committed gradient planes of the seven layers with differences produced the `actool` bytes exactly (7 of 7, run 39906634371), and the 169 taps it computes equal `KERNEL` bit for bit. So the whole difference is in the order and fusing of the sum.
2. Summation probes (run 39911654621): for every pair of taps (A, C) the output of a pixel with A = +2^25, C = -2^25 and one more tap B = 1 (all values scaled by powers of two so that products are exact) shows whether B survives, i.e. which taps are added to the running sum of A and C before they cancel. The result is the same for output columns that differ by a multiple of 4 and a function of the column modulo 4: **four accumulators** per output pixel, tap (i, j) goes to accumulator `(x + j) mod 4` in row-major order (kernel row i outer, column j inner), the sum is then `(a0 + a1) + (a2 + a3)`. Fused multiply-adds (the product is not rounded) reproduce all 276 050 tie pixels collected from the 66 probe layers; separate multiply and add leave 14 wrong.

`vtexture._dot` is exactly that; `_levels` uses it only for pixels whose double precision value is within 5e-4 of a multiple of one level (at most 0.2 % of the pixels; elsewhere the double sum and the float32 sum cannot truncate differently, the gap being about 1e-5), which keeps the pure Python time at 4 s.

## 4. Tests, evidence and what is not covered

- `python3 -I scripts/assets/vtexture.py --self-test` (manifest cell `assets-vtexture-selftest`), `python3 -I scripts/assets/visioncar.py --self-test` (cell `assets-visioncar-selftest`, about 2 minutes).
- `python3 -I scripts/assets/make_evidence_237.py OUT.json CAT=Assets.car ...` and `--oracle`: the 71 layers (`docs/research/artifacts/inix-389-normals.json`).
- Layers other than the 1024 x 1024 icon layers (the code takes `n` but the sweeps and the 4-lane convolution are only compared at 1024). The Xcode 27 `actool` was not read (see 4.INIX-400, section 5): CoreUI may change between releases; `make_evidence_237.py` over cars from an Xcode 27 runner (4.INIX-106) shows it.
- The other platform's cars are not touched.
- The `wip` commit messages on the branch are squashed when the PR is merged.
