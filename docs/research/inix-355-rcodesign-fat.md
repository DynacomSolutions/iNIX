# INIX-355: rcodesign and fat64 or hidden-arm64 Mach-O files

Task: 3.INIX-355. Date 2026-10-22. rcodesign 0.29.0 (apple-codesign, the latest release; source tag `apple-codesign/0.29.0`), x86-64 Linux, Apple tools on `mac-vm-apple` (macOS 26.0, Xcode 26.0).

## 1. Verdict

rcodesign 0.29.0 cannot sign two shapes of fat Mach-O, and for one of them it loses data without an error. The `codesign` stand-in (`scripts/swiftbuild/standins/codesign.py`) now refuses both with exit 1 and a message naming 3.INIX-355. No upstream patch was written (section 4). Apple's `codesign` signs fat64 and keeps every slice, and refuses the hidden-arm64 file (section 3): fat64 is a limit of rcodesign, the hidden entry is a shape no tool here signs.

| Shape | rcodesign 0.29.0 alone | Stand-in now |
|---|---|---|
| thin, `arm64_32`, big-endian, fat, mixed-endian fat | signs | signs |
| fat64 (`lipo -fat64`) | exit 1, `specified path is not of a recognized type` | exit 1, refused before rcodesign runs |
| fat with a hidden arm64 entry (`lipo -hideARM64`) | exit 0, **file rewritten as a thin x86_64 Mach-O, arm64 slice gone** | exit 1, refused |
| fat64 with a hidden entry | exit 1, same message as fat64 | exit 1, refused |

## 2. Reproduction (rcodesign alone)

```
python3 -I scripts/swiftbuild/standins/macho_fixtures.py build --llvm <llvm bin> --cctools <cctools-port prefix> --out <out>   # the fixtures of 3.INIX-229
rcodesign sign <out>/hidden.dylib        # in place, no other option
```

Result per fixture in `docs/research/artifacts/inix-355-rcodesign-repro.json` (rcodesign exit status, last log line, `llvm-lipo -info` before and after). `hidden.dylib` goes from a fat file to `Non-fat file: hidden.dylib is architecture: x86_64` with exit 0. (`llvm-lipo -info` does not list the hidden entry before signing either; the loss shows as the fat magic disappearing.)

Root causes, read in the 0.29.0 source:

1. fat64: `MachOType::from_path` (`apple-codesign/src/reader.rs`) accepts the fat magic `0xcafebabe` only. goblin (0.9.2 in the 0.29.0 `Cargo.lock`; its source was not read, the 0.10.5 source has no fat64 magic and the behaviour above fits) has no `FAT_MAGIC_64`, so a `0xcafebabf` file is classed `PathType::Other`, which `UnifiedSigner::sign_path` reports as `UnrecognizedPathType`.
2. hidden arm64: `MachFile::parse` goes through goblin's `Mach::parse`, which reads the `nfat_arch` counted entries only. The hidden arm64 entry sits behind them, so it is never parsed. `MachOSigner::write_signed_binary` then has one binary left and writes it as a thin file; with two or more left, `create_universal_macho` writes a fat file without it. No warning is logged.

## 3. Apple oracle (mac-vm-apple)

`scripts/signing/vm_codesign_fat.sh`, run through `codesign-verify-inix-355.yml` (final run 39684312883, green; log markers `INIX-355-RESULTS`). It builds arm64 and x86_64 executables with Apple clang and makes `fat` and `fat64` with Apple `lipo`. For the hidden shapes it uses `hide_arm64()` (3.INIX-229) on those two, and, as Apple's own hidden file, `lipo -create -hideARM64` of a static armv7 and a static arm64 executable. Each file goes through `codesign --force --sign -`, `codesign --verify --strict`, `lipo -archs`, and the stand-in with an rcodesign that does nothing.

| File | Apple `codesign --force --sign -` | `lipo -archs` after | Stand-in |
|---|---|---|---|
| fat | rc 0, verify valid | `x86_64 arm64` | passes it on |
| fat64 | rc 0, verify valid | `x86_64 arm64` | exit 1 (fat64) |
| hidden (`hide_arm64()`, nfat_arch 1 +1 hidden) | **rc 1, `object file format unrecognized, invalid, or unsuitable`** | unchanged | exit 1 (hidden arm64) |
| hidden by Apple `lipo -hideARM64` (armv7 + arm64, nfat_arch 1 +1 hidden) | **rc 1, same message** | unchanged | exit 1 (hidden arm64) |
| hidden64 (`hide_arm64()` on fat64) | rc 0, verify valid | `x86_64` (Apple `lipo` already lists only x86_64 before signing) | exit 1 (fat64) |

Findings:

1. Apple's `codesign` signs fat64 and keeps both slices, so the fat64 refusal is a limit of rcodesign only.
2. Apple's `codesign` does not sign a fat file with a hidden arm64 entry either: it fails and leaves the file alone. The stand-in therefore fails where Apple's tool fails, instead of rcodesign's silent thin file. The armv7 pair is a static `-nostdlib` executable, so a part of that failure may come from the odd test binary; the clang-built `hidden` fails the same way.
3. Apple `lipo` 26.0 accepts `-hideARM64` for x86_64 + arm64 but hides nothing (`nfat_arch 2`); it hides the arm64 entry only next to a 32-bit ARM slice. Apple `lipo -detailed_info` prints `nfat_arch 0 (+2 hidden)` for any fat64 file, so that line is not a sign of a hidden entry.
4. `hide_arm64()` on a fat64 file gives a file in which Apple `lipo` sees only x86_64, so the `hidden64` row does not show a layout Apple itself writes. It stays a fat64 file, which the stand-in refuses anyway.
5. The stand-in's detection reads Apple's own hidden file (row 4) correctly.

## 4. Decision: refuse, do not patch

- Refusing is needed whatever upstream does: the released rcodesign loses a slice silently, and Swift Build's `CopySwiftLibs` signs every embedded library with `codesign --force --sign - PATH`, which goes through the stand-in.
- An upstream fix means a new fat reader and writer in apple-codesign (fat64 header, hidden entry kept and written back in the same place), larger than the llvm-lipo patch of 3.INIX-354, and a Rust build of rcodesign to prove it. Not done. Nothing was filed upstream: a public issue on a third-party project is the owner's call. Suggested issue text:

  > `rcodesign sign` on a fat file whose arm64 entry is hidden (`lipo -hideARM64`, entry placed after `nfat_arch`) writes a thin file without the arm64 slice and exits 0. On a fat64 file (`lipo -fat64`, magic `0xcafebabf`) it fails with "specified path is not of a recognized type". Cause: `MachOType::from_path` tests `FAT_MAGIC` only, and `MachFile::parse` uses goblin's `Mach::parse`, which reads `nfat_arch` entries. Apple's `codesign` signs the fat64 file and keeps every slice, and rejects the hidden-arm64 file.

- Limit of the stand-in check (`fat_problem()` in `codesign.py`): it reads the first 4096 bytes of the main binary, so a bundle's nested fat code under `--deep` is not checked (no caller does that) and a fat header of more than about 200 entries is not looked at.
- `e2e_macho.sh` of 3.INIX-229 copies the fixtures without signing; that stays the right choice. `swbuild` with `codeSignOnCopy` on a fat64 or hidden-arm64 library now fails loudly instead of dropping a slice.

## 5. Tests

- `scripts/swiftbuild/standins/selftest.py` (`swiftbuild-standins-selftest`): `test_codesign_refuses_fat64_and_hidden_arm64` builds fat64, hidden-arm64 (with `hide_arm64()`), plain fat, fat without padding before the first slice, and thin files; the first two must exit 1 and never start rcodesign, the others must reach it.
- The real fixtures through the stand-in with rcodesign 0.29.0: fat64, hidden, hidden64 exit 1; thin, thin32, fat, be, fatbe, noswift exit 0.
