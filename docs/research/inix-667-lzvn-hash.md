# 11.INIX-667: the LZVN hash key of actool's encoder

## 1. Question

4.INIX-569 left two macOS icon runs, `m_noise` and `m_noise14`, apart as `lzvn`: every rendition decoded to actool's pixels, but the LZVN stream of the last one-row (1024-byte) chunk of `icon_256x256.png` and `icon_128x128@2x.png` differed by one byte. The gAMA icon cars (`m_gama`, `m_gama14`) were refused for the same reason. The question was which encoder choice of `lzfse.lzvn_encode` differs from the encoder actool uses.

## 2. Method (black box only)

No Apple binary was disassembled, decompiled, traced or patched. The only inputs were:

- actool's own outputs: the `c569` oracle cars of runs 41823313804 (Xcode 26.0) and 41823319182 (Xcode 27.0), and the cars already committed under `examples/` and `docs/research/artifacts/`;
- the public LZVN format and the open-source encoder (`lzvn_encode_base.c` in github.com/lzfse/lzfse), which `lzfse.lzvn_encode` is a port of;
- the five LZVN archives of the AppIntents fixtures (`scripts/appintents/fixtures/ssu/lzvn/`), which Xcode wrote.

Steps:

1. Every LZVN stream actool wrote was collected from those cars, with its decoded input: 63 distinct `bvxn` blocks (the last chunk of a KCBC rendition under 4096 bytes) and 47 raw LZVN planes of deepmap2 renditions, 110 in all.
2. A parametrised copy of the encoder was run on each input and compared with actool's stream, one parameter changed at a time: the hash function, the hash width (13, 14, 15 bits), the number of ways, and whether positions inside an emitted match are inserted into the table.
3. A hypothesis was kept only if it gave every stream byte for byte.

## 3. Result

The difference is the hash key. The open-source encoder's `hash3i` is `((x & 0xFFFFFF) * 4161 >> 12) & 0x3FFF`. The encoder actool uses keys on the same low 3 bytes, but with the multiplicative hash `((x & 0xFFFFFF) * 2654435761 mod 2^32) >> 18`, still 14 bits. Everything else (4 ways, newest candidate first, the previous distance as a candidate, the pending match, the emit rules) was already the same. With the other key, the buckets collide differently, so where more than 4 positions share a bucket a different candidate survives and a different match is chosen.

| Hash | bvxn (63) | raw planes (47) | AppIntents archives (5) |
|---|---|---|---|
| `hash3i`, 14 bits (open source, before) | 58 | 47 | 0 |
| `2654435761`, top 13 bits | 62 | 47 | |
| `2654435761`, top 14 bits (now) | 63 | 47 | 5 |
| `2654435761`, top 15 bits | 62 | 47 | |

The five streams `hash3i` got wrong are `t460/probe`, `t471/lutdata`, `inix-528` `m-levels-appletvos`, `m_gama` and `m_noise`/`m_noise14`. The raw planes do not tell the two keys apart: they are short, and no bucket holds more than 4 positions. Hypotheses that were tested and rejected: skipping table inserts inside an emitted match, and other hash widths.

The same key was already found for the AppIntents archives (`scripts/appintents/appintentsmeta.py`, 4.INIX-341), but `scripts/assets/lzfse.py` had kept the open-source key.

The size note in 4.INIX-569 was imprecise: for `m_noise` our stream was 958 bytes and actool's 957; for `m_gama` ours was 974 and actool's 975. Both now match.

## 4. Changes

- `scripts/assets/lzfse.py`: `lzvn_encode` uses the key above. The self-test also encodes the five AppIntents archives and checks each against Xcode's stream.
- `scripts/assets/maccar.py`: an 8-bit RGBA icon PNG whose only colour chunk is gAMA 1.0 (no sRGB, iCCP or cHRM) is decoded through the gAMA lookup table of `icnsmac.decode_mac_png`, as the icns already was, and written into the car. Other gAMA forms stay refused by `colour_check`.
- `scripts/assets/compare_569.py`: the `lzvn` category and `LZVN_KNOWN` are removed.

## 5. What is byte-equal now

- `m_noise`, `m_noise14`, `m_gama` and `m_gama14`: the whole output (car, icns, partial plist) on Xcode 26.0 and 27.0.
- `compare_569.py`: 90 equal, 39 refused, 0 WRONG on both Xcodes (was 86 equal, 41 refused, 2 lzvn). This host has no viraptor/actool, so its 43 runs that go through viraptor (Apple's actool, not this encoder) were skipped here and carried over unchanged from the committed results in `docs/research/artifacts/inix-569-compare-xcode{26,27}.json`; the other 86 runs were run again, and only the four runs above changed.
- Every one of the 110 LZVN streams in the corpus above, and the five AppIntents archives.
- `selftest_608.py`: `m04-universal`'s `uni.light_16.png` LZVN tie is gone (it was listed in `CHUNK_TIES` and is now removed from it); run with the old key, the same self-test still reports that tie.

## 6. Still refused

- 16-bit icon PNGs in the car (`m_deep*`): actool's dither (11.INIX-668).
- Icon sets with sizes missing or wrong: actool's scaler (11.INIX-669).
- gAMA PNGs other than 8-bit RGBA with gAMA 1.0 alone, and every other colour metadata form `colour_check` refuses.
