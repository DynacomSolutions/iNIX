# INIX-398: code directory layout of the codesign stand-in against Apple's codesign

Row 3.INIX-398. Date 2026-10-22. Apple: `codesign` on `mac-vm-apple` (macOS 26.0, Xcode 26.0), `codesign-verify-inix-398.yml`, run 39727152956 (log `inix-398-slots.log`). An earlier run with the unchanged stand-in (39726341049) found the differences below. Tools: `scripts/signing/slot_fixture.py` (fixtures, signing, comparison, self-test), `scripts/swiftbuild/standins/cdflags.py` (`repage()`, `default_identifier()`), `selftest166.py`.

The device part of the row is dropped by the owner's rule (no device runs): Apple's `codesign --verify` on the stand-in output is the check, and the tamper check below shows that it still fails when it should.

## 1. Method

`slot_fixture.py build` links 9 Mach-O fixtures with LLVM 23.1.3 (`ld64.lld`): iOS arm64 (large and small), macOS arm64, x86_64 and arm64e, watchOS arm64_32, an iOS arm64 executable without `LC_UUID`, an iOS dylib, and a universal x86_64 + arm64 file. 25 cases sign them under different file names and options (`-i`, entitlements with and without DER, `-o runtime`, launch and library constraints, all together). Four more cases are the main binaries of the iOS-layout app of 3.INIX-228 (nested code first, then the app). The macOS script signs every case with Apple's `codesign`, the stand-in signed the same bytes on Linux (`docs/research/artifacts/inix-398/standin.zip`), and one reader, `slot_fixture.summary()`, reads both: identifier, flags, page size, code slots, code limit, special slots, blob types. `codesign --verify --strict` and `--deep --strict` ran on every stand-in file.

## 2. Findings

| Item | Apple | rcodesign 0.29.0 (before) | Stand-in now |
|---|---|---|---|
| Special slots (`nspecial`) | 2 for a plain file (slot 2 requirements; the blob 0x10000 for the CMS wrapper is not a hashed slot), 7 with entitlements (slots 5 and 7), 8 with a launch constraint (slot 8), 11 with a library constraint (slot 11); the count is the highest slot that is present | the same counts | the same counts, all 29 cases |
| Code slots (`ncode`) | `ceil(codeLimit / page)` | 4 times as many for arm64 | equal to Apple's in all cases |
| Page size | **16 KiB** for arm64, arm64e and arm64_32, 4 KiB for x86_64 (also in the x86_64 slice of a universal file) | always 4 KiB | as Apple's |
| Identifier of a bare file | `<stem>-<hex("UUID" + LC_UUID)>`; the stem is the file name without its last extension; when the stem still contains a `.` the identifier is the stem alone (`a.b.c` gives `a.b`, `com.example.tool` gives `com.example`) | the file name | as Apple's |
| Explicit `-i` | as given | as given | as given |
| File without `LC_UUID` | `<stem>-<40 hex>` | file name | file stem, see section 4 |

The row's reading of `hashes=9+3` against `3+3` was a mix-up: in Apple's `codesign -d` line the first number is the code slots (`9` for a 39 KB file in 4 KiB pages, `3` in 16 KiB pages) and the second the special slots. The special slots were already equal (`+3` on both sides in 3.INIX-228); the page size was the real difference and it is the one that mattered for the `9` against `3`.

The suffix of a default identifier is not random: signing the same bytes twice gives the same identifier, and the suffix of every fixture with `LC_UUID` is exactly `555549444c4c44` ("UUID" in hex) followed by the 16 bytes of `LC_UUID` (3.INIX-228 saw this too: `libswiftCore-555549444c4c441355553144a1498b53...` for `LC_UUID` `4c4c4413-5555-3144-a149-8b53f1caf94a`; the string `UUID` is the part that looks like a prefix of the UUID).

## 3. What the stand-in does now

`codesign.py` calls `cdflags.repage()` after rcodesign (and after the constraint and flag patches): for each arm64 or arm64_32 slice it rehashes the code in 16 KiB pages and rewrites every CodeDirectory (primary and alternative), shrinking the SuperBlob inside the signature space rcodesign reserved (the load command, the file size and the rest of the zero fill are untouched; the entitlements, DER, requirement, CMS wrapper and constraint blobs are copied as they are, and the special-slot hashes do not change). A bare Mach-O without `-i` gets `cdflags.default_identifier()` as `--binary-identifier` (a fat64 file gets one identifier for all slices). `--deep` repages the main executable only; nested code that rcodesign sealed with `--deep` keeps 4 KiB pages (no caller does this: Swift Build signs nested code in turn).

Result against Apple (log section `compare`): 29 cases, 0 differences in identifier, page size, code slots, special slots, code limit and flags, except the two `exe-ios-nouuid` identifiers (section 4); 0 verification failures (`codesign --verify --deep --strict` on the stand-in app: valid, satisfies its Designated Requirement; the app with `libswiftCore.dylib` changed after signing: `a sealed resource is missing or invalid`).

`selftest166.py` (real phase, `INIX_RCODESIGN`): identifiers of five file names, no `LC_UUID`, re-sign, `-i`, `--preserve-metadata=identifier`; arm64 pages hashed again by SHA-256 and compared, the CodeDirectory length, x86_64 and arm64_32, entitlements, DER, flags and constraints surviving the repaging, a universal file with one slice of each page size; the always-on phase has the `developer-mode` and array cases of 3.INIX-404.

## 4. Not done

- **A Mach-O without `LC_UUID`** (`ld64.lld -no_uuid`; no real toolchain output omits it): Apple writes `<stem>-<40 hex>`; the hex is not the SHA-1 or SHA-256 prefix of the file, of the code limit, of any segment or of the page hashes (tried). The stand-in keeps the file stem. Solved in 3.INIX-411 (docs/research/inix-411-nouuid.md): SHA-1 of the header (28 bytes) and load commands.
- Universal files: Apple names the identifier of a fat file from its arm64 slice (measured with an x86_64 + arm64 file whose arm64 slice came second). A file with the arm64 slice first was not measured; `default_identifier()` also takes arm64 first.
- No device: simulators do not enforce signatures, so installd and amfid acceptance of a stand-in-signed app is untested (Apple's verifier, which the owner named as the bar, accepts it).

## 5. Reproduce

```
python3 -I scripts/signing/slot_fixture.py --self-test
INIX_RCODESIGN=<rcodesign> python3 -I scripts/signing/slot_fixture.py sign --out docs/research/artifacts/inix-398      # needs fixtures.zip there
gh workflow run codesign-verify-inix-398.yml -R DynacomSolutions/iNIX --ref <branch> -f ref=<branch>
python3 -I scripts/signing/slot_fixture.py compare docs/research/inix-398-slots.log
INIX_RCODESIGN=<rcodesign> python3 -I scripts/swiftbuild/standins/selftest166.py
```
