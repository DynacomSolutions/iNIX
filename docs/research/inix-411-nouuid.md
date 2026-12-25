# INIX-411: Apple's default identifier of a Mach-O without LC_UUID

Row 3.INIX-411. Date 2026-10-22. Apple: `codesign -s -` and `codesign -dvvv` on `mac-vm-apple` (macOS 26.0, Xcode 26.0), `codesign-verify-inix-411.yml`, run 39776431809 (log `inix-411-nouuid.log`). Tool: `scripts/signing/nouuid_probe.py`; fixtures `docs/research/artifacts/inix-411/nouuid.zip` (5 Mach-O files linked with `ld64.lld -no_uuid`: two iOS arm64 executables with different code, a small one, a macOS x86_64 one, an iOS dylib).

## Finding

For a bare Mach-O without `LC_UUID`, Apple's identifier is `<stem>-<suffix>` (same stem rule as with `LC_UUID`: the name without its last extension, alone when a `.` remains) and

    suffix = SHA-1( first 28 bytes of the Mach-O header || all load commands )   (40 hex)

The 64-bit header's `reserved` word (bytes 28 to 32), the code, the data and the file name do not enter the hash. It matches Apple on all 5 base files, and on the tool names `tool`, `tool.bin`, `libswiftCore.dylib`, `x`, `other` (same suffix for the same bytes, whatever the name). It looks like a stand-in for the missing UUID (a hash of the header and load commands, as ld64 builds a UUID).

## Evidence for the input

About 190 copies of one file, each with one byte flipped (log lines `NOUUID a:flipN`): the identifier changes for every offset in 0..759 (header and load commands, 32 + 728 bytes), except offsets 28 to 31 (the `reserved` word), where it stays. Flips at 760 and above (padding, code, data, `__LINKEDIT`, last byte) leave it unchanged. (A flip that breaks the header or a load command gives an empty identifier: Apple refuses to sign.) The two executables with different code but the same load commands differ only in `__DATA` bytes, yet their suffixes differ: their load commands differ too (segment sizes), which is why the header and load commands alone are enough. `python3` check on the 5 base files plus `a:flip24`: `sha1(d[:28] + d[32:32+sizeofcmds])` equals Apple's suffix in all 6.

## Not measured

- 32-bit Mach-O (28-byte header, no `reserved`): the stand-in hashes the whole 28-byte header and the load commands. Apple's value for 32-bit is untested.
- A universal file without `LC_UUID`: the stand-in hashes the arm64 slice, else the first.
- An already signed file without `LC_UUID`: Apple re-signing it was not measured. The stand-in hashes the header as it is, which already holds `LC_CODE_SIGNATURE`.

## Reproduce

```
python3 -I scripts/signing/nouuid_probe.py build --llvm <llvm bin> --out docs/research/artifacts/inix-411
gh workflow run codesign-verify-inix-411.yml -R DynacomSolutions/iNIX --ref <branch> -f ref=<branch>
INIX_RCODESIGN=<rcodesign> python3 -I scripts/swiftbuild/standins/selftest166.py   # oracle: Apple's identifiers of the five base files
```
