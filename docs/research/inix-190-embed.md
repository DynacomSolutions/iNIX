# INIX-190: embed a framework and an app extension through CopySwiftLibs

Task: 3.INIX-190. Date 2026-10-18. x86-64 Linux, no Apple host, nothing ran on a device or simulator. Inputs: the Swift Build of 3.INIX-150 (patches 0001 to 0007), Swift 6.4.1, Xcode 27.0 SDKs through the xtool Darwin Swift SDK bundle (read only), rcodesign 0.29.0, LLVM 23.1.3 `llvm-bitcode-strip`.

## 1. Verdict

**Pass, with two Swift Build workarounds and one new stand-in.** `swbuild build` of a PIF with an iOS app, an embedded Swift framework (`Fw`) and an app extension (`Ext`, `com.apple.widget-extension`) succeeds for iOS device and simulator. The `CopySwiftLibs` task (`builtin-swiftStdLibTool`) scans the `Frameworks` and `PlugIns` folders, finds the Swift library references of the framework and of the extension, copies each back-deployed library once into the app's `Frameworks`, and the whole app passes `scripts/signing/adhoc.py`. Fixture: `examples/swiftbuild-embed`; PIF writer `standins/embed_pif.py`; driver `standins/e2e_embed.sh`; assertions `standins/e2e_embed_assert.py`.

## 2. Results (`standins/e2e_embed.sh`, under `systemd-run` limits)

Five cells. `-DASYNC` makes a target use Swift concurrency, which links `/usr/lib/swift/libswift_Concurrency.dylib`; the build asks for back-deployment (`--back-deploy-swift-concurrency`). Each cell first checks, from the Mach-O load commands, that exactly the named targets link the library.

| Cell | Targets linking `libswift_Concurrency.dylib` | `Frameworks` after the build |
|---|---|---|
| `none` (iphoneos) | none | `Fw.framework` only |
| `fw` (iphoneos) | `Fw` | `Fw.framework`, `libswift_Concurrency.dylib` (found by scanning `Frameworks`) |
| `ext` (iphoneos) | `Ext` | `Fw.framework`, `libswift_Concurrency.dylib` (found by scanning `PlugIns`) |
| `all` (iphoneos) | app, `Fw`, `Ext` | the same single library (545,440 bytes from the 7,741,808-byte toolchain copy, no `__LLVM` segment) |
| `sim` (iphonesimulator) | app, `Fw`, `Ext` | the same single library (fat; the simulator copy carries no bitcode) |

Every cell also asserts:

- one `CopySwiftLibs` task, successful, with `--scan-folder` for `Frameworks` and `PlugIns` (and `SystemExtensions`, `Extensions` and the linked `Fw.framework` in the build products);
- no Swift library anywhere else in the app (not in `Fw.framework`, not in `Ext.appex`), so each is copied once;
- task order (message order of the build log): `CodeSign Fw.framework` and `CodeSign Ext.appex` (build products) finish before their `Copy` into the app starts; the copy of `Fw` is signed (`CodeSign` of `EmbedApp.app/Frameworks/Fw.framework`) before `CopySwiftLibs` starts; `CopySwiftLibs` finishes before `CodeSign EmbedApp.app` starts; `ValidateEmbeddedBinary` of the extension runs after that. Every CodeSign task runs the DEVELOPER_DIR stand-in;
- the app passes `adhoc.py`, and `Fw.framework` and `Ext.appex` pass it on their own;
- the app's `CodeResources` seals exactly the files of the two nested bundles and the library, by hash;
- tampered copies are rejected, each for its own reason: `Fw` or `Ext` executable changed, the library changed, either bundle re-signed after the app was sealed (wrong order), the extension removed, a stray library added to the extension, and a second copy of the library in `Ext.appex/Frameworks` (rejected by the once-only check).

The extension is copied but not re-signed in the app (Swift Build signs it once, in its own target); the framework is signed twice, once as a product and once as the copy.

## 3. What did not work, and the workaround

1. **`embeddedBinaryValidationUtility`.** Swift Build runs Apple's tool for every embedded app extension (`ValidateEmbeddedBinary`) and the Linux DEVELOPER_DIR had none (`unable to spawn process`). New stand-in `standins/embeddedBinaryValidationUtility.py` (installed by `make_developer_dir.py --standins`): bundle identifier prefixed with the parent's, equal `CFBundleVersion` and `CFBundleShortVersionString`, `NSExtension` dictionary, executable present, ad hoc identity only, bundle signed. Apple's profile, team and extension-point rules are not checked. Offline cases in `standins/selftest.py`.
2. **`-fapplication-extension`.** An app extension needs `APPLICATION_EXTENSION_API_ONLY=YES` (Swift Build errors otherwise), which also passes clang's `-fapplication-extension` to the `swiftc` link driver, and `swiftc` rejects it. The PIF sets `SWIFT_ENABLE_APP_EXTENSION=NO` (drops both the compile and the link flag) and `OTHER_SWIFT_FLAGS=-application-extension` (restores the compile flag). Fixed by patch 0009 (3.INIX-227, `docs/research/inix-227-swb-extensions.md`); the PIF no longer sets these two settings.
3. **Bitcode strip on copy.** The copy phase runs `bitcode_strip` from `/usr/bin` (`CopyTool` does not search the executable search path; patch 0007 fixes only the stdlib tool). The PIF sets `STRIP_BITCODE_FROM_COPIED_FILES=NO`; the framework and the extension carry no bitcode. Fixed by patch 0010 (3.INIX-227); the PIF no longer sets the setting.
4. **Strip and `tapi`.** `COPY_PHASE_STRIP=NO` stops the copy phase running `/usr/bin/strip -no_atom_info` (GNU strip rejects the flag). On the simulator `GENERATE_INTERMEDIATE_TEXT_BASED_STUBS=NO` on the framework stops `GenerateTAPI` (Apple's `tapi`). Both are build settings, no patch.

## 4. Limits

- **Flat sealing.** For this iOS layout rcodesign seals the files of nested bundles and the dylib in the app's `CodeResources` by hash (`hash2`), not as nested code by `cdhash` (it does the same when it signs the whole app without `--exclude`). Whether Apple's `codesign` writes `cdhash` entries here, and whether a device accepts the flat form, is unchecked (row 3.INIX-228). The wrong-order negatives therefore fail on a changed file hash, not on a nested `cdhash`.
- The library signature is a SHA-1 primary with a SHA-256 alternate code directory; `adhoc.py` reads SHA-256 primary only, so the library is checked with `print-signature-info` and as a sealed file, not with its own page hashes.
- Only `arm64` and, in the simulator, the fat library. No `x86_64` simulator app, no watchOS or macOS embedding, no extension that links the framework, no framework with its own embedded framework.
- Nothing ran on a device or simulator; whether the stripped library, the extension or the framework loads is untested.

## 5. Reproduce

```
python3 -I scripts/swiftbuild/standins/embed_pif.py --self-test
python3 -I scripts/swiftbuild/standins/selftest.py
# patched swbuild as in docs/research/inix-150-stdlib-tool.md section 4, then
SWBUILD=<swbuild> BUNDLE=<S>/sdks/darwin.artifactbundle INIX_RCODESIGN=<rcodesign> INIX_VIRAPTOR_ACTOOL=<viraptor> INIX_BITCODE_STRIP=<llvm-bitcode-strip> scripts/swiftbuild/standins/e2e_embed.sh
```

`ONLY="fw all"` runs a subset of the cells.
