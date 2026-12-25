# 4.INIX-623: macOS storyboard deployment targets 15.0 to 27.0

INIX-618 refused AppKit storyboards above deployment target 14.0: 26.0 wrote other nibs and 15.0 to 25.x had never been probed.

## Probe

`ib-oracle.yml` variant `targets623` compiles 56 storyboards (macos618, macos618b/CollectionMenu, macos618e, macos623, and the macos
Solved, Controls, KeyTable and TableView fixtures) at 14.0, 15.0, 15.4, 15.6, 16.0, 20.0, 25.0, 25.9, 26.0, 26.1 and 27.0.

| Xcode | run | commit |
|---|---|---|
| 26.0 (17A324) | 41497449828 | c9b1461f35c01fd9544c0f0a304e066bb9be6881 |
| 27.0 | 41497456693 | c9b1461f35c01fd9544c0f0a304e066bb9be6881 |

Outputs: `docs/research/artifacts/inix-623/{oracle,oracle-xcode27}/macos623-*` (32 MB, every target kept as evidence).
ibtool exits 0 at every target on both Xcodes.

## Finding

There are two output sets. 11.0 to 14.0 write one; 15.0 to 27.0 write the other, the same at every target apart from the orders ibtool
already varies between runs. From 15.0 (`late` in `macnib.py`):

1. A submenu's menu item has no `NSAllowedForLimitedAppMode`.
2. The storyboard window template always has `NSMinFullScreenContentSize` and `NSMaxFullScreenContentSize` (`{0, 0}`).
3. `NSExternalObjectsTableForViewLoading` is an `NSMutableDictionary`, empty or not.
4. NSTextField has no `NSTextFieldLineBreakStrategyVersion` and no `NSLineBreakStrategy`.
5. A menu's items, each with its submenu, enter the object table last to first.
6. Constraint groups are ordered by the solved frames, not the document's (MetricsCentre).
7. Show segue templates are in document order in the window controller nib's keys (reversed below 15.0).
8. A shown horizontal scroller's `NSPercent` is the column width over the whole table width, without the 20 below 15.0 (TableViewS02, S05, S08).

## Result

`scripts/ib/ibcompare.py` against both oracles (`INIX_IB_XCODE=26` and `27`): 2178 macos623 nibs byte-equal, 0 WRONG.
macos618d (26.0) is now byte-equal too.

| target | Xcode 26.0 | Xcode 27.0 |
|---|---|---|
| 14.0, 15.0, 15.4, 15.6, 16.0, 20.0, 25.0, 25.9, 26.0, 26.1, 27.0 | equal | equal |
| above 27.0 | refused: measured up to 27.0 only | refused |

Refused at every target, as before: PosPartial and PosRight (window position masks other than four struts). 4.INIX-625 made both byte-equal at every target.
