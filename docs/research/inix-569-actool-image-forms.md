# INIX-569: the actool forms that carry images

Task: 4.INIX-569, follow-up of 4.INIX-552. Date 2026-10-30, second pass 2026-11-04. Gate: the Linux actool stand-in's output is byte-equal to Xcode 26.0 (actool 24127) and Xcode 27.0 (actool 25098), or the input is refused with a stated reason. The Mac is an oracle only. It compiled catalogues made by `scripts/assets/make_oracle_569.py`. No corpus file was read on the Mac.

## 1. Oracle

Workflow `actool-oracle.yml`, scope `corpus569`, groups `launch`, `macicon`, `nuke` and `symyes`:
- Xcode 26.0: runs 41019546793 (launch, macicon, symyes) and 41022320171 (nuke); second pass 41823313804 (launch, macicon: the iOS 6, wrong-size, deployment-target and launch-beside-sets variants, and the mac icons at 14.0). Extracted to `examples/asset-oracle/c569`.
- Xcode 27.0: runs 41019549969 and 41022323592; second pass 41823319182. Extracted to `examples/asset-oracle-xcode27/c569`.

To keep the tree small, every `Assets.car` and `*.icns` is kept as a SHA-256 line in `cars.sha256`, and files over 100 kB (the large symbol files of `y_colours` and `y_images`) are stored gzipped. `scripts/assets/compare_569.py` reads both forms.

The asset symbol probes (`symbols` and `symbols122b` scopes) are compared by `scripts/assets/compare_symbols_569.py`.

## 2. Results

| Check | Xcode 26.0 | Xcode 27.0 |
|---|---|---|
| `compare_569.py` | 94 equal, 35 refused, 0 WRONG | 94 equal, 35 refused, 0 WRONG |
| `compare_552.py` | 16 equal, 5 refused, 3 INIX-078, 0 WRONG | 16 equal, 5 refused, 3 INIX-078, 0 WRONG |
| `compare_symbols_569.py` | 95 equal, 45 refused, 0 WRONG | 95 equal, 45 refused, 0 WRONG |

Per-run results: `docs/research/artifacts/inix-569-compare-xcode{26,27}.json` (`compare_569.py --out`). The shared `watchcar.py` change is switched on for macOS icons only: `bytes549.py` (iOS, macOS, tvOS, visionOS), `selftest.py`, `selftest_608.py`, `selftest_atlas.py`, `selftest_catalyst.py`, `selftest_icon503.py` and the stand-in selftest pass unchanged.

Since 11.INIX-667 (`docs/research/inix-667-lzvn-hash.md`), `m_noise`, `m_noise14`, `m_gama` and `m_gama14` are equal; before, they were 2 `lzvn` and 2 refused. The 39 refusals: 32 are forms owned by other rows (the tvOS platform, watchOS symbols, the `ios-marketing` idiom); the other 7 are listed under "Stays refused" in sections 3 and 5.

`actool --version` prints 24127 / 26.0 or 25098 / 27.0, following `INIX_ACTOOL_XCODE`.

## 3. Launch images, iOS (written)

The `l_*` cases. Xcode 26.0 and 27.0 write the same output, apart from the version and the warning order of `l_wrong_two`.

- The PNGs are byte copies. Each is named `<Name>-<700|800|1100|1200>[-Portrait|-Landscape][-568h|-667h|-736h|-2436h|-2688h|-1792h][@Nx][~ipad].png`.
  - On iPhone, the orientation is part of the name for 736h, 2436h, 2688h and 1792h only.
  - On iPad, the names are `-700-Portrait` and `-700-Landscape`.
- The partial Info.plist holds `UILaunchImages`. Each entry has MinimumOSVersion, Name, Orientation, and Size in portrait points.
  - Entries are grouped by minimum OS, newest first, and keep the set's order inside a group.
  - The entries are deduplicated by name, since the iPad 1x and 2x images share one.
- `--target-device` keeps only the matching idioms.
- stdout prints the warnings, then the sorted compilation results. The deprecation warning is
  `<catalogue>:./<Name>.launchimage: warning: Launch images are deprecated in iOS 13.0. Use a launch storyboard or XIB instead.`
  It is printed at every `--minimum-deployment-target` from 8.0 up (`l_mdt8`, `l_mdt11`, `l_mdt12`, and 13.0 and later give the same output).
- The dependency file lists the sorted outputs.
- Without `--launch-image` (`l_unused`), the output is the empty partial plist, and no image files are written.

iOS 6 slots (`l_ios6*`, `l_mix*`):
- The images are copied under the legacy names `<Name>.png`, `@2x`, `-568h@2x`, `-Portrait~ipad`, `-Landscape~ipad` and their `@2x`, and the plist gains `UILaunchImageFile` = `<Name>`.
- A to-status-bar iPad image is left out when the full-screen image of the same slot is present. Alone, it is copied under the full-screen name with its own size (768x1004 portrait, 1024x748 landscape, `l_ios6_part`).
- A kept iOS 6 retina4 image gives a notice, printed after the warnings:
  `.../[iphone][retina4][2x][portrait][full-screen][]: notice: This launch image only applies to iOS 6.x and prior but the minimum deployment is 7.0 or later.`

Wrong size (`l_wrong`, `l_wrong_pad`):
- The image is left out, with its plist entry.
- `./<Name>.launchimage/[idiom][subtype][scale][orientation][extent][minimum OS]: warning: <Name>.launchimage/<file> is WxH but should be AxB.` is printed before the deprecation and required warnings, and again after them.

Required image (`l_no4*`): when iphone is a target device and no correctly sized iOS 7.0 retina4 image is present, actool warns that it is required.

Launch image beside other sets (`l_logo`, `l_logo_phone`, `l_logo_ios6`): the car is the car of the other sets alone, written by `watchcar.py`; the launch images and keys are as above. The symbol run leaves the launch set out.

`m_no16` and `m_wrong` are equal on both Xcodes since 11.INIX-669. Actool fills each missing or wrong-size slot by scaling the next larger image at the same scale, writes only the present, right-size images into the car, and prints the wrong-size warning three times. The stand-in models one 2x stage of the scaler exactly and refuses any image with a pixel it cannot settle (`inix-669-macos-icon-scaling.md`).

Stays refused, with a reason:
- two launch image sets with images (`l_wrong_two`): Xcode 26.0 and 27.0 print their warnings in different orders, so neither order is Apple's single answer;
- a minimum deployment target below 8.0 (not compared);
- a wrong-size image in an iOS 6 slot or for a device not built for, more than one wrong-size image, more than one notice (not compared);
- a launch image beside an app icon or sets that give loose files (not compared);
- any launch image with images on tvOS.

## 4. tvOS brand assets (refused)

A brand asset with images (`c552/i_tvos`, `i_tvos_ext`) is written into Assets.car as layered image stacks. No Linux car writer produces these, so the stand-in refuses the form and names the reason.

The image-free brand asset and launch image of the Kingfisher tvOS demo stay equal (INIX-552).

## 5. macOS app icons (icns and car written)

The `m_*` cases (minimum deployment 12.0) and `m_*14` (14.0), and `c552/i_macos`.

- `AppIcon.icns` is written by `scripts/assets/icnsmac.py`. 8-bit RGBA, RGB, grey, grey-alpha, palette and sRGB-profiled PNGs are converted as actool does. 16-bit RGBA is reduced with (v + 128) // 257. A gAMA 1.0 PNG goes through its lookup table. Every `m_*` icns is equal.
- `Assets.car` is written by `scripts/assets/maccar.py` over `watchcar.py`, with the macOS GA8 forms switched on (`MAC_ICON_GA8`):
  - a grey layout-12 icon has stride w * 2;
  - a grey icon sheet without a palette pads each row to a multiple of 32 bytes; TLV 1007 is the padded stride; it is plain LZFSE, chunked from 4096 px, in 2 ways under 20000 bytes and 3 above (102x68: 2 x 34 rows; 166x132: 3 x 44 rows).
- The partial plist is `{CFBundleIconFile, CFBundleIconName}`.
- Equal on both Xcodes: `m_grey`, `m_greya`, `m_logo`, `m_named`, `m_opaque`, `m_pal`, `m_rgb`, `m_srgb` and their 14.0 forms.
- Equal on both Xcodes since INIX-668: `m_deep` and `m_deep14`. A 16-bit RGBA icon is reduced with actool's 127 x 127 ordered dither, `(v + n(x, y)) // 257`, and then premultiplied in 8 bits (`docs/research/inix-668-deep-dither.md`).

`m_noise`, `m_noise14`, `m_gama` and `m_gama14` are equal on both Xcodes since 11.INIX-667. The LZVN stream of the last one-row chunk had differed by one byte; the cause was the hash key of the match finder (`docs/research/inix-667-lzvn-hash.md`). A gAMA 1.0 PNG goes through the same lookup table in the car as in the icns.

Stays refused, with a reason:
- 16-bit PNGs in the car outside the forms INIX-668 measured: the 512 pt @2x slot, near-grey images, and 16-bit grey, RGB, `tRNS` or interlaced PNGs (`docs/research/inix-668-deep-dither.md`);
- gAMA PNGs other than 8-bit RGBA with gAMA 1.0 alone (`colour_check`);
- a set with sizes missing or wrong where the scale is not one 2x stage from an image of at most 64 pixels, or where a pixel's rounding is uncertain (`m_no128`, `m_only1024`): actool scales the other images with Core Image's half-float Lanczos-3, and chains of stages and some vertical fetches near a tie are not reproduced (`inix-669-macos-icon-scaling.md`);
- a minimum deployment target below 12.0 (not compared).

## 6. Symbol extensions YES

- The members that clash with framework names are left out of the YES extensions. The clash lists were enumerated over 1293 names, and they are the same on both Xcodes and every platform: NSColor 31, UIColor 54, Color 19, UIImage 5, NSImage none. They are in `scripts/swiftbuild/standins/symbol_conflicts.py`.
- `all` resolves to a disallowed symbol. actool writes a `#warning` in its place in the Swift and Objective-C files.
- `infinity` is written as `_infinity`.
- Xcode 27.0 sorts each level in composed (NFC) code point order. Xcode 26.0 keeps the INIX-122 order.
- `--generate-asset-symbol-backwards-deployment-support YES` gives the pre-iOS 17 form. It is written for iOS only.
- Thinning follows the set's idioms and the `--target-device` list:
  - A set for some target devices only is written in the thinnable form, under YES only.
  - A set for none of the target devices is left out.
  - Without `--target-device`, such a set is refused.
- `y_thin` holds an `ios-marketing` image, for which actool warns "unassigned child", so it is refused. The same catalogue without that image (`y_thin_nomkt`) is equal.

## 7. NukeDemo's single-size iOS icon

For a single-size `--app-icon` (`n_*`), actool also writes `AppIcon60x60@2x.png` and `AppIcon76x76@2x~ipad.png`, scaled down from the 1024 image, and lists them in `CFBundleIconFiles`.

The INIX-351 path on main left these files out, so its output was wrong. The icnscat scaler is off by one level on most pixels. The compile (C) is therefore refused, and naming the scaler is follow-up INIX-547. Symbol generation (S) is equal for every `n_*` case.
