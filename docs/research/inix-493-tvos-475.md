# 7.INIX-493: the last two tvOS renditions (475 of 475)

`python3 -I scripts/assets/compare_240.py --all` compiles the committed tvOS probe catalogues (`make_oracle_240.py`) with `tvcar.py` and compares every rendition with the committed actool 24127 car: **475 of 475 byte-equal** (473 of 475 before). Runner cell `assets-compare240-all`. No Mac run was used: everything below was read from the public Cirrus image (the macOS dyld shared cache, `scripts/sdk/dyldcache.py`) and run on the Darwin userland runner of INIX-596 (`dxrun` under qemu-aarch64).

## What the two renditions were

The note of the first 493 commit (`docs/research/inix-238-visionos-grey.md`) named them: the flattened `t240_I_rgba` sheet (198 px) took row mode 2 where actool wrote 1, and `t240_L_mixed` had two pairs of equal-key palette entries in the wrong order. The v149-two LZFSE band was already closed by the pending-match rule (here merged with 504's, which equals it on that band).

## Row mode: exact float32 cost (colourdm2.row_cost)

`vImageDeepmap2Encode` picks, per row, the predictor with the least cost. Per residual value `d`, the cost computes `|d| + 1.0` in float64, converts to float32, applies `logf`, and sums in float32. Run on the runner, the five predictor cost functions equal this model in 400 of 400 random rows each (mode 1: 399 of 400):

- `logf` of macOS is the correctly rounded float32 of `ln(1 + n)` (checked for n = 0 to 65536 against the runner).
- Modes 0, 2, 3, 4 add the values one by one. Mode 1 (the edge predictor) adds the first three values one by one, then each further triple as `(a + b) + c` before it joins the sum. That is why modes 2 and 1 can differ by one float32 step although their residual codes are identical.
- A smaller cost wins, so exact ties go to 0, 2, 3, 4, 1 (mode 0 first, which also covers an all-zero row).

Against all 15949 rows of the 55 distinct committed band streams (`examples/asset-oracle*` and `docs/research/artifacts`, colour `2 1 10 4` and grey `2 1 10 2`) the model chooses the stored mode in 15949 of 15949 rows. The older double sum of `log2(1 + |d|)` missed 47 of them (and the 7.INIX-465 density rule for 3/1 ties, a fit, is gone: the ties are not ties in float32). Unexplained: one mode 1 row of 400 random rows differs from the model (the sum is 1.5 off; a different edge predictor tie or a channel rule). It does not occur in the committed streams.

## Palette order: the libc qsort (watchcar.bsd_qsort)

actool orders the palette entries of one hash slot with the macOS libc `qsort`. The old port (FreeBSD's source with a threshold of 7) was fitted and wrong for 13 of 1242 random arrays. The port now follows the macOS 26 `qsort` algorithm: insertion sort below 8 entries, median of three (nine above 40), and when a partition pass makes no swap a bounded insertion sort of the whole range (`n // 4 + 1` swaps, then the partition recursion continues). It equals the real qsort in 1242 of 1242 random arrays of 2 to 1000 records; `docs/research/artifacts/inix-493/qsort-macos26.json` holds 420 of them (recorded from the runner) and `selftest_atlas.Qsort493` checks them. The `t240_L_mixed` palette is the case that needed it.

## Tests

- `python3 -I scripts/assets/compare_240.py --all` (cell `assets-compare240-all`): `renditions byte-equal / total: 475 / 475`.
- `selftest_atlas`: `Qsort493`, `RowCost493` (the `t240_I_rgba` sheet bands equal actool's streams), `Lzfse493`, `RowTie465`, `Tie470`, `Rc482`.

## Limits

`shortcut:` the qsort port has no heapsort fallback for the depth limit (adversarial input only). Mode 1 of the row cost is measured for the three value form; the one value (grey) form uses the sequential sum, which matches all committed grey rows.

## Merge note

This branch contains `inix-504` (merged; its lzfse.py pending-match rule replaced 493's fit, which it equals on the v149 band) and main as of this commit.
