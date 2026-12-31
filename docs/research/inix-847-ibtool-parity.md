# 0.INIX-847: storyboards and XIBs on all five platforms, byte for byte

The compilers in `scripts/ib` write what `ibtool` of Xcode 27.0 writes for iOS, tvOS, visionOS, macOS and watchOS documents. The `ibtool` stand-in for Swift Build (`scripts/swiftbuild/standins/ibtool.py`) uses all of them. A document with something that was not measured is refused with a message that names the element. This is not full parity: see "Known gaps".

## Method

- `ibtool` 27.0 compiled documents that we wrote, and we compared its output with ours. We read no Apple code: a rule in the compilers is a rule that explains every measured output.
- The fixtures in `examples/ib-fixtures` are our own documents. The records in `scripts/ib/*_record.json*` hold SHA-256 digests of the output of `ibtool`, not the output. The self-tests need no Apple file and no network.
- We also scored public documents of open source projects. They are test input only and are not in this repository.
- Some output of `ibtool` changes between equal runs: UUIDs of controllers without an identifier, the order of some connections and sets, the last bit of some colours, and the position of some views in a window that changes its height. A result that differs only there counts as correct below ("random").

## Compilers

| Documents | Files |
|---|---|
| iOS, tvOS, visionOS storyboards and XIBs | `xib2nib.py`; `ibarchive.py` reads the archives from before Xcode 5 |
| macOS XIBs | `appkit.py`; colours `akcolor.py` |
| macOS storyboards | `aksb.py`, with the views of `appkit.py` |
| macOS layout | `aklayout.py` and the exact solver `autolayout.py`; intrinsic sizes `aksizes.py`, scroll views and tables `aktile.py`, grid views `akgrid.py` |
| WatchKit storyboards | `watchsb.py` |

- visionOS has no document type of its own. `ibtool` compiles iOS documents for it to the same nibs, and adds one warning.
- `ibtool` solves the constraints of a macOS document again and writes the solved frames, so the frames in the document do not help. The solver works with exact fractions, priority by priority. It refuses a layout that has more than one solution.
- The output for macOS depends on the deployment target. Rules were measured at 14.0, and at 15.0 where they change.
- A document in a `Base.lproj` folder gets localisable strings with keys such as `ID.text`.
- `INIX_IB_XCODE=26` still selects the output of Xcode 26.0 for the shapes that were measured with it. The stand-in uses 27.

## Results on public documents

| Set | Documents | Equal or random | Refused | Wrong |
|---|---|---|---|---|
| iOS and tvOS, sample used to find the rules | 502 | 498 | 0 | 4 |
| iOS and tvOS, unseen sample, scored before any fix for it | 102 | 97 | 2 | 3 |
| iOS templates of Xcode 27 | 42 | 42 | 0 | 0 |
| tvOS templates of Xcode 27 | 23 | 23 | 0 | 0 |
| macOS XIBs, target 14.0 | 292 | 221 | 71 | 0 |
| macOS XIBs, target 15.0 | 292 | 228 | 64 | 0 |
| macOS storyboards, target 14.0 | 696 | 580 | 116 | 0 |
| macOS storyboards, target 15.0 | 297 | 268 | 28 | 1 |

- The unseen sample is the honest number for a new iOS or tvOS document. The macOS sets were all used to find the rules, so a new macOS document can do worse than the table.
- Four macOS storyboard runs differ from the first recorded run of `ibtool`. More runs of the same documents showed that the difference is random and that our output is one of the results, so they are in the third column. The wrong one at 15.0 is one of these documents, with a single run at that target.
- The four iOS documents in the last column differ only in the last bit of a colour or in an order.

## Fixtures and self-tests

| Self-test | Documents | Result |
|---|---|---|
| `selftest_uikit.py` | 843, in 2,182 runs | equal; what `ibtool` refuses is refused |
| `selftest_archive.py` (`INIX_IB_XCODE=27`) | 58 archives | equal |
| `selftest_mac.py` | 115 XIBs | equal |
| `selftest_mac_story.py` | 92 storyboards | 1 refused, 1 known difference |
| `selftest_mac_tile.py` | 54 XIBs with scroll views | equal |
| `selftest_mac_color.py` | 1,250 colours | equal |
| `selftest_mac_layout.py` | 32 documents at 3 targets, 96 runs | 70 equal, 0 refused, 26 open (6 byte-exact up to connector order, 7 random-only, 13 Partial) |
| `selftest_watch.py` | 635 storyboards | 593 equal, 19 with a random order, 23 refused |

The documents of `selftest_mac_layout.py` are hard on purpose: every frame in them is wrong. The test holds the state of each run, so a gap can not turn into a silent pass.

## Known gaps

About a sixth of the macOS storyboards and a quarter of the macOS XIBs in our sets are refused. The most frequent reasons are intrinsic sizes that were not measured (named fonts, other sizes of the system font, sliders), tables and scroll views with sizes that no measurement covers, and elements that no probe has.

UIKit: of 6,865 probe runs that isolate one attribute or one combination each, 6,518 are correct, 80 are refused and 267 differ from the run of `ibtool`, without a message. Some of the 267 are repeated runs that measure what is random, and we did not split them by cause. 41 of them differ only in the `Info.plist` of the storyboard, where `ibtool` shares equal strings by a rule that is known only in part.

macOS, written wrongly and without a message. No public document of our sets shows these. Each is an open run of `selftest_mac_layout.py`:

| Run | What differs |
|---|---|
| `Attributes-14` | the frame of one view with a width that only a multiplier of 2 gives |
| `CellTables-15`, `-26` | the scroll amounts of a table with a row height of 24 and a line scroll of 19 |
| `Fields-14` | the two buttons in the cell of a search field |
| `Masks-14` | views with autoresizing masks that get a fraction of a point: `ibtool` writes whole points |
| `StackGaps-14`, `-15`, `-26` | stack views with custom spacing after a view (`NSStackViewContainerViewToCustomAfterSpaceMap` is written as `nil` in `appkit.py`) |
| `TableScene-14`, `-15`, `-26` | a table that fills the view of a controller and changes its size |
| `Texts-14` | the largest size of a text view in a scroll view that changes its size |
| `Wrapping-14` | the width of labels with several lines and `preferredMaxLayoutWidth` |

`StackFill-14`, `-15`, `-26` and `StackShare-14`, `-15`, `-26` match the recorded `ibtool 27.0` digests byte-for-byte up to the order of same-priority `NSStackView` connectors (all six are verified in `selftest_mac_layout.py`). The other open runs (`CardScene`, `Controls-14`, `FormScene`) differ only in what is random in `ibtool`.

Refused because the rule was not found: more than two storyboard references as items of one tab or split view controller, a baseline constraint on a bezelled single line field in a storyboard, and a constraint with only one of `secondItem` and `secondAttribute`.

## Two rules that were found last

- Constraints at the same distance from the corner of their view: the view itself comes first, then the ids in order. A rule that ignores the case of the ids explains one document and contradicts another.
- A text field with the colour `textColor` gets `controlTextColor` only in documents from before Xcode 10 (`toolsVersion` below 14460).
