# 4.INIX-608: corpus stops (full Swift Build patch stack, momc, ibtool cells, actool macOS and appearances, Messages stub, Kingfisher, Nuke)

Gaps first:

- **The corpus count goes from 3 to 5 built, of 26 rows** (`docs/research/artifacts/inix-608-corpus-build.json`).
  - The two new ones are Kingfisher `Kingfisher-tvOS-Demo` and Nuke `NukeTestsHost`.
  - The three from before still build: Alamofire `iOS Example`, lottie-ios `Example (Multiplatform)` and stats `LaunchAtLogin`.
- **Every stop of this row is fixed or refused with its reason.** Five targets now get past their old stop and stop later, in work this row does not cover:
  - Maccy gets past actool (Assets.car, AppIcon.icns, symbols). It then stops compiling `HistoryItemContent.swift`: the SwiftData `@Model` expansion of `scripts/apple-macros` (3.INIX-085) gives `initializer requirement 'init(backingData:)' can only be satisfied by a 'required' initializer in non-final class 'HistoryItemContent'`.
  - NukeDemo gets past actool (single-size icon with asset symbols). It then stops at the SwiftUI `@Entry` macro: `Property missing a default value (from macro 'Entry ')`. That is the SwiftUI macro row, 3.INIX-572.
  - wikipedia-ios `Wikipedia`, `Alpha` and `Experimental` get past momc (Core Data compile and code generation) and now stop in ibtool on other XIBs: `<stackView>` and `<scrollView>`. Swift Build stopped the remaining tasks after those failures, so the next stops are not reached yet:
    - the mapc stop is known: `CacheItemMappingModel.xcmappingmodel` is refused with its reason, see section 3;
    - the Messages stub copy has not run yet.
  - Kingfisher `Kingfisher-watchOS-Demo` gets past `unable to resolve module dependency: 'Kingfisher'` and stops at its WatchKit storyboard. That is 3.INIX-567's follow-up 2.
- **NetNewsWire-iOS is still refused in actool**, by asset kinds that cannot be reproduced yet:
  - 19 PDF image sets: actool rasterises each PDF with CoreGraphics at every scale;
  - one `.symbolset`;
  - six system colour references;
  - 16-bit PNGs, next.
  The single-size dark and tinted icon, and the four XIBs including `ShareFolderPickerAccountCell.xib`, are no longer stops.
- **Kingfisher depends on 3.INIX-567.** The workspace implicit dependency (`to_pif.py --workspace`, `corpus_build.workspace_of`) is 3.INIX-567's code (#599), ported here unchanged so that this row could measure it. Merging #599 after this row gives identical hunks.
- **Three stops that were not in this row's list were found and fixed on the way:**
  - empty package dylibs (section 6);
  - a missing `pkg` bind for `--workspace` rows;
  - generator timeouts that ended the corpus run.
- **The rest are unchanged and left to their rows:**
  - deployment targets below the SDK's range (Alamofire watchOS, Charts, Eureka, SnapKit, SwiftyJSON);
  - lottie `SizeTest` (scratch paths in the manifest compile line);
  - lottie `CarthageTest`, refused;
  - ReactiveSwift (submodule, 4.INIX-575);
  - stats `Stats.icon` (4.INIX-563, 4.INIX-569);
  - NetNewsWire macOS (catalogue version 1.2, 4.INIX-569);
  - Kingfisher iOS (tvOS-shaped collection view controller, 4.INIX-551) and macOS (macOS XIB).

Every new Linux output is equal to Xcode 26.0 (17A324) and Xcode 27.0 (27A266a) for our own fixtures, or refused with the reason. Corpus code ran only in `scripts/xcodeproj-ingest/sandbox.sh`; on the Mac only fixtures under `examples/` ran.

## 1. Swift Build with every patch (0001, 0002, 0004 to 0017)

`SWB_PATCHES="0001 0002 0004 0005 0006 0007 0008 0009 0010 0011 0012 0013 0014 0015 0016 0017" scripts/swiftbuild/build_swbuild.sh WORK OUT`, two builds, under `systemd-run --user --scope -p RuntimeMaxSec=14400 -p MemoryHigh=8G -p MemoryMax=12G -p IOWeight=10`.

| File | WORK/b1 (installed) | WORK/b2 |
|---|---|---|
| `swbuild` | `97b310e74cc66cdff93eb9910d8ff65b456d976a2f772eb55274ccd2bf06f828` | `64c8b947…` |
| `SWBBuildServiceBundle` | `6e2859eb48118ee410522e9a4290b3ba53f7591352e9fa811d2ca6357f66985c` | `bcefcbf5…` |
| `SwiftBuild_*.bundle` (sums file) | `b6584bd1…` | `b6584bd1…` |

- The two builds differ in 84 bytes in each binary, and in nothing else:
  - one 32-byte `.swift_modhash` value;
  - the same 32 bytes in `.debug_info`;
  - the 20-byte `.note.gnu.build-id`.
  Code and data are equal. The b2 difference that 3.INIX-571 recorded is likely the same.
- Installed in `toolchains/swift-build-patched` next to the old files:
  - `swbuild.prev-1fa6582b`, `SWBBuildServiceBundle.prev-66bce38c` and `build_swbuild.sh.prev-187d4eb7` are 3.INIX-571's;
  - `build_swbuild.sh` there is now this branch's copy, sha256 `c0f8e4ec099b9dc529d1ef0fddb5d4e1f4d7bec960fe22c9e85cb98926976c3b`.
- The README there is updated. `SHA256SUMS` is read-only and not changed: the three new hashes are above.

## 2. Corpus setup

`make_swift_sdk.py`, then `scripts/macro-plugin-load/make_macro_bundle.py` with the in-repo `AppleMacrosPlugin`, then `make_developer_dir.py --standins ... --xcode-sdks ... --xcode-version-plist ... --platform-library DIR`.

- The plugin is built with `swift build -c release` in `scripts/apple-macros`, host Swift 6.4.1.
- The "before" run used main's setup, with no macro bundle and no platform Library.
- Nuke `NukeTestsHost` builds because of the macro bundle: 3.INIX-556's `PreviewsMacros.KitViewMacro` is served only through it.

## 3. momc and mapc stand-ins (wikipedia-ios)

`scripts/swiftbuild/standins/momc.py` handles the three calls Swift Build makes (`SWBApplePlatform` `CoreDataCompiler.swift`, `CoreData.xcspec`):

- `--dry-run --action generate` prints the generated file paths;
- `--action generate` writes the Swift files;
- the compile call writes `X.momd` through `scripts/appletools/coredata.py`, and a bare `.xcdatamodel` gives `X.mom`.

`make_developer_dir.py` installs momc and mapc in `Developer/usr/bin`, with `INIX_COREDATA_XCODE` taken from `--xcode-version-plist`.

- Code generation is byte-equal on Xcode 26 and 27 for every fixture in `examples/coredata-codegen/`. That covers `<Class>+CoreDataClass.swift`, `<Class>+CoreDataProperties.swift` and `<Model>+CoreDataModel.swift`, with these rules:
  - Entities come in model file order: the class file, then the properties file, and the model file last.
  - Category entities get only the properties file. A sub-entity gets no `Identifiable` extension.
  - `.Name` and `Module.Name` classes get no `@objc` line, and `Module.Name` adds `import Module`.
  - Xcode 27 writes `@NSManaged nonisolated public`.
  - Line 5, `//  Created by <user> on <date>.`, comes from the host. Set it with `INIX_MOMC_CREATED_BY` and `INIX_MOMC_DATE`; the default is the passwd name and dd/MM/yyyy, honouring `SOURCE_DATE_EPOCH`.
- The compiler now accepts, each equal to the oracle:
  - `codeGenerationType`;
  - the `<elements>` layout;
  - `<compoundIndexes>`;
  - `customClassName` on a plain attribute;
  - `defaultDateTimeInterval`, as an NSDate default (the `.omo` refuses it);
  - transient Undefined attributes.
- Fixed `.mom` bytes:
  - `NSMinCount` is now the relationship's `minCount`;
  - the `--module` prefix is applied to `.Name` classes;
  - a renamed class is archived first;
  - transformable class names share their plist string;
  - `NSEntities` is in two-pass dictionary order.
- Fixed version handling: with no current version (no `.xccurrentversion`, or an empty dict), `VersionInfo.plist` has no `CurrentVersionName` and no `.omo` is written. Before, a lone version was taken as current.
- Refused, with the reason:
  - the `.omo` of an entity hierarchy: its subentity order depends on object addresses, and Xcode 27 wrote two different `.omo` files for one model;
  - indexes in old-editor models (tools older than 12141, or `minimumToolsVersion` other than Automatic);
  - Objective-C codegen;
  - a relationship before an attribute;
  - property names that are not lower camel case ASCII;
  - numeric or Date attributes without `usesScalarValueType`;
  - a parent class with a module prefix;
  - several versions with no current version when codegen is on.
- wikipedia-ios in the sandbox:
  - WMFData lists 25 files, generates them, and compiles 9 `.mom` files, `VersionInfo.plist` and the `.omo`;
  - `Wikipedia`, `Cache` and `RemoteNotifications` compile with `.omo`;
  - `EventPlatformEvents`, `PersistentCache` and `Wikipedia 2` have no current version, so they compile without `.omo` and print momc's warning;
  - `ArticleData` is refused (old index form), and `Wikipedia.xcodeproj` does not reference it.
- `scripts/swiftbuild/standins/mapc.py` wraps `coredata.compile_mapping_model` and writes nothing on refusal. `CacheItemMappingModel.xcmappingmodel` is refused with `mapc: entity CacheGroup: user info, fetch requests or class name`: its models carry `XD_PSK_entityClassName` and the mapping has a migration policy class, and neither is in the 4.INIX-392 mapc oracle. That is the next stop of the Wikipedia target.
- Oracle: `apple-tools-oracle` mode `momcgen`, three runs that agree on every case they share. The committed captures are from 41152324727.
  - 41135455062: Xcode 26 job 124336734415, Xcode 27 job 124336670592;
  - 41141827229: Xcode 26 job 124357684010, Xcode 27 job 124357684326;
  - 41152324727: Xcode 26 job 124391429143, Xcode 27 job 124391429451.
- Self-test: `scripts/swiftbuild/standins/selftest608.py`.

## 4. ibtool: XIBs whose top-level object is a cell, a reusable view or a view with a tap recogniser (NetNewsWire-iOS)

`scripts/ib/xib2nib.py compile_xib` now dispatches on the top-level object.

- Byte-equal on both Xcodes for the fixtures in `examples/ib-fixtures/ios608/`:
  - `CellPicker608` and `CellPickerFolder608`, shaped like NetNewsWire's picker cells;
  - `CellPlain608`, `CellValue1608` and `CellSubtitle608`;
  - `CollCell608` (collectionViewCell), `CollHeader608` (collectionReusableView) and `ViewTap608` (a view plus one tap gesture recogniser).
- The rules these fixtures fix:
  - a table cell's custom class is a `UIClassSwapper` of `UITableViewCell`;
  - `UISeparatorInset` keeps the left inset only;
  - the separator frame runs from 8 + inset to w − 8 on Xcode 26, and to w on Xcode 27;
  - the Subtitle style is 3;
  - `adjustsFontForContentSizeCategory` is archived and `userLabel` is not;
  - a symbolic 8 between siblings is `NSSpace`.
- `CellCheck608` (checkmark accessory, `selectionStyle` none) is refused. ibtool writes a `_UISystemBackgroundView` with a background configuration there, and that is one sample for two attributes.
- Newly refused rather than dropped:
  - extra top-level objects;
  - connections on the subviews of a XIB view;
  - more than one recogniser, or a recogniser action that is not to the view.
- `--platform iphoneos` gives the same bytes as no `--platform`. ibtool rejects `iphonesimulator` (`Unknown platform identifier`), so one reference per Xcode is enough.
- NetNewsWire's four iOS XIBs compile in the sandbox, among them `ShareFolderPickerAccountCell.xib` with Swift Build's arguments.
- Corpus sweep: 6 of 91 iOS XIBs compile, up from 1; Eureka's `EmojiCell.xib` is among the new ones. The rest stop on stackView (20), slider (16), scrollView (7) and others; see `docs/research/artifacts/inix-608-ibxib/corpus-sweep.txt`.
- Oracle: `ib-oracle` run 41135405722 (Xcode 26, job 124336511085) and run 41135409363 (Xcode 27, job 124336524094). References are in `docs/research/artifacts/inix-608-ibxib/`.
- Self-test: `scripts/ib/selftest.py` (`test_top_level_cells_608`). 467 of 469 nibs are equal on each Xcode.

## 5. actool: macOS app icon and image sets with appearances, single-size dark and tinted iOS icon (Maccy, NetNewsWire-iOS, NukeDemo)

- macOS: `scripts/assets/maccar.py` writes the car and `scripts/assets/icnsmac.py` writes `AppIcon.icns`, for a mac `.appiconset` and mac image sets with dark appearances and template intent. The partial plist has `CFBundleIconFile`, `CFBundleIconName` and `NSAccentColorName`.
  - Byte-equal, with BOM block order varying as already known from 4.INIX-503: `m02-icon`, `m06-alpha0`, `m07-accent`, `m03-images`.
  - `m01-maccy` and `m08-chunks`: equal except one atlas sheet. That sheet hits the deepmap2 row-mode tie of `colourdm2.py` and decodes to the same pixels.
  - `m04-universal`: one LZVN match choice differed, with the same pixels; equal since 11.INIX-667 fixed the LZVN hash key.
  - `AppIcon.icns` and the partial plist are equal in every case.
- Maccy's PNGs carry the sRGB iCCP profile plus gAMA, cHRM and pHYs. The `m05-icc` fixture adds that profile to `m01` on the Mac, and actool ignores those chunks.
- iOS (`scripts/assets/watchcar.py` iOS mode): dark and tinted single-size icons, dark image sets with intent, and colour sets.
  - Byte-equal on iphoneos and iphonesimulator: `i03-dark`, `i05-nuke`, `i07-trns`, `i09-accent`.
  - `i02-darktinted` and `i04-tinted`: the appearance block order varies.
  - `i08-nnw8`: two sheets differ in the LZVN index stream, with the same palette and pixels.
- A new `colour_check` refuses colour metadata other than sRGB IEC61966-2.1 and 72 dpi.
- **After the merge with 4.INIX-569 (main):**
  - A compile with a selected single-size iOS app icon is refused, as 4.INIX-569 decided. Beside the car, actool writes `AppIcon60x60@2x.png` and `AppIcon76x76@2x~ipad.png`, scaled from the 1024 image, and that scaling is not byte-equal on Linux (INIX-547). The car of `i02` to `i05`, `i07` and `i09` is still equal, as listed above, but those compiles now stop there (`EXPECT_REFUSED` in `scripts/assets/selftest_608.py`).
  - NukeDemo loses its actool win: it stops at actool again, not at `@Entry`. NetNewsWire-iOS was already refused. Neither comes back until the two scaled PNGs are byte-equal. Their symbol runs are still written.
  - The macOS route (`maccar.py`) refuses `--minimum-deployment-target` below 14.0, because this oracle compiled 14.0 and 26.0 only. At 12.0, 4.INIX-569's `c569/m_*` cases differ: the car of `m_noise`, `m_grey` and `m_greya`, and the icns of `m_noise` and `m_srgb`. `compare_569.py` then has 0 WRONG. The macOS outputs are listed sorted, with a closing empty line, and the icns is named after the set (`c569/m_named`).
  - The `--generate-swift-asset-symbol-extensions YES` file comes from 4.INIX-569's writer (`symbols.asset_symbols_swift_ext`), which covers this row's image-only form. Maccy's file is still byte-equal.
- Symbols: `GeneratedAssetSymbols.swift` is byte-equal for Maccy (extensions YES, 14.0 and 26.0) and Nuke (extensions NO). The extensions option is passed only for NO, so no option is actool's default, YES.
- Still refused:
  - PDF image sets;
  - 16-bit PNGs (`i01-nnw` is in the oracle);
  - `.symbolset`;
  - system colours;
  - extensions YES with colour sets.
  - From before (4.INIX-351, 4.INIX-509): the loose iOS icon PNGs and `CFBundleIconFiles`.
- Oracle (`xctest-oracle`, `script=scripts/assets/vm_608.sh`): Xcode 26 runs 41136207870 (job 124339186965), 41146038938 (job 124371263805) and 41152827601 (job 124393013745). Xcode 27 runs 41136212247 (job 124339199312) and 41152829806 (job 124393017725).
- Digests are in `docs/research/artifacts/inix-608-actool-oracle.json`. Self-test: `scripts/assets/selftest_608.py`, in modes 26 and 27.
- `make_developer_dir.py` copies `maccar.py` and `icnsmac.py`; without them the full corpus run hit `ModuleNotFoundError`. The Maccy row in the evidence is the rerun after that fix.

## 6. Smaller fixes

- **Messages stub (wikipedia-ios).** `scripts/sdk/lazy_paths.py` reads named platform paths from the pinned public Cirrus image (`xcode-27.1-cirrus`) with the lazy layer reader, without reassembling the disk.
  - It took the iPhoneOS and iPhoneSimulator `Library/Application Support/MessagesApplicationExtensionStub` binaries, and wrote `downloads/xcode-27.1-cirrus/platform-library` with its `SHA256SUMS` and `README.md`.
  - The sha256 are `dbe18403…` (device) and `80a6683c…` (simulator, x86_64 and arm64).
  - `make_developer_dir.py --platform-library DIR` links `<P>.platform/Library`. Swift Build copies Apple's stub as Xcode does, so the bytes are Apple's.
- **Empty package dylibs (NetNewsWire-iOS).** `libActivityLog.dylib`, `libRSTree.dylib` and `libRSDatabase.dylib` had no sections, and rcodesign stopped with `invalid Mach-O binary: no sections`.
  - Cause: `ld64-relocatable.sh` (3.INIX-537) turns Swift Build's `-r` prelink into an archive, and the dylib link pulled no members from it.
  - Xcode links the prelinked object whole, so the front now passes an `.o` that is an archive as `-force_load` (inline or in a `-filelist`).
  - `libActivityLog.dylib` now has `__text` and 154 exported symbols. The test is in `make_swift_sdk.py --self-test`.
- **Kingfisher.** `to_pif.py --workspace` and `corpus_build.workspace_of` are 3.INIX-567's code, ported unchanged. The corpus binds the package scratch only when it exists: a `--workspace` row has `extra` without packages, and bwrap stopped on the missing `pkg`.
- **Generator timeouts.** In one run, wikipedia's `scripts/setup_bundle_id ci` wrote its file but did not exit within 600 s. The same command takes 0.2 s alone; <ci-node> was loaded. A timeout is now that pin's refusal, not the end of the corpus run.

## 7. Reproduce

1. Build swbuild (section 1). Build the plugin with `swift build -c release` in `scripts/apple-macros`.
2. Run `make_swift_sdk.py`, then `make_macro_bundle.py --bundle <that> --plugin <plugin> --out SDKS/darwin.artifactbundle`, then `make_developer_dir.py --bundle SDKS/darwin.artifactbundle --out DEV --standins --viraptor ... --rcodesign ... --bitcode-strip ... --xcode-sdks downloads/xcode-27-cirrus/sdks --xcode-version-plist downloads/xcode-27-cirrus/meta/version.plist --platform-library downloads/xcode-27.1-cirrus/platform-library`.
3. Run `corpus_build.py examples/xcodeproj-corpus/pins.json SRC OUT --sdks SDKS --pkgs PKGS --ro ...` with `SWBUILD`, `DEV`, `HOSTBIN`, `INIX_RCODESIGN`, `INIX_BITCODE_STRIP`, `INIX_VIRAPTOR_ACTOOL`, `XCODE_VERSION_PLIST` and `SWIFT_BUILD_BIN` set (3.INIX-537 section 7).
4. On the Mac, run `apple-tools-oracle` mode `momcgen`, `ib-oracle`, and `xctest-oracle` with `script=scripts/assets/vm_608.sh`, `runner=xcode26` and `runner=xcode27` (sections 3 to 5).
