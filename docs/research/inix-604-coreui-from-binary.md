# 4.INIX-604: CoreUI refusals closed by reading Apple's binary

**Update (4.INIX-614).** The 3 GA8 lines left refused here are now matched, and the 2500-pixel explanation below is superseded. Every GA8 image draws through one vImage unpremultiply and premultiply, whatever its size and provider. See `docs/research/inix-614-grey-draw-vimage.md`.

Totals of `python3 -I scripts/assets/carread.py check` after 4.INIX-614 (the figures further down are this row's own, before it): `TOTAL {"matched": 199, "refused": 13, "different": 0, "not_decoded": 0, "non_image_lines": 40, "decoded_not_printed": 54}`, `REFUSED {"JPEG needs Apple's decoder": 1, "PDF needs Apple's decoder": 6, "SVG needs Apple's decoder": 6}`, `OLD-182 {"expected": 182, "reproduced": 182, "refused": 0, "unaccounted": []}`.

Totals after 4.INIX-650 (cars renewed, hashes from run 41453751673, 258 Mac lines): `TOTAL {"matched": 205, "refused": 13, "different": 0, "not_decoded": 0, "non_image_lines": 40, "decoded_not_printed": 56}`, with the same `REFUSED` and `OLD-182` lines.

Follows 4.INIX-589 (`docs/research/inix-589-linux-oracle-readers.md`). That row left 23 Mac lines refused in `scripts/assets/carread.py check`. Two groups were modelled refusals rather than "needs Apple's decoder": radiosity cells (3 lines) and GA8 grey with partial alpha (7 lines). This row read CoreUI's code for both and ported what it does. No Mac run was made, and nothing new was downloaded.

## Result

`python3 -I scripts/assets/carread.py check`:

`TOTAL {"matched": 196, "refused": 16, "different": 0, "not_decoded": 0, "non_image_lines": 40, "decoded_not_printed": 54}`

`REFUSED {"GA8 image over 2500 pixels with partial alpha: CoreGraphics' draw of these pixels from CoreUI's block provider is not modelled": 3, "JPEG needs Apple's decoder": 1, "PDF needs Apple's decoder": 6, "SVG needs Apple's decoder": 6}`

`OLD-182 {"expected": 182, "reproduced": 180, "refused": 2, "unaccounted": []}`

| Group | INIX-589 | Now | How |
|---|---|---|---|
| Radiosity cells (MLEC type 6) | 3 refused | 3 matched | `_decodeRadiosity` ported bit-exactly |
| GA8 members `p007`, `p008` (30x30, alpha 128) | 4 refused | 4 matched | CoreUI passes premultiplied bytes unchanged; CoreGraphics copies images of 2500 pixels or fewer into plain data, and these draw unchanged |
| GA8 1024x1024 image, `v149-lab` middle layer and two copies | 3 refused | 3 refused | Stays on CoreUI's block provider; that draw is not ported (see below) |
| PDF, SVG, JPEG | 13 refused | 13 refused | Need Apple's decoders, unchanged |

Matched went from 189 to 196, and there are still 0 wrong decodes. `decoded_not_printed` rose from 52 to 54 because the two 66x34 GA8 sheets now decode too; sheets have no Mac line.

## Where the code came from

- **Binary.** CoreUI from the Xcode 27.0 Cirrus image that other rows already hold. The file is `Xcode_27.app/Contents/Developer/Platforms/MacOSX.platform/System/AssetRuntime/System/Library/PrivateFrameworks/CoreUI.framework/Versions/A/CoreUI`.
  - It was read with `scripts/sdk/xcode_files.py` from the layer cache already on disk. The read downloaded nothing.
  - The file is 4784160 bytes, SHA-256 `9a6181a5dcc793d2f063a060c79d39f6b87f3bce7e4690a52592c69806029a9e`.
  - Unlike the CoreUI inside the dyld shared cache, this copy keeps its local symbols: 6779 functions and 3569 Objective-C methods. The shared-cache copy, rebuilt with `scripts/sdk/dyldcache.py` from the Xcode 27 cryptex, has only 122 exported symbols.
- **CoreGraphics and ColorSync.** These are read the same way from `.../AssetRuntime/System/Library/Frameworks/{CoreGraphics,ColorSync}.framework/Versions/A/`, with local symbols (15291 and 1740 functions). The read downloaded nothing. CoreGraphics is 10204272 bytes, SHA-256 `b76c494f6f76cedab57863eb4a74d32cf49ad365dfc99cf3f0994474740c73b4`.
- **Method.** The method of 4.INIX-587 (`scripts/sdk/refit.py`, PR #615): its `MachO` class lists functions and resolves stubs and selectors, and its `asm` command gives an `llvm-objdump` listing per symbol. The functions below were read this way.

| Function | Address | Used for |
|---|---|---|
| `_decodeRadiosity` | 0x581e4 | Radiosity expansion |
| `-[_CSIRenditionBlockData expandCSIBitmapData:fromSlice:makeReadOnly:]` | 0x19844 | Dispatch by MLEC compression: deepmap2, radiosity (`bl _decodeRadiosity`), LZFSE, and others. GA8 bytes are not converted here. |
| `___csiBlockDataProviderGetBytePointer` | 0xbb4a0 | Block provider. GA8 is pixel-format case 2 (2 bytes per pixel), with no conversion. |
| `-[_CUIThemePixelRendition newImageFromCSIDataSlice:ofBitmap:usingColorspace:]` | 0x11794 | How the CGImage is made |
| its `dispatch_once` block | 0x11ea0 | Image provider options |
| `-[_CUIThemePixelRendition _initWithCSIHeader:version:]` | 0xb9ac0 | Colour space per pixel format |
| `___csiCompressImageProviderCopyImageBlockSetWithOptions` | 0x18ea0 | CoreUI's block callback: GA8 is block format 2, expanded with `expandCSIBitmapData` and handed over as a `CGImageBlock` |
| CoreGraphics `_img_image` | 0x358d0 (gate at 0x35ad8) | Image-provider images: at most 2500 (`0x9c4`) pixels are copied through `CGImageGetDataProviderInternal(image, 1)` into plain data (0x35db4); larger ones keep the provider's blocks (0x35af0) |
| CoreGraphics `_CGImageGetDataProviderInternal` | 0x3862c | `CGDataProviderCreateWithImageProvider`, then `CGDataProviderCopyData` when asked to copy |

## Radiosity (`carread.radiosity`)

The MLEC body after its 16-byte header holds a u16 width W, u16 height H, u32 cell size (a power of two, 2^k) and f32 tension F. Then come int16 cells, `nx = (cell - 1 + W) >> k` by `ny = (cell - 1 + H) >> k`, each with four channels (BGRA). A cell's value is the int16 divided by 64.

**Weights.** For each offset i in 0..cell-1, with `half = cell / 2` and `t = (i + 0.5 - half) / half`, three weights are computed in double with fused multiply-add, in the binary's operation order, and stored as float32:
- `w0 = fma(a, F, b)`
- `w1 = fma(1 - t², F, t² / 2)`
- `w2 = fma(c, F, d)`

The terms a, b, c and d are cubic polynomials in t. The exact operation order is in the code, because a different order changes the last bit.

**Rows.** Each pixel x of a cell row, with `cx = x >> k`, sums `w0·cell[cx-1] + w1·cell[cx] + w2·cell[cx+1]`. A neighbour outside the grid is left out. The sum is a chain of float32 fused multiply-adds.

**Columns.** The same three weights are applied down the columns over the row results: `vDSP_vsma` per cell row, starting from 0.

**Output.** Each value is `trunc(float32(v + 0.5))`, clamped to 0..255, as premultiplied BGRA at W×H.

**Check.** All 3 Mac lines match: `tvos-whole` "App Icon - Small" at 480x320, and the 144x118 and 960x640 renditions. In pure Python, the 960x640 one takes about 3 s.

## GA8 grey

**What CoreUI does** (from the functions above):
- **Colour space.** `_initWithCSIHeader:version:` gives every `GA8 ` rendition `CGColorSpaceCreateWithName(kCGColorSpaceGenericGrayGamma2_2)` (Display P3 only for colour-space id 5). The car's colour space (id 2) and `assetutil` ("gray gamma 22") agree.
- **Bitmap info.** `newImageFromCSIDataSlice:` sets components 2, 8 bits and bitmap info `0x3003` for GA8. Only the raw `CGImageCreate` path uses that bitmap info.
- **Provider.** Compressed data, which includes every deepmap2 GA8 here, goes through `CGImageProviderCreate` with component type 1. Its options come from the `dispatch_once` block: `{kCGImageProviderAlphaIsPremultiplied: true}`, or `{kCGImageProviderAlphaIsOne: true}` when the slice is flagged opaque.
- **No conversion.** `expandCSIBitmapData` decodes deepmap2 and does not convert GA8 bytes. The bytes reach CoreGraphics as premultiplied grey, unchanged.

**What CoreGraphics does** (CoreGraphics from the same image, functions above):
- **Small images become data.** `_img_image` checks width × height. An image-provider image of at most 2500 pixels, with no cached data, is copied once into a plain data provider and drawn from that copy. A larger one keeps the provider and is drawn from CoreUI's image blocks.
- **Which images fall where.** The packed members are 30x30 sub-images (900 pixels) of a 66x34 sheet (2244 pixels), so they take the copied-data path. The middle layer is 1024x1024, so it takes the block path.

**What the Mac lines show:**
- **Opaque greys.** Opaque mid greys draw unchanged in sRGB: members `p005` and `p006` are (58, 255) and (66, 255) on a GA8 sheet. An exact Gray Gamma 2.2 to sRGB conversion would give 55 for 58.
- **Partial alpha, small image.** It also draws unchanged: `p007` and `p008` are (37, 128) and (41, 128) on the sheet, and the Mac prints (37, 37, 37, 128) and (41, 41, 41, 128). This holds in `v311-a-four-classes` and `inix-238/visionos-grey`.
- **The change.** `carread` hashes a GA8 image of at most `SMALL_IMAGE = 2500` pixels as stored, even with partial alpha (`grey_sha(bytes, pixels)`). That moves these 4 lines to matched. A larger GA8 image with partial alpha over a grey above 0 is still refused.

**The middle layer still refused.** The 1024x1024 middle layer of `v149-lab` is in that car and in its copies in `inix-237` and `inix-238`, with hash `cf32d1a4…`.
- **The decode is right.** Compared with its source `examples/visionos-lab/.../Middle.solidimagestacklayer/Content.imageset/layer.png` (straight RGBA, grey 250), alpha is equal at every pixel. Grey is exactly `round(250·a/255)` at every pixel.
- **Same CoreUI path as the members.** The header (colour space 2, flags 0x10), the deepmap2 form (`3 1 10 2`) and CoreUI's provider are the same as for the sheet that holds `p007`. Only CoreGraphics' size gate differs.
- **But it does not draw unchanged.** These models of the block-path draw were tried, and none gives the Mac hash:
  - Identity and flips.
  - Unpremultiply then premultiply, with floor, round, ceiling or round-half-even in each step, at 8 bits, 16 bits or in float.
  - Double premultiplication.
  - Exact Gray Gamma 2.2 (2.2 and 2.19921875) to sRGB, with 8, 12 or 16-bit or float quantisation in the linear and output steps.
  - Per-channel neutral errors (±3·10⁻⁴ on each of R, G and B).
  - An 8-bit transfer table with each rounding combination.
  - Every table that moves the unpremultiplied values 245 to 252 by −1, 0 or +1 (6561 tables).
  - float32 pipelines with truncation and with +0.5.

Most of the 4224 partial-alpha pixels have an unpremultiplied value of 245 to 252.

The block path draws through `CGDataProviderCreateForDestinationWithImage` (0x36ed4), `CGDataProviderCreateForDestination` (0x38aec) and `CGCMSConverter` into `vImageConvert_AnyToAny` and ColorSync. Porting it means following CoreGraphics' converter choice and vImage's grey-to-RGB kernels. vImage's symbols in the shared cache are exports only. That is a row of its own, so these 3 lines stay refused, and the reason now names the path.

## Still refused

- **PDF and SVG (12 lines).** CoreUI rasterises them at run time through CoreGraphics' PDF and CoreSVG renderers. That is a full vector renderer, so it is not a cheap port.
- **JPEG (1 line).** It needs ImageIO's JPEG decoder, and its IDCT rounding would have to be bit-exact. Not attempted.

## Checks

- `python3 -I scripts/assets/carread.py --self-test`. It adds radiosity shape and refusal cases and the 2500-pixel GA8 rule, then runs the full check.
- `python3 -I scripts/runner/selftest.py`
- `python3 -I scripts/capability-matrix/matrix.py check`
