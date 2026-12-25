# INIX-112: reproducibility of signed and packaged outputs

Task: 2.INIX-112. Date 2026-10-18. Host: x86-64 Linux, no Apple host, no network (every build ran in a network namespace with only loopback, `scripts/offline-rebuild/preflight.py`). Evidence: `docs/research/evidence/inix-112-evidence.json` (`evidence-v1`), pass results `docs/research/artifacts/inix-112-repro.json`, harness `scripts/repro-signed/`.

## 1. Verdict

**Partial, with a clear positive result.** A signed iOS `.app`, `.xcarchive` (with dSYM), `.ipa`, and a signed macOS `.app`, `.zip` and `.dmg` are **byte-identical** across two builds from different directories, different times and different source mtimes (16 of 16 files), provided four things are fixed: `--signing-time`, `SOURCE_DATE_EPOCH`, file-prefix maps with relative `N_OSO` paths, and the zip and dmg staging times. Without the signing-time pin every remaining difference is accounted for (section 4). Not shown: Apple's own `codesign` and timestamp server, `.pkg` signing, notarisation, Swift sources, running anything (section 6).

## 2. What was built

`scripts/repro-signed/build.py` does one build in a fresh directory:

1. Compile one Objective-C fixture (`scripts/macos-cross/src/hello_foundation.m`, `-g`) with LLVM 23.1.3 `clang` and link with `ld64.lld`: iOS arm64, macOS arm64 and x86-64 (fat through `llvm-lipo`). `dsymutil` makes the DWARF companion.
2. Assemble the iOS `.app` inside an `.xcarchive` (INIX-124 assembler), embed a development `embedded.mobileprovision`, sign the app with `rcodesign sign` and the entitlements from the profile, export the `.ipa`.
3. Assemble the macOS `.app`, sign with `--code-signature-flags runtime`, make the `.zip`, make the `.dmg` (hybrid ISO9660/HFS+ from `xorriso` in a UDIF), sign the `.dmg`.

The identity is a throwaway development certificate from `scripts/signing/fake_apple.py` (`ident.py`), made once and shared by both builds: key material is an input, not something that should reproduce. Nothing is notarised and nothing contacts Apple.

`run.sh` builds each pass twice (`runs/<pass>-a`, `other/deeper/<pass>-b`: different parent directory depth, 3 s apart, source mtime moved by 9000 s) and `compare.py` byte-compares and attributes. Passes:

| Pass | Signing time | Time-stamp server | Zip and dmg normalised | Prefix map | Result |
|---|---|---|---|---|---|
| `default` | now | none | yes | yes | 11 identical, 5 differ |
| `fixed` | `2023-11-14T22:13:20Z` | none | yes | yes | **16 identical, 0 differ** |
| `tsa` | fixed | local RFC 3161 server (loopback) | yes | yes | 11 identical, 5 differ |
| `naive` | fixed | none | no | yes | 14 identical, 2 differ |
| `nomap` (control) | fixed | none | yes | no | 10 identical, 6 differ |

`compare.py --verdict` makes `run.sh` exit 0 only if `fixed` is identical, every difference in `default` and `tsa` is classified, and the two controls still show differences (so the comparison cannot go blind).

## 3. What needed fixing

- **`.dmg` staging times (fixed in this row).** `make_macos_dmg` copied the app and created the staging directory with real times, and xorriso records them. It now pins the whole staging tree to `SOURCE_DATE_EPOCH` when that is set (`scripts/bundle/assemble.py`). Control: the `naive` pass (set `SOURCE_DATE_EPOCH` aside) differs in 59 ranges of directory records and volume metadata.
- **`.zip` entry times.** Info-ZIP `zip -ry` stores the real mtime and an extended-timestamp extra field per entry (`naive` pass: 9 entries differ in `date_time` and `extra`). `build.py` writes the zip itself: sorted entries, 1980-01-01 times, fixed modes, symlinks kept.
- **`.ipa`.** Already deterministic in the INIX-022 assembler (sorted walk, 1980 times, fixed attributes); no change.
- **`Info.plist` ordering, `PkgInfo`, `CodeResources`, `.xcarchive` `Info.plist`, dSYM `Info.plist` and DWARF.** Identical with no change (plistlib sorts keys; the archive creation date is a parameter; `CodeResources` came out identical).
- **Debug info and build directory.** Without `-ffile-prefix-map` the run directory leaks into DWARF and the dSYM (`nomap`: executable bytes before the signature differ, the dSYM DWARF differs). The `N_OSO` paths are made relative with `-Wl,-oso_prefix` and object mtimes are fixed (inputs of the `LC_UUID` hash, found in 2.INIX-012).

## 4. Every remaining difference

Without the signing-time pin (`default`), the files that differ are the three signed executables and the three containers that hold them. `compare.py` reports for each Mach-O slice that all bytes before the signature, the CodeDirectory, the requirements, the entitlements and the DER entitlements are identical, and that the CMS blob differs in exactly:

1. **The `signingTime` signed attribute.** `rcodesign` uses the current time unless `--signing-time` is given (seen: 21:44:53 against 21:44:59 UTC). Legitimate: the signature records when it was made.
2. **The RSA signature value** (18 decoded lines, 256 bytes). It is a signature over the signed attributes, which contain the signing time. PKCS#1 v1.5 is deterministic, so it follows from item 1 only.

The containers differ only through those bytes: the `.ipa` and `.zip` entries for the executable differ in CRC and compressed size and nowhere else (same names, times, attributes); in the `.dmg` the differing ranges all lie inside the extent of the executable, plus the `.dmg`'s own signature. That signature differs because its CodeDirectory hashes the data fork, so the CMS message digest and `cdhashes` attributes change with it.

With a time-stamp server (`tsa`, the signing time pinned), the signed attributes and signature are identical and the **only** difference is `unsignedAttrs`: the RFC 3161 token (TSTInfo serial, `genTime`, the TSA's own signed attributes and signature). A token is made for the moment of the request by someone else's key, so it cannot reproduce; the answer is to leave it out of the compared bytes (`--timestamp-url none`, as here) or to compare everything except `unsignedAttrs`. The local server is `tsa.py` (`openssl ts`, throwaway key, loopback only); Apple's server was not contacted.

Apple's `codesign` has no `--signing-time` option, so on a Mac the item 1 difference is unavoidable; this proof shows `rcodesign` can pin it.

## 5. Reproduce

```
python3 -I scripts/repro-signed/ident.py <S>/ident
bash scripts/repro-signed/run.sh <S> <downloads>        # exit 0 = verdict ok
python3 -I scripts/repro-signed/compare.py --self-test; python3 -I scripts/repro-signed/tsa.py --self-test
python3 -I scripts/repro-signed/make_evidence.py <S> <downloads> docs/research/evidence/inix-112-evidence.json
```

Manifest cells: `repro-signed-compare-selftest` (offline), `repro-signed-tsa-selftest` (needs `openssl`), `repro-signed-run` (toolchain). Inputs: LLVM 23.1.3, the Xcode 27.0 SDKs, rcodesign 0.29.0, `xorriso`.

## 6. Not shown

- **Swift sources.** The fixture is Objective-C. 2.INIX-012 found Swift debug info and module-cache hashes need a canonical build path; a signed Swift app is open in INIX-217.
- **Apple tools.** Apple's `codesign`, `productsign`, the real timestamp server, `.pkg` signing, notarisation and stapling were not run; the signing-time argument above is an observation about `rcodesign` and the CMS format. INIX-218.
- Nothing was installed or run on a device or a Mac (`runtime` and `distribution` are `unverified`), and `archive.dmg_read` from INIX-124 rejects a signed `.dmg` (`koly offsets inconsistent`), so the comparison strips the signature first.
- `rcodesign` verification of the CMS chain against a real Apple root was not attempted; the chain is the throwaway one.
