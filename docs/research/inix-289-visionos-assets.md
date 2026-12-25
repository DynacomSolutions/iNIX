# 7.INIX-289: visionOS image sets and colour sets in the actool stand-in

Row 7.INIX-289. Date 2026-10-19. Result: **partial.** The `actool` stand-in (`scripts/swiftbuild/standins/actool.py`) now accepts `--platform xros` and `xrsimulator`. It routes them to `scripts/assets/visioncar.py`, which writes the solid image stack app icon (7.INIX-149) and, new here, image sets and colour sets, alone or together with the icon. Before, the stand-in stopped with `unsupported platform 'xros'` (seen in the 7.INIX-216 run).

## 1. Reference

No new `actool` run was made. The reference is the visionOS whole-catalogue car already committed for 4.INIX-018 (`examples/asset-oracle/visionos-whole`, Xcode 26.0 (17A324), `actool` 24127, CoreUI 969), which holds `Colour-Vision`, `Image-Vision` and the icon, compiled with `--platform xros`. The `actool-oracle.yml` workflow reads its definition from the default branch, so a new scope cannot run before this PR merges (7.INIX-310).

## 2. What the oracle shows

| Item | Finding |
|---|---|
| Key format | with an icon: appearance, localization, scale, idiom, subtype, dimension1, identifier, element, part (9 tokens). The stand-in's viraptor/actool path writes a different, macOS-style format for `xros` (`size`, `layer` tokens, no idiom), so it cannot be used |
| Colour set | facet element 85, part 217, no idiom attribute; rendition key scale 1, idiom 8 (vision); layout 1009. The rendition is `RLOC` version 1, colour space 1 (sRGB), four doubles that are float32 values widened to double (0.2 reads 0.20000000298) |
| Image set | facet element 85, part 181, no idiom attribute; key scale 2, idiom 8; the file name is the rendition name; flags 0x10; BGRA |
| BITMAPKEYS | colour: marker 2, idiom mask 0x100; image: marker 4, idiom mask 0x100 |
| Partial Info.plist | unchanged for the icon (`CFBundleIcons` with the plain icon name); empty without an icon |

## 3. What is written

- `.imageset` with one PNG entry, idiom `vision`, scale `2x`; `.colorset` with one sRGB entry, idiom `vision`. Any other idiom, scale, colour space, appearance variant, extra entry or attribute fails with `PATH: error: ...` and nothing is written. Namespaced folders are rejected like other folders.
- The icon is written only when `--app-icon` names it; image sets and colour sets are always written.
- The stand-in rejects `--include-all-app-icons`, `--complication` and asset symbol generation for visionOS.

## 4. Verification

`python3 -I scripts/assets/visioncar.py --self-test` (cell `assets-visioncar-selftest`) now also compiles `Colour-Vision` and `Image-Vision` and compares with the oracle car: key format (without dimension1 when there is no icon), appearances and facet attributes equal; the colour rendition equal **byte for byte**; the image rendition equal in key, name, pixel format, scale and flags, and its pixels decode to the PNG. `scripts/swiftbuild/standins/selftest.py` (cell `swiftbuild-standins-selftest`) runs the stand-in for `xros` and `xrsimulator` with and without the icon, and its refusals.

## 5. Gaps

| Gap | Row |
|---|---|
| The oracle has only a whole catalogue with an icon. A catalogue without an icon is written with an 8-token key format (no dimension1) by analogy with the other platforms; no `actool` car confirms it. The oracle capture needs a workflow scope on the default branch | 7.INIX-310 |
| actool packs image bitmaps into `ZZZZPackedAsset` atlases (layouts 1003 and 1004) when a catalogue holds several; the writer stores layout 12, which is what `actool` writes for an asset compiled alone (4.INIX-141) | 7.INIX-311 |
| `scripts/watch-vision-probes/run.py` still compiles no visionOS catalogue (a recorded gap cell); using the writer there needs a toolchain run and a matrix regeneration | 7.INIX-312 |
| Loading by CoreUI, Xcode 27 `actool` output, texture renditions, deepmap2 | 7.INIX-238, 4.INIX-106, 7.INIX-237 |
