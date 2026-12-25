# Xcode 27 oracle for ibtool, momc, mapc and coremlc (4.INIX-519, gap G4 of inix-059)

Oracle: Xcode 27.0 (27A266a) on macOS 26.5, runner `[apple-builder, apple-xcode27]`. Twin jobs with fixed labels (YAML anchors, no `runs-on` expression) were added to `ib-oracle.yml` (`ibtool27`, input `runner=xcode27`) and `apple-tools-oracle.yml` (`apple-tools27`, `coredata-hash27`, `mapc-lab27`, input `runner=xcode27`). The Xcode 26 path was also made independent of `/Applications/Xcode_26.app` (it is `/Volumes/Xcode/Xcode.app` on the 27 runner). The texture jobs (`TextureConverter`) were not given twins: they are outside the row.

Outputs are committed in `docs/research/artifacts/inix-519/`: `oracle/` (Xcode 26.0 outputs of the new table samples), `oracle-xcode27/` (ibtool outputs for every fixture, `appletools/` for momc, mapc, coremlc, Core Data labs), `linux-nibs-xcode27/`.

## ibtool

Every fixture of `examples/ib-fixtures` (iOS, macOS, tvOS, Capacitor) compiled on Xcode 27.0. `INIX_IB_XCODE=27` makes `scripts/ib` write what Xcode 27 writes; the default stays Xcode 26.0. Result of `ibcompare` (graph and bytes): 333 of 335 nibs byte-equal on both Xcode 26.0 and Xcode 27.0. The two left are the same on both: `SizeClasses` (NSSet order is a hash of object addresses) and the `Window` view (two solved Auto Layout frames).

Xcode 27 differs from 26 in these places (all in `xib2nib.py`, behind the switch):

1. `IBUINibLNEVersionKey` (value 1) is written into the root object of every UIKit nib (101 of 101 nibs; on 26 only into 10 plain controller nibs).
2. A size constraint of a control (label, image view, button) lives on the view that declares it, not on the control.
3. Named system colours and greys have their `-Double` components rounded to 10 decimals; an unnamed colour (the button tint) keeps full precision; every button configuration gets its own tint object.
4. `UIBackgroundConfiguration` of a button configuration lists each key followed by its `hasCustomized-` flag.
5. The three icon button types (infoLight, contactAdd, detailDisclosure) have no title content.
6. A tab bar is 54 high (frame 83 given; any other frame refuses in 27 mode, since only that one was seen).
7. The table cell separator is inset on the left only (`w - 8` wide, centred at `w/2 + 4`).

Refusal: a tab bar frame other than 83 high, and everything the 26 compiler already refused, refuses in 27 mode too.

### Nib leftovers (closed)

- **440 x 230 `NSTableView`.** It was not a property of the document, of the height, or of the origin. Sixteen height samples (S56 to S71), twelve vertical-scroller samples (S72 to S83), sixteen origin samples (S84 to S99) and eight single-change copies of the original (S100 to S107) all gave the normal `d = 5` result. The probe `variants=cold` then compiled the byte-identical `TableViewS105` first and the original `TableView` third in one job: the first table view of an ibtool run (job) is laid out with the scroller laid out and the table wider than the clip, whichever document it is; the same document later in the job is normal. Same on Xcode 26.0 (run 40798221667) and 27.0 (run 40798225139). `tiling.tile` now has `cold=True` for that case (only `d = 5` was seen cold, other values refuse); `ibcompare.mac_uuids` reads from the reference whether a nib was the cold one, as it does for the random UUIDs. A scroll view at origin (0, 0) is archived as `NSFrameSize` only (S97). 107 table view storyboards, all byte-equal.
- **28-key controller table.** All five reference nibs (`Window`, `Solved`, `KeyTable01..03`) have the same key set, so no more samples of this shape can separate a model from the truth, and the search for a model (moving one or two insertions of the order; the growth-threshold search did not finish) found nothing that also keeps the other 40 tables. The table is therefore taken from the references (`nibarchive._KEYS28`) for exactly that key set, marked `shortcut:` in the code. The five controller nibs are byte-equal now (they were the five of the seven left).

## momc, mapc, coremlc

`INIX_COREDATA_XCODE=27` and `INIX_COREML_XCODE=27` (default 26; any other value refuses). `scripts/appletools/xcode27_compare.py` compares the Linux writers with the committed Xcode 27 outputs and fails if an oracle group is missing:

| group | files | byte-equal to Xcode 27.0 |
|---|---|---|
| `vinfo` (VersionInfo.plist and .omo, 178 sets, short and long source paths) | 356 | 356 |
| `omo3` (135 feature sets, three momc runs each) | 135 | 135 (124 written equal; 11 H sets whose momc runs differ and T04, a hierarchy outside the oracle, refused) |
| `mom4`, `mom5`, `mom6` (.mom, .omo, VersionInfo.plist of the lab models) | 74 | 74 |
| `mapc` (14 XDPMModel-archive mapping models) | 14 | 14 |
| `wide` (momc, mapc, coremlc of the 4.INIX-127 fixtures) | 91 | 91 |

What differs from Xcode 26.0: the `.mom` writes `CDMCompilerToolVersion` 25249.0 and `CDMCompilerXcodeVersion` 270000 (26: 24299.0 and 260000); the ML Program `model.mil` has `buildInfo` 3600.16.1 and 3600.25.1 (26: 3500.14.1, 3500.32.1); in `Structure 2.omo` the flattened subentities under `Leaf` are `Leaf, Twig` (26: `Twig, Leaf`; this order is address based, so it is only verified for that hierarchy and other hierarchies keep refusing). Nothing else differs: `.omo`, `VersionInfo.plist`, dictionary orders (864 of 864), string hashes, tagged-pointer table (2362 lines equal), `.cdm` files and all 72 other Core ML files are byte-equal to Xcode 26.0. The `mapping/*/xcmapping.xml` files differ only because genmap writes a fresh UUID and Xcode 27 changed model hash numbers; the `.cdm` output is the same.

The Linux-written nibs in Xcode 27 mode load on Xcode 27.0 (`variants=nib-load27`, run 40817561550, `oracle-xcode27/nibload27/`): AppKit instantiates `MainMenu.nib` with the outlets connected, and UIKit in the iOS 27.0 simulator loads `BadgeView.nib` with both outlets and 7 constraints, the same lines as ibtool 27's nib (the Xcode 26 mode gives 5 constraints).

Apple's own frameworks on Xcode 27 load all 33 Linux-built outputs (`oracle-xcode27/appletools/logs/load-linux-built.txt`).

The disassembly labs (`coredata`, `omo`, `omo2`, `cfplist`, `momctrace`, `momc`, `momcdis`) ran on Xcode 27 and their logs are committed gzipped under `appletools/logs/`; they are reverse engineering aids and were not compared line by line.

## Not done

- Metal (`metal`, `metallib`) is in the `tools` scope and its 108 Xcode 27 outputs are committed, but every one differs from Xcode 26.0; that is G10 and was not compared.
