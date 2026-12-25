# 4.INIX-504: tvOS and visionOS whole cars byte-equal

Date 2026-10-29. Verdict: done. All nine whole cars of `scripts/assets/bytes498.py` (six watchOS, `tvos-whole`, `v149-two`, `v149-lab`) are byte-equal to the committed oracle in the Xcode 27 mode and in the Xcode 26 mode (before: 6 of 9 in both, 4.INIX-502). Renditions byte-equal: 136 of 136 (was 127). The tests assert it (`tvcar.py --self-test`, `visioncar.py --self-test`, `selftest.py`).

## 1. Gaps first

- The BITMAPKEYS order rule is fitted, not read from code: 40 of 42 distinct committed key sets fit with the table growth `CF_GROW` and the final copy; `ios-whole-darktinted` still does not (the dictionary there holds identifiers that are not in the renditions we compare) and the two cars `v149-two` and `v311-a-opaque3` need table sizes 7 and 3 for three identifiers (the writer takes 7 for a visionOS icon stack). No iOS whole-catalogue writer exists, so that case has no consumer.
- `lzfse.encode` changed for one situation (section 4). 291 of 292 distinct committed streams equal Apple's now (was 289); the one still differing is `docs/research/artifacts/inix-440/gx-slow.car` (4994 bytes), as before. The limits 945 (literal bytes) and 905 to 1006 are fitted: any value in that range gives the same result on the corpus.
- Mac probes ran only on the Xcode 26.0 runner (actool 24127). The Xcode 27 mode was checked against the committed Xcode 27 oracle (`tvos-whole`, `v149-*`), not against new Xcode 27 probes. 4.INIX-497's `tvos240` twin job is not on main yet.

## 2. tvOS

The fixture `examples/asset-fixtures/tvos.xcassets` has stacks that do not fill their canvas, so actool reports errors and still writes the car. Four differences were left (4.INIX-498 gap 2), all found by comparing the car block by block:

1. **Canvas of the App Store stack.** For the stack whose back layer does not fill the canvas actool uses the back layer's size as the stack size: the stack rendition's header width and height are the flattened image's size (64 x 38) and the layer frames are relative to that size (offset 0, 0), not 1280 x 768 (`imagestack`: `fw, fh` before the records).
2. **Packing phantoms.** The flattened image (opaque class, 64 x 38) and the blurred radiosity image (translucent class, slot 144 x 118) of a stack take part in the atlas packing with the layer bitmaps when they are small enough (`w * h` under the limit of 4.INIX-383). They get a slot and a bleed on a sheet but no member rendition. The radiosity slot draws the flattened image at its origin with its own bleed. That explains the three sheets (214 x 122, 68 x 42, 134 x 42) and the stale pictures the oracle sheets show (a copy of the flattened image where the radiosity slot is). It also explains the two missing renditions: the sheets with dimension1 1 and 2. `Cat.phantoms` and `pack_bitmaps` (`rgba.draw`) carry this; evidence also in `examples/asset-oracle/tvos-p430/p_l2_64` and `p_l3_64`, which had the same sheets.
3. **BITMAPKEYS** holds no entry for identifier 0 (atlas sheets); the writer added one.
4. **BITMAPKEYS order**, see section 4.

## 3. visionOS (the 147 bytes)

The 1008 texture of the Front layer (distance field, `layer.png`, dimension2 1) is four chunks of LZFSE. Three equal Apple's; chunk 1 was 147 bytes larger. All decoded the same; the difference was in the encoder (`lzfse.py`): after a run of 1100 literal bytes Apple had sent out the pending 4 byte match (distance 8) that sat 6 bytes into the run, while the port dropped it when a good (40 byte or longer) match followed. The port now emits the pending match in that situation. The rule that fits the 292 distinct committed streams (`scratchpad` search, 291 of 292): the good match comes after more than 945 (3 * 315) literal bytes since the last emitted match and the pending match starts within the first 945 of them. With a nearer good match the pending one is still dropped (the layer chunk 3 case: a 5 byte match 12 bytes before a match of 57, dropped by Apple).

## 4. The BITMAPKEYS order of tvos-whole

`tvos-whole` wrote the two Top Shelf identifiers in the wrong order. The model of 4.INIX-502 (dictionary filled in rendition store order, `cf_dictionary_order`) is right but had the wrong growth. With the added tvOS data (the car and 12 probe catalogues run on the Mac: scope `tvos240`, the committed fixture with parts removed `t240_V_V0` to `V9`, and small Top Shelf images `t240_B_*`) the table sizes are:

| entries | table | 
|---|---|
| to 3 | 3 |
| 4 to 7 | 7 |
| 8 to 13 | 13 |
| 14 to 21 | 23 |
| 22 to 41 | 41 |
| up to 71 | 71 |

and at the end the dictionary is copied once into the smallest table that holds its entries (`CF_CAPS`: 3, 6, 11, 19, 32, 52, 85, ...), in bucket order. That copy moves colliding keys (Top Shelf Image and Top Shelf Image Wide, home bucket 1 and 2 beside Colour-TV in 1). The old model grew at 3, 6, 11, 19 entries (the CFBasicHash capacities) and gave 36 of 42; this one gives 40 of 42.

## 5. Probes (Xcode 26.0, runs 40746447759, 40748718375, 40754853593)

`scripts/assets/make_oracle_240.py` has the new catalogues: `t240_B_tiny*` (small Top Shelf images in the grey, colour and mixed classes, one and both roles, 2x, with image sets) and `t240_V_V0` to `V9` (the committed tvOS fixture with the Large stack, the Small stack, the image set and colour set, a Top Shelf image removed). The job step "Print cars small Top Shelf images" prints their cars; the app icon name of the `t240_V_*` catalogues is the fixture's brand asset. Findings: the allocation order and the dictionary model agree for every valid catalogue; only the group with the error stacks plus an image set needed the copy step.

## 6. Tests

All of `selftest.py` (27 tests), `selftest_atlas.py` (31), `tvcar.py --self-test`, `visioncar.py --self-test`, `texturecar.py --self-test`, `vtexture.py --self-test`, `lzfse.py --self-test` and `parity141.py` pass in both modes (PR for the run lines). New assertions: `tvos-whole` and `v149-two`/`v149-lab` whole cars byte-equal to the oracle of the mode.

## 7. Reproduce

    python3 -I scripts/assets/bytes498.py --xcode 27   # and 26: 9 of 9 cars, 136 of 136 renditions
    gh workflow run actool-oracle.yml --ref inix-504 -f ref=inix-504 -f scope=tvos240 -f "groups=t240_V_V0 t240_B_tinygrey"
