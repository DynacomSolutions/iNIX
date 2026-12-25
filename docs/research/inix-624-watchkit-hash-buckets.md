# INIX-624: WatchKit keys that share a hash bucket, large dictionaries and notification controllers

Task: 4.INIX-624, a follow-up from 4.INIX-618 (PR #639). Date 2026-11-03. Gate: the Linux output equals Xcode 26.0 (17A324) and Xcode 27.0 (27A266a), or the input is refused with a reason; 0 WRONG. The Mac is an oracle only.

INIX-618 refused 14 of the 35 watch618 cells: keys that share a hash bucket, more than 20 controllers, and the notification controller.

## Probes

`scripts/ib/gen_fixtures_624.py` writes the fixtures. The `ib-oracle.yml` variant `watch624` runs them in its "WatchKit repeat and link probes" step:

- **Repeat.** Each of the 13 watch618 documents with colliding keys is compiled and linked 8 times with a fresh ibtoold (`IBToolNeverDeque=1`) and 8 times through the daemon.
- **Docs** (`examples/ib-fixtures/watch624`). Notification controllers in 10 shapes. Big21, Big25, Big32 and Big40 have that many controllers and no shared buckets. Id03Rev is Id03 with its scenes reversed.
- **Link alone** (`examples/ib-fixtures/watch624-link`). Compiled files are written with a chosen `controllers` key order and linked twice with `ibtool --link`. Sizes are 3 to 40 keys, in forward, reversed and two shuffled orders. Id32x26 and Id32x27 are Id32's compiled files from the 618 oracles.

Runs: Xcode 26.0 run 41525279280 and Xcode 27.0 run 41525285235. Their plists, the three ibtool errors, `versions.txt` and `run-id.txt` are in `docs/research/artifacts/inix-624/oracle` and `oracle-xcode27`.

## Findings

- **The compile order of colliding keys is not repeatable.** This holds in one job on one Mac, for a fresh ibtoold and for the daemon alike.
  - Id03 and FirstNoId gave all 6 permutations of their 3 colliding keys.
  - Id32 gave 16 orders in 16 runs on each Xcode (31 distinct over both).
  - Documents without shared buckets always gave the same bytes.
  - No rule over the document can predict the order. So, as `oracle_eq.py` treats nib connection order (EQ-ORDER, 4.INIX-642), the writer has two modes:
    - Without a reference, it fills `controllers` in page order. That is one of the layouts a linear-probed table can hold.
    - Given the key order read from a reference, it writes that order. It first checks that the order holds the same keys and is a layout linear probing can leave (`cfplist.is_table_order`). That check matched brute force on 33216 cases, and all 1576 measured dictionaries pass it.
- **The link step is repeatable:** the a and b runs are identical.
  - It reads `controllers` into a table of its final size and inserts the keys in that table's order into a table growing from empty.
  - When a key outgrows the table, it still goes into it if a bucket is free, and is then rehashed with the rest. The INIX-618 model did not do this, which is why it missed Id32. Varying the size thresholds or the probe sequence did not help.
  - Results: 348 of 348 `controllers` samples on each Xcode (oracle, repeat, docs and link probes), and every whole linked file (756).
  - The other dictionaries are written as read, which the same growth rule also explains.
  - With this model the 20-key limit is gone. Big21 to Big40 are byte-equal.
- **Arrays of page names.** The root array holds a document identifier's key object itself; a generated `controller-<id>` name gets a copy. This was only visible for IdLong (99-character identifiers).
  - One page's root name stays a copy (NoId, Empty, Hosting).
  - One page with a long identifier was not measured.
- **Notification controllers** go to `Interface-notification.plist`: `{categories: {<category>: {static: {items, controllerClass}, dynamic: {controllerClass}}}}`.
  - The alert label's item gets `alert: true` and no property.
  - `Interface.plist` leaves out the notification controller and its dynamic interface controller.
  - The link step writes the file back unchanged.
  - Measured: one category, two categories, a second label, a class, a dynamic interface, and pages next to the notification.
  - Refused, because ibtool fails on them too:
    - No `notificationAlertLabel` outlet (NotifyNoOutlet, NotifyImage): `error: Static notification controller has no notificationAlertLabel outlet connected.`
    - No category (NotifyNoCategory): ibtool throws `-[NSArray arrayByAddingObject:]: object cannot be nil`.

## Results

`python3 scripts/ib/watchsb.py`, against both Xcodes, compile and link:

| set | equal | equal-order | refused | WRONG |
|---|---|---|---|---|
| watch618 (35 cells) | 25 | 10 | 0 | 0 |
| watch624 docs (15 cells) | 11 | 1 | 3 (ibtool fails too) | 0 |
| repeat runs and link probes (648) | 345 | 303 | 0 | 0 |

equal-order means the bytes are equal once `controllers` is written in that run's own order of its colliding keys. It applies to FirstNoId, Id02, Id03, Id04, Id07, Id09, Id13, Id16, Id20, Id32 and Id03Rev. The order is checked as a valid layout, never taken blindly.

All 14 cells that INIX-618 refused are now equal or equal-order.

## Changes

- `scripts/ib/cfplist.py`:
  - The growth rule above.
  - `Laid`, a dictionary given in bucket order.
  - `table_size` and `is_table_order`.
- `scripts/ib/watchsb.py`:
  - `compile_storyboard`, which returns both plists and takes `order`.
  - Notification controllers.
  - The link model.
  - The root array rule.
  - `compare` now covers watch618 and watch624; `compare_runs` covers the repeat runs and the link probes.
- `scripts/swiftbuild/standins/ibtool.py`: both steps write and link `Interface-notification.plist`.
- Tests: `scripts/ib/selftest.py` and `scripts/swiftbuild/standins/selftest.py`.
- `scripts/xcodeproj-ingest/watch567.py`: the refusal reason.
