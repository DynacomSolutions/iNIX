# INIX-119 and INIX-114: ibtool oracle for the rejected shapes, and the tvOS exit 255

Tasks: 4.INIX-119 and 4.INIX-114 in `TASKS.md`. Date 2026-10-25. Reference output is real `ibtool` 24127 (Xcode 26.0, macOS 26.5 VM) from `ib-oracle.yml` on `mac-vm-apple`, committed under `docs/research/artifacts/inix-119/oracle/` and used for comparison only, never as a build input.

## 1. Oracle runs

| Round | Run | Content |
|---|---|---|
| 1 | 40174795599 | 17 new documents (iOS 11, macOS 4) and the second `tvos-diag` probe set. Every new iOS and macOS document compiled with exit 0. |
| 2 | 40176282739 | `ConstraintOrder`, `Unwind` and the corrected tvOS document type. All exit 0, tvOS included. |
| 3 | 40191676394 | `TableViewA`, `TableViewB` (exit 0) and `FontsColors2` (exit 1, section 5). |

`ib-oracle.yml` now compiles every `.storyboard` and `.xib` in a platform folder, so a new fixture needs no workflow edit.

## 2. 4.INIX-114: why `ibtool` exited 255 for tvOS

The guess in `inix-019-ib.md` section 3.1 (the IB agent cannot use the tvOS simulator runtime in a headless session) is **refuted**.

- `ibtoold` (the daemon behind `ibtool`) aborts with a DVT assertion `platform == _platform` inside `-[IBDocument setPlatform:]`, called from `-[IBDocument setTargetRuntime:]` while unarchiving the document. Evidence: the `ibtoold-*.ips` excerpts in `diag/70-crash-reports.txt`. `ibtool` reports only the lost daemon, hence exit 255 and no message.
- Cause: the fixture header was `type="com.apple.InterfaceBuilder3.CocoaTouch.Storyboard.XIB"` with `targetRuntime="AppleTV"`. The document type fixes the platform to iOS; `AppleTV` contradicts it. A tvOS storyboard must use `type="com.apple.InterfaceBuilder.AppleTV.Storyboard"`.
- Proof: the same empty document with only the type changed (`diag/80-alt-header.txt`) compiles with exit 0 in the same job and writes `Info.plist` and two nibs. No simulator was booted for that probe.
- Other hypotheses, each tested in the same job: booting a tvOS 26.0 simulator first (`diag/62` to `69`) did not change the exit code of the old header (`diag/65`, exit 255) while the iOS control passed (`diag/67`); `--target-device tv`, `--platform`, `--sdk` and minimum target variants all failed alike with the old header (round 0, `tvos-diag/`); no `IBSC_*` string exists in `ibtool`, `IBFoundation` or the IB plug-ins (`diag/52`), only `IB_DOCUMENT_COMPILATION_MODE`, `IB_IS_USING_BOOTED_SIMDEVICE`, `IB_USE_IOSURFACES`, `IB_USE_RENDER_SERVER` and `IB_LAYOUT_RULE_PATHS`. `launchctl asuser` is not permitted for this user (exit 1), `arch -arm64` changes nothing.
- A document that says iOS but is compiled with `--target-device tv` gives a normal error (`diag/81`): `iOS storyboards do not support target device type "tv".`

No VM image or session change is needed.

## 3. Fixtures and the compiler result

Every document below is compared object graph to object graph (`ibcompare.py`), index for index. Key tables are not compared (section 5).

| Fixture | Shapes it adds | Result |
|---|---|---|
| `ios/SizeClasses` | `widthClass` and `heightClass=regular` variations; stored constant follows the design device | equal |
| `ios/Segues` | presentation segues (two styles, one transition style), embed segue with container view, button-triggered segues | equal |
| `ios/Cells` | two prototype cells, no accessory, table without header, navigation item without title, plain destination controller | equal |
| `ios/Buttons` | styles plain, tinted, gray; system, rounded, custom, info, add, detail disclosure buttons without configuration | equal |
| `ios/SystemImages` | SF Symbol on a button configuration and an image view | equal |
| `ios/FontsColors` | five text styles, medium weight, italic, named font, custom sRGB, custom grey, two system colours | equal |
| `ios/ConstraintKinds` | relations, multipliers, priorities, left/right/bottom, centre within margins, self-owned constraint | equal |
| `ios/ConstraintOrder` | every kind of other item, written in scrambled order | equal after a refit (the rule fitted to round 1 failed on two of three groups) |
| `ios/Unwind` | unwind segue, exit placeholder | equal |
| `tvos/Main` | button, `primaryActionTriggered`, legacy top and bottom layout guides | equal |
| `ios/TabBar`, `SplitView`, `PageView` | the three container controllers | equal |
| `macos/MenuBar.xib` | File and Edit menus, modifier masks, recent documents menu | equal |
| `macos/Solved` | Window storyboard with Xcode-solved frames | equal except the random UUID |
| `macos/Controls` | window controller with identifier, check box, pop-up, image view, secure text field | equal except two random UUIDs |

Rules that rest on little data (each is flagged in the code and needs the round 3 samples to harden): constraint order inside an owner group (13 groups in 8 documents, refitted once), `IBUINibLNEVersionKey` (a rule that fits 10 nibs with the key and 18 without), the plain `UIViewController` object for a segue-only destination (1 sample), tab bar height 72 (1 sample), connection order of the main menu (1 sample), a non-required size constraint staying with the declaring view (1 sample).

## 4. Auto Layout frames (4.INIX-115 limit)

`macos/Solved.storyboard` holds the frames that `ibtool` wrote for `Window.storyboard` (text field 18,234,444,16; button 216,20,48,24). `ibtool` leaves them unchanged, so a document already saved by Xcode compiles identically on Linux. A hand-written frame still needs the control's intrinsic size: text height comes from font metrics and button width from the text width. The compiler does not solve layout, so `Window.storyboard` keeps its two documented unequal strings. Limit: no Linux font metrics for AppKit or UIKit text.

## 5. What stays unequal or unsupported

- **Bytes** (4.INIX-462). Solved to the extent the data allows; see section 7. 41 of the 49 compiled nibs are now byte equal to `ibtool`.
- **Sets** (`NSSet`) are written in hash order, so the graph comparison treats them as unordered.
- **macOS table view** (`TableView`, `TableViewA`, `TableViewB`): about 60 objects whose geometry `ibtool` recomputes. Three samples do not give a formula: the column width stayed 300 (B), became 265 for 280 (A) and stayed 426 (original) while the table frame was 458, 298 and 438 wide and the horizontal scroller got 17 points height and a `NSPercent` of 0.9563 only in the original. Not compiled; needs more size samples or a model of `NSTableView` tiling.
- **`FontsColors2`** (text styles `LargeTitle`, `Title2`, `Title3`, `Callout`, `Footnote`, `Caption2`; eight weights; eight more system colours) made `ibtool` fail with `Internal error` (`logs/ios-compile-FontsColors2.storyboard.txt`). One name in it is invalid (likely `linkColor`, `separatorColor` or a weight spelling); the fixture was removed and not retried because three runs are the limit. Those styles, weights and colours stay rejected by the compiler.
- **tvOS**: one sample (button, centre constraints, no safe area). The compiler adds the two legacy layout guides and the 29 pt medium button font from it; other tvOS elements are untested.
- Controls beyond label, button and image view on iOS (text field, switch, slider, stack view, scroll view, collection view) and the other AppKit controls were not in the list of rejected shapes and have no fixture.
- Runtime: nothing loaded a Linux-written nib in UIKit or AppKit (harness added by 4.INIX-462, run pending, section 7).

## 6. Checks

- `python3 -I scripts/ib/selftest.py`: 18 tests, offline, now covering 34 matrix rows (33 compiled, 31 equal, 1 unsupported: the macOS table view; the two others unequal are the Window storyboard residual and the Window assembly row).
- `python3 -I scripts/ib/ibcompare.py` prints one line per reference file; only `macos/Window.storyboardc/WIN-01-vc-view-WIN-01-vw.nib` is unequal (two solved frames).
- Mutation tests change exactly the expected files for the new fixtures; rejection tests cover unknown styles, system colours, presentation styles, tab items, menus, check box state and tvOS variants.

## 7. Leftovers (4.INIX-462)

**Key table order (solved on Linux).** The key table is the enumeration of a hash table, not a sort. Evidence: for every nib the keys are in non-decreasing order of `CFStringHash(key) % size` with a few displaced neighbours, and `size` is one of the NSDictionary prime sizes (23, 41, 71, 127, 191, 251 for 17 to 156 keys). The model in `nibarchive.key_order`:

1. Keys are inserted in depth-first order of the object graph: a key, then (if it points at an object not yet seen) that object's keys, in value order.
2. The table is open addressing with linear probing, starts at 3 slots and grows through 7, 13, 23, 41, 71, 127, ...; on growth the old table is re-inserted in slot order.
3. The finished table is copied once more, in slot order, into a table sized for the count; its slot order is the key table.
4. Growth thresholds and the final size rule are fitted: the table grows when the count reaches 3, 7, 13, 21, 34, 54, 87, 120, 157, 239, ...; the final table is the smallest size with capacity 3, 6, 11, 20, 33, 53, 86, 119, 156, 238, ... at least the count.

`CFStringHash` is the one in CoreFoundation (four characters per step, multiplier 67503105, final `r + (r << (len & 31))`). The first attempt in 4.INIX-119 failed because it left out that final shift and had no probing or growth history.

Result: 33 of 36 distinct reference key tables are reproduced exactly (102 of 112 files). Three differ by two adjacent keys (a 44 key iOS navigation controller nib, the 71 key macOS main menu nib, the 28 key macOS controller nib): the insertion order of a few keys is not the plain depth-first order, and the constants in step 4 are fitted to 36 tables, so they may be off for tables above 156 keys (never seen). Treat the model as a strong fit, not a proof.

Two more byte rules found while closing the gap: a class with a superclass entry (`UIColor` to `NSColor`, `UIFont` to `NSFont`, `_UILayoutGuide` to `UIView`, `_UILayoutSupportConstraint` to `NSLayoutConstraint`, `UITableViewCellContentView` to `UIView`) carries that class index as its extra and the superclass is appended to the class table if absent; an object without values points at value 0; the nib ends in `LNE\0` exactly when it has `IBUINibLNEVersionKey` (24 of 24 samples).

`nibarchive.write` applies all of this when it is not given a key table. `selftest.py` checks that at least 85 percent of the reference key tables are reproduced and that at least 41 compiled nibs are byte equal. Still unequal at byte level: the three key tables above, the `NSSet` element order (hash of object addresses, not modelled), two `UIWhite-Double` values where `ibtool` writes ten decimals but others keep full precision, and the two documented Window frames.

**INIX-115 evidence.** `docs/research/evidence/inix-115-evidence.json` was regenerated by `make_evidence_115.py` on the committed tree (fixture hash, oracle outputs and logs now match the 4.INIX-119 tree).

**Mac run (pending the maintenance hold).** Added for one `ib-oracle.yml` dispatch with `variants=nib-load`:
- `examples/ib-fixtures/macos/TableViewS01..S18.storyboard`: one scroll view with width 200 to 500 and one to four columns of various widths, for the tiling model.
- `examples/ib-fixtures/ios/FontsColors2Probe01..22.storyboard`: one label each (six text styles, eight weights, eight system colours), and `FontsColors2ProbeRes*` for the colours with a `<systemColor>` resource entry. The failing ones name the cause of the `Internal error`.
- Step `Load Linux-written nibs`: `scripts/ib/nibload/{mac,ios}.swift` load `docs/research/artifacts/inix-462/linux-nibs/{MainMenu,BadgeView}.nib` in AppKit and in an iOS simulator, with the `ibtool` nib as control, and print whether the outlets are connected.

### 7.1 Mac runs (ib-oracle runs 40235546391 and 40236197680, variant nib-load; kept outputs in `docs/research/artifacts/inix-462/oracle/`)

- **Nib load, iOS (iPhone 16 simulator, iOS 26.0): proven.** The Linux-written `BadgeView.nib` and the `ibtool` nib print the same: `objects=1 badge=true`, `captionLabel=true text=Caption`, `iconView=true`, `subviews=2 constraints=5`, exit 0. UIKit accepts a Linux nib and both outlets connect (`nibload/24-*`, `25-*`).
- **Nib load, AppKit: not proven in these two runs (proved in 4.INIX-475, section 7.3).** The harness did not build in either run (`NSNib(contentsOf:)` unavailable; then `NSNib(nibData:bundle:)` is not optional). Fixed in `scripts/ib/nibload/mac.swift` (plain `let`) but not run: a third dispatch waits for the Mac hold. The `exit=0` lines for steps 11 and 12 are `limit` swallowing the missing binary, not a pass. Follow-up: one `variants=nib-load` run.
- **FontsColors2: solved.** 30 probes, one failure: text style `UICTFontTextStyleLargeTitle` gives `Internal error`. Its correct IB spelling is `UICTFontTextStyleTitle0` (control `FontsColors2ProbeTitle0` compiles, exit 0). The other five text styles, eight weights and eight system colours (with and without a `<systemColor>` resource) are accepted. The compiler still rejects those names until a reference nib is extended to them (not done here).
- **NSTableView tiling: fitted** in `scripts/ib/tiling.py` on 19 samples (scroll view width 200 to 500, one to four columns, intercell 17, clip width cw = W-2). The nib column widths are the XML widths, except that a single column whose `c + 17` is one point below `cw` loses 15 (four samples). The scroller shows when `sum(c) + 17 n > cw`: clip height 181, scroller frame `{{1, 182}, {cw, 17}}`, table width `sum(c) + 17 n + 15`, `NSPercent = cw / (table width - 20)` (eight samples, exact to four decimals). Otherwise the table is `cw` wide, clip height 198. `selftest.py` checks all 19. Not resolved: the original `TableView` sample (440, [426]), where `ibtool` hides the scroller and writes `cw / (c + 32)`; the range `cw-16 <= need <= cw`; multi-column shrink. The NSTableView object graph (about 60 objects) is still not compiled; this is the geometry model it needs.


### 7.2 Compiler leftovers (4.INIX-476, Linux only)

Byte-equal compiled nibs, counted by `ibcompare.compile_all()` against every committed `ibtool` output: **41 of 49 before, 147 of 151 after** (the set grew by the 21 macOS table view and 30 FontsColors2 nibs below; on the old 49, 45 of 49).

- **NSTableView object graph: compiled, byte for byte.** `macnib.table_nib` writes the scroll view, clip view, table view, columns, header and data cells, both scrollers, the pan gesture recogniser and the oid tables (about 85 objects for one column, 6 more per extra column). Geometry comes from `tiling.py`. All 18 `TableViewS01..S18` view nibs, `TableViewA`, `TableViewB` and the original `TableView` view nib are equal to `ibtool` (`TableView`: the 440 / [426] case is laid out with the scroller hidden-but-laid-out; `tiling.tile` now returns it, with `NSPercent = cw / (c + 32)`). The ranges no sample covers (`need` in `cw-16..cw`, except one column at `cw-1`) now raise `ValueError` instead of guessing. Rules found on the way: an outlet to an id that is not in the document is dropped (the fixtures name `TS01-01-ck`); `AutomaticTableColumnIdentifier.N` starts at 0; the NSNumbers of the font descriptor (int 3, double 11.0) are the same objects as the oid values 3 and 11 (numbers are shared by value); colour fallbacks keep 10 decimals (`0.4246723652`, `0.6666666667 1`).
- **Window controller nib: one of two connection orders.** In the 18 samples `ibtool` writes the content controller's `storyboard` connection second (9 nibs) or last (9 nibs), with identical content otherwise, so the order varies between runs (as the view controller UUID does). `Storyboard.compile(..., swapper_last)` produces both; `ibcompare.mac_uuids` reads which one the reference has, the way it already reads the UUIDs. A given run of `ibtool` cannot be predicted from the input.
- **Text styles, weights, colours.** The 30 FontsColors2 outputs were still in the job logs of ib-oracle runs 40235546391 and 40236197680 (`gh run view --log`, `extract_oracle.py`); they are committed in `docs/research/artifacts/inix-476/oracle/ios/compiled/` and compared byte for byte. Added: `UICTFontTextStyleTitle0` (31 pt), Title2 (19), Title3 (17), Callout (13), Footnote (12), Caption2 (11); the eight system font weights (`.SFUI-Ultralight` traits 16, Thin 4, Light 8, Regular 0, Medium 0, Semibold 2, Heavy 2, Black 2; `bold` equals `boldSystem`); the colours `systemBlueColor`, `systemGreenColor`, `systemGrayColor`, `tertiaryLabelColor`, `secondarySystemBackgroundColor`, `separatorColor`, `linkColor`, `systemOrangeColor`. `UICTFontTextStyleLargeTitle` stays rejected (ibtool rejects it too). Also found: `UIViewDoesNotTranslateAutoresizingMaskIntoConstraints` is archived only for a view that a constraint refers to (the lone label of a probe has the attribute and no key), the same rule `macnib` already had.
- **Key tables.** The three tables that differed: the 44 key navigation controller nib and the 71 key MainMenu/MenuBar nibs are fixed by one change to the insertion order: an object's keys are inserted where the encoder numbers the object (the reference to the next unnumbered object), not for every reference. A reference to an object numbered earlier, or one that a later key encodes (`UINavigationItem.UINavigationBar`), adds no keys at that point. 34 of 35 distinct reference key tables are reproduced now. See the end of this section for the 28 key table.
- **`UIWhite-Double`** of a grey is written with ten decimals (`0.3333333333`), RGB doubles keep full precision: fixes `FontsColors`.
- **NSSet order: not modelled.** Two nibs have a multi-element `NSSet` (Main DET view: guide, label, button, constraint; SizeClasses: label, guide, four constraints). Neither the object index, the class nor the insertion order explains both; the order is the hash of object addresses, which the file does not hold. `SizeClasses` stays unequal at byte level (graph equal; `nibarchive.graph` compares sets unordered).

### 7.3 AppKit nib load and table tiling (4.INIX-475; ib-oracle runs 40248755119 `variants=nib-load` and 40252349112; outputs in `docs/research/artifacts/inix-475/oracle/`)

- **Nib load, AppKit: proven.** The fixed `scripts/ib/nibload/mac.swift` builds (`10-mac-build`, exit 0). The Linux-written `MainMenu.nib` and the `ibtool` nib print the same lines: `instantiate=true objects=4 delegate=true`, `window=true title=Window`, `mainMenu=["IBFixtures"]`, exit 0 (`nibload/11-*`, `12-*`). AppKit accepts a Linux nib and the `window` outlet of the custom `AppDelegate` connects. Both nibs were loaded by the same binary in the same session.
- **NSTableView tiling: fitted on 57 samples** (19 before, `TableViewS19..S55` now; generator `scripts/ib/gen_table_samples.py`; run 1 had 20, run 2 had 17 for the band edges). With `d = need - cw` (`need` = column widths plus 17 per column, `cw` = scroll view width - 2, scroll view height 200) the model in `tiling.tile` is:
  - `d <= -16`: nothing changes; table is `cw` wide, no scroller.
  - `d = -15` and `d = 0`: the last column becomes `last + 5 - d` (so `need` becomes `cw + 5`); table still `cw` wide, scroller hidden, `NSTvFlags` 37748736.
  - `d = -14..-1`: the last column loses 15 (this is the old "one column at cw-1" case, now many samples, also multi-column).
  - `d = 1..5`: the last column becomes `last + 5 - d`; `NSTvFlags` 37748736; the horizontal scroller is laid out at `{{1, 182}, {cw, 17}}` and carries `NSPercent = cw / (need + 15)` using the XML widths (0.949, 0.946, 0.943, 0.9401, 0.9371 at `cw` 298), but stays hidden; table `cw` wide, clip height 198.
  - `d >= 6`: scroller shown, as before (`sum + 17 n + 15` wide, clip 181, `NSPercent = cw / (width - 20)`).
  - The `refusal` for `cw-16..cw` is gone. All 55 table view storyboards, plus `KeyTable01..03`, now compile with an equal object graph (`ibcompare`); `selftest.py` checks the 57 tiling samples and 224 of 231 nibs byte for byte.
- **Not explained:** the original `TableView` sample (scroll view 440 x 230, `[426]`, `d = 5`) has a 458 wide table, a 228 high clip and the scroller flags of a shown scroller, while the 200 high `d = 5` samples (`TableViewS46`) give the model above. Height is the only difference found; it is kept as a special case (`height != 200`). Follow-up: one run with `d = 5` at heights 230 and 260. Also open: the boundary `d = -15` was seen for one and two columns only at width 300, and `d = 1` at widths 200, 300 and 440; three and four columns in the `d >= -15` bands were seen only at `d = -9` (`[80, 80, 80]`) and `d = -16`.
- **Controller key table (28 keys).** `KeyTable01..03` (Solved variants: no outlet, no custom class, two outlets) give the same reference key table as `Window` and `Solved`: all five reference tables are identical, so more samples of this shape cannot separate the model from the truth; the difference to the model (two adjacent runs of the table: `NSOidsKeys`, `NS.intval` sit at the start in the model and at the end in `ibtool`) needs a different key set. Found on the way: a controller whose view only has an action targeting it (no outlet) still gets the non-empty `NSExternalObjectsTableForViewLoading`; two outlets are written in property name order (`runButton` before `statusField`). The five 28 key controller nibs stay unequal in bytes (key order only).
