# 4.INIX-498: Xcode 27 output mode of the Linux actool stand-ins

Date 2026-10-28. Verdict: the stand-ins have a selectable Xcode 27 mode (actool 25098, Xcode 27.0 27A266a). It reproduces every difference 4.INIX-106 found, except the Icon Composer car. Byte-equal against the Xcode 27 oracle: 1 of 9 compared cars, 127 of 136 renditions (section 2). The Xcode 26 mode stays the default and passes everything as before.

## 1. Gaps first

1. **Whole cars are byte-equal for 1 of 9 cases** (`complication-circular`, 18280 bytes). The other eight differ although the rendition and BOM variable blocks are equal for the six watchOS cases (`bytes498.py`, `variables_differing` empty): the BOM *block allocation order* of the rendition key/value pairs differs. Apple 27 allocates `i.png`, `AppIcon`, `w.png` for the single-size icon (tree order `AppIcon`, `i.png`, `w.png`); the writer allocates in key order. The same order is in the Xcode 26.0 cars, so it is an old gap, not a new one. It is not sorted by key, by name, by layout or by rendition size. 7 hash functions (ELF, FNV-1a 32 and 64, djb2, CRC-32, Adler-32, murmur3) over the key bytes, forward and reversed, with moduli up to 400 and all powers of two, did not reproduce it in the 3 watch cars tried. One more hit (FNV-1a reversed, modulus 122, one inversion) was for `w141-comp-all` only and is chance. A fix needs the CoreUI writer (the tree is a `NSDictionary` walk) or more probes.
2. **tvOS (`tvos-whole`) 19 of 26 renditions byte-equal.** The writer emits 24 renditions and Apple 26 (the CARHEADER differs only in that count, byte 16; the CoreUI word, strings and TLV 1022 are right). The BITMAPKEYS tree differs in its entries and 3 `ZZZZPackedAsset` sheets and some atlas members differ in size. Both are the same differences as against Xcode 26.0 (sheet cut and payload encoder, 4.INIX-383/405, 7.INIX-445/473), not Xcode 27 changes.
3. **visionOS 1024 px layers** (`layer.png`, layout 1008 normal field and distance field): 11 of 12 and 16 of 17 byte-equal. One 1008 rendition differs by 147 bytes in size (pre-existing, 4.INIX-237/389).
4. **Icon Composer (`ios-whole-iconcomposer`) is not covered.** The Linux iOS writer does not write icon groups or `IconImageStack`; the 4.INIX-106 findings stay unreproduced: flattened 1024 px icons of 937894 bytes (light), 904785 (dark ARGB) and 483800 (tinted ARGB) against 66398 / 33542 / 2760 in Xcode 26.0, the named gradient `AppIcon_Assets/system-dark` (was `Gradient-1`), the `IconGroup` (353 to 381 bytes) and `IconImageStack` (470 to 510). Each of the three bitmaps keeps the chunked LZFSE layout (341 + 341 + 341 + 1 rows) and is rebuilt by the same encoders; what makes them large is Apple's choice of the plain LZFSE form (no deepmap2) for them, which the stand-in has no input for yet. Follow-up row: Icon Composer output (`.icon` bundles) in the iOS writer.
5. **Probe scopes without an Xcode 27 twin run.** The tests in mode 27 read the committed Xcode 27 run where one exists (`examples/asset-oracle-xcode27`: 20 cars from 4.INIX-106) and fall back to the Xcode 26.0 run of the same name otherwise (`watchcar.oracle_path`). These tests therefore still compare against Xcode 26.0 probe cars in mode 27: `tvos-r239`, `tvos-p430` and `tvos-valid` (`tvcar.py`, sections 5 to 7 are skipped in mode 27, because the stack descriptor of those cars lacks TLV 1022), `s378-*`, `s403-*` (skipped in `selftest.py`), `v289-*`, `v311-*` (`visioncar.py`, header compared without the CoreUI word), `t460`, `t471` (`texturecar.py`, runs in mode 26). 4.INIX-497 adds the Xcode 27 twin jobs for these scopes; once its outputs are committed, the skips and fallbacks drop out without code changes (`oracle_is_27`).
6. The two `selftest_atlas.py` count changes listed in 4.INIX-106 (5 against 4 payloads, 18 against 14) came from the iOS Icon Composer car being in the glob only for Xcode 27 and from the v149/v311 probe cars being missing from the Xcode 27 directory. Counted per run: the Xcode 27 Icon Composer car holds the same 3 grey and 0 colour second-form payloads as the Xcode 26 one, so the totals are 14 and 4 in both modes. No encoder change was needed.

## 2. Byte-equal counts against the Xcode 27 oracle

`python3 -I scripts/assets/bytes498.py --xcode 27 --out ...` (JSON in `docs/research/artifacts/inix-498-bytes-xcode27.json`; the Xcode 26 mode against the Xcode 26.0 oracle is in `...-xcode26.json`). A rendition is a CSI blob compared by rendition key.

| case (oracle run) | Xcode 27: car | renditions | Xcode 26: car | renditions |
|---|---|---|---|---|
| watch complication circular (w141-comp-circular) | equal | 1 of 1 | differs (strings) | 1 of 1 |
| watch eight families (w141-whole-watchos) | differs (alloc order) | 13 of 13 | differs | 13 of 13 |
| watch single-size icon (watchos-whole) | differs (alloc order) | 3 of 3 | differs | 3 of 3 |
| watch legacy partial (w141-icon-partial) | differs (alloc order) | 5 of 5 | differs | 5 of 5 |
| watch legacy full (w141-icon-full) | differs (alloc order) | 29 of 29 | differs | 29 of 29 |
| watch icon + complication (w141-whole-full) | differs (alloc order) | 30 of 30 | differs | 30 of 30 |
| tvOS whole (tvos-whole) | differs | 19 of 26 | differs | 19 of 26 |
| visionOS two-layer icon (v149-two) | differs | 11 of 12 | differs | 11 of 12 |
| visionOS three-layer icon (v149-lab) | differs | 16 of 17 | differs | 16 of 17 |
| total | 1 of 9 | 127 of 136 | 0 of 9 | 127 of 136 |

In mode 27 no BOM variable except the tvOS BITMAPKEYS and CARHEADER differs for any case: the CARHEADER (CoreUI 1010, tool strings) and the EXTENDED_METADATA (authoring tool string with `CoreThemeDefinition-664 ... CMPhoto[1][218]] [IR-120(hw)]`) are byte-equal for six watchOS and both visionOS cars. The Xcode 26 mode differs from its oracle in the provenance strings by design (`INIX-141 Linux watchOS Assets.car writer`), as before.

The bitmap payload compressors are not Apple's, but the Xcode 27 watch icon payload equals Apple's byte for byte (single-size icon 3466 bytes, 3 chunks of 341 rows and a last row, legacy icon sizes, atlas sheets).

## 3. What the Xcode 27 mode changes

Select it with `INIX_ACTOOL_XCODE=27`, `--xcode 27` (watchcar.py, tvcar.py, visioncar.py, texturecar.py) or `watchcar.set_xcode(27)`. Default 26.

| Difference found by 4.INIX-106 | Mode 27 |
|---|---|
| CoreUI word 1010 in the car header (iOS 970, others 969 before); header strings `CoreUI-1010 [LAR]`, `Xcode 27.0 (27A266a) via AssetCatalogAgent-AssetRuntime`; metadata tool string `CoreThemeDefinition-664 ...` (`CMPhoto[1][219]` iOS, `[218]` others) | `watchcar.stamp`, used by all four writers |
| Stack descriptors (visionOS SolidImageStack layout 1018, tvOS ImageStack layout 1002) grow by 40 bytes (52 for one tvOS stack): new TLV 1022 between 1021 and 1004, `u32 layer count`, zeros; 32 bytes for 2 layers, 44 for 3 | `watchcar.stack_tail(n)`; 8 + 12 n bytes. v149-two descriptor is byte-equal (visioncar self-test). The 52 extra bytes of the 3-layer tvOS stack are the 8 + 12 * 3 + zero tail of the same TLV (44 bytes plus header) |
| watchOS flat 1024 px icon 3122 to 3466 bytes; icon sizes of legacy sets grow too | the LZFSE chunking of watchOS bitmaps is thirds, not halves (`CHUNK_WAYS`: 1024 rows as 341 + 341 + 341 + 1, 88 rows as 29 + 29 + 29 + 1); all 29 renditions of `w141-icon-full` (icons and atlas sheets) are byte-equal |
| flattened pixels of the visionOS icon | unchanged (sha256 equal; the two `flattened.sha256` files are copied into the Xcode 27 oracle) |
| Warnings about flattened icon stacks | not printed by Xcode 27; the stand-ins never printed them |

The ways-of-3 form applies to watchOS cars only. The iOS, tvOS and visionOS cars of the oracle have the same LZFSE chunking in both versions (the 4.INIX-106 comparison found no payload change there).

## 4. Tests, both modes

Mode 26 is the default and runs against `examples/asset-oracle`. Mode 27 runs the same files with `INIX_ACTOOL_XCODE=27` against `examples/asset-oracle-xcode27`. The runner manifest has five new cells for mode 27 (`assets-selftest-xcode27`, `assets-atlas-selftest-xcode27`, `assets-parity141-xcode27`, `assets-visioncar-selftest-xcode27`, `tvcar-selftest-xcode27`).

| Test | Mode 26 | Mode 27 |
|---|---|---|
| `selftest.py` | 27 tests OK | 27 tests, 25 OK, 2 skipped (`s378`/`s403` cars have no Xcode 27 twin) |
| `selftest_atlas.py` | 31 tests OK | 31 tests OK |
| `tvcar.py --self-test` | ok | ok (sections 5 to 7 skipped, see gap 5) |
| `visioncar.py --self-test` | ok | ok |
| `parity141.py` | exit 0, 6 cases keys, layout, atlas equal | exit 0, 6 cases keys, layout, atlas equal; `complication-circular` byte-identical |
| `texturecar.py --self-test` | ok | ok (runs in mode 26, gap 5) |
| `vtexture.py --self-test` | ok | ok |

Offline-only: no Mac run was needed; no new Apple output was produced.

## 5. Reproduce

    INIX_ACTOOL_XCODE=27 python3 -I scripts/assets/selftest.py
    INIX_ACTOOL_XCODE=27 python3 -I scripts/assets/selftest_atlas.py
    INIX_ACTOOL_XCODE=27 python3 -I scripts/assets/tvcar.py --self-test
    INIX_ACTOOL_XCODE=27 python3 -I scripts/assets/visioncar.py --self-test
    python3 -I scripts/assets/parity141.py --fixtures examples/asset-fixtures --oracle examples/asset-oracle-xcode27 --work /tmp/p --out /tmp/p.json   # with INIX_ACTOOL_XCODE=27
    python3 -I scripts/assets/bytes498.py --xcode 27
    python3 -I scripts/assets/watchcar.py CATALOGUE.xcassets --compile OUT --app-icon AppIcon --xcode 27
