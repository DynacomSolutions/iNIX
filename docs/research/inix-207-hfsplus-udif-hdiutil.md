# INIX-207: the pure HFS+ UDIF on a Mac (hdiutil, fsck_hfs)

Date: 2026-10-21. Verdict: **pass**. macOS 26.0 (Xcode 26.0, arm64, runner `mac-vm-apple`) verifies, attaches, checks and mounts the UDIF that INIX-136 builds on Linux. Raw output summary: `docs/research/inix-207-results.json`.

## Method

`scripts/hfsdmg/run.py --fixtures DIR` builds two images from the same 8 MiB `newfs_hfs` volume: `pure-hfsx-label.dmg` (unpatched libdmg-hfsplus, partition type `Apple_HFSX`) and `pure.dmg` (libdmg patched to write `Apple_HFS` for an `H+` volume). Both are committed under `docs/research/artifacts/inix-207/`. The manual workflow `hfsdmg-hdiutil.yml` runs `scripts/hfsdmg/vm_check.sh` on the Mac (run 39639408468): `hdiutil verify`, `imageinfo`, `pmap`, `attach -nomount`, `diskutil list`, `fsck_hfs -n`, a read-only attach with a listing, `detach`.

## Result (both images)

- `hdiutil verify`: every partition and the whole image `VALID`.
- `imageinfo`: UDIF read-only compressed (zlib), partitioned, kernel compatible; `HFS+` detected in the volume partition.
- `pmap`: Apple partition map, ATAPI driver stub, volume at block 72, free gap.
- `fsck_hfs -n` on the volume slice: `The volume INIX appears to be OK.` (non-journaled HFS Plus). It printed `Can't open /dev/rdisk7s3: Permission denied` first, then ran in the no-write mode, so the check is real.
- Attach mounts as `hfs`, read-only; `Hello.app` and `README.txt` are listed; `diskutil info` shows File System Personality `HFS+`.

## The label

macOS accepts `Apple_HFSX` on a case-insensitive `H+` volume: nothing fails. diskutil simply reports the slice as `Apple_HFSX`, which is wrong for an HFS+ volume. The fix is small and kept: `run.py` patches `dmg/dmglib.c` so `dmg build` writes `Apple_HFS` (partition map and `blkx` name `Mac_OS_X (Apple_HFS : 3)`) unless the volume signature is `HX`. The patched image passes every check above and diskutil reports `Apple_HFS`. `hfsdmg-hdiutil-results` (offline, in the runner manifest) checks the committed fixtures against the results file and their labels.

## Gaps

- Finder double-click mounting: no GUI session on the runner; `hdiutil attach` is the same disk-image path.
- Signing and notarisation of the dmg: epic 8.
- LZFSE and journal remain as in INIX-136.
