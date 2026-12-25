# 5.INIX-599: tvOS brand assets and visionOS solid image stacks, byte-equal

Date 2026-10-31. Gate: `scripts/assets/bytes549.py --xcode 26|27 --platforms tvos,visionos` (offline cells `assets-bytes599-xcode26` and `-xcode27`): **8 of 8 oracle runs byte-equal Assets.car in both Xcode modes, 0 refused, 0 differ** (4.INIX-566 left 4 refused). Evidence: `docs/research/artifacts/inix-599-bytes-xcode26.json`, `-xcode27.json`. No Mac run was made; every rule below was read from the committed oracle cars of 4.INIX-566 (actool-oracle.yml runs 40971257327 and 40971262565), which also carry the layer, sheet and BITMAPKEYS structure. The CoreUI binaries were not re-read for this row: the rules are fitted to the cars, as 4.INIX-504 says of its own, and are listed under Limits.

## Stacked on

This branch merges `inix-566` (#583) and `inix-504` (#518; whole tvOS car, phantom sheet members, BITMAPKEYS growth, LZFSE pending match). #518 and #500 (4.INIX-493, which changes the same `lzfse.py` line differently) are not merged yet; merging #500 will conflict in `lzfse.py` and `selftest_atlas.py` and needs a decision by its owner. The matrix owners of the tvOS and visionOS cells stay 7.INIX-493 and 4.INIX-504 because neither row is closed.

## tvOS (brand assets, layered stacks, Top Shelf images)

The four refusals of 566 were one brand asset: with the 504 changes `tvcar.py` writes the 64 x 38 App Store back layer sheets (phantom flattened and blurred members) and the BITMAPKEYS order. 599 routes it: the actool stand-in sends `.brandassets` and `.imagestack` catalogues for `appletvos` to `tvcar.py` (`mobile_car`), so the `tvos-lab` negative `neg-actool-brand-assets` no longer applies to the fixture; the stand-in still refuses with `unsupported platform 'appletvos'` for anything else.

## visionOS (solid image stacks)

1. 147 bytes: the encoder rule of 504 (a good match after more than 945 literals sends the pending match out) fixes the 1008 distance field of v149-two and v149-lab; the 32 px car needs no encoder change.
2. 32 px layers: `visioncar.py` took 1024 px only. Now the layer size drives the stack frame (size / 2 pt), the texture size and row bytes, the texture data (raw below 4096 bytes, one LZFSE stream below 16 KiB, else chunks), TLV 1014 (set for a layer whose pixels are all opaque), the flattened image (one LZFSE stream, version word 2, below 16 KiB), and the sheet: below the sheet area the flattened image takes room on the opaque sheet beside the layers, and a layer above the Back layer packs as translucent.
3. BITMAPKEYS: a dictionary that never grew is not copied into a second table. This replaces the fitted "table of 7 for a visionOS stack" of 504 and fits 74 of 75 distinct committed key sets (73 before; the one left is the iOS mixed catalogue of 5.INIX-560, whose order is set by its appearance-name dictionary and is covered by its own table).

## Limits (stated, not hidden)

- Layer sizes other than 32 and 1024 px are refused (`MEASURED_SIZES`); the texture chunk rule between 16 KiB and 4 MiB is a guess marked `shortcut:` and unreachable for the accepted sizes.
- A translucent flattened image small enough for a sheet is refused (its sheet pixels were not measured).
- The tvOS shapes are those of the fixture (two stacks, two Top Shelf images); other shapes are written only if `tvcar.py` accepts them, with the bytes of its existing rules.
- The 2 renditions of 473 of 475 in the tvos-valid probe set (7.INIX-493) are not part of this gate.

## After the merge with 4.INIX-569 and 4.INIX-608

4.INIX-569 refused every tvOS brand asset with images before the writers ran (`refuse_image_forms`). That refusal now skips the tvOS platforms: tvcar.py writes the brand asset, or the stand-in refuses it there with the cause. compare_552.py and compare_569.py stay at 0 WRONG on Xcode 26 and 27, and the tvOS and visionOS runs of bytes549.py stay at 8 equal of 8. watchcar.py keeps the 5.INIX-560 and 4.INIX-608 writers apart (`watchcar.FORM`, see inix-560-csi-writer.md). tvOS and visionOS use the 560 forms and the BITMAPKEYS rule of this task.
