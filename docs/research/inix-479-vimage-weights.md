# 7.INIX-479: actool's mip filter is vImage's, read from the macOS dyld shared cache

Row 7.INIX-479 (follows 7.INIX-477, `inix-477-texture-filter-order.md`). Date 2026-10-26. Linux only: no `mac-vm-apple` dispatch, no Apple login. Counts by `python3 scripts/assets/texture_counts.py --jobs 2`; the writer is `scripts/assets/texturecar.py` (`Resampler`).

## 1. Result, gaps first

**Gaps.** 11 of 9 384 168 RGBA8 level bytes still differ from actool's (`lutdata--iphoneos` 6, `chunks--macosx` 3, `photo--macosx` 2; all colour bytes; not analysed: the iOS data path and non-square chains, probably the unpremultiply and the `sinf` argument `px / 5` of a few taps). Two things are not proven bit for bit but only by the counts: the `fma` in the polynomial of `_sinf` is done in plain double (a result changes only when it lies within 1e-16 of a float32 rounding boundary), and `Resampler` handles only shrinking (a window wholly outside the image, which vImage sums separately, never occurs there). The cache reader has no committed test data (a cache block is 64 KiB of Apple code); the check is the disassembly (section 3).

| | 7.INIX-477 | now |
|---|---|---|
| bytes equal to actool (`t460` + `t471`) | 9 351 267 of 9 384 168 | **9 384 157** of 9 384 168 |
| bytes that differ | 32 901 | **11** |
| opaque alpha 254 flags (`opx`, `opy`, 1 550 rows) | 1 425 right | **1 550** right (0 alpha bytes off in both cars) |
| y phase ties (`phy`, 2 997) | 2 769 | all (0 bytes off) |
| x phase ties (`phx`, 2 997) | 2 990 | all (0 bytes off) |
| `lutdata--macosx` | 5 735 bytes off | 0 |
| `alx`/`aly` impulse cars | not counted | 0 bytes off on macOS (`alx--iphoneos` 0 too) |

`texturecar.py --self-test` and `test_actool_texture_sets` pass. The 10 pinned 2:1 weights of 7.INIX-477 section 3.2 are reproduced (9 of 10 exactly; `t = 4.75` is 1 ulp below the hex there, inside the range 7.INIX-477 gives for it).

## 2. How the cache was read

`scripts/sdk/dyldcache.py` (new). The public Cirrus image `macos-tahoe-xcode` (the pin `xcode-27-cirrus`) holds the macOS install: volume `Preboot` has `cryptex1/current/os.dmg` (7 115 636 736 bytes, a raw APFS container with the OS cryptex), and in it `/System/Library/dyld/dyld_shared_cache_arm64e` with 12 subcaches. Reading it:

1. `lazy_sdks.py`'s layer reader streams the 7 GB file out of the image (about 25 minutes, `IOWeight=10`, the layers cached on the root disk; no full image).
2. libfsapfs fails on this volume (no root directory). The volume is sealed: its fs tree has hashed nodes without object header (flags `0x19`/`0x1a`) and the child oids are **relative to the root oid** (stored value + root oid); the file extents are in the separate fext tree. `dyldcache.py` has a small APFS reader for that (about 50 lines).
3. The cache files are decmpfs **type 14 (LZBITMAP)** in 64 KiB chunks of the resource fork. The decoder (about 30 lines) is written from libzbitmap's format (Corellium, MIT); its source was read, not run.
4. `dump DMG ADDR LEN OUT` returns bytes by virtual address (mappings of the main file and the subcaches); the `.map` file of the cache lists every dylib's `__TEXT` range. `llvm-objcopy -I binary -O elf64-littleaarch64` + `llvm-objdump -d --mattr=+pauth` disassembles them. The export tries (a Mach-O's `LC_DYLD_EXPORTS_TRIE`) name the functions.

## 3. What the code does (macOS 26, vImage in the cache, arm64e)

`actool` calls `vImageScale_ARGBFFFF` with `kvImageHighQualityResampling | kvImageEdgeExtend` (export at 0x10dd80 of `__TEXT`; the Lanczos 5 kernel is selected by flag 0x20 in `vImageNewResamplingFilterForFunctionUsingBuffer`, 0x1c44c).

* **Kernel** (0x2a8bc): `|t| >= 5` gives 0, `|t| < 2^-24` gives 1, else `px = t * pi` (float32 pi), `w = sinf(px) * sinf(px / 5) / (t * (px * pi) / 5)`, all float32; each row is then scaled by `1 / sum` where the sum is the sequential float32 sum of the row. 7.INIX-477 had `sin(px) / px * (sin(py) / py)`.
* **`sinf`** is libsystem_m's (0x3118): a double polynomial (degree 7 below pi/4, else `n = rint(x * 2/pi)`, `r = x - n * pi/2`, sine or cosine polynomial by the parity of n, sign by bit 1), **not correctly rounded in 1.3 % of the arguments**; the constants are in `texturecar._sinf`.
* **Filter table**: `scale = float32(dst / src)`, `inv = 1 / double(scale)`, `K = int(2 * 5 * inv + .5)` taps, `bits = clamp(133 - exponent field of float32(inv), 0, 6)` (`N = 2^bits` phases, 32 for 2:1, 16 for 4:1), row r: `t_j = scale * ((1 - K/2 - r/N) + j)`.
* **Positions**: 32.32 fixed point, `S_i = S0 + i * trunc(inv * 2^32)`; tap j reads source index `(S >> 32) + j`, phase row `(S & 0xffffffff) >> (32 - bits)`. Horizontal: `S0 = trunc(((1 - K/2) + (inv/2 - 1/2)) * 2^32) + (2^31 >> bits)` (the half step is why x **rounds**); vertical: `S0 = trunc(((fma(dst - 1/2, 1 - inv, off * inv) - K/2) + 1) * 2^32)`, `off = float32((dst/src) * (src - dst))` (no half step: y **floors**). This replaces the empirical phase rules of 7.INIX-477 section 3.4, including the "float32 reciprocal" and double forms.
* **Pass order**: both axes differ: horizontal first when `src_h * dst_w < src_w * dst_h`, else vertical first (equal is vertical first); an axis of equal size is skipped (the `opx` and `opy` images have no pass on their 1-pixel axis).
* **Accumulation**: horizontal: `acc = fma(w, s, acc)` over the taps in order, edge taps one by one (the 7.INIX-477 model). **Vertical: the float32 sums of the weights above the image and below it are formed first, then `acc = first_row * sum_above; acc = fma(last_row, sum_below, acc)`, then the inside taps follow.** That is why the opaque alpha is 254 only in some rows near the bottom edge and never above, and why x flags depend on the phase only.
* The int16 tables (sum forced to 16384) in the same function serve the integer formats and are not used here.

The last gap in alpha was not the sums: with the exact filter an alpha one ulp below 1 has to give 255, and the epsilon of the floor in `srgb8` (`EPS`, measured between 2e-6 and 1e-5 on level 0) becomes 7e-6 (6.7e-6 is the one ulp threshold).

## 4. Follow-ups

1. The 11 bytes (section 1); likely the iOS data path (`recip_nr`, now possibly simpler) and the `px / 5` sine of a few taps.
2. The unpremultiply and the 12-bit quantisation of 7.INIX-467 are assumptions fitted before the exact filter; with the filter exact they can be rechecked against `lutdata--iphoneos`.
