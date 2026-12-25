# INIX-551: ibtool stand-in coverage for the corpus storyboards and XIBs

Task: 4.INIX-551, follow-up of 3.INIX-537 (the corpus build, PR #556). Date 2026-10-30. Gate: the Linux stand-in's output is byte-equal to Xcode 26.0 and Xcode 27.0 ibtool, or the input is refused. The Mac is an oracle only. It compiled our own fixtures, never corpus code. The fixtures copy the structure of the corpus documents.

## 1. Result

| Set | Xcode 26.0 | Xcode 27.0 (`INIX_IB_XCODE=27`) |
|---|---|---|
| Earlier fixtures (`ios`, `macos`, `tvos`, `capacitor`, ...) | 333 of 335 nibs byte-equal | 333 of 335 |
| Corpus-shaped fixtures and probes (`ios551`, `tvos551`, `macos551`) | 126 of 126 nibs, 50 of 50 `Info.plist` | 126 of 126, 50 of 50 |
| Total (`scripts/ib/selftest.py`) | 459 of 461 | 459 of 461 |

The two unequal nibs are the same as before: SizeClasses (NSSet order) and the macOS Window view (two solved frames).

Corpus-shaped fixtures, in `examples/ib-fixtures`:

| Fixture | Corpus document | Result |
|---|---|---|
| `ios551/TemplateLaunch` | the Xcode 8 launch screen template (Alamofire, Eureka, SnapKit) | equal |
| `ios551/LaunchCharts`, `ios551/LaunchMultiline` | Charts and Kingfisher launch screens | equal |
| `ios551/LegacyGuides` | top and bottom layout guides (Charts) | equal |
| `ios551/SplitStatic` | Alamofire iOS Example `Main.storyboard` (split view, navigation, static table, segues) | equal |
| `tvos551/CollectionGrid` | Kingfisher tvOS `Main.storyboard` | equal |
| `ios551/CollectionMain` | Kingfisher iOS `Main.storyboard` | refused: an iOS `collectionViewController`, and a `hostingController` |
| `macos551/CollectionMenu` | Kingfisher macOS `Main.storyboard` | refused: `visibleAtLaunch` on the window |
| `macos551/CollectionCell.xib` | Kingfisher macOS `Cell.xib` | refused: a File's Owner without a custom class |

`ibcompare.REFUSED551` records the refusals, and `test_corpus551_refusals` checks them.

## 2. Oracle runs

`ib-oracle.yml` was dispatched on the branch (`--ref inix-551`), because a run from `main` does not have the `ios551`, `tvos551` and `macos551` groups.
- Xcode 26.0: run 40984877640 at `e8fd11a2`, in `docs/research/artifacts/inix-551/oracle`.
- Xcode 27.0 (27A266a): run 40984880584 at `e8fd11a2`, in `docs/research/artifacts/inix-551/oracle-xcode27`.
- The run before them (40977607479, `cf003aa`) put the probes of each kind into one document. ibtool compiled only the first scene of each such document (see 3.1), so each probe now has its own document.

## 3. ibtool rules found

1. **Only reachable scenes are compiled.** ibtool compiles the entry point and everything that segues lead to from it. Every other scene gets the warning "is unreachable because it has no entry points" and no nib, and it is left out of `Info.plist`. Storyboard identifiers are the other way in, and they are refused because they were not measured.
2. **Constraint order.** The owner groups are ordered by where the views sit on screen, not by subview order: top first (the frame's y, then x, then subview order). AppKit's y grows upwards, so on macOS the larger y comes first. A constraint whose first item is the root view's layout guide (Xcode writes `safeArea.centerX == view.centerX` like that) leaves its group. These constraints go in front of all the others, the last group's first. Inside a group, the 4.INIX-119 rank still applies. Document order, multipliers, `symbolic` and frame swaps were each varied in one of the 21 ConstraintOrder551 probes. The rule fits all 21 probes and the three launch screens, and every earlier fixture is unchanged (the earlier ones only ever had views in subview order).
3. **Multipliers are floats.** `1/3` is stored as 0.3333333432674408.
4. **Prototype dictionaries are sorted** by reuse identifier (14 ProtoOrder551 probes, with and without segues). Only ASCII identifiers were measured, so other identifiers are refused.
5. **Static-table segues.** The controller nib's placeholder names follow the same numbering as the view nib: section by section, each section from its last cell up (9 SegNumber551 probes). `inferredMetricsTieBreakers` does not change anything.
6. **Implicit layout guides.** A plain controller root view with no safe area guide and no layout guides gets the top and bottom layout guides, the same objects as LegacyGuides. That nib has no `IBUINibLNEVersionKey` (12 view nibs).
7. **No design device.** A document without a `<device>` is laid out on IB's 600 x 600 canvas, so every controller root view is 600 x 600.
8. **Xcode 27.0 tvOS navigation bar.** It is 54 high, like iOS. Xcode 26.0's keeps the frame's height (145).
9. **Collection view controllers.** These were measured on tvOS with a collection view only. Any other use is refused, which covers Kingfisher iOS.

The rules found before the oracle reruns are in the commit history of `scripts/ib/xib2nib.py` on this branch: labels, grouped and static tables, refresh controls, the document tint, navigation, split and collection nibs, and the shared empty connections array.

## 4. Corpus build

`corpus_build.py` was run over the 22 cells of `examples/xcodeproj-corpus` in the no-network bwrap container, with the inix-537 corpus tree and this branch's `scripts/ib`. The result is **2 of 22 built**: Alamofire iOS Example (its two storyboards now go through the stand-in) and stats LaunchAtLogin. Before this row it was 1 of 22. The cells that still fail stop for reasons outside ibtool:
- Deployment targets that Xcode 27 rejects: Charts (3 cells), Eureka, SnapKit, SwiftyJSON and Alamofire watchOS.
- actool options (INIX-552): the four Kingfisher cells. Kingfisher iOS and macOS would then stop at the refused storyboards above.
- SwiftPM binary downloads (lottie Example, Maccy, NetNewsWire ×2), the SizeTest manifest, missing Carthage files (CarthageTest, ReactiveSwift, wikipedia-ios), Previews macros (Nuke ×2) and `/usr/libexec/PlistBuddy` (stats).

## 5. Follow-up 3.INIX-570

Date 2026-10-30. Same gate: byte-equal to Xcode 26.0 and 27.0 ibtool, or refused. `scripts/ib/ibcompare.py` now has 773 equal cases on both Xcode versions (672 before). The only unequal one is still the macOS Window view (two solved frames). `selftest.py` counts 546 of 548 nibs byte-equal.

| Fixture | Result |
|---|---|
| `ios551/CollectionMain` (Kingfisher iOS `Main.storyboard`) | equal: 39 nibs and `Info.plist`, Xcode 26.0 and 27.0 |
| `macos551/CollectionCell.xib` (Kingfisher macOS `Cell.xib`) | equal, Xcode 26.0 and 27.0 (the two references are the same file) |
| `macos551/CollectionMenu` (Kingfisher macOS `Main.storyboard`) | refused: "a storyboard application scene (main menu) is not compiled on Linux" |
| `ios570/SbId570S01`..`S10` (storyboard identifiers) | equal: 34 nibs and 10 `Info.plist`, Xcode 26.0 and 27.0 |
| `ios570/ProtoOrder570U01`..`U03` (reuse identifier order) | equal: 6 nibs and 3 `Info.plist`, Xcode 26.0 and 27.0 |

Rules taken from the CollectionMain and CollectionCell references (one document each, so each rule rests on the samples named in the code):
1. iOS collection view controllers: a vertical flow layout with the default spacing of 10 writes only the item size and the section inset; prefetching is off on iOS. A cell can have one show segue, wired like a table cell's.
2. A view-less `hostingController` with a custom class is a `UIViewController` class swapper.
3. A view's size constraints declared on the view itself live on that view. Its aspect ratio (`1:1`) comes after its size constraints.
4. A width or height relative to the declaring view sorts with its axis: trailing, leading, width, bottom, top, height. Relative to a sibling it stays after all edges (4.INIX-119).
5. Guide-first constraints sort by rank, then the last group first. This replaces "the last group's first", which was only seen with centerX.
6. When the root and a nested view with subviews both declare constraints, the object list goes level by level (a scroll view's content view).
7. `IBUINibLNEVersionKey` is also written for iOS controllers with outlets and no navigation item (4 samples). The tvOS sample with an outlet still has none.
8. Placeholder tables are sorted by key as strings (`UpstreamPlaceholder-10` before `-2`). A show segue without an identifier has no `UIIdentifier`. A static cell without a reuse identifier has no `UIReuseIdentifier`. An empty frame size is not archived.
9. Picker views, scroll views (zoom scales, hidden indicators), button image edge insets, label background and highlighted colours, custom image view and table cell classes, `automaticallyAdjustsScrollViewInsets="NO"` (stored as int8 0), and named-font traits (`DINAlternate-Bold` is bold) are taken from the samples. Other named fonts are refused.
10. macOS direct XIB (`customObjectInstantitationMethod="direct"`): a File's Owner without a class is a plain `NSObject`. A top-level custom view is an `NSView`-to-`NSView` class swapper. A custom object such as `NSCollectionViewItem` is a class swapper with `NSInitializeWithInit`. A frame at the origin is archived as its size only. Superview references are conditional.
11. Storyboard identifiers (ib-oracle runs 41031809042 on Xcode 26.0 and 41031813641 on Xcode 27.0, `docs/research/artifacts/inix-570`):
    - A controller with an identifier is compiled even when no segue reaches it.
    - Its nib is named after the identifier. The file name is decomposed (NFD), while `Info.plist` keeps the identifier as written.
    - It is always a class swapper, and `UIStoryboardIdentifier` follows `UINibName`. A tab bar or navigation controller writes it as its first key.
    - A navigation root or tab with an identifier also gets its own nib.
    - `useStoryboardIdentifierAsRestorationIdentifier` adds `UIRestorationIdentifier`, which points to the same string, and drops `IBUINibLNEVersionKey`.
    - Two 20-key tables are taken from the references as written (`nibarchive._MEASURED`).
12. Smaller rules from the same probes:
    - A navigation root without a navigation item gets one with only `UILargeTitleDisplayMode` and the bar. It is not listed among the nib's objects.
    - A tab bar without a background colour writes none.
    - A collection view cell whose content view has no subviews has no system constraints.
    - A view-less hosting controller without a navigation item has `IBUINibLNEVersionKey`.
13. Prototype reuse identifiers are sorted by the code points of their decomposed (NFD) form:
    - `Banana`, `Cell1`, `Cell10`, `Cell2`, `Z`, `_x`, `a b`, `a-b`, `apple`.
    - `Ä` comes before `a`. `Æ` and `ß` come after `z`. An astral character comes after U+FF5E.
    - Two identifiers with the same decomposition are refused.

Refusals and why:
- **CollectionMenu.** The macOS compiler has no main-menu nib for a storyboard application scene, no show-segue templates and no `NSCollectionView` or `NSStackView`. A further blocker would remain after all of that: ibtool re-solves the four push buttons from font metrics (the XML frame 13,448,108,32 becomes 20,451,118,24 in both Xcode versions). Linux cannot reproduce that, which is the same residual as the macOS Window fixture. Before this row the stand-in ignored an application scene and show segues and still wrote the other nibs. It now refuses both.
- **Storyboard identifiers and reuse identifier order.** These are no longer refused. The ib-oracle runs measured them, and items 11 to 13 give the rules. The remaining refusals in these areas are named in `xib2nib.py`:
  - a split view controller with an identifier;
  - a restoration identifier without a storyboard identifier;
  - two reuse identifiers with the same decomposed form.
