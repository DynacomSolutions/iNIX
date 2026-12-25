# 4.INIX-587: the binary re-fit toolkit

Date 2026-10-31. `scripts/sdk/refit.py` is INIX-580's method (take TextureConverter apart with llvm-objdump instead of running it on a Mac) as one tool, for the Mac retirement plan of INIX-583 (section 2.3, item 4).

## 1. Use

    refit.py extract --release 26.0 --tool actool,ibtool --out DIR      binaries of the tools from the public Cirrus image of that release (only the image layers they live in)
    refit.py diff --tool TextureConverter,actool,ibtool,momc --old 26.0 --new 27.0 --work DIR --out REPORTDIR
    refit.py compare OLD_BINARY NEW_BINARY [--out R.json]                two local Mach-O files (what the self-test and the runner cell use)
    refit.py asm BINARY SYMBOL                                           the normalised listing of one function
    refit.py compact REPORTDIR --out FILE.json                           the committed form of a multi-tool diff
    refit.py bytes OLD_BINARY NEW_BINARY [--out R.json]                  byte compare with Apple's build directory masked (4.INIX-606)
    refit.py --self-test                                                 runner cell `refit-selftest`

Needs `INIX_PYDEPS` (pyfsapfs, pyliblzfse) for `extract` and `diff` only; run them as `systemd-run --user --scope -p IOWeight=10 -p RuntimeMaxSec=N timeout N ...` with `INIX_LAYER_CACHE=DIR` (the compressed layers are kept, a second tool or release in the same layers costs nothing). Nothing is downloaded but layers of the public image `ghcr.io/cirruslabs/macos-tahoe-xcode` (tag `26` = Xcode 26.0 17A324, `27` = 27.0 27A266a, `27.1`). `dyld:/usr/lib/...` entries read a dylib of the macOS dyld shared cache through `scripts/sdk/dyldcache.py` and rebuild it as a small Mach-O.

A tool is a list of files below `Xcode.app/Contents`: the `COMPONENTS` of `scripts/intake/fetch.py` (actool, ibtool, momc, mapc, coremlc, ...), the `TOOLS` table of `refit.py` or `Developer/usr/bin/<name>`.

## 2. Method

1. Hash every binary (sha256). Same hash in both releases: status `unchanged`, the fixtures that were fitted to it still hold.
2. Otherwise disassemble both with `llvm-objdump` function by function. Function starts come from LC_FUNCTION_STARTS, names from the symbol table, the export trie and the Objective-C method lists (`-[Class sel]`); a start without a name is `<previous name>+N`.
3. Normalise so that layout does not count: branch targets become function names, adrp/add/ldr pairs and literal loads become what they point at (a C string, a selector, an import, a function, the bytes of a constant), stubs become the imported symbol. A function that only moved or whose neighbour grew is unchanged.
4. Report: status `unchanged`, `relinked` (other bytes, every listing equal), `changed` (per binary the changed, added and removed functions by symbol), `new` (not in the old release) or `removed`. A listing that differs only in Apple's build directory (`/AppleInternal/Library/BuildRoots/<id>/.../TemporaryDirectory.<id>/`, the `__FILE__` of an assertion or a Swift `#file`) counts as `build_root_only`, not as changed (4.INIX-606).

Intake policy this supports (INIX-586): a component whose status is `unchanged` keeps its fixtures; a `changed` one makes the writers refuse that Xcode version until the listed functions have been looked at (`refit.py asm`) and the writer re-fitted.

## 3. Gate

Run: `refit.py diff --tool TextureConverter,actool,ibtool,momc --old 26.0 --new 27.0` (Cirrus images `:26` and `:27`, no Mac, about 25 minutes in all). The compact result is `docs/research/artifacts/inix-587/refit-26.0-27.0.json`; the self-test (runner cell `refit-selftest`) checks it.

| Tool | Result | Detail |
|---|---|---|
| TextureConverter | changed | 8543 functions in 26.0, 8897 in 27.0: 5888 unchanged, 2383 changed, 626 added, 272 removed. **`PixelBuffer::*`: 71 functions added (`PixelBuffer::FloatToHalf`, `HalfToFloat`, `IsBgrFormat`, `PackNormals`, `ScaleAndAdd`, ...), none removed: new in 27**, as INIX-580 found. |
| actool | changed | `actool` 12 of 70 functions changed, +1; AssetCatalogFoundation, Kit, CocoaTouchFoundation, CocoaTouchKit, AppleTVFoundation, VisionFoundation, VisionExtensions changed; **AssetCatalogAppleWatchFoundation: new in 27** (in 26.0 the watch code is elsewhere). |
| ibtool | changed | ibtool, ibtoold (181 of 402 changed, +24, -15), IBAutolayoutFoundation, IBCocoaTouchToolFoundation, IBBuildSupport, IBCocoaBuildSupport, IDEInterfaceBuilderKit changed. |
| momc | changed | `momc` shim and IDEModelFoundation (1137 of 2092 functions changed, +27, -6) changed. |

The 26.0 to 27.0 report was regenerated with the current engine in 4.INIX-606 (`refit.py compact` writes the committed form). The named binaries above kept their counts; the pairing of nameless functions moved AssetCatalogFoundation from 4154 to 4152 changed, IDEInterfaceBuilderKit from 854 added, 290 removed, 11658 changed to 844, 280, 11657, and IBCocoaBuildSupport, with no changed function, is now `relinked`. The same binary against itself reports `unchanged`.

How to read it: the listed functions are the ones to look at with `refit.py asm BINARY SYMBOL` when a writer fitted to 26.0 meets 27.0. The count of changed functions in a framework is large because a rebuild with another compiler moves register allocation; `PixelBuffer::*` and a new framework are the signals of a real feature. A tool whose files all have the same sha256 needs no look.

## 4. Limits

- The normaliser treats a pure move as unchanged; inlining or outlining changes (`OUTLINED_FUNCTION_N`) do show as changed.
- Needs symbols or LC_FUNCTION_STARTS; stripped system dylibs from the dyld cache have only the export trie and ObjC names.
- The extraction reads layers of a 60 GB image: the gate run (two releases, 17 binaries) took about 25 minutes from a warm layer cache of 5 GB and a few hours were budgeted for a cold one (INIX-521 measured 2 h 20 min for a whole SDK tree; this reads only the layers of its files).


## 5. Closing the two caveats (4.INIX-587b)

**A real "unchanged" pair: Xcode 27.0 against 27.1** (Cirrus `:27` and `:27.1`, the same four tools, `docs/research/artifacts/inix-587/refit-27.0-27.1.json`, checked by the self-test). No binary is byte-identical (the code signatures differ), so the report has a status between the two: **`relinked`** = other bytes, every function's normalised listing equal. A tool is `unchanged` when all bytes are equal, `relinked` when all its binaries are relinked, `changed` otherwise.

| Tool | 27.0 to 27.1 | Changed functions |
|---|---|---|
| momc | **relinked** (both binaries) | 0 |
| actool | changed | `actool` and 7 of 9 frameworks relinked; AssetCatalogFoundation 1 (`ACAssetSymbolGenerator.parseQualifiedNames`, the symbol generator), AssetCatalogKit 2 (`IBICCatalogNoticeProvider.orderedInternalNotices`, `.payload(for:domain:vitality:)`: notices) |
| ibtool | changed | `ibtool`, ibtoold and 5 frameworks relinked; IDEInterfaceBuilderKit 3 (`IBNoticeProvider.orderedInternalNotices`, `.payload`, `IBHybridPackageConverter.collectAndPrepareFileReference`) |
| TextureConverter | changed | 136 of 8897 functions, none added or removed (`emit_block` and `map_colors` of the BC6/BC7 encoders among them): the writers fitted to the 27.0 texture encoder need a look at 27.1 |

So 27.1 can keep the fixtures of momc, and of actool and ibtool outside the named functions; the three named notice/symbol functions and the texture encoder are what a re-fit has to read.

> Superseded by 4.INIX-606 (`docs/research/inix-606-texture-271.md`): every one of those 142 functions differs only in Apple's build directory inside a string. The engine now counts them as `build_root_only`, and all four tools are `relinked` between 27.0 and 27.1, so no re-fit is needed. The table above keeps the first reading; the committed report has the new one.

**The `dyld:/` path against the real shared cache**: `refit.py diff --tool CoreUI --old 26.0 --new 27.0` streamed the cryptex `os.dmg` of both images (the existing path of `dyldcache.py`; 7 GB each, deleted afterwards), rebuilt `/System/Library/PrivateFrameworks/CoreUI.framework/Versions/A/CoreUI` as a small Mach-O and diffed it: 6211 functions in 26.0, 6249 in 27.0, 3749 unchanged, 1436 changed, 1064 added, 1026 removed (`docs/research/artifacts/inix-587/refit-coreui-26.0-27.0.json`; the first run, before nameless functions were paired by listing, had 937 unchanged). A cache dylib is stripped: only 122 functions have names (exports, `_CUI*`), the others are `<previous name>+N`, so a change there is located by the previous exported name. `vImage` (Accelerate) is not at the path assumed in 26.0 or 27.0 and was left out of `TOOLS`.
