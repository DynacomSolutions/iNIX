# 5.INIX-560: Linux CSI writer for iOS and macOS image, colour and icon renditions

Date 2026-10-30. Gate: `scripts/assets/bytes549.py --xcode 26|27` (runner cells `assets-bytes560-xcode26` and `-xcode27`, offline). Result: **24 of 41 oracle runs byte-equal Assets.car in both Xcode modes (38 single-asset and whole-catalogue runs plus 3 mixed-catalogue runs), 17 refused with a reason, 0 differ.** Evidence: `docs/research/artifacts/inix-560-bytes-xcode26.json`, `-xcode27.json`; oracle cars `examples/asset-oracle*/ios--*` and `macos--*` (per-asset runs of `actool-oracle.yml` scope `all`, runs 40971257327 for Xcode 26.0 and 40971262565 for Xcode 27.0, runners `mac-vm-apple` and `[apple-builder, apple-xcode27]`).

## What changed

The actool stand-in sent iOS and macOS catalogues to the pinned viraptor/actool binary. Its cars have Apple's rendition keys, layouts and pixel formats but only 9 of 24 iOS and 3 of 5 macOS comparable CSI blobs were byte-equal (4.INIX-549). `scripts/swiftbuild/standins/actool.py` now tries `mobile_car` first: `scripts/assets/watchcar.py` (the writer already byte-equal for watchOS and the iOS single-size icon) writes the car. A catalogue or option it was not compared on is **refused** when `INIX_ACTOOL_STRICT=1` (the gate sets it); otherwise the stand-in prints a warning and falls back to viraptor, so existing callers keep working. The fall-back is the open part: its output is not byte-equal.

Written byte-equal (every committed per-asset oracle, both modes):

| Asset | iOS | macOS |
|---|---|---|
| image sets, PNG, scales 1x to 3x, idioms universal, iphone, ipad; JPEG; template intent; 3-part horizontal slicing; dark and high contrast appearances | yes | mac idiom, 1x and 2x PNG |
| colour sets: srgb, display-p3, extended-srgb, gray-gamma-22, 0x hex components, idioms, dark and high contrast | yes | srgb with dark; accent colour |
| app icons | legacy per-size set (iphone, ipad, marketing, with the loose 60 and 76 pt PNGs and `CFBundleIconFiles`); single-size 1024; any, dark and tinted 1024 set | ten-PNG set (16 to 512 pt, 1x and 2x) |

## Refused (never guessed)

Vector PDF and SVG, size-class, direction, gamut, memory and platform variants, `Data` sets, symbol sets, system colour references (`Colour-System`), macOS image templates (PDF), Icon Composer bundles (separate writer, 4.INIX-503), and every combination whose appearance-name allocation order or atlas behaviour was not measured. The whole-catalogue oracle runs (`ios-whole-*`, `macos-whole`) are refused because they hold vectors and symbols.

## What the measurements showed

- iOS and macOS bitmaps and sheets are cut in thirds in both Xcode modes (watchOS: thirds in Xcode 27 only); a 64 px sheet (16384 bytes) is cut in halves; a 102 x 68 sheet in thirds. The limit between 16 KiB and 27 KiB is a guess, marked `shortcut:` in `mlec`.
- The order in which the appearance names are allocated differs per Xcode version and per kind (colour or image set); tables `IOS_APPEARANCE_ALLOC` and `MAC_APPEARANCE_ALLOC` list the measured sets only.
- macOS cars use another key format (appearance, localization, element, part, size, identifier, dimension2, layer, scale), no `APPEARANCEKEYS` tree without dark variants, CoreUI 969 headers in Xcode 26, and an extra scale-mask word in the BITMAPKEYS values.
- The tinted icon is a grey GA8 bitmap with two bytes per pixel even though it is opaque.

## Limits

Combinations of several assets are compared on the oracle runs `ios-mix560`, `ios-mix560b` and `macos-mix560` (byte-equal in both modes, workflow `actool-oracle.yml`, runs 40983421348 and 40983425147); other mixes rely on the atlas rules measured for watchOS and iOS (4.INIX-184, 4.INIX-383). The Xcode 27 mode copies the 26 mode for the properties not measured separately.

## After the merge with 4.INIX-608

4.INIX-608 (on main first) has its own iOS writer in watchcar.py (any, dark and tinted single-size icon, dark images, `original` intent, colour sets by the catalystcar.py rules) and sends a macOS catalogue with an icon or a dark image to maccar.py. The two writers were compared with actool on different catalogues and differ in what they accept, so both are kept: `watchcar.FORM` picks the one the plain function names use (`"608"` by default; `mobile_car` sets `"560"`), and the shared helpers that diverged (KLNI attribute order, member pixel format, GA8 detection, grey atlases, chunking, BITMAPKEYS order, appearance names) follow it.

The stand-in sends a catalogue that 608 does not take (no single-size iOS icon, no macOS icon or dark image) to `mobile_car`, as before. A catalogue 608 takes goes through `both_cars`: 608's writer writes it and its refusal stands. Until INIX-636 a catalogue on which both wrote differing cars was refused; that refusal is gone (see below). The icns, loose PNGs and partial Info.plist come from 608, which measured them.

bytes549.py, before and after (both Xcode modes alike): 24 equal, 17 refused, 0 differ became 20 equal, 21 refused, 0 differ. The four runs lost:

- `ios--AppIcon-Single.appiconset`, `ios--AppIcon-DarkTinted.appiconset`, `ios-mix560b`: main refuses a single-size iOS icon because actool also writes the 60x60@2x and 76x76@2x~ipad PNGs scaled from the 1024 px image, and those are not byte-equal yet (4.INIX-569). This writer never compared those files.
- `macos-mix560`: maccar.py and this writer both write a car, and the cars differed. This writer's car equals the oracle, so maccar.py was wrong on this catalogue; it was refused instead of written wrong (fixed by INIX-636, below).

The 608 gates are unchanged: selftest_608.py 63 checks, 0 failed (Xcode 26 and 27); compare_569.py 8 equal, 34 refused, 0 WRONG; compare_552.py 10 equal, 6 refused, 0 WRONG.

## INIX-636: maccar.py and this writer agree on macos-mix560

maccar.py allocated the APPEARANCEKEYS blocks by a fit (the first asset's first entry dark or not). On `macos-mix560` (Image-Mac, Colour-Mac, AccentColor, AppIcon) that put NSAppearanceNameDarkAqua first; actool allocates NSAppearanceNameSystem first in both Xcode modes, so the two cars differed in the name blocks and the tree's block numbers only. maccar.py now takes the order from the measured table `watchcar.IOS_APPEARANCE_ALLOC` when it holds the Xcode mode, the kinds of asset and the appearance values (the fit stays for the rest). This also makes maccar.py byte-equal on `macos--Colour-Mac` in Xcode 27, which went through the 560 writer anyway.

The refusal in `both_cars` is removed: a catalogue both writers take is written by the 608 writer. bytes549.py now also builds every macOS mixed-catalogue run with maccar.py and with this writer and counts the run as DIFFERS when both write and the cars differ (`writers` in the JSON). Result, both modes: 21 equal, 20 refused, 0 differ; `macos-mix560` equal to Apple's car, writers agree. selftest_608.py (49 checks in 26, 56 in 27), compare_569.py (8 equal, 56 refused, 0 WRONG), compare_552.py (10 equal, 6 refused, 0 WRONG) and the catalyst-lab selftest (29 assertions) are unchanged.
