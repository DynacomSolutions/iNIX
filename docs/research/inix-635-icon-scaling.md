# 4.INIX-635: icon scaling byte-equal to Apple

Question: can the scaled icon entries actool writes from the corpus app icons be reproduced byte for byte on Linux, or refused each with a reason?

Answer: the two loose PNGs of a single-size iOS icon (`AppIcon60x60@2x.png`, 120 px, and `AppIcon76x76@2x~ipad.png`, 152 px) are now byte-equal on every oracle file
(`scripts/assets/iconscale.py`). The scaled entries of a Mac Catalyst `AppIcon.icns` stay refused with icnscat.py's reason: they are scaled inside IconServices, not by this path.

## Where Apple scales

`scripts/assets/vm_635_trace.sh` (run 41525597245, Xcode 26.0, macOS 26.5) interposes the vImage, CoreGraphics and ImageIO scaling entry points while a re-signed actool compiles both icon kinds.

* iOS loose icons: `IBCreateCGImageOfPointSizeWithCommands` (AssetCatalogFoundation) creates an 8 bpc CGBitmapContext of the target size, bitmap info 0x2002 (premultiplied first, little
  endian), sRGB, sets interpolation quality 3 (`kCGInterpolationHigh`) and draws the 1024 px source (info 3, sRGB, intent 3) under a CTM of scale 2. No vImage call.
* Mac Catalyst icns: `-[ISCompositor imageForSize:scale:]` and its `drawLayer:` path in IconServices resample before any CoreGraphics draw is reached. Not reproduced; `icnscat.py`
  keeps its refusal (`INIX_ICNS_APPROXIMATE=1` still writes the 4.INIX-547 approximation).

## The CoreGraphics high-quality resampler

`scripts/assets/vm_635_cg.sh` (run 41525809658, Xcode 26.0) draws the probe images of `scripts/assets/cg635/probes.py` (impulses, steps, ramps, noise, alpha planes) with
`scripts/assets/cg635/cgscale.c` in the context above and in a float context. Fitted and then checked to zero mismatches:

* mapping align-corners: output j has centre c = j (N - 1) / (n - 1) in source pixels, S = (N - 1) / (n - 1);
* kernel Lanczos-2, L(x) = sinc(x) sinc(x / 2), x = (q - c) / S, taps q from floor(c - 2S) to ceil(c + 2S) with |x| < 2; the tap q = floor(c + 0.5) takes 1 in place of L(x);
  weights normalised; taps outside the image add to the edge pixel. The float context matches this to 2.6e-7;
* 8-bit context: each weight becomes floor(w 16384 + 0.5) and the centre tap takes the remainder so the sum is 16384 (Q14; no other width and no other remainder rule gives zero mismatches);
  rows first, (sum + 8192) >> 14 clamped to 0..255, then the columns of that 8-bit intermediate the same way (columns first does not match);
* alpha: premultiply (c a + 127) // 255, filter the four channels, un-premultiply min(255, (p 255 + a // 2) // a), and 0 where a = 0.

The integer weight matrices for 1024 to 120 and 1024 to 152 are pinned by sha256 in iconscale.py; a host whose libm rounds a weight otherwise is refused.

## The PNG

Chunks IHDR (8-bit RGBA, always), sRGB (intent 0), eXIf, IDAT, IEND. IDAT as `icnscat.png_libpng` writes ImageIO's: libpng's minimum-sum filter per row, zlib level 1, window shrunk to the
data, 16384-byte chunks. The eXIf is the three-entry form of actool's loose icons (ColorSpace 1, PixelXDimension, PixelYDimension; 68 bytes), not the two-entry form of the icns entries.

## Results

| oracle | entries | equal | refused | differ |
|---|---|---|---|---|
| 4.INIX-608 fixtures i01 to i09, Xcode 26.0 (run 41152827601) | 48 loose PNGs | 48 | 0 | 0 |
| 4.INIX-608 fixtures i01 to i09, Xcode 27.0 (run 41152829806) | 48 loose PNGs | 48 | 0 | 0 |
| c569 n_nuke, n_rgba, n_scales, n_ios16, n_device, Xcode 26.0 and 27.0 | 10 + 10 | 20 | 0 | 0 |
| Catalyst probes with scaled content, Xcode 26.0 (6 icns) and 27.0 (2 icns) | 24 + 8 icns entries | 0 | 32 | 0 |

Sources covered: 8-bit RGB (NukeDemo i05, i07, n_nuke) and RGBA with partial alpha (NetNewsWire i01, i08; i02, i03, i09). The Xcode 27.0 loose files equal the Xcode 26.0 ones on every case.
The c569 compile runs n_* now pass `compare_569.py` whole (car, both PNGs, partial plist with CFBundleIconFiles, dependency file, the sorted result list): 5 of 5 in both modes.

Gate: `scripts/assets/bytes549.py` counts these entries through `scripts/assets/scaled635.py` (equal, refused with the reason, or DIFFERS, which fails the gate).
bytes549.py, both Xcode modes alike (`docs/research/artifacts/inix-635-bytes-xcode26.json`, `-xcode27.json`): 41 runs, 22 equal, 1 equal-order, 18 refused, 0 differ
(origin/main before this row: 21 equal, 20 refused). `ios--AppIcon-Single` went from refused to equal; `ios--AppIcon-DarkTinted` is written and is byte-equal but for the order in which
the three APPEARANCEKEYS name and value blocks are allocated (blocks 8 to 11 and their block table entries). actool does not keep that order from run to run: the oracle has Any, Tintable,
Dark on Xcode 26.0 and Any, Dark, Tintable on 27.0, and the 4.INIX-608 i01 oracle differs between targets of one run. bytes549.py counts such a car as `equal-order` (not a failure)
only when the length, the parse, every other block, its place and every byte outside those blocks are equal and the name and value blocks are equal as a multiset.
`ios-mix560b` stays refused (its iphone idiom image set entry).

`selftest_608.py` checks the loose PNG digests and CFBundleIconFiles, recorded from the 608 runs into `docs/research/artifacts/inix-608-actool-oracle.json` (keys `loose`, `icon_files` added; no existing value changed).

## Limits

* Only 1024 px 8-bit RGB and RGBA sources without colour chunks were measured; grey, palette, 16-bit, interlaced, tRNS and colour-tagged sources are refused by iconscale.py with the reason.
  i01 (NetNewsWire) as a whole is still refused for its 16-bit image sets, not for the icon.
* numpy is required (CI installs it, `INIX_PYDEPS`); without it the compile is refused with the reason.
* The Catalyst icns scaling (IconServices) and the macOS icns slots of another size stay refused.
