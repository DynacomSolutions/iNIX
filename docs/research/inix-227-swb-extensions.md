# INIX-227: Swift Build patches for embedded app extensions and copy-phase bitcode stripping

Task: 3.INIX-227. Date 2026-10-21. x86-64 Linux, no Apple host, nothing ran on a device or simulator. Evidence: `docs/research/artifacts/inix-227-embed.json`. Builds on 3.INIX-190 (`docs/research/inix-190-embed.md`).

## 1. Verdict

**Pass.** Two Swift Build 6.4.1 patches replace the three build-setting workarounds of `standins/embed_pif.py`. The five cells of `standins/e2e_embed.sh` (none, fw, ext, all, sim) build and pass every 3.INIX-190 assertion with the settings removed.

| Patch | Gap | Fix |
|---|---|---|
| `0009` | `APPLICATION_EXTENSION_API_ONLY=YES` adds clang's `-fapplication-extension` (the `AdditionalLinkerArgs` of `SWIFT_ENABLE_APP_EXTENSION`) to a `swiftc` link, which rejects it (`error: unknown argument: '-fapplication-extension'`) | `LdLinkerSpec.constructLinkerTasks` drops that one flag when the resolved linker driver is `swiftc`; the compile keeps `-application-extension` |
| `0010` | `CopyTool` looks for `bitcode_strip` in the toolchains only, so `STRIP_BITCODE_FROM_COPIED_FILES` runs `/usr/bin/bitcode_strip` | the same executable-search-path fallback as patch 0007 |

Removed from the PIF: `SWIFT_ENABLE_APP_EXTENSION=NO`, `OTHER_SWIFT_FLAGS=-application-extension` (extension) and `STRIP_BITCODE_FROM_COPIED_FILES=NO` (app). `embed_pif.py --self-test` asserts they stay absent.

## 2. Evidence

- Control, same tree and PIF without the workaround settings. Patches 0001 to 0008 only: link fails with `unknown argument: '-fapplication-extension'`. Plus 0009 only: the link passes and the copy of `Fw.framework` fails on `/usr/bin/bitcode_strip`. Each patch is therefore needed on its own.
- Patched (0001 to 0010): 5 of 5 cells build and assert. New assertions in `e2e_embed_assert.py`: the extension compiles with `-application-extension`, its `Ld` task has no `-fapplication-extension`, and every copy that strips bitcode passes `-bitcode-strip-tool DEVELOPER_DIR/usr/bin/bitcode_strip` and succeeds (device cells; the simulator copy phase does not strip).
- The embedded back-deployed library, the signing order, `adhoc.py` and the tamper negatives of 3.INIX-190 still pass in all five cells.

## 3. Pinned Swift Build rebuild

The 3.INIX-077 `swift-build-0002` binary is gone (see `inix-211-rootless-offline.md`). This work rebuilt `swbuild` from the pin below, which replaces it for the `swbuild` route (the `swift-build` driver of 077 also needs patch 0003 and the SwiftPM tree, not rebuilt here).

| Item | Pin |
|---|---|
| Source | `swiftlang/swift-build` tag `swift-6.4.1-RELEASE`, commit `495f7280` (merge of #1772) |
| Patches | `scripts/swiftbuild/patches/` 0001, 0002, 0004, 0005, 0006, 0007, 0008, 0009, 0010 (0003 is SwiftPM plumbing, not used) |
| Patch 0009 sha256 | `3436c2882c8726e88184995f428f026b589b10d3012aa99d086b964c730eb1ea` |
| Patch 0010 sha256 | `40ad38c9af1f73f6de941fa4fd056169cd3e51e2bd12a5aaf4824e12c6f9ae22` |
| Dependencies | `Package.resolved` of the tag: swift-llbuild `ab642120`, swift-driver `174567a5` (both `release/6.4.x`), swift-argument-parser 1.8.2, swift-system 1.8.1 |
| Toolchain | Swift 6.4.1 (Ubuntu 24.04), `swift build -c release -j 4 --product swbuild` then `--product SWBBuildServiceBundle` |
| `swbuild` sha256 | `01d99b5bc45450bc61c87ec4e66fa25ae0e2b7d7063e47efca6ebe8e1b399420` |

The binary is bit-identical across two builds (one after a revert and re-apply of the two new patches). A fresh clone with the nine patches applied gives a source tree identical to the built one (only `Package.resolved` differs). `inputs.py` still listed the old `patched-swift-build-binary` path; 2.INIX-385 repointed it and regenerated the 2.INIX-012 manifest (`docs/research/inix-385-swift-build-driver.md`).

## 4. Limits

- Patch 0009 matches the flag by string; a user who passes `-fapplication-extension` through `OTHER_LDFLAGS` is not affected (`OTHER_LDFLAGS` is a separate path). It is applied only for the `swiftc` link driver; clang links keep the flag.
- No unit test in the Swift Build suite (not run on this host); the proof is the end-to-end cells.
- Nothing ran on a device or simulator.
- Upstream: patches 0009 and 0010 should join the upstream drafts of 0006 and 0007.

## 5. Reproduce

```
SWBUILD=<swbuild> BUNDLE=<S>/sdks/darwin.artifactbundle INIX_RCODESIGN=<rcodesign> INIX_VIRAPTOR_ACTOOL=<viraptor> INIX_BITCODE_STRIP=<llvm-bitcode-strip> D=<.data> scripts/swiftbuild/standins/e2e_embed.sh
python3 -I scripts/swiftbuild/standins/embed_pif.py --self-test
```
