# INIX-018: asset catalogue compatibility

Task: 4.INIX-018. Date 2026-10-17. x86-64 Linux; the only Apple-side step is the manual `actool` oracle run on the sanctioned macOS VM runner (reference data, no build). Evidence: `docs/research/evidence/inix-018-evidence.json` (`evidence-v1`, generated from committed HEAD by `scripts/assets/make_evidence.py`). Nothing ran on a device.

## 1. Result

**Verdict: partial.** An open-source Linux compiler can already produce `Assets.car` for images, colours and the legacy app icon with the same CoreUI rendition keys, layouts and pixel formats as real `actool`. Most other cases do not match or fail. Byte-identical output was reached for no case.

- Prototype (section 5): `viraptor/actool` (MIT, Rust) compiled 11 iOS fixtures (scale and idiom image sets, JPEG, template image, six colour sets, the multi-size app icon) into one catalogue whose renditions are equal to the matching `actool` renditions by key, layout and pixel format (33 of 33, `docs/research/artifacts/inix-018-parity.json`). `xtool-org/AssetKit` (MIT, Swift) matches for image sets only; its colours use element 0 and part 0 where `actool` writes 85 and 217.
- Per-asset matrix over 43 fixture assets (section 4): viraptor writes 37 (keys equal 17, keys and layout equal 15), AssetKit writes 30 (keys equal 8, keys and layout equal 7). Gaps: dark and high-contrast appearance ids, size classes, gamut, memory and graphics variants, direction, PDF, SVG, data sets, symbol sets, single-size and dark/tinted icons, tvOS brand assets, watchOS and visionOS icons, complications, stickers, system colours.
- Reference: `actool` 24127 from Xcode 26.0 (17A324), CoreUI 970 (969 on tvOS, watchOS and visionOS). The runner has no Xcode 27, so Xcode 27 `actool` output is not compared (follow-up INIX-106).
- The CAR reader `scripts/assets/car.py` parses all 51 actool cars, plus cars from three public apps built with Xcode 26.x (CoreUI 972, 973 and 975, up to 518 renditions).
- The `runtime-unverified` column is "yes" for every row: no catalogue was loaded by CoreUI.

## 2. Method

1. `scripts/assets/make_fixtures.py` generates `examples/asset-fixtures` (deterministic, no third-party assets): five platform catalogues, a sticker catalogue and an Icon Composer `.icon`. `--self-test` is in CI.
2. `.github/workflows/actool-oracle.yml` (`workflow_dispatch`, `mac-vm-apple`) compiled each catalogue whole and each top-level asset alone with `actool`, and printed the `actool` log, `assetutil --info` JSON and base64 `Assets.car` into the job log (artefacts do not upload). `scripts/assets/extract_oracle.py` splits the log. Final run 39031122519 on branch `inix-018-assets`. Outputs: `examples/asset-oracle` (our own content compiled by `actool`; per-asset cars not committed, whole-catalogue cars are).
3. Pitfalls found on the way: one base64 line over about 100 KB and a step output above about 1.4 MB were cut from the job log (fixed by `fold` and one print step per group); single-size and dark/tinted icons need a deployment target of 18.0 for `actool`; icon PNGs must have the declared pixel size or `actool` reports "did not have any applicable content"; a symbol set needs the full SF Symbols template (guides for S, M and L).
4. `scripts/assets/car.py` reads BOM, `CARHEADER`, `KEYFORMAT`, `FACETKEYS`, `APPEARANCEKEYS` and `RENDITIONS` (key attributes and the CSI header: layout, size, pixel format). Rendition count equals the `assetutil` entry count for every car except visionOS solid image stacks (13 renditions, 9 listed by `assetutil`). Comparison drops the name hash `identifier`, atlas indexes (`dimension1`, `dimension2`) and zero-valued attributes (keyformat width differs between catalogues), and skips `ZZZZPackedAsset` atlas renditions.
5. `scripts/assets/matrix.py` compiles every asset alone with both Linux tools and compares with the oracle; `scripts/assets/parity.py` is the prototype check.

## 3. Fixture cases

| Row case | Fixture assets (`examples/asset-fixtures`) |
|---|---|
| Images, scales, idioms | `ios` `Image-Scales` (1x, 2x, 3x), `Image-Idioms` (iphone, ipad, universal), `Image-JPEG`, `Image-Template`, `Image-Slicing` (3-part cap insets) |
| Vectors | `Vector-PDF`, `Vector-PDF-Preserve` (preserves-vector-representation), `Vector-SVG`, `Vector-SVG-Dark`; macOS `Image-Mac-Template` |
| Colours | `Colour-SRGB`, `-P3`, `-Extended`, `-Gray`, `-Hex`, `-Idiom`, `-System` (named system colour), `AccentColor` (macOS) |
| Dark and high contrast | `Image-Appearances` (any, dark, high contrast, dark plus high contrast), `Colour-Dark`, `Colour-HighContrast` |
| App icons | `AppIcon-Legacy` (iPhone and iPad sizes and 1024 marketing), `AppIcon-Single` (single-size 1024), `AppIcon-DarkTinted` (iOS 18 dark and tinted), macOS `AppIcon`, watchOS `AppIcon` and `AppIcon-Legacy`, Icon Composer `icon/AppIcon.icon` (Xcode 26) |
| tvOS layered assets | `App Icon & Top Shelf Image.brandassets` with large and small image stacks of layers, top shelf and wide top shelf |
| Platform-specific variants | `Variant-Platforms` (universal, mac, tv, watch, car, vision idioms), `Variant-Gamut`, `Variant-SizeClass`, `Variant-Direction`, `Variant-MemoryGraphics`; `Image-TV`, `Image-Mac`, `Image-Watch`, `Image-Vision`, `Colour-TV`, `Colour-Mac`, `Colour-Vision` |
| Other | `Data-JSON.dataset` (with dark variant), `Symbol-Custom.symbolset`, watchOS `Complication.complicationset` (8 roles), visionOS `AppIcon.solidimagestack`, `stickers.xcstickers`, a namespaced folder |

## 4. Capability matrix

Columns: the Linux parser reads the `actool` output; AssetKit and viraptor/actool each write a catalogue (`no write` means no `Assets.car`), and the best level reached against `actool` for the same asset: `keys` equal rendition keys, `keys+layout` also equal CSI layout and pixel format. Byte-identical: none. Runtime-unverified: all rows.

| Case (fixture) | actool renditions | Parser reads oracle car | AssetKit | viraptor/actool |
|---|---|---|---|---|
| ios / AppIcon-DarkTinted.appiconset | 8 | yes | no write | no write |
| ios / AppIcon-Legacy.appiconset | 22 | yes | write, keys differ | keys+layout |
| ios / AppIcon-Single.appiconset | 4 | yes | no write | no write |
| ios / Colour-Dark.colorset | 2 | yes | write, keys differ | keys+layout |
| ios / Colour-Extended.colorset | 1 | yes | write, keys differ | keys+layout |
| ios / Colour-Gray.colorset | 1 | yes | no write | keys+layout |
| ios / Colour-Hex.colorset | 1 | yes | write, keys differ | keys+layout |
| ios / Colour-HighContrast.colorset | 4 | yes | write, keys differ | write, keys differ |
| ios / Colour-Idiom.colorset | 3 | yes | write, keys differ | write, keys differ |
| ios / Colour-P3.colorset | 1 | yes | write, keys differ | keys+layout |
| ios / Colour-SRGB.colorset | 1 | yes | write, keys differ | keys+layout |
| ios / Colour-System.colorset | 1 | yes | no write | no write |
| ios / Data-JSON.dataset | 1 | yes | write, keys differ | write, keys differ |
| ios / Image-Appearances.imageset | 4 | yes | write, keys differ | write, keys differ |
| ios / Image-Idioms.imageset | 3 | yes | keys+layout | keys+layout |
| ios / Image-JPEG.imageset | 1 | yes | keys+layout | keys+layout |
| ios / Image-Scales.imageset | 3 | yes | keys+layout | keys+layout |
| ios / Image-Slicing.imageset | 1 | yes | keys | keys |
| ios / Image-Template.imageset | 1 | yes | keys+layout | keys+layout |
| ios / Namespaced | no car (actool produced none) | n/a | n/a | n/a |
| ios / Symbol-Custom.symbolset | 15 | yes | write, keys differ | no write |
| ios / Variant-Direction.imageset | 2 | yes | write, keys differ | write, keys differ |
| ios / Variant-Gamut.imageset | 2 | yes | write, keys differ | write, keys differ |
| ios / Variant-MemoryGraphics.imageset | 2 | yes | write, keys differ | write, keys differ |
| ios / Variant-Platforms.imageset | 1 | yes | no write | keys+layout |
| ios / Variant-SizeClass.imageset | 4 | yes | write, keys differ | write, keys differ |
| ios / Vector-PDF-Preserve.imageset | 4 | yes | no write | write, keys differ |
| ios / Vector-PDF.imageset | 4 | yes | no write | write, keys differ |
| ios / Vector-SVG-Dark.imageset | 8 | yes | write, keys differ | write, keys differ |
| ios / Vector-SVG.imageset | 4 | yes | keys+layout | write, keys differ |
| macos / AccentColor.colorset | 1 | yes | write, keys differ | keys+layout |
| macos / AppIcon.appiconset | 13 | yes | write, keys differ | keys |
| macos / Colour-Mac.colorset | 2 | yes | write, keys differ | keys+layout |
| macos / Image-Mac-Template.imageset | 3 | yes | no write | write, keys differ |
| macos / Image-Mac.imageset | 2 | yes | write, keys differ | keys+layout |
| tvos / App Icon & Top Shelf Image.brandassets | 21 | yes | write, keys differ | no write |
| tvos / Colour-TV.colorset | 1 | yes | write, keys differ | write, keys differ |
| tvos / Image-TV.imageset | 2 | yes | keys+layout | write, keys differ |
| visionos / AppIcon.solidimagestack | 13 | yes (13 of 9 assetutil entries) | no write | no write |
| visionos / Colour-Vision.colorset | 1 | yes | no write | write, keys differ |
| visionos / Image-Vision.imageset | 1 | yes | no write | write, keys differ |
| watchos / AppIcon-Legacy.appiconset | 4 | yes | no write | write, keys differ |
| watchos / AppIcon.appiconset | 2 | yes | no write | write, keys differ |
| watchos / Complication.complicationset | no car (actool produced none) | n/a | n/a | n/a |
| watchos / Image-Watch.imageset | 1 | yes | keys+layout | write, keys differ |
| icon / AppIcon.icon (Icon Composer) | 20 | yes | no write (no `.icon` support) | write, keys differ (names equal, 10 of 20 renditions equal) |

Notes on the cells:

- `Image-Appearances`, `Colour-HighContrast` and `Colour-Idiom`: both tools write the renditions but use other `appearance` and `idiom` ids than `actool` (for example high contrast is appearance id 2 in `actool`; the tools collapse it).
- Platform other than iOS and macOS: viraptor writes the macOS keyformat (`size`, `layer`) where `actool` writes the iOS-style keyformat (`idiom`, `subtype`) for tvOS, watchOS and visionOS. AssetKit rejects the `vision` and `watch-marketing` idioms when it parses `Contents.json`.
- PDF: AssetKit has no PDF path. viraptor writes one rendition where `actool` writes four (vector plus three bitmaps), and with other scale ids.
- `Colour-Gray` (gray-gamma-22 components) fails in AssetKit (expects red, green and blue); `Colour-System` fails in both.
- Atlas packing: `actool` stores images as layout 12 when one asset is compiled alone and as layout 1003 plus `ZZZZPackedAsset` atlases in larger catalogues. Both tools behave like the large case; `parity.py` therefore compares against the whole-catalogue run.
- visionOS solid image stack: `assetutil` lists 9 of the 13 renditions that `car.py` finds.

## 5. Open-source tools

Pinned commits (all fetched 2026-10-17).

| Tool | Commit | Licence | Reads | Writes | Notes |
|---|---|---|---|---|---|
| [xtool-org/AssetKit](https://github.com/xtool-org/AssetKit) | `e763558b55fcbb5a443b1d7b2c6f0972d8bd14f7` (2026-05-25) | MIT | no | `.xcassets` to `Assets.car` (imageset PNG, SVG, JPG; colorset; appiconset PNG) | Swift library, built here with Swift 6.4.1 on Linux (driver `scripts/assets/prototype`). Needs `rsvg-convert` for SVG. Targets CoreUI 970. Aborts on the first unsupported `Contents.json` field, so one bad asset fails the catalogue |
| [viraptor/actool](https://github.com/viraptor/actool) | `e7a65f308dea3aa25cf885d2ae33a0caec4448bb` (2026-06-03, v2.2.4) | MIT declared in `Cargo.toml`; the repository has no LICENSE file | no | `.xcassets` and Icon Composer `.icon` to `Assets.car` and `.icns` | Rust, `cargo build --release` on Linux. Written largely by an AI assistant, clean-room by its own statement. LZFSE only; deepmap2 only through private macOS APIs. Targets macOS and iOS; has atlas packing |
| [iineva/bom](https://github.com/iineva/bom) | `6ae267192ee0fa282fba51ed086bec08f6355154` (2025-02-26) | none published (all rights reserved) | `Assets.car` decoder (Go, cgo LZFSE) | no | Builds on Linux; not exercised. Cannot be vendored |
| [bartoszj/acextract](https://github.com/bartoszj/acextract) | `df3b018d53cd4b684a5f6d63535dcc4156be1a97` (2019-04-28) | MIT | extracts and lists | no | Objective-C on private CoreUI; macOS only. Not run |
| [alexzielenski/ThemeEngine](https://github.com/alexzielenski/ThemeEngine) | not pinned | BSD-2-Clause | edits `.car` | yes | Objective-C on CoreUI; macOS only. Not run |
| [wstyres/carify-python](https://github.com/wstyres/carify-python) | `c66a84bbf2069690fa1d68f67837fa509b21e9f0` (2021) | none published | no | no | Builds an `.xcassets` folder and calls Apple's `actool`; not a CAR writer |
| Other `Assets.car` extractors found by search (`cartool`, `Assets.carTool`, `iOS-Images-Extractor`, `AssetsExtractor`) | not pinned | mixed or none | yes, on macOS | no | macOS apps; not run |

Format references: Timac, "Reverse engineering the .car file format" (2018) and `AssetKit/docs/coreui-970-format.md`. The latter matches what `car.py` reads (keyformat order, appearance ids, BITMAPKEYS, DWAR envelope).

Real third-party cars (`docs/research/artifacts/inix-018-real-cars.json`, hashes only, not committed): SwissKnife 0.3.1 iOS (MIT, CoreUI 973), MiniWatts 1.5.1 iOS (Apache-2.0, CoreUI 975, 25 renditions with `memory_class`), VisualDiffer 2.2.2-alpha.1 macOS (GPL-3.0, CoreUI 972, 518 renditions incl. SVG layout 1017). The keyformat attributes differ between these cars (for example `memory_class` in 975), so a compiler must follow the Xcode version. The Xcode 27 SDK extraction holds no `.car` file.

## 6. Prototype

`scripts/assets/parity.py` copies 11 iOS fixture assets into one catalogue, compiles it with viraptor/actool (`--platform iphoneos --minimum-deployment-target 18.0 --app-icon AppIcon-Legacy`) and compares with the whole-catalogue `actool` run: 33 oracle renditions, 40 in the tool output (7 are atlas packing), all 33 equal by facet name, key attributes, layout and pixel format. This is the 3.INIX-078 starting point: wrap viraptor/actool (or extend it) behind an `actool` command line. `scripts/assets/prototype` builds AssetKit as an alternative; it fails the colour keys.

Limits: compared by rendition keys and CSI header, not by bitmap payload or file bytes; the name hash `identifier` differs between writers and is not compared (AssetKit documents that it uses CRC32; `actool` uses another hash, which matters for SpringBoard lookups); `actool` for Xcode 27 is unavailable.

## 7. Unsupported or unverified cases

- No Linux writer: dark/tinted and single-size app icons (both tools), tvOS brand assets and image stacks (viraptor writes nothing; AssetKit differs), visionOS solid image stack, watchOS and visionOS icons, complications (`actool` itself wrote no car for the complication set without further options), stickers, symbol sets (viraptor), PDF (AssetKit), data sets with appearances, system colours.
- Written but different from `actool`: high contrast and dark appearance ids in some cases, size classes, display gamut, memory and graphics-feature variants, language direction, PDF and SVG vectors (viraptor), non-iOS idioms.
- Icon Composer `.icon`: `actool` accepts the generated layout (IconImageStack, IconGroup, gradients). viraptor writes the right names with different keys.
- Unverified: bitmap payload, loading on a device, Xcode 27 `actool` output.

## 8. Follow-ups

- INIX-105: evidence-v1 has no input kind for output captured on the sanctioned macOS VM runner, so reference data cannot be listed in `inputs`.
- INIX-106: done, see `docs/research/inix-106-actool-xcode27.md` (Xcode 27 `actool` oracle on the `apple-xcode27` runner).
- The compiler work itself stays in 3.INIX-078.

## 9. Reproduce

```
python3 -I scripts/assets/make_fixtures.py examples/asset-fixtures
gh workflow run actool-oracle.yml --ref main -f ref=<branch>   # then: gh run view RUN --log > log; extract_oracle.py log OUT
python3 -I scripts/assets/selftest.py
python3 -I scripts/assets/parity.py --fixtures examples/asset-fixtures --oracle examples/asset-oracle --viraptor <actool> --work <dir>
python3 -I scripts/assets/make_evidence.py <iNIX .data> docs/research/evidence/inix-018-evidence.json
```
