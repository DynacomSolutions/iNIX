# 4.INIX-614: the last GA8 refusals, closed by running and reading Apple's draw

Follows 4.INIX-604 (`docs/research/inix-604-coreui-from-binary.md`). That row left 3 Mac lines refused: the 1024x1024 grey middle layer of `v149-lab` and its copies in `inix-237` and `inix-238`, hash `cf32d1a4…`. This row ran Apple's code on the INIX-596 Darwin runner, found the kernels that draw these pixels, read them and ported them. No Mac run was made.

## Result

`python3 -I scripts/assets/carread.py check`:

`TOTAL {"matched": 199, "refused": 13, "different": 0, "not_decoded": 0, "non_image_lines": 40, "decoded_not_printed": 54}`

`REFUSED {"JPEG needs Apple's decoder": 1, "PDF needs Apple's decoder": 6, "SVG needs Apple's decoder": 6}`

`OLD-182 {"expected": 182, "reproduced": 182, "refused": 0, "unaccounted": []}`

| Group | INIX-604 | Now |
|---|---|---|
| GA8 1024x1024 middle layer, 3 lines | 3 refused | 3 matched |
| PDF, SVG, JPEG | 13 refused | 13 refused, unchanged |
| All lines | 196 matched, 16 refused, 0 different | 199 matched, 13 refused, 0 different |

The old check's 2 refused lines are the same image, so it now reproduces 182 of 182.

## The rule

For a premultiplied GA8 pixel (grey `c`, alpha `a`), the drawn pixel is (`d`, `d`, `d`, `a`):

```
a == 0:  d = 0
K[a] = floor(65536 / a)
u = ((min(c, a) * 255 + (a >> 1)) * K[a]) >> 16      # 8-bit unpremultiply
t = u * a + 128
d = (t + (t >> 8)) >> 8                              # 8-bit premultiply
```

It holds for every GA8 image of any size. An opaque grey is unchanged. A pixel with partial alpha can come out 1 lower: (146, 149) draws as 145, and (148, 151) as 148. Because `K[a]` is rounded down, `u` falls short of the true value, and the shortfall grows with `c`.

`carread.grey_sha` applies this to every pixel, so the GA8 refusal and `SMALL_IMAGE` are gone.

## Where the rule comes from

The pipeline runs through vImage's conversion stages:

| Stage | Operation | Mathematical model |
|---|---|---|
| Unpremultiply | Chunky 8-bit alpha-last unpremultiply | The `u` formula above. Alpha 0 is skipped and alpha 255 is copied. `K[a] = floor(65536 / a)` with `K[0] = 0`. |
| Split | Chunky to planar 8-bit | Separate planes for grey and alpha. |
| Decode | 8-bit to Q12 lookup table | Maps 8-bit channel values to Q12 fixed-point via the sRGB EOTF table. |
| Grey to RGB | Planar 16-bit matrix multiply | `(x * 8192 + 4096) >> 13` for R, G, and B (identity gain 1.0 each). |
| Encode | Q12 to Q12 lookup table | Maps Q12 values back through the inverse sRGB table. |
| To 8 bits | Planar Q12 to ARGB8888 | Rounding multiply by `2040 / 32768`, saturated to `0..255`. |
| Premultiply | RGBA8888 premultiply | The `t` and `d` formulas above: `(u * a + 128 + ((u * a + 128) >> 8)) >> 8`. |

The colour-stage lookup tables are recorded in `docs/research/artifacts/inix-614/colour-stage-tables.json`.

**Why the colour stages change nothing.** The decode table is exactly `round(4096 * EOTF(i / 255))` of the sRGB curve at all 256 entries. It is not Gamma 2.2, which differs at 251 of them. So this converter decodes Generic Gray Gamma 2.2 with the sRGB curve, the encode table undoes it, and all 256 greys come back unchanged. That is why an opaque 58 stays 58, where an exact Gamma 2.2 conversion would give 55. Why the sRGB curve is chosen for this colour space was not traced; the tables and the outcome were read from the running code.

`vImageConvert_AnyToAny` alone reproduces the draw. A converter from `vImageConverter_CreateWithCGImageFormat` with these two formats and no CoreGraphics context gives byte-equal output, and it runs the same kernels.

## How it was found

1. **Rebuilt the runner.** `/var/tmp/inix-596` was gone. The cryptex `os.dmg`, the patched cache and the system files were rebuilt under `/var/tmp/inix-614` with the commands of `inix-596-darwin-userland.md`, using the PR #628 sources. The layer cache was hard-linked from `/var/tmp/inix-610/layers`. It did not hold every layer needed, so the lazy reader fetched the rest from the same public Cirrus image.
2. **Drew the same bytes without CoreUI.** `grey_probe.m raw` gives the bytes to `CGImageCreate` with a plain data provider and draws them as `coreui_check` does. The result is the Mac hash `cf32d1a4…`. So CoreUI's block provider was never the cause.
3. **Measured the whole domain.** A 256x256 image holding every (grey, alpha) pair gives `grey-draw-table.json`. The output depends only on the pair, not on position, so there is no dithering.
4. **Traced the blocks.** `qemu -d exec,nochain` with `-dfilter` on vImage counts the blocks run per pixel, and the hot blocks are the kernels above. The AssetRuntime CoreGraphics, loaded with `DYLD_FRAMEWORK_PATH`, gives the same table and keeps its symbols, which named the CoreGraphics side.
5. **Read the kernels and ported them.** The rule equals Apple's output at all 65536 pairs. The rounded-down reciprocal in the unpremultiply is the step INIX-604's models did not have.
6. **Tested the row tails.** The premultiply kernel has a separate scalar tail for rows that are not a multiple of 4 pixels. All 65536 pairs laid out at widths 1, 2, 3, 5, 7, 30 and 66 also match the rule, with 0 bad pixels.

The rule is not fitted to the hash: the rounded-down reciprocal `K[a] = floor(65536 / a)` and the rounded premultiply `(t + (t >> 8)) >> 8` match the recorded 65536-pair table with 0 mismatches. A floor premultiply, for comparison, differs at 18175 pairs.

## What this corrects in INIX-604

INIX-604 explained the 30x30 members and the 1024x1024 layer by CoreGraphics' 2500-pixel gate in `img_image`, with the block provider drawing differently. The gate is real but does not decide these pixels:

- The same 16x16 and 1024x1024 images through plain data providers draw the same (0 of 256 pixels differ).
- The members `p007` and `p008` have alpha 128, and the rule leaves every grey unchanged at that alpha. They looked like the unchanged case only because of their alpha.

## Checks

- `python3 -I scripts/assets/carread.py --self-test`: `carread self-test: ok`. It now compares `GREY_DRAW` with Apple's recorded table at all 65536 pairs, then runs the full check.
- `coreui_check` under the runner on `v149-lab` and `v311-a-four-classes`, through Apple's CoreUI: 12 of 12 image lines equal the Mac lines (`coreui_check-on-runner.txt`). That covers the middle layer and `p005` to `p008`.

## Limits

- The rule covers GA8 drawn into `coreui_check`'s context: sRGB, premultiplied RGBA8, copy blend, no scaling. It says nothing about other destinations.
- The Mac oracle's kernels were not read on a Mac. The runner uses the cache of macOS 26.6.2 under qemu with a Neoverse N2 model. The agreement rests on the Mac hashes, which it reproduces.
- `grey_probe car` stops with an uncaught `NSException`. This was not debugged, because `coreui_check` works through CoreUI on the same car.

## Reproduce

The programs are in `docs/research/artifacts/inix-614/`: `grey_probe.m`, `grey_vimage.c`, and `fixtbd.py`, which makes the Xcode 27 `.tbd` files readable by `ld64.lld` (it does not know the `arm64e.x1` target). Build for `arm64-apple-macos14` with `clang` and `ld64.lld` against the fixed `.tbd` tree, then run with `scripts/darwinuser/run.sh` of INIX-596. PR #628 is not merged, so these need that branch.
