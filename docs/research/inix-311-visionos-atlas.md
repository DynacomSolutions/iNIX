# 7.INIX-311: visionOS image set bitmaps packed into ZZZZPackedAsset atlases

Result: **done** for the measured cases. `scripts/assets/visioncar.py` now packs the image set bitmaps and the icon layer bitmaps of a visionOS catalogue as `actool` does, with the watchOS packer (`watchcar.pack_bitmaps`, `ATLAS_MAX_AREA`, 4.INIX-184 and 4.INIX-233).

## Oracle

Workflow `actool-oracle.yml`, scope `vision311` (run 39706044652, Xcode 26.0 (17A324), `actool` 24127, `--platform xros`). `scripts/assets/make_oracle_311.py` writes 12 catalogues of vision 2x image sets (solid PNGs, pairwise different); cars are in `examples/asset-oracle/v311-*` (the icon probes `i-opaque2` and `i-lone` were run but not committed, 2.8 MB each).

| Finding | Evidence |
|---|---|
| Layout 1003 members and a layout 1004 sheet `ZZZZPackedAsset-2.<opaque>.<gray>-gamut0` at idiom 8, scale 2, element 9, part 181 | every probe with at least two bitmaps of a class |
| A class with one member stays layout 12; a bitmap over 36099 px stays layout 12 | `a-lone`, `a-transl-lone`, `i-lone`, `a-oversize` |
| Classes number dimension1 as on watchOS: 2.0.0, 2.0.1, 2.1.0, 2.1.1 | `a-four-classes` |
| Icon layer bitmaps and image sets share the sheets (they have the same scale, idiom and subtype) | `i-mixed`, `i-opaque2`, `visionos-whole` |
| The same growing packer places the members; the sheet sizes and rectangles equal the writer's | `a-sizes` (5 sizes, 150x146), all others |
| Key format gains dimension1 only for the icon or for a second sheet; BITMAPKEYS descriptors are unchanged (image: marker 4, idiom mask 0x100, dimension1 mask 1) | all probes |

## Writer

`visioncar.write_car` collects the layer and image set bitmaps, calls `watchcar.pack_bitmaps`, writes members with `member_csi` and sheets with `atlas_csi`, and packs the rendition keys after the sheets are known.

## Verification

- `python3 -I scripts/assets/visioncar.py --self-test` (cell `assets-visioncar-selftest`): step 3c compares the members, sheets, key format, facets and BITMAPKEYS with the probe cars: equal except the payload.
- CoreUI (workflow scope `payload234`, run 39706881959): `docs/research/artifacts/inix-311/visionos-atlas.car` (7 image sets, a colour set and the icon; 9 expected bitmaps, 9 matched, CoreUI errors 0). Evidence: `docs/research/artifacts/inix-311-coreui.json`.

## Gaps (shared with watchOS)

- Cut between sheets: fixed by 4.INIX-383 (`inix-383-atlas-cut.md`). `a-many` (95 equal 20 px bitmaps): actool puts 91 on the first sheet (222x222) and 4 on the second, the writer now too; compared in the self-test.
- Grey members: actool stores them as `GA8`, the writer as `ARGB` (`a-four-classes`); sheets and rectangles are equal.
