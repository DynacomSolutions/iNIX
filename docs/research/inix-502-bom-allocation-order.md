# 4.INIX-502: BOM block allocation order of the rendition pairs

Date 2026-10-28. Verdict: done for watchOS. All six watchOS whole cars of the committed oracle are byte-equal, in the Xcode 27 mode (actool 25098) and in the Xcode 26 mode (actool 24127). The order is not a hash order; it comes from a sort and a deterministic permutation in CoreThemeDefinition, and from a CFDictionary in CoreUI. Both are reproduced from the disassembly.

## 1. Gaps first

- **visionOS** (`v149-two`, `v149-lab`) is still not byte-equal: all BOM variables and the allocation order are equal now, but one 1024 px 1008 texture rendition per car differs in size (147 bytes, pre-existing gap of 7.INIX-237/389, not an order effect).
- **tvOS** (`tvos-whole`): the writer emits 24 of Apple's 26 renditions (the CARHEADER differs in the count) and 3 sheets and some atlas members differ (4.INIX-498 gap 2). The BITMAPKEYS order is still wrong here: the identifiers of the tvOS and iOS dark-tinted/Icon Composer cars are not all in the rendition keys, so the dictionary insertion order is not known (it matches for the iOS single and legacy cars, macOS and all watchOS/visionOS cars).
- `texturecar.py` allocates in sorted order and was not changed; its probe cars compare block by block already.

## 2. Counts, whole cars byte-equal against the committed oracle

| Case (oracle run) | Xcode 27 mode | Xcode 26 mode |
|---|---|---|
| watch complication circular (w141-comp-circular) | equal | equal |
| watch eight families (w141-whole-watchos) | equal | equal |
| watch single-size icon (watchos-whole) | equal | equal |
| watch legacy partial (w141-icon-partial) | equal | equal |
| watch legacy full (w141-icon-full) | equal | equal |
| watch icon + complication (w141-whole-full) | equal | equal |
| tvOS whole | differs | differs |
| visionOS two-layer icon (v149-two) | differs | differs |
| visionOS three-layer icon (v149-lab) | differs | differs |
| total | 6 of 9 | 6 of 9 |

Before (4.INIX-498): 1 of 9 in mode 27 and 0 of 9 in mode 26. Renditions byte-equal are unchanged, 127 of 136 (`scripts/assets/bytes498.py`, JSON in `docs/research/artifacts/inix-502-bytes-xcode26.json` and `-xcode27.json`). Mode 26 also needed the exact Xcode 26.0 provenance strings (`Xcode 26.0 (17A324) via AssetCatalogSimulatorAgent`, `CoreThemeDefinition-651 [IIO-2773.0.2.1]` for watchOS, `-652 [IIO-2773.0.1.2]` for iOS, `-651 [IIO-2772]` for tvOS and visionOS) instead of the `INIX-141 Linux ... writer` marker; mode 27 already wrote Apple's.

## 3. What the code does (read from the Xcode 26.0 binaries)

Binaries: `CoreUI` (CoreUI-969) and `CoreThemeDefinition` (CoreThemeDefinition-652) already extracted from the dyld cache in earlier rows (`.data/DynacomSolutions/iNIX/inix-400/bin`); no new cache read and no Mac run were needed. The allocation order is identical in the Xcode 26.0 and 27.0 oracle cars, so the 969 code explains both.

1. `-[CUIMutableCommonAssetStorage setAsset:forKey:withLength:]` calls `BOMTreeSetValue` at once, so the block numbers of a rendition's key and value follow the order of the calls.
2. `-[TDDistiller distillRenditions]` calls `_renditionsWithError:` and then, for each rendition spec **in the array order**, `setAsset:nil forKey:` (a placeholder that allocates the key and value blocks) before it enqueues the real work; the finished renditions later replace the values of the same keys (the block numbers stay).
3. `_renditionsWithError:` sorts with `sortedArrayUsingComparator:` and the comparator `_CUICompareRenditionKey(key1, key2, keyFormat)`: the attribute values compared as unsigned numbers, one attribute after the other in the key format order (appearance, localization, scale, idiom, subtype, dimension2, dimension1, identifier, element, part), ascending. Then `__midpointQuickPermuteInRange(sorted, 0, n, out)` rearranges the sorted array: take element `lo + k/2`, recurse into the left part `[lo, lo + k/2)`, then the right part `[mid + 1, ...)`. The block numbers follow that order. This is why the order looked like a hash order (`watchcar.mqp_order`, `alloc_sequence`, `rendition_pairs`).
4. The BITMAPKEYS tree values (one block per identifier) are allocated in the enumeration order of an `NSMutableDictionary` with `NSNumber` identifiers, filled while the renditions are stored (`_addBitmapIndexForNameIdentifier:...` in `setAsset:forKey:withLength:`): hash = `|n| * 2654435761` (CFNumber), linear probing, bucket sizes 3, 7, 13, 23, 41, ... that grow at 3, 6, 11, 19, 32, ... entries and rehash in bucket order (`cf_dictionary_order`, `bitmap_order`). This reproduces the order of 95 identifiers (`v311-a-many`) and of every watchOS, visionOS, macOS and iOS single/legacy car.

The tree itself is still sorted by the key bytes (the tree comparator), so the writers allocate in the new order and write the tree entries in byte order.

## 4. Tests

The six `WatchCar` tests of `selftest.py` now assert byte equality of the whole car against the oracle of the mode, in both modes; `scripts/assets/selftest.py`, `selftest_atlas.py`, `tvcar.py --self-test`, `visioncar.py --self-test`, `texturecar.py --self-test` and `parity141.py` pass in both modes (see the PR for the run lines). `parity141.py` now reports `byte_identical` true for all six cases in mode 27.
