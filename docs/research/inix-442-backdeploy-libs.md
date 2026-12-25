# 3.INIX-442: back-deployment Swift libraries in the default Darwin Swift SDK bundle

**Pass.** `~/.swiftpm/swift-sdks/darwin.artifactbundle` has `usr/lib/swift-5.0`, `swift-5.5` and `swift-6.2` again under `Developer/Toolchains/XcodeDefault.xctoolchain`. All five `scripts/swiftbuild/standins/e2e_embed.sh` cells (`none`, `fw`, `ext`, `all`, `sim`) print `build rc=0` and `assertions ok` with the pinned `toolchains/swift-build-patched/swbuild` and the default bundle (no workaround bundle). The `sim` cell has no `_c_standard_library_obsolete` error: the bundle keeps the clang 21 resource headers of 2.INIX-425.

## Cause and fix

`xtool sdk build` does not carry the three back-deployment folders into the bundle, so `CopySwiftLibs` found no `swift-5.5/<platform>/libswift_Concurrency.dylib` and embedded nothing. The generator is `scripts/swift-sdk/fix_clang_headers.py --replace` (run by `scripts/ios-xtool/run.py` after every `xtool sdk install`):

- new `--xcode-toolchain <XcodeDefault.xctoolchain/usr>` copies the three folders from the Xcode toolchain (the Cirrus extraction in `downloads/xcode-disk-26`) into the new bundle;
- `check()` now fails unless every `usr/lib` has the three folders with a platform `*.dylib`, and `swift-5.5` has `libswift_Concurrency.dylib` (the self-test covers a missing folder and a build without `--xcode-toolchain`);
- `--copy` now copies, not links, the old `clang/<N>` entries and the `swift` mirror, so `--replace` also works on a bundle that an earlier `--replace` already fixed (it refused with 21 symlinks into the old bundle).

The swap stays atomic (`mv -T --exchange`); the bundle was only swapped after `check()` passed. The previous bundle is kept as `darwin.pre-clang-headers`.
