# INIX-141: watchOS app icons and complication asset sets on Linux

Task: 4.INIX-141. Date 2026-10-17. x86-64 Linux; the only Apple-side step is the manual `actool` oracle run on the sanctioned macOS VM runner (reference data, no build). Evidence: `docs/research/evidence/inix-141-evidence.json` (`evidence-v1`, generated from committed HEAD by `scripts/assets/make_evidence_141.py`, validated against `schemas/evidence-v1.schema.json`, reference runs listed under `oracles`). Nothing ran on a device and no catalogue was loaded by CoreUI.

## 1. Result

**Verdict: partial.** A Python writer, `scripts/assets/watchcar.py` (standard library only), now produces `Assets.car` for the watchOS single-size 1024 app icon, the legacy per-size watch app icon and the complication set with its eight families, and the INIX-078 `actool` stand-in calls it for `--platform watchos` and `watchsimulator`.

- Against `actool` 24127 from Xcode 26.0 (CoreUI 969) the rendition keys, facet names, key format, appearance table and partial Info.plist are equal in all six compared cases (`docs/research/artifacts/inix-141-parity.json`). Layout and pixel format are also equal in three of them. In the other three the only difference is that `actool` packs some bitmaps into `ZZZZPackedAsset` atlases (layouts 1003 and 1004) and the writer stores every bitmap as layout 12, which is what `actool` itself writes when an asset is compiled alone.
- **Byte identity was not reached** in any case: the header strings name this writer, bitmap payloads are LZFSE stored blocks (`actool` compresses icons with LZFSE and complications with deepmap2), there is no atlas packing and the block allocation order of the key and value pairs differs. A 1024 icon therefore costs about 4 MB in the car where `actool` writes about 3 KB.
- `examples/watchos-lab` has an `Assets.xcassets` (single-size icon, four complication families). The INIX-035 build script runs the stand-in on it and the watch apps in the standalone, companion and independent bundles carry the car and the partial plist keys. The INIX-022 checker now verifies that `Assets.car` parses and that the icon and complication names in `Info.plist` exist in it; it passes the lab bundles and rejects a bundle whose names are absent (section 6).
- Missing required icon, unsupported complication family, unlisted watch icon size, wrong pixel size, missing image and unsupported asset types are rejected with `PATH: error: ...` and nothing is written.
- Runtime is unverified everywhere.

## 2. What `actool` does (oracle run)

`actool-oracle.yml` gained a `watch141` job (`scope=watch141`) that compiles the new fixtures `examples/asset-fixtures/watchos-icons.xcassets` and the 018 watchOS catalogue with `--platform watchos --target-device watch --minimum-deployment-target 10.0`. Run 39044309732 on branch `inix-141-watch-icons`, Xcode 26.0 (17A324), `actool` 24127; outputs split by `scripts/assets/extract_oracle.py` into `examples/asset-oracle/w141-*` (host paths and runtime library noise removed from the logs). One run of the three allowed was used. All nine invocations exit 0.

| Finding | Detail |
|---|---|
| Complications need `--complication NAME` | 018 saw no car for the complication set because the option was missing. With it `actool` writes the car and the partial plist key `CLKComplicationDefaultImagesAssetName`. Without the option the set is ignored |
| App icon plist | `CFBundleIcons` / `CFBundlePrimaryIcon` / `CFBundleIconName` = the icon name, for single-size and legacy sets |
| Complication car | one facet per imageset named `<Set>/<Imageset folder>` (for example `Complication/Extra Large`), element 85, part 181, idiom 5, scale 2, flags 0x10; the pixel sizes are 2x sizes of the 018 fixture; deepmap2 compression |
| Single-size icon | facet part 220; one multi-size rendition (layout 1010, part 218) holding one entry (1024, 1024, index 1) and one image rendition (dimension2 1); lzfse |
| Legacy icon | one layout 1010 rendition per (idiom, subtype) that lists `(width pt, height pt, index)` entries, one image rendition per file; the index (key attribute dimension2) counts the distinct (role, subtype) groups of `Contents.json` in file order, so 2x and 3x of `companionSettings` share index 3; the 1024 marketing icon has idiom 6 |
| Subtypes | 38mm 320, 40mm 340, 42mm 384, 44mm 390; `appLauncher` 38mm and `companionSettings` have subtype 0; `27.5` points is stored as 27 |
| Missing marketing icon | only a warning (`A 1024x1024 App Store icon is required for watchOS apps`), exit 0, car written. The writer is stricter and rejects it |
| Partial legacy set | companion settings and marketing only: compiles without further warning. Every legacy set also prints `Failed to generate flattened icon stack` (not for single-size) |
| Deployment target | 7.0 and 10.0 give equal complication keys |
| BITMAPKEYS descriptor | per facet; 48 or 52 bytes depending on the key format width: `[1, 0, 4n+4, n, ~0, 1, kind, idiom mask, subtype mask, (dimension mask), ~0, ~0, ~0]` with kind 4 (image), 2 (single-size icon) or 14 (legacy icon); the masks are the sets of idioms, subtype slots (0, 320, 340, 384, 390 are bits 0, 8, 9, 13, 14) and index values used |
| Containers | leaf pages are padded to 4096 plus the inline key bytes when all keys of a tree have one length; trees list their keys inline in that case; rendition keys sort as little-endian byte strings; block 1 starts at file offset 512 |
| Name identifier | the 16-bit hash of 4.INIX-018 (`name_hash`) reproduces all measured identifiers |

## 3. The writer

`scripts/assets/watchcar.py` (about 300 lines): PNG decoder (8-bit grey, RGB, RGBA), premultiplied BGRA rows padded to 32 bytes, CSI headers with the TLV set of 4.INIX-018, layouts 12 and 1010, BOM container with `CARHEADER`, `RENDITIONS`, `FACETKEYS`, `APPEARANCEKEYS`, `KEYFORMAT`, `EXTENDED_METADATA` and `BITMAPKEYS` in `actool`'s block order. CLI: `watchcar.py CATALOGUE... --compile DIR [--app-icon N] [--complication N] [--platform watchos|watchsimulator] [--output-partial-info-plist F]`.

- Supported: universal single-size 1024 icon (platform watchos, no appearances), legacy icons with the nine (role, subtype) slots in section 2 plus the marketing icon, complication roles `circular`, `extra-large`, `modular`, `utilitarian`, `graphic-bezel`, `graphic-circular`, `graphic-corner`, `graphic-large-rectangular`, image sets with idiom `watch` at 2x. Only the sets selected by `--app-icon` and `--complication` are compiled.
- Pixel payload: LZFSE stored blocks (`bvx-`) in the chunked (`KCBC`, two chunks) or plain `MLEC` frame that `actool` uses; the reference LZFSE decoder (Apple's open source C code, built locally, not part of the repository) decodes all 38 bitmaps of five writer cars and the 9 LZFSE bitmaps of three `actool` cars, which also confirmed the chunk layout and the 32-byte row stride read from `actool`. The size at which `actool` switches from the plain to the chunked frame is not known (58 px plain, 87 px chunked); the writer uses 16 KiB of pixels.
- Rejected before anything is written: marketing icon missing, image missing, wrong pixel size for an entry, size or subtype outside the table (41mm, 45mm and 49mm are measured, see inix-185-watch-slots.md; longLook has no actool slot; 3x appLauncher and others were not measured), dark, tinted or other appearances, other idioms, colour sets and every other folder type, complication roles other than the eight, complication images that are not image sets, damaged PNGs, 16-bit or interlaced PNGs.

## 4. Comparison with `actool`

`scripts/assets/parity141.py` compiles six fixture selections and compares them with the committed `actool` cars with `scripts/assets/car.py`.

| Case | actool renditions | Writer renditions | Keys | Keys, layout, pixel format | Partial plist |
|---|---|---|---|---|---|
| legacy-partial (companion settings 2x, 3x, marketing) | 5 | 5 | equal | equal | equal |
| legacy-full (ten sized icons, marketing) | 19 | 17 | equal | differs: atlas members are layout 1003 in `actool` | equal |
| single-size-with-image (018 `watchos-whole`) | 3 | 3 | equal | equal | not captured in 018 |
| complication-circular | 1 | 1 | equal | equal | equal |
| complication-eight-families (with single-size icon and image set) | 13 | 11 | equal | differs: atlas members | equal |
| icon-and-complication | 20 | 18 | equal | differs: atlas members | equal |

The renditions that the writer lacks are the `ZZZZPackedAsset` atlas renditions (two per catalogue); the atlas member images are present as layout 12 renditions with identical keys. In the three equal cases the writer's block layout is also equal except for the header strings, the order of the key and value block pairs of `RENDITIONS` and the compressed payloads.

## 5. Stand-in, lab and checker

- `scripts/swiftbuild/standins/actool.py`: `--platform watchos` and `watchsimulator` go to `watchcar.compile_catalogues`; `--complication` is a new known option (rejected outside watchOS); symbol generation is rejected for watchOS (Swift Build asks for it when a target has an asset catalogue; the symbol files for watch image sets are not written); the partial plist and dependency files are written as for iOS. All other platforms behave as in 4.INIX-078.
- `examples/watchos-lab/Assets.xcassets` (generated by `make_fixtures.py --lab`, checked in `make_fixtures.py --self-test`): `AppIcon` single-size, `Complication` with circular, modular, utilitarian and graphic-circular.
- `scripts/watchos-lab/build.py` runs the stand-in per watch platform and minimum OS, passes `Assets.car` and the partial plist to `bundle_specs`, and records the commands and outputs in the evidence of INIX-035. The full build (`systemd-run` limits as in INIX-035, six targets) ran again from committed HEAD: three stand-in runs exit 0 (watchOS 10.0 for arm64_32, watchOS 26.0 for the arm64 device slice that the compiler clamps, watchsimulator 10.0), the standalone bundles pass 40 checks (were 37), the companion and independent bundles 62 (were 59), the companion IPAs 66 (were 62), and the new negative `neg-embed-icon-name-not-in-assets-car` is rejected. `docs/research/evidence/inix-035-evidence.json` was regenerated; its `resource_processing` stage is now `pass`, and the INIX-141 gap is gone from `examples/watchos-lab/coverage.json`.
- `scripts/bundle/check.py` (INIX-022): when a bundle holds `Assets.car` it must parse with at least one rendition; `CFBundleIconName` of the primary icon must be an app icon facet (part 220); `CLKComplicationDefaultImagesAssetName` must have facets below `<name>/`. Bundles without `Assets.car` keep their previous check counts.

## 6. Negatives

| Negative | Result |
|---|---|
| legacy set without the marketing icon | `required 1024x1024 watch-marketing icon` |
| complication role `graphic-extra-large` | `unsupported complication family 'graphic-extra-large'` |
| icon image missing from disk | `image 'appLauncher-40mm-88.png' is missing` |
| subtype 45mm in the stand-in | `unsupported watch icon entry` |
| 512 px image for the 1024 icon, 100 px image for a 172 px slot | `the entry needs 1024x1024` / `172x172` (self-test) |
| colour set, dark appearance, unknown icon or set name, damaged PNG, symbol generation | each rejected (self-test) |
| watch app Info.plist naming an icon or complication set that is not in `Assets.car` | checker: `is an app icon in Assets.car`, `has images in Assets.car`; device and simulator families (self-test and 035 build) |

## 7. Limits and unverified

- No bitmap was loaded by CoreUI; the stored LZFSE blocks and the missing atlas are valid by the format as read from `actool` output, not proven on a device. Xcode 27 `actool` is not compared (INIX-106).
- Only the sizes in section 2 were measured. The newer watch sizes, dark and tinted watch icons, localized complication images and 3x complication images are not written. INIX-157 added LZFSE (LZVN block) compression, which cut the lab car from about 4.6 MB to 63 KB; atlas packing was added by INIX-184 (`docs/research/inix-184-atlas.md`; the atlas differences described in sections 1 and 4 no longer apply), the remaining sizes (INIX-185) are open.
- The `actool` pixel size rules for complication images were not tested (the fixture uses the sizes `actool` reported in 018); the writer does not check them.

## 8. Reproduce

```
python3 -I scripts/assets/make_fixtures.py --self-test
gh workflow run actool-oracle.yml --ref <branch> -f ref=<branch> -f scope=watch141     # then: gh run view RUN --log > log; extract_oracle.py log OUT
python3 -I scripts/assets/selftest.py
python3 -I scripts/assets/parity141.py --fixtures examples/asset-fixtures --oracle examples/asset-oracle --work DIR --out parity.json
python3 -I scripts/swiftbuild/standins/selftest.py
python3 -I scripts/watchos-lab/selftest.py
python3 -I scripts/assets/make_evidence_141.py <iNIX .data> docs/research/evidence/inix-141-evidence.json
```
