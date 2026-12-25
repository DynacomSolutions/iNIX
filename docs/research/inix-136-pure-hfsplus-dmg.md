# INIX-136: pure HFS+ UDIF without root, loop mounts or a Mac

Date: 2026-10-18. Verdict: **partial**. A pure HFS+ volume (not a hybrid ISO) is built, filled and wrapped into a UDIF with an Apple partition map using two pinned open-source tools. Three independent readers accept it. Not shown: any Apple tool (`hdiutil attach`, Finder) accepting it.

## Tools (pinned, built from source, no sudo)

| Tool | Source | SHA-256 | Role |
|---|---|---|---|
| `newfs_hfs` (the `mkfs.hfsplus` of hfsprogs) | Debian `hfsprogs_540.1.linux3.orig.tar.gz` (Apple diskdev_cmds 540.1) | `b01b203a...5497` | make an empty HFS+ volume in a plain file |
| `hfsplus` | planetbeing/libdmg-hfsplus `7ac55ec` | `56fbdc48...850c` | `addall` a directory tree into the volume file |
| `dmg` | same | same | `dmg build volume.hfs out.dmg` writes the UDIF |

Build fixes: `newfs_hfs` includes `<sys/sysctl.h>` (absent on current glibc; an empty shim header is enough) and needs `-fcommon`. libdmg-hfsplus `filevault.c` uses `HMAC_CTX_init`/`cleanup`, which OpenSSL 3 removed; the harness patches the file (not used by `build`) to the heap API with `sed`. The `fanquake/libdmg-hfsplus` fork builds as is but only converts ISO to DMG and has no `hfsplus` tool, so it was not used. `scripts/hfsdmg/run.py` does the whole thing and fills the sources into `$INIX_DOWNLOADS/inix-136` (checked against the hashes above).

## Result

`newfs_hfs -v INIX` on an 8 MiB file, then `hfsplus addall`, then `dmg build`:

- `hfsplus ls` lists the tree; `hfsdump` (hfsfuse) shows `signature: H+`, version 4, not journaled, block size 4096.
- `7zz t` passes and `7zz l` lists `INIX/Hello.app/Contents/Info.plist` and the other files (it sees the inner volume as HFS+, unlike the hybrid image of INIX-124).
- INIX-124's `check.py` passes it (3/3) after two fixes in `archive.dmg_read` (below).
- Apple partition map written by `dmg build`: DDM, `Apple_partition_map` (63 blocks), `Apple_Driver_ATAPI` (8 blocks, a stub driver), the volume at block 72, `Apple_Free` (10 blocks). Five `blkx` tables, plus `cSum`, `nsiz`, `plst`, `size` in the resource fork.

Raw numbers: `docs/research/evidence/inix-136-evidence.json`.

## Comparison with a Mac-made .dmg

Fixture: the Xcode 26 `DeveloperDiskImage.dmg` under `DeviceSupport/15.4` (SHA-256 in the evidence file), which Apple's own tools wrote. It is a different kind of image from ours, so this compares structure, not bytes.

| | libdmg-hfsplus | Apple (Xcode DeveloperDiskImage) |
|---|---|---|
| `koly` version / flags | 4 / 1 | 4 / 1 |
| `koly` image variant | 1 (device image) | 2 (partition image, no map) |
| partitions | 5 `blkx`, DDM + APM + driver stub + volume + free | 1 `blkx` named `Whole_Disk` |
| partition map | Apple partition map | none (bare HFS+ volume) |
| chunk types | zlib, ignore | lzfse, raw, ignore |
| plist keys | `blkx`, `cSum`, `nsiz`, `plst`, `size` | `blkx`, `plst` |
| volume | `H+` v4 | HFS+ (7zz) |

Findings:

1. `dmg build` labels the volume partition `Apple_HFSX` although `newfs_hfs` made case-insensitive `H+`. `Apple_HFSX` in the map is for case-sensitive HFSX volumes. Whether macOS accepts the mismatch is unknown; the map entry is wrong for this volume.
2. libdmg stores chunk sector numbers relative to each partition, and an `Apple_Free` gap as a single "ignore" chunk with CRC 0. INIX-124's reader assumed absolute sectors and a real CRC and rejected the file; `archive.dmg_read` now takes relative sectors and treats an ignore-only partition with CRC 0 as valid. Apple's reference also uses "ignore" chunks.
3. Apple's current images use LZFSE and no partition map; libdmg only writes zlib. Both are valid UDIF; modern macOS reads zlib images.
4. Apple's fixture was not rebuilt by us (no `hdiutil`), so only structure can be compared.

## Gaps

- Resolved by INIX-207 (`docs/research/inix-207-hfsplus-udif-hdiutil.md`): `hdiutil verify`/`attach` and `fsck_hfs` pass on macOS 26; the `Apple_HFSX` label is now `Apple_HFS`. Finder mounting was not tried.
- No journal (`newfs_hfs -J` is supported, not tried), no custom icon or background (`.DS_Store`), no `/Applications` symlink, no code signing or notarisation (epic 8).
- LZFSE and bzip2 chunks are not decoded by `scripts/hfsdmg/udif_info.py` (fine for the reference's structure, not for its partition map).
