# 7.INIX-460: actool `.textureset` writer on Linux

Row 7.INIX-460. Date 2026-10-25. x86-64 Linux plus the `mac-vm-apple` runner (macOS 26.5, Xcode 26.0 (17A324), `actool` 24127, CoreUI 969 and 970).

## 1. Result

**Verdict: partial, with the container exact.** `scripts/assets/texturecar.py` writes `Assets.car` for catalogues that hold texture sets, for macOS, iOS, watchOS, tvOS and visionOS (device and simulator). Compared with 46 `actool` cars (`examples/asset-oracle/t460`, 2 164 mip renditions, 410 metadata renditions; evidence `docs/research/artifacts/inix-460-textures.json`, made by `scripts/assets/make_evidence_460.py`):

| Part | Linux against `actool` |
|---|---|
| BOM blocks (header, key format, facets, bitmap keys, extended metadata), rendition keys and their order, tree geometry | byte for byte equal in all 46 cars |
| Layout 1007 metadata renditions (header, TLVs, `RTXT` data) | byte for byte equal, 410 of 410 |
| Layout 1008 level renditions: header, TLVs, MLEC framing (raw, one LZFSE stream, chunk row counts) | equal, 2 164 of 2 164 (the chunk rule is a size rule, section 4) |
| RGBA8 level pixels (1 640 renditions) | 840 equal. 98.5 % of the 6.38 million bytes are equal, the rest differ by one level (two in 4 % of the dark bytes of 8 by 6 textures), see section 3 |
| LZFSE streams where the pixels are equal | 812 of 840 byte for byte equal (the others are very repetitive data; `lzfse.py` picks other matches) |
| ASTC 4x4 payload (APPLE2, 524 renditions) | not byte equal and cannot be (another encoder); decode-level comparison in section 5 |

Level 0 of a colour texture is exact for every (value, alpha) pair (table `texture_tables.py`, 65 536 pairs measured), the data interpretation is exact for the macOS probes, and every generated mip level is within one level except the cases named in section 3. So the row's "byte-equal RGBA8 plus mip chain" is met for the container and level 0, and **not** for the filtered mip pixels of colour textures: about 1.5 % of their bytes are one level off (Apple's float32 conversion noise is not reproduced). Follow-up row proposed in section 6.

The stand-in `actool` (`scripts/swiftbuild/standins/actool.py`) no longer refuses `.textureset`: a catalogue of texture sets is compiled by `texturecar.py` on iphoneos, iphonesimulator, macosx, watchos, watchsimulator, xros and xrsimulator. A catalogue that mixes texture sets with image sets, colour sets or icons is refused (`unsupported asset type '.imageset'`), as is asset symbol generation with texture sets. Test: `test_actool_texture_sets`; manifest cells `assets-texturecar-selftest` and `assets-astc-selftest`.

## 2. What `actool` writes (measured)

Probe catalogues: `scripts/assets/make_oracle_460.py` (23 catalogues); runs of `actool-oracle.yml` scope `texture460`: 40174781908 (first batch) and 40179705916 (second batch: premultiplication table, chunking, realistic content, entry keys). A third run, 40191501518, was dispatched by mistake by a retry loop after a GitHub rate limit and cancelled before it started.

- **Layout.** `Name.textureset/Contents.json` (properties `interpretation` `color`|`data`, `origin` `top-left`|`bottom-left`, `textures` entries with `idiom`, `filename`, optional `pixel-format`) and `Name.mipmapset/Contents.json` (`levels`: `base`, `mipmap-level-N`). Unknown set properties are ignored by `actool` except as noted; `appearances` and a `pixel-format` in the properties have no effect. An entry for an idiom of another platform leaves no car at all (exit 0). On macOS the entry idiom does not appear in any key.
- **Renditions.** Per set, idiom and graphics class: one layout 1007 rendition (part 0; CSI name = set name, TLV 1014 = (0, interpretation 2 colour / 0 data, 1 when the base image is opaque), `RTXT` data: pixel format 70 RGBA8 Unorm, 71 RGBA8 sRGB, 186 ASTC 4x4 sRGB, 204 ASTC 4x4, level count, then the key of level 0 and of each further level as (attribute, value) pairs in the order element, part 181, dimension2, scale, identifier, idiom, graphics class) and one layout 1008 rendition per level (part 181, dimension2 = level, CSI name = file name, TLV 1007 = row bytes). iOS, tvOS and visionOS: classes none, APPLE1 (equal RGBA8) and APPLE2 (ASTC); macOS and watchOS: none only; a texture entry with `pixel-format` has no classes. The key format has the graphics class token only when some rendition has a class. A grey source (grey colour type, or red = green = blue everywhere) makes the 1008 headers say GA8 and colour space 2; the data stays RGBA8.
- **Levels.** Floor halving to 1 x 1. A given level of the right size replaces the generated one; a generated level is filtered from the last given level (not from the previous level) and takes the file name of the last level entry at or below it. A given level of the wrong size is accepted by `actool` with a result not reproduced: refused here.
- **Storage.** Rows are stored bottom up (`origin` `top-left`, default) or in file order (`bottom-left`). Raw below 4 096 bytes of row bytes times height (for ASTC too), else LZFSE. RGBA8 levels from 16 KiB in chunks of floor(h / n) rows (n = 2 up to about 20 KB, else 3; two at most on watchOS); ASTC never chunked.
- **Pixels.** Colour: premultiplied in **linear** light, stored sRGB encoded through the **same curve for alpha too**; with `pixel-format`: linear premultiplied RGBA8 Unorm; data: the straight bytes (iOS family: texels with alpha below 255 go through premultiplication and back). PNG: 16 bit rounded, grey and palette expanded; `gAMA` 1.0 means linear pixel values; other gamma, ICC and tRNS refused.
- **Mip filter.** Lanczos with a = 5 stretched by the scale in linear light (colour) or on the bytes (data, rounded), edge pixels repeated, weights normalised; the output sample centre is `(i + .5) / ratio - .5` in float32 with ratio = float32 destination / source, its fraction quantised to 64 / 2^round(log2 scale) steps per source pixel, rounded to nearest along x and down along y. Colour outputs are the floor of the sRGB encoding. Found with impulse, checker, halves and noise probes; the data interpretation reproduces all measured levels but 4 of 17 000 bytes.

## 3. Where the pixels differ

- Colour mip levels: 98.5 % equal. The difference is one level in nearly all cases and sits where the exact value is within about 1e-4 of an integer or in dark tones (steep curve). Against the exact float64 chain `actool` itself is off by one for 2.8 % of the (value, alpha) pairs at level 0 (tabulated). A threshold per output value would separate the data of the clean 2:1 probes completely, but not together with level 0, so the noise is in Apple's arithmetic (not in the filter), and the exact float32 code was not found. Smooth code-linear ramps (probe `G128`) are the worst case (about 7 % of the bytes).
- A given level followed by generated levels of odd sizes (`E1`: 37 by 25 to 18 by 25): 13 % of the bytes, up to 5 levels off. The cause is not found.
- Data interpretation on iOS family with alpha below 255: 6.7 % of the mip bytes off by one (round half rule of the unpremultiply not matched).
- 1 x 1 and tiny levels of colour textures carry the same noise.

## 4. Size rules that are guesses

The chunk count was measured for 25 sizes and fits "n = 1 below 16 384 bytes, 2 up to about 20 000, 3 above"; the exact thresholds between 16 384 and 20 736 bytes are unknown, and watchOS used 2 chunks for 30 000 bytes. The compression threshold is exact on all sizes seen.

## 5. ASTC

`scripts/assets/astc.py` decodes all 2D LDR block types (partitions, dual plane, all endpoint modes except HDR) and encodes with one partition, 4x4 weights of 3 bits and RGBA direct endpoints. Checked against Apple's TextureConverter 4.0.200200 (`tc/*.ktx2`, ARM decompressor, runs 40174781908 and 40179705916): all 8 images (6 044 blocks, partitions 1 to 4, dual plane, endpoint modes 0 to 13) decode **byte for byte**. The unquantisation tables of the trit and quint ranges were calibrated against that data (the ranges 12, 24 and quint 20 have 5 to 158 blocks each); `astc.py --self-test` repeats the comparison.

The container is exact: pixel format code, level headers, row bytes (`ceil(w/4) * 16`), LZFSE framing. Decode-level comparison of the 524 APPLE2 renditions: PSNR of the Linux encoding against the `actool` encoding, both decoded, is at least 13.3 dB (random noise, where any encoder is at about 15 dB against the source) and the median is 35 dB. Both encoders reach the same PSNR against the source (for example 15.8 dB against 15.1 dB on level 0 of 64 x 64 noise). Apple's encoder uses one and two partitions, dual plane and modes 8, 10, 12; its blocks decode without error.

## 6. Gaps and follow-ups

- Exact float32 arithmetic of the colour conversion (section 3) and the odd-size given-level case: follow-up row proposed, "actool texture colour conversion bit exact" (needs a probe that sweeps the encode curve through 16-bit sources: 16-bit PNGs reach 65 536 input values).
- tvOS and visionOS were measured for the container only on `noise`, `explicit`, `multi`, `sizes`; watchOS on `noise`, `explicit`, `multi`; their data+alpha behaviour (iOS rule) is assumed.
- Mixed catalogues (texture sets with image sets or colours): the cars of runs `mixed--*` are committed; merging needs one writer for all asset kinds.
- Nothing loaded a texture rendition with `MTKTextureLoader` or CoreUI (4.INIX-126 still open).
- Level 0 conversion uses a table derived from this oracle; Xcode 27 was not compared (4.INIX-106).
