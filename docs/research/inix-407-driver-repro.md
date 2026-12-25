# 2.INIX-407: the patched swift-build driver is bit-identical at any build path

**Pass.** `scripts/swiftbuild/build_driver.sh` now gives the same `swift-build` (patches 0001 to 0011) from any `WORK` folder: `cf16e49a8bc1ba997d5a209dff5da28da64be0d41bbc92fc94c74bfbceb118ce`. It is installed in `.data/.../toolchains/swift-build-patched/`, the 2.INIX-012 input manifest is regenerated, and the SwiftPM legs of `e2e_metal.sh` pass with it. One gap: the 148-byte in-run difference of 3.INIX-397 did not recur, so it is not mapped to a section (section 4).

## 1. Cause: the build path is embedded in more than the debug info

Pair `r1` (before the fix, builds in `WORK/b1` and `WORK/b2`, with `-file-prefix-map`, `-debug-prefix-map` and `-ffile-prefix-map` mapping the folder to `/b`) still differed. `readelf -SW` sections, then bytes that differ (an ELF section walker, `cmp -l` over the file gives 107 587 855 bytes because the sections shift):

```
.debug_info          41 295 536  1 113 693 bytes differ
.debug_names         19 956 388    537 935
.debug_str_offsets    1 166 464    297 547
.swift_modhash           34 336     34 198
.debug_str           35 555 193 vs 35 555 185 (module cache directory name 3FN8UBAQ11YKU vs KH702WKE2LF8, 13 vs 12 characters)
.rodata               3 588 050         17
.note.gnu.build-id           36         20
```

The 17 `.rodata` bytes are 17 absolute build paths: `#filePath` strings of nine Swift files, and the `SwiftBuild_*.resources` bundle fallback paths of SwiftPM's generated resource accessor. The `.debug_str` shift is the clang module cache hash, which is derived from the real path. Prefix maps reach DWARF paths only (no `inix-407` string was left in `.debug_str`), so they cannot fix these.

## 2. Fix

`build_driver.sh` builds in `WORK/b1` and `WORK/b2`, each bind-mounted at the fixed path `/mnt` (`BM`) inside a private user and mount namespace (`unshare --user --map-root-user --mount`, then a second `unshare --user --map-user=<uid>` so the build runs as the caller). The compiler sees `/mnt/...` in both builds, whatever `WORK` is. No sudo, no host mount change. `PATCH_MAX=0011` applies patches up to 0011 only (without it the script also applies 0012, 8.INIX-220, which is not in the install). `-j 4` became `-j 8`. The prefix maps were dropped again: with a fixed path they add nothing.

## 3. Verification (all under `systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M -p IOWeight=10`)

Each pair is two builds with a fresh clone (about 16 minutes per build, `-j 8`, host load 40 to 57). The WORK folders differ in name, depth and length.

| Pair | WORK folder (under `.data/.../inix-407/`) | sha256 of both builds |
|---|---|---|
| 1 | `p1/work` | `cf16e49a8bc1ba99...` x2 |
| 2 | `p2/work` | `cf16e49a8bc1ba99...` x2 |
| 3 | `pairs-longer-name-3/work` (run beside pair 2) | `cf16e49a8bc1ba99...` x2 |
| 4 | `p4/work` (run beside pairs 2 and 3) | `cf16e49a8bc1ba99...` x2 |

Eight builds, four WORK folders, three pairs partly concurrent: one hash, `IDENTICAL` each time. The SwiftPM resource folders `SwiftBuild_*.resources` of pair 4 equal the installed ones (`diff -r`). The installed binary runs: `swift-build --version` prints `Swift Package Manager - Swift 6.4.1`.

## 4. Gap: the 148-byte flake

3.INIX-397 saw one pair (`af8a4439` against `ac83bb76`, 148 bytes) in a run whose binaries were deleted. It did not recur in four later builds then, nor in the eight above, and no pair differed after the fix. I cannot name its section. The most likely cause, from the sizes (148 bytes in a file of the same length), is a timing-dependent value recorded in a module, but that is a guess. The script now fails loudly (`DIFFER`) if it ever recurs; keep the two binaries then and run the section walker (`readelf -SW`, then compare each section).

## 5. Install

In `toolchains/swift-build-patched/`: `swift-build` replaced (the old binary kept as `swift-build.prev-2da15f6d`, sha256 `2da15f6d...`), `build_driver.sh` replaced (old kept as `build_driver.sh.prev-2da15f6d`), `SHA256SUMS` and `README.md` updated, `sha256sum -c SHA256SUMS` all OK. Nothing deleted. `swbuild`, `SWBBuildServiceBundle` and the resource folders are unchanged.

## 6. Manifest

`python3 -I scripts/offline-rebuild/inputs.py verify` crashed with `TypeError: expected str, bytes or os.PathLike object, not NoneType` because `--manifest` was required but defaulted to `None` (`$DATA` was not the cause: `inputs.py` reads `$INIX_DATA` and has a default). `--manifest` and `--out` now default to `docs/research/artifacts/inix-012-inputs.json`. `inputs.py generate` regenerated it: 60 entries, 0 missing. New or changed: `patch-0011`, `patch-0012`, `build_driver.sh`, the driver (`cf16e49a`), and five tree hashes whose folders changed on disk since 2.INIX-385 (`darwin-swift-sdk-bundle`, which was rebuilt today, and the `osxcross` trees, re-cloned at the same pins). `verify` and `verify --trees` both print `verify: ok`. The `inputs.py --self-test` passes. No new self-test: the change is a default value, checked by the run above.

## 7. `e2e_metal.sh` with the new driver

`SWIFT_BUILD_BIN=<install>/swift-build`, `SWBUILD` the installed `swbuild`, Metal cache `toolchains/metal-wine-cache`, Wine `toolchains/wine-11.19-amd64`, no installer, a fresh `make_swift_sdk.py --xcode-sdks` copy of the Swift SDK bundle. The SwiftPM legs:

```
spm build rc=0
spm assertions ok
spm-neg build rc=1
spm-neg ok
spm-nostandin build rc=1
spm-nostandin ok
all 42 wine runs offline ok
```

Also ok in the same run: the `ios`, `tv` and `vision` swbuild cells, the eight-shader build (47.38 s), the neg-syntax and three environment negatives, and all five direct cells. The script ended `e2e rc=1` because of two swbuild cells, not the SwiftPM legs: `sim` and `mac` `BUILD FAILED` with `module '_c_standard_library_obsolete' requires feature 'found_incompatible_headers__check_search_paths'`. Those cells use `swbuild` (unchanged) with the Developer folder of `make_developer_dir.py`, whose clang resource folder `usr/lib/clang/17` in `~/.swiftpm/swift-sdks/darwin.artifactbundle` has `lib` and `share` but no `include` (that folder was modified at 20:18 today, before this task's runs; I did not change it). Their `assertions ok` lines are unexplained, since the builds failed (leftover products of the first, killed attempt in the same folder are possible). This is a host state problem outside this row and not caused by the driver; I did not fix it.

## 8. Limits

- Shown on this host with the host Swift 6.4.1 and the same network-fetched pins; the path trick needs unprivileged user namespaces (the Wine runs of 4.INIX-169 need them too).
- Evidence logs: `.data/DynacomSolutions/iNIX/inix-407/` (`p*/run.log`, `e2e-metal.log`, `inputs-gen.log`); the build trees and binaries are deleted.
