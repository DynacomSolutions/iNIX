# INIX-420: Swift Build property lists in sorted key order, and the Swift Build `.app` through the rcodesign pipeline

Task: 2.INIX-420 in `TASKS.md`, split from 2.INIX-412 (`docs/research/inix-412-hash-search.md` section 3). Host: x86-64 Linux. Evidence: `docs/research/evidence/inix-420-evidence.json` (`evidence-v1`). Harness: `scripts/repro-signed/swbapp/` (new), `scripts/repro-signed/swbplist/`, `scripts/swiftbuild/build_swbuild.sh` (new), `scripts/swiftbuild/patches/0013-*`.

## 1. Verdict

1. **The writer is found and fixed.** `swbuild` no longer needs `SWIFT_DETERMINISTIC_HASHING` for a reproducible `.app`. Patch 0013 makes `PropertyListItem.asBytes` (`Sources/SWBUtil/PropertyList.swift`) write every property list with sorted keys on Linux. `swbplist/run.sh` with the variable unset: 0 files differ in 3 runs (the 2.INIX-412 result was 22 of 46); with the variable set: 0 differ too.
2. **The `.app` goes through the rcodesign pipeline.** `swbapp/run.sh` builds `examples/swiftpm-resources` three times with the variable unset, signs the iOS `.app` into an `.xcarchive`, exports an `.ipa` and signs a `.dmg` of it (`swbapp/pack.py`, `scripts/bundle`, rcodesign 0.29.0, throwaway development identity, signing time pinned): the three `.app` trees are identical (32 files each, iOS and simulator), and `compare.py` finds 21 of 21 packed files identical between run 1 and run 2 and between run 1 and run 3 (run 2 packed one directory deeper).
3. **Control.** The same `swbapp/run.sh` with the swbuild before the patch (sha256 `01d99b5b...`) gives `NOT ok`: 18 of 32 files differ (`Info.plist`, `.strings`, `.stringsdict`, `_CodeSignature/CodeResources`, the executable).
4. **Installed.** The patched `swbuild` (`084bdf31...`) and `SWBBuildServiceBundle` (`67d6c8d9...`) were built twice by `build_swbuild.sh` with identical results, the driver `swift-build` (`29f70fb9...`, patches 0001 to 0013) twice by `build_driver.sh` with `PATCH_MAX=0013`, also identical. All three are in `toolchains/swift-build-patched/`; the previous binaries stay beside them as `*.prev-*`. The `swb` pass of `repro-signed/run.sh` with the new driver gives `swb-fixed` 16 identical, `swb-nohash` 0 differing, as in 2.INIX-395.

## 2. Where the order came from

Swift Build writes a property list with `PropertyListItem.asBytes`, which converts the tree to an `NSDictionary` and calls Foundation. On Darwin, `swb_stableData` first wraps each dictionary in a subclass that lists its keys sorted (rdar://44838677). That path is disabled on Linux (`// Not working on Linux`), so the plain `NSDictionary` goes to swift-corelibs-foundation. CoreFoundation's binary writer (`_flattenPlist` in `CFBinaryPList.c`) numbers the objects in the order `CFDictionaryGetKeysAndValues` returns them; for an `NSDictionary` that is the iteration order of its Swift `Dictionary` storage, seeded per process. `SWIFT_DETERMINISTIC_HASHING=1` fixes the seed, which is why the variable helped. A stand-alone program with the same code (a dictionary of 18 strings, `PropertyListSerialization.data`, `.binary`) gave a different hash in 5 of 5 runs.

Why the Darwin shim fails on Linux: with the shim enabled the binary writer wrote every object reference as 0 (`bplist00`, then `df 10 15 00 00 ...`). The writer finds the object number of a key or value by pointer (`CFDictionaryGetValue(objtable, value)`), but the shim returned keys and values through `object(forKey:)` and `keyEnumerator`, and corelibs bridges Swift `String` values back to a new object on each call, so no pointer matched. Patch 0013 therefore does not wrap the old tree. `PropertyListItem.stableCocoaObject` builds a fresh Foundation tree from the `PropertyListItem` (`NSNumber`, `NSString`, `NSData`, `NSDate`, `NSArray`), where every dictionary is a read-only `NSDictionary` subclass (`SWBSortedPropertyListDictionary`) that holds its `NSObject` keys and values in two arrays (keys sorted with `<`, as on Darwin) and returns those same instances from `getObjects(_:andKeys:count:)`. Foundation then numbers the objects depth first in key order. The same tree goes to the XML writer, so `.xml` output is ordered too. Darwin keeps `swb_stableData` unchanged.

A probe with the patch code and a mixed tree (nested dictionaries, arrays, `Bool`, `Int`, `Double`, `Data`, `Date`, repeated strings, empty containers) gave one hash in 4 of 4 runs, read back equal through `PropertyListSerialization`, and kept `Bool` as `Bool`.

Fallback not needed: no `swift-build` or `swbuild` launcher sets the variable.

## 3. Builds

| Build | Command | Result |
|---|---|---|
| Driver | `PATCH_MAX=0013 scripts/swiftbuild/build_driver.sh WORK OUT` in a `systemd-run` scope | `swift-build-1` = `swift-build-2` = `29f70fb99a8c...`, `IDENTICAL` |
| `swbuild` | `scripts/swiftbuild/build_swbuild.sh WORK OUT` (same recipe as `build_driver.sh`: bind mount at `/mnt`, epoch mtimes, modulemap pass) | `swbuild` `084bdf317fa3...`, `SWBBuildServiceBundle` `67d6c8d9e18f...`, both builds identical |

The driver includes patch 0012 (8.INIX-220) because `PATCH_MAX` takes a maximum; 0012 only acts when `INIX_PROVISIONING_DIR` is set. The new `swbuild` has the patches of the old one plus 0013 (not 0011 and 0012). `swift-build` (the Swift Build repository) has no `Package.resolved` at the tag, so `scripts/swiftbuild/swbuild.Package.resolved` pins what `swift package resolve` gave (swift-driver and swift-llbuild `release/6.4.x` at the 2.INIX-227 commits, swift-argument-parser 1.8.2, swift-system 1.8.1, swift-tools-support-core `75a4f858`, swift-toolchain-sqlite 1.0.13). The `SwiftBuild_*.bundle` resource folders of the install are unchanged (patch 0013 touches no resource; a fresh build's `.resources` equal the installed ones except `SwiftBuild_SWBUniversalPlatform`, which carries the patch 0011 `Ld.xcspec`). `scripts/offline-rebuild/inputs.py` and `docs/research/artifacts/inix-012-inputs.json` list the new patch, scripts, pins and the three new hashes (`inputs.py verify`: ok).

## 4. Not shown

- A Swift Build **macOS** `.app`: `package_pif.py` writes iOS applications only, so the `.dmg` holds the iOS `.app` (a container check, not a macOS app check). The iOS simulator `.app` is compared as a tree but not packed.
- The Darwin path of `PropertyList.swift` is unchanged and was not run (no Mac). Patch 0013 is Linux only.
- Swift Build tasks that write other files in hash order were not searched for: the `.app` of `examples/swiftpm-resources` is identical in 3 runs, nothing more is claimed.
- No upstream test was added to the Swift Build repository (the suite is not run on this host); the proof is the end-to-end runs. The patch is a candidate for upstream.
- Apple tools, notarisation, runtime.
- The `SwiftBuild_*.bundle` resources were not rebuilt.

## 5. Reproduce

```
systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M -p IOWeight=10 PATCH_MAX=0013 scripts/swiftbuild/build_driver.sh WORK OUT
systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M -p IOWeight=10 scripts/swiftbuild/build_swbuild.sh WORK OUT
bash scripts/repro-signed/swbplist/run.sh <work> <downloads> 3     # exit 0: 0 files differ unset, 0 set
bash scripts/repro-signed/swbapp/run.sh <work> <downloads> 3       # exit 0: app trees identical, packed runs identical
SWBUILD=<old swbuild> bash scripts/repro-signed/swbapp/run.sh <work> <downloads> 3   # control: exit 1
bash scripts/repro-signed/run.sh <S> <downloads> swb               # 2.INIX-395 pass with the new driver
python3 -I scripts/repro-signed/swbplist/verdict.py --self-test
python3 -I scripts/repro-signed/make_evidence_420.py <logs> <downloads> docs/research/evidence/inix-420-evidence.json
```

Manifest cells: `repro-signed-swbplist-run` (verdict now: 0 differing), `repro-signed-swbapp-run`, `repro-signed-swbplist-selftest`.
