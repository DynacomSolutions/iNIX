# 4.INIX-234: deepmap2 and FSE payloads in the Linux Assets.car writer

Task: 4.INIX-234. Date 2026-10-22. x86-64 Linux, no Apple-side step: everything below is derived from the `actool` 24127 (Xcode 26.0, CoreUI 969) cars that are already committed in `examples/asset-oracle`. CoreUI loading was checked on the macOS runner (section 5b).

## 1. Result

**Verdict: done; Apple's assetutil and CoreUI accept the output (section 5b).** `scripts/assets/lzfse.py` is a pure-Python LZFSE decoder and encoder with the FSE (`bvx2`) blocks, and `scripts/assets/watchcar.py` writes `actool`'s two payload forms:

- deepmap2 (MLEC type 11, a palette plus an index plane) for image set and vector bitmaps and for atlas sheets that hold any such member, when the image has at most 256 colours;
- LZFSE for app icons, as before, but with FSE blocks from 4096 bytes up (LZVN below), as Apple's encoder chooses.

Measured (`docs/research/artifacts/inix-234-payloads.json`, written by `scripts/assets/make_evidence_234.py`):

| | before | now | actool |
|---|---|---|---|
| flat 1024 icon rendition | about 31 KB | 3090 bytes | 3122 bytes |
| `single-size-with-image` car | 50104 bytes | 21832 bytes | 21864 bytes |
| `icon-and-complication` car | | 36424 bytes | 41144 bytes |
| six `ZZZZPackedAsset` sheets of the parity cases | | smaller than actool's in all 8 | |

The 8 sheets of the six parity141 cases decode (offline, in `selftest_atlas.py`) to the same pixels as the actool sheets, in the same payload kind (deepmap2 or LZFSE) and with the same MLEC version word, image size and palette.

## 2. Formats

LZFSE (Apple's open-source `liblzfse`, BSD): the stream is blocks `bvx-` (stored), `bvxn` (LZVN), `bvx2` (LZ matches coded with FSE) and `bvx$`. A `bvx2` block holds a header with the four frequency tables (20 literal-length, 20 match-length, 64 distance and 256 literal symbols over 64, 64, 256 and 1024 states), four interleaved literal streams and the match triples, both written backwards. `lzfse.py` follows the C source for the header packing, the table construction and the bit order. The decoder rejects `bvx1` blocks (uncompressed tables, which no encoder writes any more) and checks every length, state and distance.

deepmap2 (read from the 38 distinct deepmap2 payloads of the committed cars): inside the MLEC data (`MLEC`, version word, type 11, length) the 16 bytes `1 4 len 0` precede the body `dmp2`, the bytes `4 1 10 4`, width and height (u16), the palette (u16 entry count, u16 4, BGRA entries), the u32 byte length of the index stream and the stream. The index plane has one byte per pixel and no row padding; planes under 4096 bytes are a raw LZVN op stream, larger ones an LZFSE stream. The version word is 2 when every palette entry is opaque and 0 otherwise.

## 3. Which payload `actool` chooses (measured)

| Bitmap | Payload | Evidence |
|---|---|---|
| image set, vector and tvOS image bitmaps (flags 16, 20, 268) | deepmap2 when at most 256 colours | 19 distinct payloads, all deepmap2 (18 with a BGRA palette) |
| app icon bitmaps (flags 0), single-size and legacy | LZFSE, chunked in rows | 18 distinct payloads (watchOS, iOS, macOS icons), 1 to 1428 colours |
| a sheet with at least one member of flags other than 0 | deepmap2 | 19 distinct sheets; the iOS, macOS and watchOS sheets that mix icons and image sets are deepmap2 |
| a sheet whose members are all app icons (flags 0) | LZFSE, chunked | 5 distinct sheets: `w141-icon-full` 144x84, 174x106, 226x176 and `ios-whole-legacy` 306x272, 64x64 |

The palette order is the transparent entry first, then by pixel count (most first), ties by the BGRA bytes: it reproduces every palette but four. The four others (two tvOS sheets whose members have different pixel counts in the opposite order, and the 108-colour gradient layers of `v149-lab` and `v149-two`) do not follow the count; the order is not needed to decode, so it is a recorded difference and not a failure.

## 4. Code

- `scripts/assets/lzfse.py`: `decode`, `encode`, `lzvn_decode`, `--self-test` (manifest cell `assets-lzfse-selftest`). The encoder is a greedy matcher with four candidates per 4-byte hash plus the previous distance, so `text` compresses to 9.9 KB where Apple's encoder gets 6.2 KB; a 1 MB eight-symbol noise buffer compresses to 437 KB against Apple's 443 KB. Every stream it writes decodes with Apple's `liblzfse`.
- `scripts/assets/watchcar.py`: `deepmap2`, `csi_pixels` (reads types 0, 4 and 11, raises `ValueError` for damaged data), `mlec` and `atlas_csi` (palette switch), `lzfse_pack` (4096 byte threshold), `pack_bitmaps` (a sheet is flagged when a member is not an app icon bitmap). `tvcar.py` takes the new sheet tuple; `visioncar.py` reads deepmap2 layers with the shared decoder.
- `scripts/assets/selftest_atlas.py` class `Payload`: sheet pixels against actool, 166 of the 169 BGRA bitmap renditions of all oracle cars decode, palette order, FSE re-encode of the actool planes, deepmap2 round trip, damaged payloads.

## 5. Checks

- `python3 -I scripts/assets/lzfse.py --self-test`, `selftest.py` (25 tests), `selftest_atlas.py` (16 tests), `tvcar.py --self-test`, `visioncar.py --self-test`, `make_fixtures.py --self-test`, `parity141.py` (six cases, `atlas_equal` true) pass; offline runner on the 10 affected cells: 10 pass, 0 fail.
- Development only, not in CI: Apple's `liblzfse` (built from the vendored copy in the xtool AssetKit source, `downloads/assetkit-e763558`) decodes the 68 LZFSE streams of the six written cars to the same bytes, and the decoder here decodes Apple's encoder output for the test buffers.

## 5b. Apple-side proof (macOS runner, Xcode 26.0, CoreUI 969)

Workflow `actool-oracle.yml`, scope `payload234`, dispatched from the branch. Final run 39657828566 (success); earlier runs 39644391995 and 39646469410 found the problems below. Cars: `docs/research/artifacts/inix-234/*.car`, written by `scripts/assets/make_payload_cars_234.py` (watchOS icon 1024 with FSE, complications with deepmap2 sheets, legacy icons with LZFSE sheets, small LZVN bitmaps, a translucent chunked bitmap, tvOS brand assets and image set, visionOS icon layers and image set, an iOS single-size icon with image sets), plus five actool cars of `examples/asset-oracle` as the baseline. For each car the job runs `xcrun assetutil --info` and `scripts/assets/coreui_check.m` (loads `CUICatalog`, draws every named image to sRGB premultiplied RGBA and prints size and SHA-256 between markers); `scripts/assets/compare_coreui_234.py` compares that with `watchcar.csi_pixels`.

- `assetutil --info` reads all 9 + 1 written cars; its item counts equal the Linux parser's, and it reports `Compression` deepmap2 and lzfse as expected (for example watch-icon-1024-fse: lzfse icon, deepmap2 sheet).
- CoreUI: no error on any of 15 cars. Every bitmap rendition we expect (layout 12 and the members of layout 1003 sheets, 108 in all) has a CoreUI image of the same size and the same pixel hash: `watch-small-lzvn` 3/3, `watch-translucent-chunked` 1/1, `tvos-brand-assets` 12/12, `visionos-icon-layers-fse` 2/2, `ios-single-icon-images` 5/5, the actool baseline cars too.
- Found and fixed: with the MLEC version word set to 2 (opaque) on a translucent LZFSE bitmap CoreUI returned alpha 255, so the pixels differed (`watch-small-lzvn` Noise, first run 39646469410: 2 of 3 matched). actool's words are 2 and 3 for opaque icons and 0 and 1 for others; `mlec` now sets bit 1 only when every pixel is opaque, and `csi_pixels` reads the word as flags. The second run's mismatch is gone in 39657828566 (Noise: alpha 0x80 kept, hashes equal).
- First run problem in the harness only: `CUIStructuredThemeStore` has no `allRenditionKeys`, so `coreui_check` walks the named images of `CUICatalog` instead.
- Not covered: a `CUINamedImage` is drawn for the 1x/2x/3x image of a name, not for each sheet; sheets are covered through their members.

## 6. Gaps

- Loading in an app on a device or simulator was not tested; CoreUI on the macOS runner decodes every car of section 5b.
- Three of the 169 actool BGRA bitmap renditions are not read: the 1024 px layer images of `v149-lab`, `v149-one` and `v149-two` use a second deepmap2 form (body header `2 1 10 4`, with a second data plane after the index stream). It is neither read nor written; the visionOS writer keeps LZFSE for layers.
- The row count of the LZFSE chunks is fixed at two (`mlec`); actool uses 2 for watch icons but 3 or 4 for iOS and macOS icons, and 3 for 87 px. The pixels are the same; the byte size differs by tens of bytes.
- Whether actool uses deepmap2 above 256 colours for image sets is untested (no such case in the oracle cars); this writer stores those as LZFSE.
- The match finder is not Apple's, so photographs compress a little less than with `actool`.
