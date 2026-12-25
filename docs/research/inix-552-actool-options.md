# INIX-552: the missing actool options of the corpus

Task: 4.INIX-552, follow-up of 3.INIX-537. Date 2026-10-30. Gate: the Linux actool stand-in's output is byte-equal to Xcode 26.0 and Xcode 27.0 actool, or the input is refused. The Mac is an oracle only. It compiled catalogues made by `scripts/assets/make_oracle_552.py`, which have the structure of the corpus catalogues. No corpus file was read on the Mac.

## 1. What the corpus asks for

The INIX-537 corpus build stopped in actool on the four Kingfisher-Demo cells. Swift Build's command lines are kept in `.data/DynacomSolutions/iNIX/inix-552/actool-cmds.txt`. Each app target runs actool twice: GenerateAssetSymbols (S: the compile options plus `--bundle-identifier` and the three `--generate-*` outputs) and CompileAssetCatalogVariant thinned (C).

| Cell | Options | Catalogue |
|---|---|---|
| Kingfisher-Demo (iOS) | `--app-icon AppIcon`; no `--generate-swift-asset-symbol-extensions`, so actool's default YES applies | one `AppIcon.appiconset` with 18 slots and no image files |
| Kingfisher-tvOS-Demo | `--launch-image LaunchImage`, `--leaderboard-identifier-prefix`, `--leaderboard-set-identifier-prefix`, `--app-icon "App Icon & Top Shelf Image"` | a brand asset (two image stacks of three layers, a Top Shelf image) and a launch image, with no image files |
| Kingfisher-macOS-Demo | `--app-icon AppIcon` | a macOS `AppIcon.appiconset` with 10 slots and no image files |
| Kingfisher-watchOS-Demo | the extension's catalogue | a folder that holds only `README__ignoredByTemplate__` (no Contents.json) |

None of the corpus catalogues holds an image file.

## 2. Oracle

Workflow `actool-oracle.yml`, scope `corpus552` (new), dispatched on the branch:
- Xcode 26.0 (actool 24127): run 40981727743, extracted to `examples/asset-oracle/c552`.
- Xcode 27.0 (actool 25098): run 40981731750, extracted to `examples/asset-oracle-xcode27/c552`.

Every file is printed base64 encoded, so the references are byte-exact. There are 12 cases, each run as S and as C:
- `k_ios`, `k_tvos`, `k_macos`, `k_watch`: the corpus shapes.
- `i_macos`, `i_tvos`, `i_ios_launch`: the same options with images (flat-colour PNGs made by the script).
- `i_ios_ext`, `i_ios_ext_yes`, `i_ios_ext_no`, `i_macos_ext`, `i_tvos_ext`: an image set and a colour set beside the icons, with the extensions option absent, YES and NO.

What actool does for a catalogue with no image file:
- C writes no `Assets.car`. It writes the partial Info.plist `<dict/>`, and a dependency file that lists the catalogue as input and the plist as output. stdout lists the plist. There are no warnings, for the empty brand asset and launch image too.
- S writes only the three symbol files: the `.h` with the empty `AC_SWIFT_PRIVATE` block, an index plist with empty `colors`, `images` and `symbols`, and the Swift file. The four platforms give identical files.
- With the extensions option at YES (or absent), the Swift file is the NO file plus empty NSColor, UIColor, Color, ShapeStyle, NSImage and UIImage extension blocks and the thinnable support. These come before the backwards deployment part.
- Xcode 27.0 differs from 26.0 only in the dependency file's version record: `actool-25098` against `actool-24127`.

## 3. The stand-in

`scripts/swiftbuild/standins/actool.py`, `empty_car`: a catalogue whose sets are all `.appiconset`, `.launchimage` or `.brandassets` (with their stacks, layers and image sets), holding only Contents.json files and naming no file in any slot. Only the measured options and platforms are accepted: iphonesimulator, appletvsimulator, macosx and watchsimulator. Such a catalogue gets the outputs above. `--app-icon` and `--launch-image` must name a set of the right kind. `scripts/swiftbuild/standins/symbols.py`, `asset_symbols_swift_ext`: the YES form for a catalogue without colour or image sets, at a deployment target that uses the backwards deployment form. `INIX_ACTOOL_XCODE=27` selects the Xcode 27.0 version record. The other dependency files the stand-in writes (watchOS, visionOS, texture sets) now use the same measured versions, where they used to say `actool-27000`.

Two byte bugs on the way:
- viraptor's symbol index plist had no final newline. actool's has one (`i_ios_ext_no`).
- `make_developer_dir.py` copied `actool.py` without the car writers it imports. Kingfisher-watchOS-Demo stopped on `ModuleNotFoundError: No module named 'watchcar'`. `watchcar`, `visioncar`, `vtexture`, `colourdm2`, `lzfse`, `texturecar`, `astc`, `iconcar`, `rbcpu` and their two tables are now installed.

`scripts/assets/compare_552.py` runs the stand-in over the same catalogues with the same command lines and compares every file (runner cells `assets-compare552` and `assets-compare552-xcode27`). On both Xcode versions: `9 equal, 12 refused, 3 078, 0 skipped, 0 WRONG`.
- Equal: the four corpus shapes, S and C, and `i_ios_ext_no` S.
- Refused: launch images, macOS app icons and tvOS brand assets that hold images, and the YES extensions with colour or image sets. For these, the Linux car writers are not byte-equal (tvOS: `tvcar.py`, keys only), or the clash rules for the extension members were not enumerated.
- 078: the C run of the plain iOS image and colour catalogue. This is the INIX-078 viraptor path, which matches keys and layout only. This row does not change it.

## 4. Corpus build

With this branch and the inix-551 `scripts/ib`, the result is 2 of 22 built. That is unchanged, but the four Kingfisher cells now get past actool:
- Kingfisher-Demo and Kingfisher-macOS-Demo stop at the storyboards that INIX-551 refuses (an iOS `collectionViewController` and a `hostingController`; macOS documents).
- Kingfisher-tvOS-Demo and Kingfisher-watchOS-Demo stop at `unable to resolve module dependency: 'Kingfisher'`. That is the framework from the second project, which the corpus build does not wire up. It is a follow-up outside actool.

## 5. Not done

The image-bearing forms are refused. Their actool references are in `c552` for a follow-up: the iOS launch image (a byte copy named `LaunchImage-700-568h@2x.png` and a `UILaunchImages` plist), the macOS icon (`AppIcon.icns` and a car), and the tvOS brand assets. The actool `--version` answer of the stand-in still says 27000.
