# 4.INIX-503: Icon Composer `.icon` output of the Linux iOS actool writer

Date 2026-10-28. Verdict: the iOS writer (`scripts/assets/watchcar.py`, new `scripts/assets/iconcar.py`) now compiles an Icon Composer bundle into the 20 icon renditions of actool, in both output modes (Xcode 26.0 and Xcode 27.0). Every rendition except the three flattened 1024 px icon images is byte-equal to actool's (the fixture plus 74 probe bundles in each mode). The flattened images have the right key, layout, size, pixel format and encoder but not Apple's pixels, so **the car is not byte-equal to Xcode's, and it cannot become byte-equal without Apple's renderer**.

## 1. Gaps first

1. **Flattened icon images (the pixels).** actool renders the three 1024 px images (light `UIAppearanceAny`, `UIAppearanceDark`, `ISAppearanceTintable`; each for phone and pad) with IconServices: a lit glass edge around the whole canvas, specular highlights and shadows on the layers, translucency, the dark gradient. `iconcar.render` only composites fill and layers. Sizes differ (the fixture: stand-in 41144 bytes against 4727992 in Xcode 27 and 280264 in Xcode 26). Pixel agreement of the stand-in with Apple's images of the fixture in Xcode 27: light 212966 of 1048576 pixels equal (946888 within two levels per channel, largest channel difference 157), dark 46260 (680373, 118), tinted 685063 (1047674, 84). Exactly equal today: in Xcode 26 the tinted image of an icon without layers (all black; the 5 `fillonly-*` probes whose image is under 2048 bytes in the log). Xcode 27 lights that image too (484488 bytes for a layerless icon). The encoders are Apple's: given actool's own pixels and file names, the fixture car is byte-equal in every rendition (section 4), so what is missing is the render and nothing else. Follow-up row: render IconServices' glass lighting (read `IconServices` from the dyld cache of the public Cirrus image with `scripts/sdk/dyldcache.py`; not started, the shader chain is large).
2. **Two properties of actool make "byte-equal to Xcode" undefined beyond the pixels** (found with the probes, section 3):
   - the random file names of the flattened images (`AppIcon1024x1024_UIAppearanceAny_<UUID>-<pid>-<counter>.png`) change from run to run, so no two actool runs give the same bytes; `iconcar.random_name` makes up the same shape from a hash of the bundle;
   - the BOM block allocation order of the `APPEARANCEKEYS` pairs (four fixed names) differs between actool runs on the same machine (`UIAppearanceDark, ISAppearanceTintable, UIAppearanceAny, UIAppearanceLight` in one probe, `UIAppearanceAny, UIAppearanceDark, ISAppearanceTintable, UIAppearanceLight` in another; four different orders in four cars). That settles the open question of 4.INIX-498 (gap 1): the allocation order of the key/value blocks is not a deterministic function of the content, so no hash can reproduce it. The writer keeps its fixed order; the tests compare trees, not block numbers.
   - the part of the `AppIcon` facet is 245 (stack) in the oracle fixtures and in some probes, 220 in others (51 of 86 probes in Xcode 26, 41 of 85 in Xcode 27; `fill-lingrad` and `fill-lingrad-orient` differ by one JSON key that does not reach the car and still disagree). The writer writes 245.
3. **Loose icon files.** actool writes `AppIcon60x60@2x.png` (120 px) and `AppIcon76x76@2x~ipad.png` (152 px) next to the car and lists them in the partial `Info.plist` (`CFBundleIconFiles`). The writer lists the names (the plist equals actool's) but does not write the PNGs: they are Apple's downscale of the flattened image.
4. **Keys that actool accepts and the writer refuses** (a clear error instead of a guess): `fill-specializations`, `image-name-specializations`, `glass-specializations`, `opacity-specializations` in the probe schema (actool 24127 compiled the probes to the same car as without the key, so the schema read by actool is not the one probed; `UNMODELLED` in `selftest_icon503.py` lists the 12 probes), a group scale together with a translation, other layer fills than a solid one, other fill kinds than `solid`, `automatic-gradient`, `linear-gradient` with two colours and the three system names.
5. **Large colour layer images.** A layer image over 200000 px with more than 256 colours (probe `img-full`, 1024 px) needs actool's lossy colour deepmap2 form (`2 1 10 4`), which `watchcar.mlec` does not build for big images (shortcut of 7.INIX-440): same size, other payload bytes.
6. **iOS only.** The macOS, watchOS, tvOS and visionOS writers do not take `.icon` bundles; the whole-catalogue run `ios-whole-iconcomposer` also holds the other iOS assets of the fixture catalogue, which the iOS writer refuses as before (its rendition count of 100 is not reproduced; the 20 icon renditions are).

## 2. What is written

For `actool --app-icon AppIcon ... Assets.xcassets AppIcon.icon` (the bundle is an input of its own, `--platform iphoneos`, 26.0): per bundle

| Rendition | Layout | Key (appearance, idiom, dimension2, part) | Notes |
|---|---|---|---|
| `AppIcon_Assets/Color-N` | 1009 `RLOC` | 0, 0, 0, 217 | spaces: srgb 1, gray gamma 22 2, display-p3 3, extended srgb 4, extended gray 6; three decimals kept, stored as doubles of float32 |
| `AppIcon_Assets/Gradient-N` | 1021 `ARGG` | 0, 0, 0, 247 | stop count, `count - 1`, 0, start x/y, end x/y (default 0.5, 0 to 0.5, 1), per stop its position (index as float) and the colour name |
| `AppIcon_Assets/<image stem>` | 12 `image.png` (flags 16, palette forms) or 9 `image.svg` | 0, 0, 0, 181 | one per image file; GA8 for grey images; SVG: `DWAR`, 1, length, one LZVN block |
| `AppIcon/Group` (`Group 2`, ... or the group's `name`) | 1020 `IconGroup` | dark 1, light 4, tinted 10; 0; 0; 246 | one per group with layers and per appearance; TLV 1012 (position, size, blend, opacity, key of each layer, last layer first), 1020 (glass flag, fill colour name), 1021, 1022 (Xcode 27) |
| `AppIcon` | 1010 multi-size | 0; phone 1, pad 2; 0; 218 | `1024x1024 index 1` |
| `AppIcon.iconstack` | 1019 `IconImageStack` | dark 1, light 4, tinted 10; 0; 0; 245 | fill entry (colour 217 or gradient 247), then the groups last to first; TLV 1012, 1020 (lighting 2 individual / 0 combined, blur), 1021 (specular, translucency, shadow kind 0 none, 2 layer colour, 3 neutral, shadow opacity), 1022 (Xcode 27), 1005 `public.layeredimage` |
| `AppIcon1024x1024_<appearance>_<random>.png` | 12 | 0 / 1 / 10; phone and pad (the same CSI); 1; 220 | ARGB LZFSE in thirds (341 + 341 + 341 + 1 rows, both modes); Xcode 26: GA8 (stride 2048) when the picture is grey; display-p3 fills add a gamut-1 image (key attribute 24, colour space 4) |

Rules read from the probes (all equal to actool's bytes in the 74 compiled probes, both layers of detail):

- Colour numbering: `Color-1` is extended grey white (the fill of an icon without `fill`); the light fill comes next (its colours, then its gradient), then the dark fill (always the system dark gradient, grey 0.192 to 0.078); colours are shared by value, gradients are not (`fill-system-dark` writes two identical gradients). A layer `fill` colour is numbered last.
- The tinted stack uses the light fill; the dark stack the system dark gradient whatever `fill` says.
- Layer position: centre of the 1024 canvas plus the translations of group and layer (added), size = image size times the product of group and layer scale; a hidden layer or group has opacity 0 and glass flag 0; the glass flag defaults to true; group `opacity` and `blend-mode` go into the stack entry, layer ones into the group entry. Blend ids: normal 0, multiply 1, overlay 3, soft-light 8, hard-light 9, plus-darker 26, plus-lighter 27, screen/darken/lighten 0; actool 24127 refuses color, color-burn, color-dodge, difference, exclusion, hue, luminosity and saturation ("A BlendMode must be one of ...", exit 0 and no car) and a gradient with other than two colours ("Linear gradients require exactly 2 colors"); the writer refuses the same.
- A group without layers leaves no rendition and no facet. The facet of a group is `AppIcon/<name>`, default `AppIcon/Group`, `AppIcon/Group 2`, ...
- Unknown JSON keys are errors; `supported-platforms` is read and ignored (probes `platform-*`: no change to the car).

The `AppIcon` facet and the facets of the assets are in the BITMAPKEYS tree with marker 2, idiom mask 7 (`AppIcon`) or 1, subtype 1, dimension mask 3 or 1; the key format has dimension2 (and the display gamut, attribute 24, when a display-p3 fill adds the wide gamut image). The appearances tree lists the four icon appearances.

## 3. Xcode 27.0 against Xcode 26.0 (the mode switch)

The mode 27 differences found by the probes (actool 25098 run 40713098721 against 24127 runs 40713130377 and 40718414496; the same 96 bundles):

| | Xcode 26.0 | Xcode 27.0 |
|---|---|---|
| system gradients | `Gradient-N`, one per use (`fill-system-dark` writes two equal ones) | named by role, once per car: `AppIcon_Assets/system-light` (fill `automatic` or `system-light`) and `AppIcon_Assets/system-dark`; other gradients keep `Gradient-N` counting only themselves; colours are still numbered the same |
| flattened images | ARGB, GA8 (stride 2048) when the picture is grey | ARGB always (3 chunks of 341 rows and one of 1) |
| display-p3 fill | extra wide gamut image of the light picture (key attribute 24, colour space 4) | none |
| hidden layer or group | kept, opacity 0, glass flag 0 | dropped before the groups are numbered and the images written |
| default translucency (key missing) | 0.5 | 0.3 |
| blend ids screen, darken, lighten | 0 | 2, 4, 5 (the other ids are the same) |
| unsupported blend mode | exit 0, no car, "A BlendMode must be one of ..." | exit 255, same message |
| TLV 1022 in stack and group | none | 8 + 12 n bytes (`watchcar.stack_tail`), CoreUI 1010 header strings |
| layerless tinted picture | black | lit edge, 484488 bytes |

The `AppIcon` facet part and the random names behave as in Xcode 26. The probe `base` of the Xcode 27 run lost its text blocks in the job log (the start of the step log was cut off), so the Xcode 27 evidence file has 95 probes; the fixture covers `base`.

## 4. Tests, both modes

`python3 -I scripts/assets/selftest_icon503.py` (manifest cells `assets-icon503-selftest` and `...-xcode27`, 9 tests, about 5 minutes; one is skipped in mode 27, see section 3):

- `Fixture`: the fixture bundle against the 20 icon renditions of `ios-whole-iconcomposer`; given actool's pixels and file names every rendition is byte-equal, facets equal (the `AppIcon` part aside), partial plist equal; with the stand-in pixels key, layout, size and pixel format stay equal.
- `Probes`: the 96 probe bundles of `make_icons_503.py` against the packed actool runs (`examples/asset-oracle/icon503` 96 probes, `examples/asset-oracle-xcode27/icon503` 95): 74 compile in each mode, every non-flat rendition is byte-equal (key, CSI header, TLVs, payload hash; `img-full` payload excepted, gap 5); the 10 that actool refuses and the 12 `UNMODELLED` ones raise `CarError`. The layerless tinted picture is byte-equal in mode 26.
- `Unsupported`: unknown keys are refused; output is deterministic.

## 5. Reproduce

    gh workflow run actool-oracle.yml --ref <branch> -f ref=<branch> -f scope=icon503 -f runner=xcode27 -f groups="base"    # runner=xcode26 for Xcode 26.0
    gh run view RUN --log > log; python3 -I scripts/assets/extract_oracle.py log OUT
    python3 -I scripts/assets/make_evidence_503.py OUT examples/asset-oracle-xcode27/icon503/probes.json.gz
    python3 -I scripts/assets/watchcar.py AppIcon.icon --compile OUT --platform iphoneos --app-icon AppIcon --minimum-deployment-target 26.0 [--xcode 27]
