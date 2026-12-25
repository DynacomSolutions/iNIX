# INIX-229: Mach-O fixtures built with LLVM tools through the CopySwiftLibs scan

Task: 3.INIX-229. Date 2026-10-19. x86-64 Linux, nothing ran on a device. Inputs: the Swift Build of 3.INIX-191 (patches 0001 to 0007, with the portable Mach-O reader of patch 0006), LLVM 23.1.3 (`clang`, `ld64.lld`, `llvm-lipo`, `llvm-objcopy`), the synthetic DEVELOPER_DIR stand-ins, rcodesign 0.29.0.

## 1. Verdict

**Pass, with three fixture steps that no LLVM tool does** (section 4). Eleven fixtures, each embedded alone in the `Frameworks` folder of an iOS app (`examples/swiftbuild-macho`, no concurrency of its own) and built with `swbuild build`. For ten of them `CopySwiftLibs` (`builtin-swiftStdLibTool`) succeeds and copies exactly the Swift libraries the fixture links; the eleventh must fail and does.

Each fixture is a dylib with a Swift ABI 7 `__objc_imageinfo` section that links `/usr/lib/swift/libswift_Concurrency.dylib` (the first slice) and, in the fat files, `libswiftCompatibilitySpan.dylib` (the second slice). A library is only copied if the scan reads the slice that links it, so each cell tells slices apart.

| Cell | How it is built | Libraries copied |
|---|---|---|
| `thin` | clang and ld64.lld, arm64 | Concurrency |
| `thin6432` | ld64.lld `-arch arm64_32` (32-bit Mach-O, `MH_MAGIC`) | Concurrency |
| `thin32`, `thini386` | cctools-port `as` + `ld`, `-arch armv7` and `-arch i386` (3.INIX-356) | Concurrency |
| `fat` | `llvm-lipo -create` arm64 + x86_64 | Concurrency, Span |
| `fat64` | `llvm-lipo -create -fat64` | Concurrency, Span |
| `hidden`, `hidden64` | the same, arm64 entry moved behind `nfat_arch` (fat, fat64) | Concurrency (hidden slice), Span |
| `be`, `be64` | cctools-port `as` + `ld`, `-arch ppc` and `-arch ppc64` (big endian, 3.INIX-356) | Concurrency |
| `fatbe` | `llvm-lipo -create` of an arm64 and a ppc slice | Concurrency, Span |
| `fat32` | `llvm-lipo -create` of armv7 and i386 slices (3.INIX-356) | Concurrency, Span |
| `noswift` | `llvm-objcopy --remove-section __DATA_CONST,__objc_imageinfo` | none (not a Swift binary, skipped) |
| `objcopyadd` | `llvm-objcopy --add-section __DATA,__objc_imageinfo=...` on `noswift` | Concurrency |
| `abimismatch` | fat with Swift ABI 7 and 6 slices | build fails: "Expected a single Swift ABI version" |

`e2e_macho_assert.py` checks per cell: one successful (or, for `abimismatch`, failed) `CopySwiftLibs` task that scans `Frameworks`; `Frameworks` holds the fixture and exactly the expected libraries, none larger than the toolchain copy.

## 2. Reproduce

```
python3 -I scripts/swiftbuild/standins/macho_fixtures.py --self-test      # offline cell swiftbuild-macho_fixtures-selftest
python3 -I scripts/swiftbuild/standins/app_pif.py --self-test
# patched swbuild as in docs/research/inix-150-stdlib-tool.md section 4, then
LLVM=<llvm bin> SWBUILD=<swbuild> BUNDLE=<S>/sdks/darwin.artifactbundle INIX_RCODESIGN=<rcodesign> INIX_VIRAPTOR_ACTOOL=<viraptor> INIX_BITCODE_STRIP=<llvm-bitcode-strip> D=<iNIX .data> scripts/swiftbuild/standins/e2e_macho.sh
```

`ONLY="fat hidden"` runs a subset. The driver runs each build in a `systemd-run --user --scope` with `IOWeight=10`. The full run took about eight minutes.

## 3. Findings

1. **The reader handles every shape.** Thin 32-bit (`arm64_32`), fat, fat64, a hidden arm64 entry, big-endian and mixed-endian fat files are all read through the real `swbuild` scan, matching the unit suite of 3.INIX-191.
2. **Signing on copy hides the hidden slice.** The first run signed the fixture on copy (`codeSignOnCopy`). rcodesign rewrote `hidden.dylib` as a thin x86_64 file (the arm64 slice was dropped) and failed on fat64 and on a hidden fat64 with "specified path is not of a recognized type". The cells therefore copy without signing; the app seal still covers the files. Row 3.INIX-355.

## 4. Limits

- **`llvm-lipo` 23.1.3 has no `-hideARM64`.** The hidden entry is written by `hide_arm64()` in `macho_fixtures.py` (moves the arm64 entry behind the counted ones, as lipo does). Row 3.INIX-354.
- **No big-endian or 32-bit ARM/x86 linker.** `ld64.lld` supports no `armv7`, `i386` or PowerPC target, so the 32-bit cell is `arm64_32` and the big-endian files are byte-swapped copies of a linked little-endian file (`swap_thin()`, checked by `llvm-objdump` and `llvm-lipo`, not by a Darwin loader). Row 3.INIX-356.
- Only the fixture's Swift library references and ABI version are real; the code and symbols are an empty function. Nothing loaded on a device.
- No CI cell runs `e2e_macho.sh`: it needs the patched Swift Build tree (as for 3.INIX-191, 3.INIX-190). Only the `macho_fixtures.py` self-test runs offline.

## 5. Update (3.INIX-354): hidden arm64 entry from llvm-lipo

No LLVM release or `main` (checked 2026-10-21) has `-hideARM64` in `llvm-lipo`; upstream issue llvm/llvm-project#41688 (reader and writer lack the hidden arm64 case) is still open. `scripts/swiftbuild/standins/llvm-lipo-hidearm64.patch` (against `llvmorg-23.1.3`, paths from the llvm-project root) adds `-hideARM64` to `llvm-lipo -create`: `writeUniversalBinary` takes a `HideARM64` flag, and the arm64 slice, which the writer already sorts last, stays in the table but is left out of `nfat_arch`. It refuses without an arm64 slice and one other.

Built `llvm-lipo` from the patched tree (X86 target, Release with assertions, `ninja llvm-lipo`) and ran `macho_fixtures.py build --lipo <patched llvm-lipo>`: the `hidden` and `hidden64` files from `llvm-lipo -create [-fat64] -hideARM64` equal the output of `hide_arm64()` byte for byte (the build asserts it), and `llvm-lipo -info` on them lists only `x86_64`. `hide_arm64()` stays the default because the stock tools lack the flag. Not done: an upstream lit test and review, as no patch was sent upstream.

## 6. Update (3.INIX-356): real armv7, i386 and big-endian fixtures

`ld64.lld` links none of armv7, i386 or PowerPC, so the 32-bit and big-endian cells are now linked by Apple's `ld` as ported in tpoechtrager/cctools-port, branch `877.8-ld64-253.9-ppc` (the PPC fork of ld64-253.9), and `swap_thin()` and the synthetic `thin_fixture()` are gone. Build on Linux x86-64 (gcc; `libobjc2` and `otool` are left out of `SUBDIRS` because the libobjc2 needs `cc1obj`):

```
./autogen.sh && mkdir b && cd b && ../cctools/configure --prefix=PREFIX --target=powerpc-apple-darwin11
sed -i 's/ libobjc2//' Makefile && sed -i '363s/ otool//' Makefile && make -j8 && make install
python3 -I scripts/swiftbuild/standins/macho_fixtures.py build --llvm <llvm bin> --cctools PREFIX --out <out>
```

Cells added or changed: `thin32` is now armv7 (the old `arm64_32` file is `thin6432`), `thini386`, `be` (ppc), `be64` (ppc64), `fatbe` (arm64 + ppc, linked slices), `fat32` (armv7 + i386). `build()` checks each file's magic and cputype with `check_arch()`; `llvm-lipo -info` reads `fatbe` as `ppc arm64` and `fat32` as `i386 armv7`; `file` reads the thin files as `Mach-O armv7|i386|ppc|ppc64 dynamically linked shared library`. The `--self-test` is offline and covers `check_arch()`.

`e2e_macho.sh` (patched Swift Build of 3.INIX-227, `swb/.build/release/swbuild`, sha256 01d99b5b..., `LLVM` and `CCTOOLS` set) on 2026-10-22: `thin`, `thin6432`, `fat64`, `hidden`, `thini386`, `thin32`, `be`, `be64`, `fatbe`, `fat32` print "assertions ok" (CopySwiftLibs copies exactly the expected libraries); `abimismatch` fails the build as required. `INIX_BITCODE_STRIP` must point to `llvm-bitcode-strip` or the first run fails on the toolchain's bitcode libraries.

Apple's tools on `mac-vm-apple` (macOS 26.0, Xcode 26.0; `codesign-verify-inix-356.yml`, run 39708753536, script `scripts/signing/vm_macho_real.sh`, fixtures in `scripts/signing/fixtures-inix-356/`): `lipo -info` and `otool -hv -L` read every file (armv7, i386, ppc, ppc64, `fat32` as `i386 armv7`, `fatbe` as `ppc arm64`), so Xcode 26 still reads ppc headers. `codesign --force --sign -` then `codesign --verify --strict` succeeds ("valid on disk", "satisfies its Designated Requirement") on `thin32`, `thini386`, `fat32` and `fatbe` (the ppc slice included); `lipo -info` after signing is unchanged. ppc files were not signed. Nothing was loaded or run.
