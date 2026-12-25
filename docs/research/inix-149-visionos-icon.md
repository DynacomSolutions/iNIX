# 7.INIX-149: visionOS solid image stack app icon and Assets.car on Linux

Row 7.INIX-149. Date 2026-10-18. Result: **partial.** `scripts/assets/visioncar.py` compiles a `.solidimagestack` app icon of two or three layers into an `Assets.car` on x86-64 Linux, in the iOS-style key format that `actool` uses for visionOS. The stack, the layer bitmaps and the flattened composite are written; the stack rendition and the key structure equal `actool` byte for byte, and the flattened image is pixel-exact. The per-layer texture renditions are not written (7.INIX-237) and nothing was loaded by CoreUI (7.INIX-238).

## 1. Oracle

An `actool` oracle for a valid visionOS icon did not exist: the 4.INIX-018 fixture used 16 px layers and `actool` rejected them ("must exactly fill the image stack ... size {512, 512}"), though it still wrote a car. The `actool-oracle.yml` workflow gained a `vision149` scope (`scope=vision149`) that compiles four catalogues with `--platform xros --target-device vision --app-icon AppIcon` on the `mac-vm-apple` runner:

| Run | Catalogue | Result |
| --- | --- | --- |
| `v149-lab` | `examples/visionos-lab/Assets.xcassets`: three 1024 px layers (Front disc, Middle grey ring, Back gradient), minimum deployment target 1.0 | exit 0, 17 renditions |
| `v149-lab-mdt2` | the same, deployment target 2.0 | exit 0; only the metadata block differs |
| `v149-two` | `examples/asset-fixtures-vision/two.xcassets`: Front disc and Back gradient | exit 0, 12 renditions |
| `v149-one` | `examples/asset-fixtures-vision/one.xcassets`: one layer | exit 0 but "must have at least 2 layers" error; the car holds a plain image |

Run 39072062362 on branch `inix-149-visionos-icon`, Xcode 26.0 (17A324), `actool` 24127, CoreUI 969 (the runner has no Xcode 27; the repeat is 4.INIX-106). Outputs: `examples/asset-oracle/v149-*` (the `lab-mdt2` car is not committed; it is 5.5 MB and equals `v149-lab` apart from the deployment target string). The fixtures come from `visioncar.py --fixture DIR`. `flattened.sha256` is the SHA-256 of the decoded flattened pixels, decoded locally with Apple's liblzfse, because the oracle stores them with FSE blocks that the pure Python self-test cannot decode.

## 2. What the oracle shows

Key format (9 tokens): appearance, localization, scale, idiom, subtype, **dimension1**, identifier, element, part. Idiom 8 is vision. A stack of N layers has N+2 renditions plus 4N texture renditions:

| Rendition | Layout | Key | Notes |
| --- | --- | --- | --- |
| Stack | 1018 (`DATA`), 512x512 pt, scale 100 | scale 1, idiom 0, icon identifier, element 85, part 181 | TLVs 1012 (one 48-byte entry per layer, bottom layer first, holding the 512 pt size, 1.0 opacity and the layer key), 1020, 1021, 1004, 1005 (`public.layeredimage`), 1006; data `RAWD` plus two zero words. Colour space 0. |
| Layer | 12, 1024 px, scale 200, flags 16 | scale 2, idiom 8, layer identifier, element 85, part 181 | name is the PNG file name; bottom layer first in the stack, but `Contents.json` lists the front layer first |
| Flattened | 0, `ZZZZFlattenedImage-2.1.0-gamut0`, flags 0 | scale 2, idiom 8, icon identifier, element 85, part 208 | premultiplied BGRA, LZFSE chunks of 341 rows |
| Texture metadata | 1007 (`RTXT`), 60 bytes | dimension1 1 and 2, element 41, part 0 | per layer; pixel format 55 (R32Float) and 32 (RG8Snorm) |
| Texture | 1008, LZFSE chunks of 341 rows | dimension1 1 and 2, element 41, part 181 | per layer |

Facets: the icon (element 85, part 181) and `ICON/LAYER/IMAGESET` per layer (element 41, part 181, idiom 8). Name identifiers use the 16-bit hash of `watchcar.name_hash`. `CARHEADER` carries the rendition count and the tuple (1, 1, 4) at offset 424; the metadata block holds the deployment target, `vision` and the authoring tool. The partial Info.plist is `CFBundleIcons: {CFBundlePrimaryIcon: "AppIcon"}` with the icon name as a plain string, unlike watchOS (a dictionary with `CFBundleIconName`). `actool` requires at least two layers and 1024 px layers; the last layer must fill the stack.

The flattened image is `out = round(premult(layer)) + round(out_below * (255 - a) / 255)` per channel, from the bottom layer up; this reproduces the oracle exactly (0 of 1,048,576 pixels differ in both stacks).

## 3. The writer

`scripts/assets/visioncar.py` imports the PNG, CSI, LZFSE and BOM helpers of `watchcar.py` and writes its own block assembly (the facet values and BITMAPKEYS descriptors differ). `python3 -I scripts/assets/visioncar.py --self-test` (manifest cell `assets-visioncar-selftest`) checks, for the two- and three-layer icons against the committed oracle cars: header, key format, appearances and facets equal; the FACETKEYS, APPEARANCEKEYS and KEYFORMAT blocks and the deployment target equal byte for byte; the stack rendition equal byte for byte; layer and flattened headers and TLVs equal except the data length; the flattened pixels equal the oracle digest; the layer bitmaps decode to their PNG pixels; the renditions `actool` writes and the writer does not are exactly the texture renditions (and the grey layer's Gray pixel format); refusals (one layer, four layers, wrong size, wrong asset type, wrong platform, missing icon); the command line. `scripts/visionos-lab/run.py` compiles the lab catalogue with it and bundles `Assets.car` and the plist; `verify.py` asserts both.

## 4. Gaps

| Gap | Row |
| --- | --- |
| **Done in part by 7.INIX-237 (docs/research/inix-237-visionos-textures.md): the renditions and the BITMAPKEYS mask are written, the distance field is bit for bit equal to actool's (it is a chamfer transform, not an anti-aliased Euclidean one as the text below says), the normal field is approximate.** Texture renditions (layouts 1007 and 1008, dimension1 1 and 2) were not written. dimension1 1 is a signed distance field of the layer alpha in R32Float: inside positive, outside negative, an edge pixel of alpha a holds `a/255 - 0.5` and its neighbours differ by 1; it matches an anti-aliased Euclidean distance transform (Gustavson, edtaa3) to within about 0.5 near edges and 1 to 20 px far from them, and the oracle leaves the last pixel at -FLT_MAX. dimension1 2 is RG8Snorm: a position-dependent ramp from 0.22 at the layer edge to 1.0 seven pixels in, equal for all layers at the same position, whose rule is not understood. The BITMAPKEYS descriptors claim dimension1 0 only (actool: 7) for that reason. | 7.INIX-237 |
| CoreUI loading of the car (Simulator or device) was not tested; layer bitmaps are LZFSE BGRA where `actool` uses deepmap2 (and Gray for the grey layer); no FSE blocks. Image sets and colour sets were added by 7.INIX-289 (docs/research/inix-289-visionos-assets.md); other visionOS asset kinds are rejected by this writer. | 7.INIX-238 |
| Xcode 27 `actool` output (the oracle is Xcode 26.0) | 4.INIX-106 |
| Reality Composer Pro assets | 7.INIX-148 |
