# 7.INIX-162: tvOS brand assets and image stacks in Assets.car

`scripts/assets/tvcar.py` writes an `Assets.car` and the partial `Info.plist` for tvOS catalogues on Linux. It imports the PNG decoder, the LZFSE LZVN encoder, the rendition and BOM writers from `scripts/assets/watchcar.py` (4.INIX-141, 4.INIX-157) and does not change them.

## Oracle

`actool` 24127 from Xcode 26.0 (17A324), CoreUI 969, platform `appletvos`, run by `.github/workflows/actool-oracle.yml` on the `mac-vm-apple` runner (run 39072093772, ref `inix-162-tvos-brand`) for `examples/asset-fixtures/tvos.xcassets`. The committed output is `examples/asset-oracle/tvos-*` (this row adds `tvos-whole/partial.plist`, which the first capture lacked). No Xcode 27 tvOS output (4.INIX-106) exists, so the reference stays Xcode 26.0; the car of this run equals the earlier capture byte for byte.

## What the oracle shows (key format `appearance, localization, scale, idiom, subtype, dimension1, identifier, element, part`)

| Rendition | Key | Layout | Notes |
|---|---|---|---|
| layer image `Stack/Layer/Content` | idiom 3 (tv) at scale 1 and 2; idiom 6 (marketing) at scale 1; part 181 | 12, or 1003 when packed | one facet per layer, named `<stack>/<layer>/Content` |
| image stack | idiom 0 (tv) or 6 (marketing), scale 1, part 181 | 1002 (`DATA`, payload `DWAR` plus 8 zero bytes) | TLVs 1012 (layer frames and layer facet keys, back layer first), 1020, 1021, 1004, 1005 (`public.layeredimage`), 1006; the colour space field is 0 |
| flattened image | idiom 3 at scale 1 and 2, idiom 6 at scale 1, part 208 | 0 | `ZZZZFlattenedImage-<scale>.1.0-gamut0`, the layers composited and centred on the canvas |
| radiosity image | as flattened, part 209 | 0, "blurred" compression | `ZZZZRadiosityImage-<scale>.0.0`, a larger blurred rendition used for parallax |
| Top Shelf image sets | idiom 3, scale 1, part 181 | 1003 | grey PNGs are stored as GA8 |
| colour set | idiom 3, part 217 | 1009 (`RLOC`) | float32 components widened to doubles |

The brand asset has one facet: the name of the tvOS stack (`App Icon - Small`), shared by the 400x240 tvOS stack (idiom 0, flattened and radiosity at idiom 3) and the 1280x768 App Store stack (idiom 6). `--app-icon` names the `.brandassets`, and the partial plist holds `CFBundleIcons.CFBundlePrimaryIcon` as that stack name (a string, unlike watchOS) and `TVTopShelfImage` with `TVTopShelfPrimaryImage` and `TVTopShelfPrimaryImageWide`. Layers sit centred on the canvas. `actool` reports "The last image stack layer with content ... must exactly fill the image stack" as an error but still writes the car and exits 0; the 4.INIX-018 fixture triggers this, and `tvcar.py` does the same.

## Result

`tvcar.py --self-test` (manifest cell `tvcar-selftest`):

- compiles the 4.INIX-018 fixture and compares with the oracle car by facet and rendition key (atlases skipped, as `car.py compare`): nothing the oracle lacks, and only the three radiosity renditions missing; key format, header versions and `partial.plist` equal; the fill errors and Top Shelf size warnings equal the `actool` log;
- by a one-off byte comparison (not in the self-test), the tvOS image stack rendition (layout 1002) and the colour set rendition equal the oracle's bytes; the App Store stack differs because for this invalid fixture `actool` sets its canvas to the 64x38 layer size instead of 1280x768 (a valid catalogue was not measured, INIX-240); flattened images differ in the pixel payload only;
- compiles a valid demo catalogue (`--demo-catalogue`): no diagnostics, flattened images at the right scales and idioms;
- checks the compositing arithmetic and that an unsupported asset type is rejected with its path.

`scripts/tvos-lab/run.py` now compiles the demo catalogue, puts `Assets.car` in the app bundle through `assets_car`, merges the partial plist and parses the placed car with `car.py`.

## Gaps

- Radiosity renditions (part 209, blurred compression): written since 7.INIX-239 with a fitted blur (docs/research/inix-239-tvos-radiosity.md); the exact cells are tracked by INIX-400.
- Atlas packing uses the 4.INIX-184 packer (`watchcar.pack_bitmaps`). On the fixture the sheets differ from the oracle's (3 sheets against 6): `actool` treats every image-stack layer above the back layer as translucent even when all its pixels are opaque, and stores grey-valued layer images and Top Shelf images in GA8 sheets (`ZZZZPackedAsset-*.1`); `tvcar.py` classes layers by pixels, and keeps grey-valued plain and Top Shelf images as unpacked layout 12 BGRA. The packer limits are brackets (4.INIX-233). Tracked by 7.INIX-240.
- No oracle for a catalogue whose stacks fill their canvas (the fixture is invalid for `actool`), nor for 2x Top Shelf images or stacks of other sizes; tracked by 7.INIX-240.
- CoreUI loading of the written car is untested (no Apple host); the stack, flattened and colour renditions follow the Xcode 26 oracle, not Xcode 27.
