# INIX-655: a Mach-O strip for PbxCp on Linux

Task: 3.INIX-655, follow-up of 3.INIX-639 (gap 2 of `docs/research/inix-639-generated-infoplist.md`). Date 2026-11-03. Swift Build
source: 495f7280.

## Result

The fixture App (`examples/xcodeproj-fixtures`) now builds on Linux with `PBXCP_STRIP_UNSIGNED_BINARIES` at its default
(`$(COPY_PHASE_STRIP)`, YES). The developer directory ships `usr/bin/strip` (`scripts/swiftbuild/standins/strip.py`, installed by
`make_developer_dir.py --standins`). Swift Build resolves `strip` on the executable search path, so its copy of the embedded
Core.framework now runs `DEV/usr/bin/strip -D -S -no_atom_info SRC -o DST` instead of GNU `/usr/bin/strip`. GNU strip failed on the
flag `-no_atom_info` ("invalid option -- 'n'").

- **Byte-equal to Xcode's strip.** There are 32 input/output pairs of Xcode's own strip (cctools, Xcode 26.0 17A324 and Xcode 27.0
  27A266a), taken from Xcode's builds of the fixture. They cover the Core.framework that PbxCp copied, Debug and Release, simulator
  and device, and the App executable under `-D -S -no_atom_info`, `-S` and `-D -S`. For all 32, the stand-in on Xcode's input gives
  Xcode's output byte for byte, including the rebuilt linker signature of the simulator binaries.
- **The Linux build uses it.** The fixture was built with `build_project.py` on the Xcode 26.0 and 27.0 lanes, in 8 cells, without
  the 639 workaround setting. In every cell the copy task passes `-strip-unsigned-binaries -strip-deterministic -strip-tool
  DEV/usr/bin/strip`. The copied Core is the stand-in's output on the Linux-linked input. Only the 7 debugging (N_STAB) symbols are
  removed (Xcode's strip also removes 7). The kept symbols equal Xcode's output except `dyld_stub_binder`, which ld64.lld puts in the
  input and ld64 does not. The signature kind matches Xcode's: linker-signed on the simulator and unsigned on device.
- **The Info.plist and paths are unchanged.** `plist639.py linux` on the default-setting builds gives `linux-xcode26.json` and
  `linux-xcode27.json` byte-identical to the committed 639 evidence. `plist639.py check` reports 0 differences on both Xcodes.

The Linux and Xcode stripped binaries are not byte-compared with each other. Their inputs differ, because ld64.lld is not ld64, so
equality is shown on Xcode's own inputs instead.

Mac oracle run: **41517393809**, workflow `xcodebuild-oracle`, suite `strip655`, ref `inix-655`
(`scripts/xcodeproj-ingest/oracle655.sh`). It has one Xcode 26 job and one Xcode 27 job, and all 8 builds exited 0. On device,
Xcode's strip run by hand on the copy's input equals the copy byte for byte. On the simulator they differ only in the signature
identifier, which is the output file name (`hand`, not `Core`).

## What cctools `strip -S` does, as measured

On a thin, linked Mach-O (MH_DYLIB or MH_EXECUTE from ld64), `strip -S` makes these changes:

1. Symbol table: the N_STAB entries go, and every other entry stays in order. LC_DYSYMTAB's local, external and undefined groups and
   the indirect symbol table are renumbered.
2. String table: it is rebuilt from scratch. It starts with 4 zero bytes, then holds the names of the external symbols (defined, then
   undefined, in table order), then those of the local ones. Each symbol gets its own copy of its name, and the table is zero padded
   to 8 bytes. `n_strx` 0 stays 0. ld64's order is different (a space first, locals last), so the stand-in cannot keep the old string
   table.
3. Layout: the symbol table, the indirect symbols and the string table are written back at the old symbol table offset. Chained fixups,
   the exports trie, function starts and data in code come before them and are left as they are.
4. Signature: a linker-signed ad hoc signature (CS_LINKER_SIGNED, the one ld64 writes) is rebuilt at the next 16-byte boundary. It keeps
   CodeDirectory 0x20400, the flags, SHA-256 and 4 KiB pages. The identifier is the output file's name and the code limit is new. The
   executable segment is __TEXT: base 0 and limit = __TEXT file size (the linker wrote 44 in these inputs). The page
   hashes cover the final load commands. LC_CODE_SIGNATURE reserves the SuperBlob size rounded up to 8.
5. LINKEDIT's file size follows the new end. Its VM size is kept while the data still fits.

`-D` has no effect on a thin file. `-no_atom_info` drops LC_ATOM_INFO, which ld64.lld never writes, so the stand-in refuses a file that
has one instead of guessing.

## Gaps, refused with the reason

- A file with a real signature (not linker-signed) is copied unchanged, with the warning PbxCp itself prints. On the Mac PbxCp does not
  strip a signed binary. Off Darwin `pbxcp_path_is_code_signed` always returns false, so the stand-in makes the same decision. This
  case was not measured on the Mac.
- Fat files, archives, flags other than `[-D] -S [-no_atom_info]`, LC_ATOM_INFO, and LINKEDIT layouts other than "symbols, indirect
  symbols, strings, signature" are refused with the reason, and nothing is written. Only thin arm64 inputs were measured. A universal
  embedded framework would need a fat-file pass, which is a later row if a corpus project needs it.
- Swift Build's `Strip` spec (`STRIP_INSTALLED_PRODUCT`, install builds) also finds this `strip`. Its flags (`-x`, `-u -r`, ...) are
  refused. They already failed with GNU strip, and `to_pif.py` sets `STRIP_INSTALLED_PRODUCT = NO`.

## Side fix

PbxCp runs `bitcode_strip DST -r -o DST` on device copies after it strips. The `bitcode_strip` stand-in (3.INIX-150) copied with
`shutil.copyfile`, which raises SameFileError when SRC is DST. With no `__LLVM` segment it now leaves the file alone. `selftest.py` covers
this case.

## Evidence and checks

- `docs/research/evidence/inix-655/oracle-xcode{26,27}.json` (`strip655.py record` from the job logs): per cell, the copy task, the
  input of each pair (gzip+base64), and the output's sha256 and size.
- `docs/research/evidence/inix-655/linux-xcode{26,27}.json` (`strip655.py linux`): per Linux cell, the `-strip-tool`, the strip setting
  overrides (none), the Core input (gzip+base64) and the output's sha256, and the symbols and signature of both.
- `strip655.py --self-test` (manifest `xcodeproj-strip655-selftest`) runs the stand-in on all 32 pairs and checks the 8 Linux cells. Five
  mutants must be rejected: a changed Xcode output, GNU strip as the tool, the 639 workaround setting, a Linux copy that is not the
  stand-in's output, and a wrong signature kind.
- `strip.py --self-test` (manifest `swiftbuild-standins-strip-selftest`) checks the 32 pairs and the refusals.

The 639 write-up's setting 2 is now resolved. The 639 evidence did not need to change: the Linux builds without the setting gave the same
JSON.
