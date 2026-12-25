# INIX-618: macOS application scenes, WatchKit storyboards and the Xcode 26 symbol lane

Task: 4.INIX-618. Date 2026-10-31. Gate: the Linux output is byte-equal to Xcode 26.0 (17A324) and Xcode 27.0, or the input is refused with a stated reason. The Mac is an oracle only.

Scope, after checking what PR #599 (inix-567) and PR #592 (inix-567a) already cover. #599 records WatchKit storyboard output (oracle567.sh section E) but refuses it on Linux; #592 is lipo only. Neither writes anything this row needed, so all four parts are here:

1. macOS application scenes, written by the ibtool stand-in.
2. Asset symbol probes on Xcode 26.0, so that `compare_symbols_569.py` has both lanes.
3. The WatchKit storyboard writer.
4. actool symbol extensions in NO mode with thinnable sets (added by the coordinator).

Out of scope, owned elsewhere: the single-size icon scaler (INIX-547), tvOS brand stacks (#599) and the macOS icon car (#578).

The branch merges origin/inix-570 (PR #587), origin/main, origin/inix-569 (PR #586, for `compare_symbols_569.py` and the thinning code) and origin/inix-567 (PR #599, for `oracle567.sh` and the WatchKit fixtures). It stacks on those three PRs.

## 1. Oracle runs

| Run | Xcode | What |
|---|---|---|
| 41183080078 | 26.0 | `ib-oracle.yml`: macos618, watch618, system font widths, and the existing fixtures |
| 41183082531 | 27.0 | the same |
| 41183085110, 41183087270 | 26.0 | `actool-oracle.yml` scopes `symbols122` and `symbols122b`: the asset symbol probes |
| 41183089714 | 26.0 | `actool-oracle.yml` scope `actool569`, groups `y_no_*` |
| 41183092090 | 27.0 | the same |
| 41184929657, 41184932109 | 26.0, 27.0 | `ib-oracle.yml` round 2: show destinations with outlets, window position masks, constraint group order, deployment targets 11.0, 14.0 and 26.0 |
| 41194574896, 41194576749 | 26.0, 27.0 | round 3 (dispatched from the side branch `inix-618e`, whose fixture commit is in this branch): 16 `macos618e` documents, a tall view under a row of buttons |

Evidence:
- ibtool: `docs/research/artifacts/inix-618/oracle` (Xcode 26.0) and `oracle-xcode27` (Xcode 27.0), with `macos618`, `watch618`, `fontwidths618.txt.gz`, the WatchKit logs and `run-id.txt`.
- Asset symbols: `examples/symbols-oracle/oracle26/<case>/GeneratedAssetSymbols.swift`.
- Fixtures: `examples/ib-fixtures/macos618` and `watch618`, written by `scripts/ib/gen_fixtures_618.py`.

## 2. Results

| Check | Xcode 26.0 | Xcode 27.0 |
|---|---|---|
| `compare_symbols_569.py` | 94 equal, 46 refused, 0 WRONG | 94 equal, 46 refused, 0 WRONG |
| `compare_569.py` (with `INIX_VIRAPTOR_ACTOOL`), including `y_no_*` | 50 equal, 56 refused, 0 WRONG | 50 equal, 56 refused, 0 WRONG |
| `watchsb.py` (watch618, compile and link) | 21 equal, 14 refused, 0 WRONG | the same |
| `ibcompare.py`: macos618 (20 documents), macos618b and c (deployment targets 11.0 and 14.0, 4 each), macos618e (16), macos551/CollectionMenu | 43 documents byte-equal; PosPartial, PosRight and the four at 26.0 refused; 0 WRONG | the same |
| `scripts/ib/selftest.py` | 24 tests OK | (both lanes inside) |
| `scripts/swiftbuild/standins/selftest.py` | 34 tests OK, 1 skipped | |

Xcode 26.0 and 27.0 write different symbol files for 22 of the 140 probes. The stand-in follows `INIX_ACTOOL_XCODE` and is equal on both.

## 3. macOS application scenes (macnib.py)

`CollectionMenu` (the Kingfisher macOS `Main.storyboard` shape, 4.INIX-551) was refused for its application scene, its show segues and the button frames that ibtool solves. It is now byte-equal on both Xcodes, at 11.0, 12.0 and 14.0. The other 39 written probes are byte-equal too.

What ibtool writes, measured on the probes:

- **MainMenu.nib** for the application scene; `Info.plist` gets `MainMenu` in `NSViewControllerIdentifiersToNibNames` but not in the UUID table. A storyboard with only the application scene has no UUID table, and its entry point is `MainMenu`.
- **Window rectangle.** Without `initialPositionMask` the window is centred on the design screen, in half points (`{{600, 378.5}, {480, 270}}` for 480 × 270 on 1680 × 1027). With all four struts the document's origin is kept (CollectionMenu). Other masks were refused here; 4.INIX-625 measured all of them (see inix-625-window-position-masks.md).
- `visibleAtLaunch` changes nothing in the nib (`NSWTFlags` stays 1618477056).
- `minSize` adds `NSWindowContentMinSize` (the size) and `NSMinSize` (32 points taller, for the title bar). One sample.
- **Show segues.**
  - The source controller gets one `NSStoryboardShowSegueTemplate` per segue: trigger `IBSegueTriggerAction`, the destination's nib name and its UUID.
  - The view nib connects each button to a placeholder with `perform:`. The placeholders are numbered: the controller first (only when something in the view uses it), then the templates.
  - The destination gets its own nib and appears in both `Info.plist` tables.
- **Plain view controllers.** A controller without a custom class whose view uses nothing of it is a plain `NSViewController`, not a class swapper. A show destination has no `connectionsRequireClassSwapperForStoryboardCompilation`.
- **Solved button frames.** ibtool runs Auto Layout over a view's constrained push buttons and writes the solved frame, whatever the document says:
  - Height 24. Width = ceil(text width) + 24, where the text width is the sum of the 13 pt system font advances and pair kerns.
  - 20 titles measured, all equal. `scripts/ib/fontwidths618.swift` measured every printable ASCII character and pair on both Xcodes; the tables are identical and stored in `scripts/ib/font_widths_618.json`.
  - A button centred on a half point rounds up (367.5 to 368).
  - Everything else in the view must be pinned on both sides of each axis, or the frame is refused.
  - When the view has other controls (no metrics on Linux), the document's frames are kept, but only if each button's width agrees with the measured one. The hand-written `macos/Window` fixture has a stale width and is now refused on this path. It was written with the wrong frames before (the known residual of 4.INIX-019).
- **Constraint groups.** In AppKit, a view's constraints are written in groups, one per subview. The groups go by the distance of each subview's top-left corner from the superview's top-left corner, in the document's frames (not the solved ones).
  - The rule matches every AppKit view nib in the references: 63 of them, among them CollectionMenu, OrderScroll, OrderChain, OrderStagger, OrderTieX, the Metrics probes and the 16 macos618e probes, on both Xcodes.
  - Round 1 used the horizontal centre for views that overlap vertically. Round 2 disproved that (OrderScroll), and round 3 (macos618e: the tall view's x, width and height, the row's x and length, document order) pinned the distance rule down.
  - The rule was also tested against other keys: top then x, x + top, top + x / k, the larger coordinate, and the centre's distance. Each fails on some of these nibs.
  - The solved frames would put MetricsCentre and MetricsTrail in another order, which is why the document frames are used.
- An empty custom view under Auto Layout is a class swapper to `NSView` (macos618e).
- **Deployment target.** macos618b (11.0) and macos618c (14.0) write the same nibs as 12.0. 26.0 (macos618d) changes the menu items (`NSAllowedForLimitedAppMode`), the window controller nib (one object more) and the external object tables (`NSMutableDictionary`). A macOS storyboard with a target above 14.0 was refused here; 4.INIX-623 measured 15.0 to 27.0 (see inix-623-macos-deployment-targets.md).
- **Window position masks** other than all four struts (PosPartial, PosRight) were refused here; PosAll is byte-equal. 4.INIX-625 writes every mask, and PosPartial and PosRight are byte-equal.
- **The `perform:` connectors** of two show segues come in either order between runs (CollectionMenu at 11.0 on Xcode 27.0, against 14.0 on the same Xcode). They are hinted like the other orders below.
- **Show destinations without a class** are a plain `NSViewController` even when an outlet uses them (ShowOutletPlain). A window's content controller that its view uses is a class swapper (KeyTable02).
- `NSSymbolicConstant` `NSSpace` is written for AppKit's standard spacing of 12 as well as 20.
- `NSStackView` priorities and spacing are floats; the default hugging priority is 249.99998474121094.
- **Key tables.** The AppKit controller and view nibs here have three key sets whose order the hash model gets wrong: NS.intval and NSAccessibilityConnectors share a bucket. The measured orders (one per key set on both Xcodes) are in `nibarchive._MEASURED`.

### Orders that change between ibtool runs

These orders differ between runs of one document, or between two documents with the same shape, on the same Xcode. So no rule can reproduce them:

- the menu actions of MainMenu.nib (AppDelegate and AppVisible, one shape in two orders);
- the outlet connections of a window controller nib (ShowOne on Xcode 26.0 and 27.0);
- an outlet inside a collection view against the controller's own (CollectionMenu).

The stand-in writes document order, which is one of ibtool's orders. The comparison reads the reference's order (`menu_order`, `wc_order`, `view_order` in `ibcompare.mac_uuids`) and is then byte-equal. The `swapper_last` hint of 4.INIX-551 already worked this way.

### Wiring

`scripts/swiftbuild/standins/ibtool.py` decides by the document's own type, since Swift Build may pass no `--platform`:
- AppKit storyboards and XIBs go to macnib.py, through `--compile` and the two-step `--compilation-directory` / `--link` form.
- A class with `customModuleProvider="target"` takes `--module`.
- macnib.py, cfplist.py, watchsb.py and the font table are installed by `make_developer_dir.py`.

## 4. WatchKit storyboards (watchsb.py, cfplist.py)

`Interface.plist` is a CF binary property list:
- `controllers` maps each controller's identifier (or `controller-<id>`) to `{items, controllerClass}`.
- `root` is the entry controller's key, or the array along its `nextPage` segues.

The writer models Core Foundation byte for byte (`scripts/ib/cfplist.py`):
- **Hash.** CFStringHash, 64-bit, over the UTF-16 units: all of them up to 96, else the first, middle and last 32.
- **Dictionary order.** Linear probing; the table size comes from CF's prime table, and the table grows from empty, rehashing in bucket order.
- **Object order.** Depth first: the dictionary, its keys, then each value with everything below it.
- **Uniquing** is by identity, not by value:
  - Strings short enough to be tagged pointers, literals and numbers are one object each.
  - A string copied from the document is its own object at every use. The root names are copies of the keys.
  - A boolean is written at every use, but every reference names its first copy.
- **The link step** reads the compiled file and inserts its keys again in file order, into a growing table. That explains 393 of the 394 dictionaries measured. The exception has 32 keys, so dictionaries over 20 keys are refused. (4.INIX-624 replaces this with a measured link model and drops the limit: docs/research/inix-624-watchkit-hash-buckets.md.)

**Item keys.** For an image:
- width and height only when given;
- `property` when an outlet names it;
- `alignment` if not left, `verticalAlignment` if not top;
- `contentMode` 1 for aspect fit;
- `type` image and `duration` false.

A label has type, text and fontScale 1.0. A button has title, type, width and action. A group has type, width and items. All the observed key orders come from one insertion order (`watchsb.KEYS`).

**Controller class.**
- `_TtC<len><module><len><class>` with `customModule`, or with `--module` when the document has `customModuleProvider="target"`.
- The plain class name without a module.
- Left out without a class. A `hostingController` follows the same rules.

**Stand-in behaviour,** as Swift Build calls it (`--target-device watch`, no `--platform`):
- The first step writes `DIR/Interface.storyboardc/Interface.plist`, an empty partial Info.plist (byte-equal to Xcode's) and the deprecation warning on stdout.
- `--link` writes `APP/Base.lproj/Interface.plist` and prints nothing.

**Refused, with the reason:**
- **Keys that share a hash bucket** (Id02 to Id04, Id07, Id09, Id13, Id16, Id20, IdSpace, IdLong, NoItems, FirstNoId). ibtool's compile-step order of `controllers` for these is not stable: Id02, Id03, Id04, Id07, Id09, Id16 and FirstNoId came out differently on Xcode 26.0 and 27.0, and only documents with a bucket collision did. Without a collision the order does not depend on insertion, so those documents are written. The Kingfisher demo (identifiers 1 to 5), the `examples/xcodeproj-watch-ib` fixture and Alamofire (one hosting controller) have no collision.
- **Over 20 controllers** (Id32).
- **Notification controllers** (Notify): the link also writes `Interface-notification.plist`, which is not modelled.
- Every item kind, attribute or connection that no probe measured.

## 4a. Full builds on Linux

Built in `sandbox.sh` with Swift Build and a DEVELOPER_DIR from `make_developer_dir.py --standins` of this branch, against the `/var/tmp/inix-608/sdks` bundle (watchOS 27 SDKs).

**`examples/xcodeproj-watch-ib`** (`watch567.py build`, cells `ib-watchsimulator` and `ib-watchos`): both built, where they were refused before.
- `Base.lproj/Interface.plist` has SHA-256 `9ab5a261...30d14` (617 bytes) on Linux and in the Xcode 26 and 27 oracles of 3.INIX-567 (runs 41066324918 and 41066329951).
- Lane 27, with a DEVELOPER_DIR that carries the Xcode 27.0 version plist: verdict `equal` for both cells, no path differences. The byte differences are the ones that already have a reason: `BuildMachineOSBuild` in the two Info.plists, and the extension binary (Linux swiftc and ld64.lld). `evidence/inix-618/compare567-x270.json`.
- Lane 26 stays `differs`, not for the storyboard: only watchOS 27 SDKs were at hand, so the `DT*` keys and the `WK` stub are the 27 ones. That needs an Xcode 26 SDK set; no reason was added to the table, since it would hide a real input mismatch.

**Corpus** (`corpus_build.py`, `evidence/inix-618/corpus-build-watch.json`):
- Kingfisher-watchOS-Demo: built, with `Base.lproj/Interface.plist` in the bundle. 3.INIX-567 and 4.INIX-608 stopped at this storyboard. There is no Xcode oracle of this target, but `xcodeproj-watch-ib` copies its shape.
- Kingfisher-macOS-Demo: built, through macnib.py. Its `Main.storyboard` has the CollectionMenu shape, which is byte-equal on both Xcodes.
- Kingfisher-Demo and Kingfisher-tvOS-Demo: built.
- Alamofire `watchOS Example WatchKit App`: stops before the storyboard, for its deployment target 6.0 against the SDK's range from 9.0 (the same stop as in 4.INIX-608). Calling the writer on the document directly gives one hosting controller, 199 bytes, no oracle.

## 5. Asset symbols on Xcode 26.0

The `symbols122` and `symbols122b` probes ran on Xcode 26.0. Their `GeneratedAssetSymbols.swift` files are in `examples/symbols-oracle/oracle26`, the layout `compare_symbols_569.py --xcode 26` reads. The result is 94 equal, 46 refused and 0 WRONG on each Xcode, with no change to the writer. The refusals are the same on both lanes:
- asset kinds and variants the stand-in does not compile;
- tvOS;
- watchOS and visionOS symbol generation.

## 6. Symbol extensions NO with thinnable sets

Before this row, `--generate-swift-asset-symbol-extensions NO` with a set that thinning keeps for some target devices only was refused. Swift Build passes NO for a target with `ASSETCATALOG_COMPILER_GENERATE_SWIFT_ASSET_SYMBOL_EXTENSIONS = NO`.

The probes are the `y_no_*` cases of `make_oracle_569.py`, scope `actool569`, on 10 runs each: iOS 15 and 17 for iPhone and iPad and for iPhone alone, macOS 12 and 14, tvOS 15 and 17, watchOS 9 and 10.
- `y_no_thin`: the `y_thin` catalogue.
- `y_no_nomkt`: the same without its ios-marketing set.
- `y_no_tones`: colour sets alone.
- `y_no_pics`: image sets alone.

They ran as runs 41183089714 (Xcode 26.0) and 41183092090 (Xcode 27.0). The outputs are under `examples/asset-oracle{,-xcode27}/c569/y_no_*`.

**Rule.** With NO, a thinnable set has no symbol at all. With YES it gets the `thinnableName:` initialiser and the `@available(watchOS, unavailable)` line. Sets that are plain for the target devices keep their symbol, and sets with no entry for any target device are left out, as with YES. The `.h` file and the index plist were already equal.

**Result.** On each Xcode: 18 equal (iOS and macOS of `y_no_nomkt`, `y_no_tones` and `y_no_pics`), 22 refused, 0 WRONG. The refusals:
- tvOS (the stand-in has no tvOS platform);
- watchOS symbol generation (INIX-141);
- `y_no_thin` on every platform, for the `ios-marketing` set, whose warning actool prints and the stand-in does not reproduce (as for `y_thin`).

## 7. Gaps and follow-ups

- WatchKit: a document whose identifiers share a hash bucket, over 20 controllers, or a notification controller is refused. A follow-up would need more runs per document, to find out whether ibtool's order there is random or follows something not yet seen.
- macOS: menu and connection orders that ibtool varies between runs are written in document order (one of ibtool's orders), so they can only be byte-equal with a hint from a reference.
- macOS: a deployment target above 14.0 was refused; 4.INIX-623 measured 15.0 to 27.0, above 27.0 is refused. Window position masks other than four struts were refused; 4.INIX-625 writes them all.
- Titles outside printable ASCII are refused; non-ASCII glyphs and fonts other than the 13 pt system font have no metrics.
