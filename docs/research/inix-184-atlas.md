# INIX-184: ZZZZPackedAsset atlas packing in the Linux watchOS Assets.car writer

Task: 4.INIX-184. Date 2026-10-18. x86-64 Linux, no Apple-side step: everything below is derived from the `actool` 24127 (Xcode 26.0, CoreUI 969) cars that are already committed in `examples/asset-oracle`. Nothing was loaded by CoreUI.

## 1. Result

**Verdict: partial.** `scripts/assets/watchcar.py` now packs small bitmaps into `ZZZZPackedAsset` atlases the way `actool` does. In all six `scripts/assets/parity141.py` cases every atlas member (layout 1003) and every sheet (layout 1004) is byte for byte equal to the `actool` rendition except the pixel payload and its length, and `KEYFORMAT` and `BITMAPKEYS` are equal too. The six sheets that occur (legacy full set 144x84 and 226x176; complication families 304x184 and 142x104; icon plus circular complication 144x122 and 226x176) decode to the same pixels as the `actool` sheets (section 5). The three cases with atlases are now equal in keys, layout and pixel format as well as in the atlas parts; before, they differed in the layout of every packed bitmap.

Not reproduced: the bytes of the payload (LZVN blocks here, deepmap2 or FSE blocks in `actool`), and two constants of the selection rule that could only be bracketed from the committed data (section 3). Both are open as follow-up rows (section 6).

## 2. How the rule was found

The committed oracle cars hold 57 atlas sheets (watchOS `w141-*`, `watchos-whole`; iOS, macOS, tvOS and visionOS `*-whole*`). For each sheet the layout 1010 TLV (`KLNI`) of every member gives its rectangle on the sheet and the key of the sheet it lives on. The decoded sheets (deepmap2 palette plane plus LZFSE, read with Apple's open-source `liblzfse` built locally, development only) show the pixels.

| Finding | Evidence |
|---|---|
| A member is a layout 1003 rendition with no pixel data. Its TLVs are 1001, 1003, 1010 (`KLNI`), 1004, 1006. The `KLNI` body is the magic, 0, x, y, width, height, the original layout 12, the byte length of the key list, 0, then (attribute, value) pairs of the non-zero attributes of the sheet key in attribute order and a zero pair. | all members; `scripts/assets/selftest_atlas.py` rebuilds them |
| A sheet is layout 1004 named `ZZZZPackedAsset-<scale>.<opaque>.<gray>-gamut0`. Its key has element 9, part 181, identifier 0 and dimension1 = the number of the atlas within one scale, idiom and subtype. Members keep dimension1 0 in their own key; the number sits only in the `KLNI` pairs. The CSI has TLVs 1001 (all zero), 1004, 1006 and 1007 (the row stride). | iOS, tvOS and watchOS cars |
| The `opaque` digit is 1 when every member pixel has alpha 255, the `gray` digit is 1 for GA8 members. The classes never share a sheet and take dimension1 in the order translucent before opaque, gray last. | iOS vectors and symbols against rasters, tvOS Top Shelf (GA8) |
| Packer: a growing binary tree of free nodes (Jake Gordon's `binpacking` GrowingPacker). Cells are (w + 2, h + 2); the root starts at the first cell, a new member goes to the first fitting node (right subtree before down subtree); if none fits the root grows right when `root.h >= root.w + w`, down when `root.w >= root.h + h`, otherwise right if the member fits the height, else down. | 54 of 57 sheets reproduce size and every rectangle exactly; the 3 others (tvOS app icon stack, visionOS stack) also hold actool's internal `ZZZZFlattenedImage` and `ZZZZRadiosityImage` renditions |
| Positions start at (2, 2) with y measured from the bottom; each member has a 1 px copy of its edge pixels around it; the sheet is the root plus 2, rounded down to even (a 273 px height is 272). | decoded sheets |
| Order: largest area first; ties by the rendition key in key-format order (dimension2 comes before the identifier). | macOS 2x sheet (dimension2), watch complications (identifier), tvOS 116x36 before 96x36 |
| Member selection: bitmaps of at most 36099 pixels (4.INIX-233; 189x191 packs, 190x190 does not); members share a sheet when scale, idiom and subtype agree; a class with fewer than two such bitmaps stays layout 12. | watch 55/88/100 px icons next to 196/216 px icons, lone 87 px 3x icon, the 203x203 complication, iOS lone `iphone.png` |
| Cut between sheets: a member joins the current sheet while the sum of (width + height) of the sheet's members stays within a budget; otherwise it starts the next sheet. | watch complications 3 + 5, iOS 3x icons 3 + 1, and no cut in any other group of the committed cars |

## 3. What is a bracket and not a measurement

- (superseded by docs/research/inix-233-atlas-limits.md, now 36099) `ATLAS_MAX_AREA = 32768`: 180x180 (32400 px) is packed, 196x196 (38416 px) is not; the 300x94 complication (28200 px) is packed, so the limit is on the area and not on one side. The true limit is somewhere in 32401..38415 and may be on another quantity that agrees on these samples (for example the shorter side, 180..195).
- (superseded by docs/research/inix-383-atlas-cut.md) `ATLAS_BUDGET = 800`: the sum of (w + h) over the members is 774 for the iOS 3x phone icons that stay together and 846 for the watch complications (730) plus the next member (116) that is cut; the budget is in 774..845. It is the simplest statistic found that separates all 54 reproducible sheets; the real criterion may be another one. The step is not explained by the geometry: the cut members would have fitted in free nodes of the sheet.
- The translucent and gray classes: the digit and the order come from the iOS and tvOS cars. The watch fixtures are all opaque, so the translucent path is an extrapolation, covered only by a self-test that states the expectation. Grayscale PNGs are written as ARGB here; `actool` stores them as GA8 (`Gray` in `assetutil`) and packs them on a separate sheet.

## 4. Code

`scripts/assets/watchcar.py`: `grow_pack`, `atlas_partition`, `atlas_pixels`, `klni`, `member_csi`, `atlas_csi`, `atlas_name` and `pack_bitmaps` are importable (the tvOS and visionOS writers can reuse them); `Cat.bitmap` collects bitmaps and `Cat.finish` decides per scale, idiom and subtype group what is packed. `KEYFORMAT` gains `dimension1` (token 8, after `dimension2`) when a second sheet of a group exists, and each `BITMAPKEYS` descriptor gains a dimension1 mask that reads 1 in every `actool` car.

`scripts/assets/parity141.py` reports `atlas_equal` and `atlas_renditions` and now fails when the atlas parts or the key format differ. `scripts/assets/selftest_atlas.py` (manifest cell `assets-atlas-selftest`) checks the packer and the cut against every committed oracle car, the six cases against the oracle, the sheet pixels, and the lone, oversize and translucent paths.

## 5. Checks

- `python3 -I scripts/assets/parity141.py ...`: six cases, `keys_equal`, `keys_layout_pixel_equal` and `atlas_equal` true in all (artifact `docs/research/artifacts/inix-184-parity.json`).
- `python3 -I scripts/assets/selftest_atlas.py` and `python3 -I scripts/assets/selftest.py`: pass.
- Development only, not in CI: the three cars with sheets were compiled, their sheets decoded with `liblzfse` (ours) and with `liblzfse` plus the deepmap2 palette (`actool`), and compared pixel by pixel: 6 of 6 sheets equal. The offline suite compares the sheet geometry and the bleed instead, because a bit-exact FSE decoder is not in the repository.

## 6. Gaps

- 4.INIX-233: measure the packable limit, the cut between sheets and the translucent and GA8 classes with `actool` probe catalogues on the macOS VM runner (`workflow_dispatch` only), then replace the two bracketed constants.
- 4.INIX-234 (done, `inix-234-deepmap2-fse.md`): the `actool` payload encodings (deepmap2 palette plane, FSE `bvx2`) and a pure-Python decoder; the sheet pixels are compared offline and the car reaches the `actool` byte size.
- 4.INIX-185 (done, `inix-185-watch-slots.md`): the 41mm, 45mm and 49mm slots; longLook has no actool slot.
- Loading by CoreUI was not tested.
