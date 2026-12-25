# INIX-218: reproducibility of Apple-signed and Apple-packaged outputs

Task: 8.INIX-218, extends 2.INIX-112 and 2.INIX-217 (Linux passes). Date 2026-10-22. Runner: `mac-vm-apple` (macOS 26.0, Xcode 26.0, Apple clang 17.0.0), run <https://github.com/DynacomSolutions/iNIX/actions/runs/39715531475> (workflow `codesign-verify-inix-218.yml`). Results: `docs/research/artifacts/inix-218-repro.json`. Harness: `scripts/repro-signed/vm_apple.sh` (macOS side), `compare.py` (classification, run on Linux). No `evidence-v1` record: that schema fixes `host.apple_build_execution` to `false`, which this row contradicts by design.

## 1. Verdict

**Partial.** Every Apple tool ran and exited 0 (48 of 48 steps). With the build inputs pinned, **11 of 15 outputs are byte-identical** across two builds from different directories, 3 s apart: the ad hoc signed app (universal arm64 + x86-64), its `_CodeSignature/CodeResources`, the `ditto` zip, and the `xcodebuild -exportArchive` result (an app identical to the input app). With nothing pinned, 7 of 15. Not reproducible by any means found with Apple's tools: **`.pkg` (`pkgbuild`) and `.dmg` (`hdiutil`, APFS)**, and the dSYM `binary-path` records. Every remaining difference is classified; none is UNEXPLAINED (`compare.py --verdict-apple`: ok).

## 2. What ran

`vm_apple.sh` builds a fixture (`scripts/macos-cross/src/hello_foundation.m`) twice per pass, `a` and `b` in different directory depths, 3 s apart, source mtime moved 9000 s:

- compile and link per architecture (`xcrun clang -c`, `clang` link with `-Wl,-oso_prefix`, prefix maps), `lipo`, `dsymutil`;
- `codesign -s - --force --options runtime --timestamp=none`, then `codesign --verify --deep --strict`;
- `ditto -c -k --keepParent`; `pkgbuild --root` (unsigned); `hdiutil create -srcfolder -format UDZO` (the image is APFS on macOS 26);
- `xcodebuild -exportArchive` of a hand-made `.xcarchive` with `method=mac-application`, no team, `signingCertificate -`. It worked without a team and re-signed ad hoc; the exported app is byte-identical to the input app in both passes.

Passes: `natural` (nothing pinned) and `pinned` (`SOURCE_DATE_EPOCH`, object file mtimes and every bundle file mtime set to one instant after signing, so `ditto` and `pkgbuild` see equal times).

## 3. Differences, classified

| Output | natural | pinned | Cause |
|---|---|---|---|
| app executable (`mac/`, `export/`) | differs | **identical** | `LC_UUID` and the `N_OSO` stab (object file mtime) in both slices; the ad hoc CodeDirectory follows. Same cause as Linux `nomap`/mtime, fixed by pinning object mtimes. No CMS: ad hoc signatures carry no signing time. |
| app `Info.plist`, `PkgInfo`, `CodeResources` | identical | identical | |
| `.zip` (`ditto`) | 5 entries differ | **identical** | entry DOS time and extended-timestamp extra field (mtimes); plus CRC and size of the executable |
| dSYM DWARF | differs (`LC_UUID` only) | identical | follows the executable UUID |
| dSYM `Relocations/*.yml` | differs | differs | `dsymutil` writes the absolute path of the output binary (`binary-path`); the prefix map does not cover it. Equal if both builds ran in the same absolute directory. |
| `.pkg` | differs | differs | xar TOC: `creation-time`, `ctime/mtime/atime` (wall clock), `FinderCreateTime` (uninitialised garbage in `1900-01-00T..`), `inode`; the TOC checksum follows. Payload: cpio entry mtimes are wall clock (not `SOURCE_DATE_EPOCH`, not the file mtimes). Bom: 9 to 12 words that equal those mtimes and, natural pass, the fat slice checksums. `PackageInfo` identical. |
| `.dmg` (`hdiutil`, UDZO, APFS) | differs | differs | GPT disk and partition GUIDs and CRCs; APFS container and volume UUIDs; nanosecond timestamps (wall clock); Fletcher-64 block checksums that follow; `.BC.T_xxxxxx` copyfile temporary names (6 random characters, stored in more than one record); in the natural pass also the differing executable, and a different APFS object layout. |

`SOURCE_DATE_EPOCH` is ignored by `pkgbuild` and `hdiutil` here (pinned pass: they still differ). Notarisation, stapling and `productsign` were not run (no installer identity; notarisation belongs to other rows). Apple `codesign` with `--timestamp` (Apple's server) was not contacted either.

## 4. Against the Linux result (2.INIX-112, 2.INIX-217)

- Linux, rcodesign, `--signing-time` pinned: **16 of 16** and **30 of 30** identical, including `.zip`, `.dmg` and `.ipa`. The `.dmg` there is a hybrid ISO9660/HFS+ built by our `xorriso` path with a staged tree pinned to `SOURCE_DATE_EPOCH`; that is why it can be made reproducible and the `hdiutil` one cannot.
- Linux differences without the pin: CMS `signingTime`, the RSA value over it, and what follows. Apple ad hoc has **none** of those (no CMS blob: `CMS signature: identical (8 bytes)`, an empty wrapper). For an Apple-identity signature the signing time would return and `codesign` has no way to pin it; not exercised here (no identity).
- Both sides share the same input-driven causes: object mtimes and paths in `N_OSO` and `LC_UUID`, zip entry times, and absolute paths in dSYM files.
- Only the Apple side has: `.pkg` wall-clock times and Bom, APFS UUIDs and timestamps, GPT GUIDs, `.BC.T_` names. Those come from Apple's packagers writing the time and random values themselves. Mitigation, outside this row: build `.pkg` and `.dmg` with our own writers (the `.dmg` writer already pins), and compare Apple's with `compare.py`.

## 5. Not shown

- Apple identity signing (timestamp server, CMS), `productsign`, notarisation, stapling: need an Apple account or installer identity.
- `xcodebuild archive` from a project (the `.xcarchive` was hand-made); Swift sources; iOS products.
- The classification of APFS block contents is by structure (checksums, UUIDs, timestamps, block numbers), not a full APFS parser; two runs, one fixture.

## 6. Reproduce

```
gh workflow run codesign-verify-inix-218.yml --ref inix-218 -f ref=inix-218   # prints the runs as base64 between INIX-218-TAR markers
# unpack to R, then
python3 -I scripts/repro-signed/compare.py R/natural-a R/deeper/more/natural-b --json R/natural.json   # and pinned
python3 -I scripts/repro-signed/compare.py --verdict-apple R
python3 -I scripts/repro-signed/compare.py --self-test
```
