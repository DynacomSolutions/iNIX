# 7.INIX-240: valid tvOS stacks, GA8 storage, 2x Top Shelf images, CoreUI

Oracle: `actool` 24127 from Xcode 26.0 (17A324), CoreUI 969, platform `appletvos`, `.github/workflows/actool-oracle.yml` scope `tvos240`, run 40175308991 (28 catalogues). Cars, logs and partial plists: `examples/asset-oracle/tvos-valid/<name>/`. The Xcode 27 repeat waits on 4.INIX-106 and is left over.

## Fixture and probes

`scripts/assets/make_oracle_240.py` writes the catalogues. `examples/asset-fixtures/tvos-valid.xcassets` (catalogue `valid`) is the valid fixture: tvOS stack (400x240, three layers, 1x and 2x) and App Store stack (1280x768) whose back layer fills the canvas, Top Shelf image (grey) and wide image (colour) at 1x and 2x, a grey plain image set at 1x and 2x, a colour set. `actool` accepts it without a diagnostic (the 4.INIX-018 fixture does not). 27 probe catalogues (`t240_S_*` Top Shelf scales and grey kinds: RGBA with equal channels, PNG colour types 0 and 4, translucent, noise; `t240_L_*` stack layers: opaque, translucent, grey, grey with alpha, grey back layer, several of a class, 1x only; `t240_I_*` plain image set pairs) cover the classes.

## What actool does (all 28 catalogues)

- **Grey storage.** Every bitmap whose visible pixels have equal red, green and blue is stored as GA8 (pixel format word `GA8`), whatever the PNG colour type: Top Shelf images (1x and 2x), plain images and stack layer images alike (the white front layer of `valid` is GA8; the 4.INIX-018 layers were coloured, which hid this). The earlier note "layer images stay ARGB" was wrong.
- **Atlas class of stack layers.** Every stack layer above the back one packs as translucent, even when all pixels are opaque (`valid`: the opaque white grey front layer and the opaque grey Poster stay layout 12; tvcar had packed both into a 1.1.1 sheet). Written as `Rgba.layer`, read in `watchcar.pack_bitmaps`.
- **2x Top Shelf images** are layout 12 renditions at scale 2 of the same facet, sizes twice the 1x size; with only a 2x image there is no 1x rendition.
- **Flattened image blend.** Over an opaque pixel actool adds the rounded premultiplied source, `round(c*a/255)`, to the rounded attenuated destination, `round(d*(255-a)/255)`: 0 of 18000 pixels differ (straight-alpha maths was off by one level in 15514 of 96000 pixels).

## Result

`tvcar.py --self-test` (step 7) and `scripts/assets/compare_240.py MINE ACTOOL`: for 28 of 28 catalogues the Linux car has the same renditions (facet, key), layouts, pixel formats, sizes, atlas sheets and members, and no rendition differs in decoded pixels where both payloads can be read (6 catalogues in the self-test). Blurred cells equal for those 6. Where a payload form is read on one side only the verdict is `undecoded`; CoreUI is the arbiter there (below).

## Not equal in bytes (encoding only)

- actool stores colour layers that are not palette images in a lossy colour deepmap2 form (`2 1 10 4`, chroma halved) at 400x240 and 1280x768 (`colourdm2.py` knows it at width 1024 only); tvcar wrote lossless LZFSE until 7.INIX-473. Pixels of those back layers differ by the halved chroma bit; CoreUI hashes of the 1x back layer differ, the 2x one is equal. Left to the deepmap2 owner (7.INIX-445 and 7.INIX-440).
- Large GA8 images (Top Shelf): chunked since 7.INIX-473.

## CoreUI on a tvOS simulator

Run 40193551413 (Xcode 26.0, `coreui_check.m` built for `appletvsimulator`, run with `xcrun simctl spawn` on an Apple TV 4K (3rd generation) device of the tvOS 26.0 runtime 23J352, so the simulator runtime's CoreUI loads the car; `scripts/assets/coreui_tvsim.py`). The Linux cars (`docs/research/artifacts/inix-240`) and the actool cars of the same six catalogues (`valid`, `t240_L_mixed`, `t240_L_two_trans`, `t240_I_grey`, `t240_S_both`, `t240_S_gmix`): all twelve load with `DONE bad=0`, no `E` line. Every named image (stack layers, flattened and blurred stack images, Top Shelf images at 1x and 2x, Poster) decodes to a CGImage; the SHA-256 of the decoded premultiplied RGBA of the Linux car equals the actool car's for 21 of 22 images of `valid` (including the GA8 Top Shelf images, the GA8 front layer, the Poster pair, the flattened images and the blurred images). The simulator and the macOS host give the same hashes for every image.

The images that differ are all stored by actool in the lossy colour deepmap2 form (chroma low bit dropped): the 400x240 ramp back layer at 1x (`valid` and every other catalogue), the translucent 100x60 and 60x40 layers of `t240_L_mixed` and `t240_L_two_trans`, and the noisy colour wide Top Shelf image of `t240_S_gmix`. tvcar writes those losslessly, so its pixels equal the PNG and not actool's rounded ones. Writing the lossy form for these sizes needs the choice rule between the forms (not understood, `colourdm2.py`); tracked with the deepmap2 work (7.INIX-445, 7.INIX-440).

## 7.INIX-473: the encoding forms (offline, from the committed cars)

`python3 -I scripts/assets/compare_240.py --all` compiles the 28 catalogues with tvcar and compares each rendition with the committed actool car. Renditions byte-equal / total: 272 / 475 before, 415 / 475 after (all 28 catalogues; `only_mine` and `only_actool` are 0 throughout; the 11 probes 240 did not check include `t240_S_grey2` and `t240_S_g0`, both now with every layer, Top Shelf image and flattened image rendition equal in pixels, no `differs`). What changed:

- **Lossy colour deepmap2 (`2 1 10 4`)** at tvOS sizes: `watchcar.mlec` already builds the three candidate forms of 7.INIX-445/465 (palette, raw, lossy) and keeps the smallest, and tvcar goes through it, so no second encoder exists and the form choice is the same as for visionOS. The 240 note that tvcar writes these lossless was out of date (by the 7.INIX-445 form choice it writes the lossy form where that is smaller); what was missing was the 1280 x 768 banding and reading these forms back (`compare_240` could not decode the lossy, banded and chunked forms, so those renditions showed as `undecoded`). Left: one 1x row mode of `t240_S_colnoise12`, `t240_S_gmix` (wide image) and the `t240_L_mixed` 1.0.0 sheet (the cost rule: plain bit-length sum, 267 of 268 rows of the noise images by the sum of the codes).
- **Raw deepmap2 `3 1 10 4` is banded** like the lossy form: bands of `BAND_BYTES` (2 MiB) of pixels, the first band names width and band height (1280 x 768: 409 + 359 rows). Images of over 1 MiPixel are cut into chunks of `1048576 // width` rows (`KCBC`, MLEC version word `2 * opaque + 1`, type 11): the 1920 x 720 and 2320 x 720 Top Shelf images are 2 chunks, the 3840 x 1440 one 6, the 4640 x 1440 one 7. Each chunk is a complete unchunked payload; all chunks use the same form (palette, raw or grey form), whichever has the smaller total.
- **Grey deepmap2 for large GA8 images**: `watchcar.ga8_image` builds the raw form (`3 1 10 2`) and the banded grey form (`2 1 10 2`, `colourdm2.band_stream` with one value per pixel, bands of `band_rows(w, 3)` rows) and keeps the smaller (a tie goes to raw); chunked above 1 MiPixel. `ga8_dm2` is now that general encoder. Measured on the oracle cars: the grey form predicts a pixel with the neighbour on the side of the smaller gradient (left on a tie) instead of the edge rule of the colour form (the sheet of `t240_L_greya`: all 9794 mode 1 pixels, 186 more than the edge rule), a row of all zero values takes mode 0, and a step beyond a byte goes into the high bytes.
- **Opaque GA8 images** have the row stride of one byte per pixel (tlv 1007), translucent ones that of BGRA.
- **Flattened images** are cut into 3 chunks (`h // 3` rows and the remainder), not 2: 6 of 6 oracle payloads (400 x 240, 800 x 480, 1280 x 768).
- Readers: `csi_pixels` and `ga8_bytes` decode the raw, lossy, banded and chunked forms (the lossy form with the dropped chroma bit as 0, so its pixels equal actool's only up to that bit).

Still not byte-equal (all decode to the same pixels except where noted): the palette order of the translucent 640 x 384 layer (`Icon - Large/L1/Content`, 181 colours: entries of the same hash slot come in an order that is neither first appearance nor value; 21 catalogues), the 1x noise rows named above, `t240_S_gnoise` (8 rows of 268 take mode 4 where the cost rule picks 2 or 3; the stream decodes to the PNG), the 1280 x 768 flattened image of the App Store stack (the first LZFSE chunk is 8 bytes larger than Apple's: the match finder of `lzfse.py`) and the colour sheets of the 1.1.0, 2.0.0 and 2.1.0 classes (up to 6 renditions). Follow-up: the palette slot order and the row cost rule.

## 7.INIX-470

The palette slot order of the 181 colour layers is the libc qsort (21 renditions now byte-equal), the grey noise row cost is the sum of log2(1 + |d|) (`t240_S_gnoise`), and colour layers above the Back layer have MLEC version word 0; 441 of 475 renditions are byte-equal. Left: the colour row mode cost (`t240_S_colnoise12`, `t240_S_gmix`, `t240_I_rgba` sheets), the `t240_L_mixed` sheets and the 8 to 10 byte LZFSE gap of the 27 flattened 1280 x 768 images. Details: `docs/research/inix-238-visionos-grey.md`, section 7.INIX-470.

## Left over

- Xcode 27 repeat: waits on 4.INIX-106.
- Palette slot order of large translucent palettes and the row cost rule of the noise images (see 7.INIX-473 above).
- Atlas sheets of stack layers were verified only where a class has two members (`t240_L_*`, `t240_I_*`); sheet block cuts for tvOS follow the 4.INIX-184 limits.
