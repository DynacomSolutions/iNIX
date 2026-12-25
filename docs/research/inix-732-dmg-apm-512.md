# INIX-732: the .dmg that make_macos_dmg writes has an Apple partition map with 512-byte blocks

Row 10.INIX-732. `scripts/bundle/assemble.py` `make_macos_dmg` ran `xorriso -as mkisofs -r -V NAME -hfsplus -apm-block-size 2048`. The Apple partition map (APM) of that hybrid image had 2048-byte blocks. A Mac refused the image: `hdiutil: attach failed - error -192` (Mac oracle run 42808374106). The notarised 591 dmg has a 512-byte APM and attaches.

## What libisofs does (xorriso 1.5.8.pl02, the version in `scripts/ci/xcode-inputs.sh`)

- `libisofs/ecma119.c` (~3707): an APM block size of 0 (auto) becomes 512 when no GPT is requested. It becomes 2048 only with a GPT. `-hfsplus` alone requests no GPT.
- `libisofs/system_area.c` `iso_write_apm` (~1378): block 0 is `45 52`, the block size as big-endian u16, then x86 code. Entry i sits at `(i + 1) * apm_block_size`. Entry 0 is the map itself: start block 1, count n, in APM units.
- `iso_write_apm_entry`: `PM` signature, entry count at 4, start at 8, count at 12, name at 16, type at 48, flags at 88. The other entries count in 2048-byte units times `2048 / apm_block_size`. The HFS+ entry is named `HFSPLUS_Hybrid` and has type `Apple_HFS`. Gaps get extra entries (type `ISO9660_data`).
- `system_area.c` (~1360): a block size of 512 fails only when a GPT is also requested.

## The fix

`make_macos_dmg` now passes `-apm-block-size 512`. libisofs permits this with `-hfsplus` and no GPT.

## The checks

- `scripts/bundle/selftest124.py`, section ".dmg writer (10.INIX-732)": a stand-in `xorriso` writes the libisofs layout. `make_macos_dmg` must give an image that `attach726.partitions` and `check.py check_dmg` accept. With 2048 both fail. A mutant with a 2048-byte APM must be refused by both (`-192`).
- `scripts/bundle/check.py check_dmg`: for an image with an APM, the block size must be 512. An `Apple_HFS` entry must start at the HFS+ volume. Images with no APM get neither check.
- `scripts/gatekeeper/attach726.py` `partitions()`: raises `Unsupported` (`-192`) for an APM whose block size is not 512.
- When `xorriso` is on PATH, the self-test also runs the real tool, then `attach726.py attach` and `detach`.

## First Mac run

- The pod had no `xorriso`. A host worker built the image with the pinned xorriso 1.5.8.pl02 (`Demo-single-blkx.dmg`). The real-xorriso cell of selftest124 prints `skip real xorriso: not on PATH` where xorriso is missing.
- Mac run 44810134796 (oracle732.sh through scripts/darwinuser/oracle732-fixture.sh) refused that image. See the next section.

## Mac result of run 44810134796: the UDIF layout

A Mac (macOS 26.5) refused the 512-byte-APM image: `hdiutil: imageinfo failed - Bad file descriptor`. The cause is our UDIF, not the HFS+ volume. `dmg_write` wrote one blkx over the whole disk, with `buffersNeeded` in the wrong unit (1048576), `blockDescriptors` 0 and only the `blkx` key. Every dmg a Mac accepted (`inix-207/pure.dmg`, `inix-730/MacLab.dmg`, `inix-591/CatalystLab-notarised.dmg`, macOS 26.0 to 26.5) was written by libdmg-hfsplus `dmg build`. Its layout: blkx `Driver Descriptor Map (DDM : 0)` (ID -1, sector 0), `Apple (Apple_partition_map : 1)` (ID 0, sectors 1..63), `Macintosh (Apple_Driver_ATAPI : 2)` (ID 1, 64..71), `Mac_OS_X (Apple_HFS : 3)` (ID 2, from 72), ` (Apple_Free : 4)` (ID 3, 10 sectors); `buffersNeeded` 0x208; `blockDescriptors` equal to the ID; keys `blkx`, `cSum`, `nsiz`, `plst`, `size`. The partition map that xorriso wrote does not tile the disk, so it cannot be the map of the dmg.

## The libdmg port

- `scripts/bundle/udif.py` `hfs_udif(volume, out)` is a Python port of libdmg `buildDmg` (pinned commit 7ac55ec6, patched by `scripts/distribute/dist.py` to write `Apple_HFS` for an H+ volume).
- `archive.dmg_write` takes the Apple_HFS partition of the image's own map (or the whole image) as the volume and calls `hfs_udif`. The partition size is `len(volume)`; a header that disagrees is written as it is, so `check_dmg` can refuse it.
- The dmg no longer holds the ISO9660 side of the xorriso image: only its HFS+ volume goes in. The HFS+ volume of a libisofs hybrid is self-contained (its blocks count from the partition start), and the files read from the old whole-disk dmg and the new dmg are identical (attach726, 5 files, same sha256).
- `check.py check_dmg` now also requires one blkx per partition (DDM first, tiling, every APM entry has its blkx, `blockDescriptors` equal to the ID) and a `plst` resource.
- Parity proof (`selftest124.py`): for the three Mac-accepted dmgs the volume is re-wrapped and compared with the original. The decoded disk, the compressed data fork (byte for byte), every blkx table, cSum, plst, size and the koly counters are equal. Three differences are allowed and named in the test: the koly segment ID (libdmg uses `rand()`, we use the MD5 of the volume, so builds are reproducible), the code signature fields (ours is unsigned), and the SHA-1 digest in `nsiz` (libdmg's `SHA1Transform` reads past its workspace array, so its value depends on stray memory; we write the true SHA-1 of the volume; the Mac attached all three dmgs with libdmg's values).
- The 591 "koly offsets inconsistent" fault was our reader: `dmg_read` did not allow a code signature between the plist and the koly (offset at 0x128, size at 0x130). It does now.

## The regenerated fixture

`docs/research/artifacts/inix-732/Demo-single-blkx.dmg` is the old, Mac-refused file (the real xorriso 1.5.8.pl02 output in the old wrapper). `Demo.dmg` is its decoded disk in the new layout, which is what `make_macos_dmg` gives for that xorriso image:

    python3 -I -c "import sys;sys.path.insert(0,'scripts/bundle');import archive as a;a.dmg_write(a.dmg_read('docs/research/artifacts/inix-732/Demo-single-blkx.dmg')[0],'docs/research/artifacts/inix-732/Demo.dmg','Demo')"

sha256 of `Demo.dmg`: `a384a342c2348ba3e9214237140930dffe4c81c65f73b75bff50fd62fa9863a8`. `attach726.py attach` shows `Demo.app` and `Applications -> /Applications`; `check.py` passes all 7 checks. `scripts/gatekeeper/oracle732.sh` now also prints `hdiutil imageinfo -verbose` and runs `hdiutil verify` before the attach. 

## Mac proof

Mac oracle run 44813768517 (macOS, `xctest-oracle.yml`, `scripts/darwinuser/oracle732-fixture.sh` at 2d9fb3a11) attached the new `Demo.dmg`: `hdiutil imageinfo` exit 0, `hdiutil verify` VALID with the same 5 partition checksums and master checksum `$280EBA72` as `attach726.py` on Linux, the same partition map and volume root (`Demo.app`, `Applications -> /Applications`), and `hdiutil detach` exit 0.
