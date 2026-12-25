# INIX-150: run Swift Build's swift-stdlib-tool on Linux

Task: 3.INIX-150. Date 2026-10-18. x86-64 Linux, no Apple host, nothing ran on a device. Inputs: Swift 6.4.1, `swiftlang/swift-build` at `swift-6.4.1-RELEASE` with patches 0001, 0002, 0004, 0005 and the new 0006, 0007; Xcode 27.0 SDKs through the xtool Darwin Swift SDK bundle (read only); rcodesign 0.29.0; LLVM 23.1.3 `llvm-bitcode-strip`.

## 1. Verdict

**Pass.** `CopySwiftLibs` (`builtin-swiftStdLibTool`) succeeds on Linux for the iOS device and simulator app cells of 3.INIX-121 with `DONT_RUN_SWIFT_STDLIB_TOOL` removed, and a third cell embeds a real back-deployed library. Two small Swift Build patches and one new stand-in were needed.

## 2. What failed and why

1. **Mach-O parsing.** `SWBUtil/MachO.swift` compiles its whole reader behind `#if canImport(Darwin)` (it uses Darwin's `mach_header_64`, `load_command` and friends) and throws `Mach-O parsing not supported on this platform` elsewhere. The stdlib tool needs only four facts per slice: file type, UUID, linked library paths and the Swift ABI version (bits 8 to 15 of the `__DATA,__objc_imageinfo` flags). **Patch 0006** adds a Linux-only `PortableSlice` that reads those from the raw load commands (32 and 64 bit, either byte order, bounds checked, `LC_UUID`, the five dylib load commands, `LC_SEGMENT` and `LC_SEGMENT_64` section tables) and a fat header reader. Darwin code paths are untouched. The hidden `CPU_TYPE_ARM64` slice of old fat files is read too (3.INIX-191), and the patch adds `Tests/SWBUtilTests/MachOPortableTests.swift`, which synthesises thin and fat, 32 and 64 bit, little and big endian files, a hidden arm64 entry and a malformed table (Linux only, `swift test --filter MachOPortableTests`: 4 tests, 9 cases pass). Not covered on Linux: the other `MachO` APIs (`headers`, `arch`, `installName`, entitlements).
2. **`--strip-bitcode`.** Swift Build passes `--strip-bitcode` unless bitcode is being generated, and the tool then needs `--strip-bitcode-tool`, which `SwiftStdLibToolSpec` looks up as `bitcode_strip` on the toolchains' executable search paths only. The synthetic `DEVELOPER_DIR` toolchain has no `usr/bin` and is not a registered toolchain. **Patch 0007** falls back to the producer's executable search path (which holds `DEVELOPER_DIR/usr/bin`), as 0005 does for `derq`.
3. **`bitcode_strip` itself.** New stand-in `standins/bitcode_strip.py` (`bitcode_strip SRC -r -o DST` only). A file without a `__LLVM` segment is copied byte for byte. Apple's back-deployment libraries do carry one (`libswift_Concurrency.dylib`: 7.7 MB, 7.1 MB of it bitcode), and the stand-in runs `llvm-bitcode-strip -r` (`INIX_BITCODE_STRIP`, or on `PATH`), which rewrites the load commands and LINKEDIT. With no tool and a bitcode file it fails with an explicit error. `make_developer_dir.py --standins [--bitcode-strip BIN]` installs the launcher.

## 3. Results (`standins/e2e_sign.sh`, under `systemd-run` limits)

| Check | Result |
|---|---|
| iOS device cell and simulator cell, no `DONT_RUN_SWIFT_STDLIB_TOOL` | build passes; `CopySwiftLibs` runs `builtin-swiftStdLibTool --copy` and succeeds; nothing is embedded (iOS 17 needs no back-deployed library); the 3.INIX-121 signature assertions still pass |
| `bd` cell: top-level `await` links `/usr/lib/swift/libswift_Concurrency.dylib`; `--back-deploy-swift-concurrency --back-deploy-swift-span`, toolchain `DEVELOPER_DIR/Toolchains/XcodeDefault.xctoolchain` | `Frameworks/libswift_Concurrency.dylib` (545 440 bytes, from 7 741 808) holds `__TEXT`, `__DATA`, `__LINKEDIT` only, ad hoc signed by the stand-in, sealed in `CodeResources`; `libswiftCompatibilitySpan.dylib` is not linked, so not embedded; the whole app passes `scripts/signing/adhoc.py` and its seven tamper negatives |
| negative: no `codesign` stand-in | build fails as before |
| offline | `standins/selftest.py` (`bitcode_strip` identity, refusal, tool-missing and tool-run cases), `make_developer_dir.py --self-test`, `app_pif.py --self-test` |

Limits: the toolchain is handed to the tool with `SWIFT_STDLIB_TOOL_TOOLCHAINS` because Swift Build does not register the synthetic toolchain (no `Info.plist`). The stripped dylib keeps the stale code signature blob until the tool re-signs it. Fat, 32 bit and big-endian inputs are covered by the unit tests of patch 0006 (3.INIX-191), not by an app cell. Whether the stripped library loads on a device is untested (no device).

## 4. Reproduce

```
python3 -I scripts/swiftbuild/make_developer_dir.py --bundle <S>/sdks/darwin.artifactbundle --out <S>/dev --standins --viraptor <viraptor> --rcodesign <rcodesign> --bitcode-strip <llvm-bitcode-strip>
# patched swift-build: patches 0001, 0002, 0004, 0005, 0006, 0007 at swift-6.4.1-RELEASE, then: swift build -c release --product swbuild; swift build -c release --product SWBBuildServiceBundle
SWBUILD=<swbuild> BUNDLE=<S>/sdks/darwin.artifactbundle INIX_RCODESIGN=<rcodesign> INIX_VIRAPTOR_ACTOOL=<viraptor> INIX_BITCODE_STRIP=<llvm-bitcode-strip> scripts/swiftbuild/standins/e2e_sign.sh
```

## 5. Remaining

- Frameworks and app extensions are scanned (`--scan-folder`) but no cell embeds one; that needs framework and extension targets and nested signing (3.INIX-166).
- Upstream: patches 0006 and 0007.
