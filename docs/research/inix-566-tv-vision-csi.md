# 5.INIX-566: tvOS and visionOS image and colour sets in the CSI writer

Date 2026-10-30. Gate: `scripts/assets/bytes549.py --xcode 26|27 --platforms tvos,visionos` (offline runner cells `assets-bytes566-xcode26` and `-xcode27`). Result in both Xcode modes: **8 oracle runs, 4 byte-equal Assets.car, 4 refused with a stated reason, 0 differ.** Evidence: `docs/research/artifacts/inix-566-bytes-xcode26.json`, `-xcode27.json`; oracle cars `examples/asset-oracle*/tvos--*` and `visionos--*` (actool-oracle.yml scope `all`, runs 40971257327 for Xcode 26.0 and 40971262565 for Xcode 27.0).

## Written byte-equal

`scripts/assets/watchcar.py` now writes tvOS (`appletvos`, `appletvsimulator`) and visionOS (`xros`, `xrsimulator`) cars of image sets and colour sets in the iOS key format: `Image-TV` (idiom tv, 1x and 2x), `Colour-TV`, `Image-Vision` (idiom vision, 2x), `Colour-Vision`. New facts: the metadata platform strings are `atv` and `vision`; the CARHEADER words at 424 are (2, 1, 2) for tvOS and (1, 1, 4) for visionOS; the CoreUI string is `CoreUI-969` in Xcode 26 for both. The actool stand-in routes these platforms through `mobile_car` like iOS.

## Refused, with the reason

| Run | Reason | Owner |
|---|---|---|
| `tvos--App Icon & Top Shelf Image.brandassets`, `tvos-whole` | `tvcar.py` writes 14 of 21 (brand assets) and 19 of 26 (whole catalogue) renditions byte-equal: the 64 x 38 back layer of the 1280 x 768 App Store stack is a separate GA8 sheet in actool (sheet and atlas membership of small layers), and the BITMAPKEYS insertion order is unknown | 4.INIX-504, 4.INIX-493 |
| `visionos--AppIcon.solidimagestack`, `visionos-whole` | `visioncar.py` writes 1024 px layers only and one 1008 texture rendition per car is 147 bytes off (v149-two, v149-lab); the fixture's layers are 32 px, which actool accepts | 4.INIX-504 |

The stand-in keeps refusing tvOS brand assets and stacks (`unsupported platform 'appletvos'`, as the tvOS lab's negative expects); visionOS stacks still go through `visioncar.py` outside strict mode, with Apple's keys and layouts but not its bytes.

## Limits

Only the idioms and scales of the fixtures were compared (tv 1x and 2x, vision 2x). Mixed catalogues of image and colour sets for these two platforms use the atlas rules of iOS (not compared separately). The Xcode 27 CMPhoto string for the tvOS and visionOS cars matched the oracle without change.
