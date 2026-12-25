# 4.INIX-589: Linux readers for the oracles that needed a Mac to decode fresh input

Plan: `docs/research/inix-583-mac-retirement.md` (item 3). Three Mac steps read input that Linux writes: CoreUI over our cars (`actool-oracle.yml` scope `payload234`), AppKit and UIKit loading our nibs (`ib-oracle.yml` variant `nib-load`), and `fsck_hfs` over our HFS+ images (`hfsdmg-hdiutil.yml`). Each now has a Linux reader. The reader is checked against the Mac output that is already committed. Where it cannot decode something, it refuses and says why; it never guesses. No Mac run was made for this row, and nothing was downloaded.

## 1. CoreUI car reader (`scripts/assets/carread.py`)

**Reference.** `docs/research/artifacts/inix-589/coreui27-hashes.json` holds the `N` lines that `scripts/assets/coreui_check.m` printed on Xcode 27.0 (CoreUI 1010), in run 40692491429 (`payload234`). These are the run behind `inix-497-coreui27.json`, and that file kept only counts. There are 252 lines over 20 cars: 212 image hashes and 40 non-image entries (multisize sets, layer stacks, data). Each car is pinned by its SHA-256, so the check fails if a committed car changes.

**Update (4.INIX-650).** The input cars were renewed with main's writers and CoreUI read them again: the file now comes from run 41453751673 (`payload234`, Xcode 27.0 27A266a), written by `python3 -I scripts/assets/carread.py hashes examples/coreui-oracle/payload234-xcode27.log.gz 41453751673`. It holds 258 lines over the same 20 cars: 218 image hashes and 40 non-image entries. Run 40692491429 is no longer the source. The same command over the old capture (run 41099922756) gives the old file byte for byte.

**Decode.** For every rendition, the reader computes the hash `coreui_check` prints: SHA-256 of premultiplied RGBA, with no row padding. It decodes BGRA bitmaps (MLEC raw, LZFSE, chunked and deepmap2), packed members cut out of their sheets, and GA8 grey. Two rules came from the committed Mac lines:
- **Opaque images.** Bit 1 of the MLEC version marks an opaque image (`alpha-info 5` in the `X` lines). CoreGraphics then draws alpha as 255, whatever byte the car stores. Without this rule, the tvOS flattened images were three of the "different" rows.
- **GA8 grey.** It hashes as (g, g, g, a), which is exact for every grey pixel whose alpha is 0 or 255. A grey pixel with partial alpha does not reproduce. The `v149-lab` middle layer was tried with identity, re-premultiplied (floor, round and ceiling in both steps) and sRGB/2.2 round trips, and none matched. Such images are refused.

**Result (`python3 -I scripts/assets/carread.py check`):**

`TOTAL {"matched": 189, "refused": 23, "different": 0, "not_decoded": 0, "non_image_lines": 40, "decoded_not_printed": 52}`

| Refused | Lines | Reason |
|---|---|---|
| GA8 with partial alpha | 7 | CoreGraphics' result for these pixels is not modelled. These are the 1024 px middle layer of `v149-lab` and its two copies, and the `p007`/`p008` grey members at alpha 128. |
| PDF, SVG | 12 | CoreUI rasterises the vector at run time, using Apple's decoders. |
| Radiosity cells (MLEC type 6) | 3 | CoreUI's expansion of the cell grid to pixels is not modelled. `radiosity239.py` models only the encoder. |
| JPEG | 1 | Needs Apple's decoder. |

The old 182-hash check (`compare_coreui_234.expected`, the source of `inix-497-coreui27.json`) gives `OLD-182 {"expected": 182, "reproduced": 178, "refused": 4, "unaccounted": []}`. The 4 refused are the grey partial-alpha images, which that check counted by name and size only (`GA8` placeholder). There are 0 wrong decodes.

**Update (4.INIX-604).** Radiosity cells and the `p007`/`p008` grey members are now matched, from CoreUI's own code: 196 matched, 16 refused, 0 different. See `docs/research/inix-604-coreui-from-binary.md`.

**Update (4.INIX-614).** The 3 remaining GA8 lines are matched from vImage's kernels: 199 matched, 13 refused, 0 different (`inix-614-grey-draw-vimage.md`).

**Update (4.INIX-650).** Over the renewed cars and the hashes of run 41453751673: `TOTAL {"matched": 205, "refused": 13, "different": 0, "not_decoded": 0, "non_image_lines": 40, "decoded_not_printed": 56}`, `REFUSED {"JPEG needs Apple's decoder": 1, "PDF needs Apple's decoder": 6, "SVG needs Apple's decoder": 6}`, `OLD-182 {"expected": 182, "reproduced": 182, "refused": 0, "unaccounted": []}`. The 6 new image lines are all matched; the refused lines are the same 13 that need Apple's decoders.

`decoded_not_printed` counts renditions that the reader decoded but CoreUI's named-image API did not print, for example appearance variants and members the catalogue does not pick for a name. They are counted, not failed. A truncated rendition, an unknown pixel format and an unknown layout are each refused (self-test).

## 2. NIB decoder (`scripts/ib/nibdump.py`)

**Reference.** `docs/research/artifacts/inix-589/nibload-oracle.json` lists 14 pairs. Each pairs a committed nib with the committed output of `scripts/ib/nibload/{mac,ios}.swift` (AppKit `NSNib`, UIKit `UINib` in the simulator):
- Xcode 26.0: runs of 4.INIX-475 and 4.INIX-462.
- Xcode 27.0: runs of 4.INIX-519, variants `nib-load` and `nib-load27`.

The Linux nibs are paired with the step that loaded them. The ibtool nibs of those runs (`out/*/compiled`) were not committed, so the ibtool nib in the table is the committed compile of the same fixture by the same Xcode.

**Dump.** The archive is read with `nibarchive.parse`, and the reader follows its two root forms:
- **UIKit.** `UINibTopLevelObjectsKey` (proxies dropped), `UINibConnectionsKey`.
- **AppKit.** `IB.objectdata` / `NSIBObjectData`: the objects whose parent is `NSRoot`, and `NSConnections`.

For each top-level object it gives the class (Swift-mangled names demangled), the subview and constraint count, the outlets and actions, the window title and the menu items. `lines` prints the same lines the harness prints.

**Result (`python3 -I scripts/ib/nibdump.py check`):** 14 of 14 equal, including `subviews=2 constraints=7` for the Xcode 27 nibs against 5 for Xcode 26. The dump also covers every `.nib` committed under `docs/research/artifacts` and `examples`: `corpus {"files": 1556, "uikit": 921, "appkit": 635, "refused": {}, "dangling_connections": 0}`. The self-test renames the `captionLabel` outlet and checks that the dump then says `captionLabel=false`. It also checks that a nib without the fixture class is refused, and so are truncated and non-archive files.

Limit: this shows what the nib asks for, not what a live AppKit or UIKit made of it. A class that is missing at run time, or a key a framework rejects, is not found here. That is the residual risk the plan names ("self-consistency only").

## 3. fsck for the HFS+ images (`scripts/hfsdmg/fsck_check.py`)

No `fsck.hfsplus` is installed, and Arch has no `hfsprogs` package in its repositories. But the Apple `diskdev_cmds` port is already vendored: `DOWNLOADS/inix-136/hfsprogs.tar.gz` is Debian `hfsprogs_540.1.linux3`, pinned in `scripts/hfsdmg/run.py` (sha256 `b01b203a…5497`). It contains `fsck_hfs.tproj`. `fsck_check.py run` checks the pin and builds `fsck_hfs` from it with clang (`-fblocks`, the bundled BlocksRunTime, and the same empty `sys/sysctl.h` shim as `run.py`). No new download.

It cuts the Apple_HFS (or Apple_HFSX) partition out of each UDIF in `docs/research/artifacts/inix-207` with `udif_info.decode`, and runs `fsck_hfs -d -n`. Two damaged copies of each volume are the control (volume header signature, catalogue header node). Results, committed as `docs/research/artifacts/inix-589/fsck-linux.json`:

```
pure.dmg ok {'header-signature': 'damaged', 'catalog-node': 'damaged'} ['** The volume INIX appears to be OK.']
pure-hfsx-label.dmg ok {'header-signature': 'damaged', 'catalog-node': 'damaged'} ['** The volume INIX appears to be OK.']
```

This is the same verdict the Mac's `fsck_hfs -n` gave in run 39639408468 (`inix-207-results.json`). Limit: this is fsck_hfs 540.1, and macOS 26 has hfs-704, so it checks volume consistency, not every rule of the newer checker. `hdiutil verify` (UDIF checksums) is covered by `check_results.py` hashes and `udif_info.py`, not by this cell.

## Runner cells

- `assets-carread-check` (offline): `carread.py --self-test`, which runs the full check.
- `ib-nibdump-check` (offline): `nibdump.py --self-test`, which runs the full check.
- `hfsdmg-fsck-evidence` (offline): the committed fsck evidence against the committed images and the Mac result.
- `hfsdmg-fsck` (toolchain, group `macos`, needs `INIX_DOWNLOADS` with `inix-136/hfsprogs.tar.gz`, clang, make): builds `fsck_hfs` and checks the images.

`run.py run --mode all --only …` gave 4 pass, 0 fail, 0 skipped. `matrix.py check` passes.

## Gaps

- CoreUI: GA8 with partial alpha (7 lines), PDF/SVG rasterisation (12), radiosity expansion (3) and JPEG (1) stay refused. The first and third could be read out of CoreUI and CoreGraphics in the Cirrus image with the 4.INIX-580 method (4.INIX-587 toolkit). They are follow-ups, not guesses.
- NIB: static only. A runtime load needs AppKit or UIKit.
- fsck: fsck_hfs 540.1, not 704. A newer open-source `hfs` (Apple's `hfs-704` sources) would need a new download, which was not made. INIX-605 has since built hfs-704.0.3.0.2 on Linux (cell `hfsdmg-fsck704`, `docs/research/inix-605-fsck-hfs704.md`).
