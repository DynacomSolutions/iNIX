# 7.INIX-664: tvOS catalogues with other asset kinds and stack shapes

After 7.INIX-493 the tvOS writer (scripts/assets/tvcar.py) was byte-equal to actool for 475 of 475 probe renditions. It still refused every catalogue
holding anything other than image sets, colour sets and brand assets, and every layered stack whose shape differed from the two measured ones.
This row measured 19 such catalogues against actool and closes the tvOS resources gap in scripts/capability-matrix/stages.json.

## Oracle

The cases are `CASES664` in scripts/assets/make_oracle_240.py (prefixes `t240_I_664*` for asset kinds, `t240_L_664*` for stack shapes,
`t240_S_664shelf` for Top Shelf images without stacks). They were compiled by actool-oracle.yml scope `tvos240` with
`--platform appletvos --minimum-deployment-target 17.0 --target-device tv --app-icon Brand`:

| Xcode | actool | run | output |
|---|---|---|---|
| 26.0 | 24127 | 41546299156 | examples/asset-oracle/c664 |
| 27.0 | (xcode27 runner) | 41546306015 | examples/asset-oracle-xcode27/c664 |

actool exited 0 for all 19. Each case directory holds exit.txt, actool.log, partial.plist, assetutil.json and car/Assets.car (no car for
`t240_L_664large`, because actool wrote none).

## Gate

`scripts/assets/compare_664.py --xcode 26|27` builds every case and compiles it with the Linux actool stand-in under `INIX_ACTOOL_STRICT=1`.
A case is equal only when the Assets.car is identical byte for byte and the partial Info.plist is equal as a property list. It is refused when
the stand-in exits non-zero with an error and writes no car. Anything else is WRONG.

| Xcode | cases | equal | refused | WRONG |
|---|---|---|---|---|
| 26.0 | 19 | 16 | 3 | 0 |
| 27.0 | 19 | 16 | 3 | 0 |

Evidence: docs/research/artifacts/inix-664-compare-xcode26.json and -xcode27.json. Regressions after the change: `compare_240.py --all` gives 475 of
475, `bytes549.py --platforms tvos,visionos` gives 8 of 8 equal on Xcode 26 and 27, and `tvcar.py --self-test` passes.

## Rules measured

* KEYFORMAT carries dimension1 (attribute 8) only when some rendition key has a non-zero dimension1. The BITMAPKEYS header then has 13 words
  instead of 12. Before this, every tvOS car without dimension1 keys was 336 bytes too long.
* A stack with exactly one layer that has content writes only that layer's images: no flattened, radiosity or stack rendition, and no stack facet.
* A brand asset with the 1280x768 App Store stack but no 400x240 stack writes nothing for that stack, and the partial Info.plist is empty.
  Without any stack there is no `CFBundleIcons`. Top Shelf images alone give only `TVTopShelfImage`.
* Top-level image sets and colour sets may use idiom universal (key idiom 0) as well as tv (3). A set mixing idioms is refused as unmeasured.
* A data set is one layout-1000 `CoreStructuredImage` rendition with pixel format `ATAD` and colour-space word 0. Its TLVs are 1004 (0, 1.0f),
  1005 (uti length + 1, 0, the uti and a NUL) and 1006 (1). Its payload is `DWAR`, a zero word, the length and the data. Its idiom comes from the
  entry. Only UTIs whose length + 1 is a multiple of 4 were measured, so others are refused.
* A plain group folder adds no prefix. With `provides-namespace` the names become `Group/Name`. Groups are compiled one level deep.
* A top-level `.imagestack` compiles like the app icon stack: idiom tv at 1x and 2x, canvas = the back layer's 1x size, facet = the stack name.
* The row bytes (TLV 1007) of a radiosity image round up to a multiple of 32, as the flattened image's stride already did (t240_I_664stack, 380 px
  wide: 1536, not 1520).
* Stacks of 3 to 6 layers, odd and large canvases, empty layers and a 2x large stack need no further rule: they are equal with the 7.INIX-493 writer.

## Refused, with the reason

* `t240_I_664sprite`: `.spriteatlas` is not compiled by the tvOS writer (the atlas layout of a tvOS car was not reproduced).
* `t240_I_664launch`: a tvOS launch image. actool 24127 dropped it at deployment target 17.0 (its car equals the base car), but other targets are
  unmeasured, so the stand-in keeps refusing it (INIX-569).
* `t240_L_664two2x`: a stack whose layers have only 2x images. Each layer needs a 1x image, and the 2x-only shape is unmeasured.

The viraptor fall-back that runs without `INIX_ACTOOL_STRICT=1` is not byte-equal for these.
