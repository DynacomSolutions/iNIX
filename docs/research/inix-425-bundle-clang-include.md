# 2.INIX-425: the shared Darwin Swift SDK bundle ships clang resource headers

**Pass.** `~/.swiftpm/swift-sdks/darwin.artifactbundle` now has `usr/lib/clang/21/include` and `usr/lib/swift/clang -> ../clang/21`. The swbuild `sim` and `mac` cells of `e2e_metal.sh` build again (`rc=0`, assertions ok), from a clean output folder. The SwiftPM legs still pass.

## 1. Cause

`xtool sdk build` writes `Toolchains/XcodeDefault.xctoolchain/usr/lib/clang/17` with `lib/` and `share/` only, and `usr/lib/swift/clang` points at it (INIX-087, `docs/research/inix-087-clang-headers.md`). The bundle never had `include/`; it is not a dropped copy, a deleted scratch path or a version mismatch of a file once present. `swiftc` 6.4.1 embeds clang 21, which needs its own builtin headers.

Who rebuilt the bundle at 19:56 on 2026-10-22: `scripts/ios-xtool/run.py` (`sdk-build`, `sdk-remove`, `sdk-install --slim --replace-installed-sdk`), run by the 10.INIX-182 full runner pass (`inix-182/t2.json.logs/ios-xtool-run.log`). Each run reinstalls the bundle in this broken form. `Developer/Toolchains` in the installed bundle is a symlink to the extracted Xcode 26 disk (`downloads/xcode-disk-26/sdk-hfstar/.../Toolchains`), which also has no `include`; the 20:18 mtime of `clang/17` shows on both paths because they are one folder (same inode); what changed there at 20:18 I could not tell, and it has no `include`.

Why the cells passed before: the `swbuild` cells take `CLANG_RESOURCE_DIR = $(SWIFT_RESOURCE_DIR)/clang` from `make_developer_dir.py`, which resolves to the bundle's own `usr/lib/swift/clang`. Earlier runs (3.INIX-390, 4.INIX-246) passed with their own bundle copies, which are deleted, so I could not check how they got `include`; I did not find it in any committed script. The SwiftPM legs never failed because `make_swift_sdk.py` points `swiftResourcesPath` at its own `resources/swift/clang/include`.

## 2. Fix

- `scripts/swift-sdk/fix_clang_headers.py` (INIX-087) already built a corrected copy. New: `--replace --bundle B --swift-toolchain TC` fixes the installed bundle in place. It builds a real copy beside it (`B.fixed`), runs `check()`, refuses a result that holds a symlink back into the old bundle, swaps both with one `mv -T --exchange` (two renames where the filesystem lacks it) and keeps the old bundle as `darwin.pre-clang-headers` (no `.artifactbundle` suffix, so SwiftPM ignores it). The old `clang/17` lib and share are linked into `clang/21`, because `swift/clang` now points there.
- `check()` now asserts that `Developer/Toolchains/*/usr/lib/clang/*/include/stdint.h` exists. The self-test covers a missing `stdint.h`, the in-place swap and the loop refusal. It is now a runner cell (`swift-sdk-fix-clang-headers-selftest`). The `--copy` path crashed on plain files (`copy2(symlinks=)`); fixed.
- `scripts/ios-xtool/run.py` runs the fix right after `sdk-install`, so every reinstall ships `include`.

## 3. Restoring the shared bundle

`lsof +D ~/.swiftpm/swift-sdks/darwin.artifactbundle` listed no open file. Command: `systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M -p IOWeight=10 python3 -I scripts/swift-sdk/fix_clang_headers.py --replace --bundle ~/.swiftpm/swift-sdks/darwin.artifactbundle --swift-toolchain <swift-6.4.1>/usr` (49 s). Output: `replaced ... (clang 21 resource headers); old bundle kept as .../darwin.pre-clang-headers`. The old bundle can be removed once nobody needs it. The input manifest entry `darwin-swift-sdk-bundle` is regenerated (56 774 files, `verify` and `verify --trees` ok).

## 4. `e2e_metal.sh`, clean output folder, after the fix

```
sim build rc=0 / sim assertions ok / sim tasks ran
mac build rc=0 / mac assertions ok / mac tasks ran
(ios, tv, vision, many, negatives, direct cells, spm legs also ok)
e2e rc=0
```

## 5. Why `assertions ok` followed `BUILD FAILED`

`pipeline_assert.py` only checks the metallib file. The Metal tasks (`CompileMetalFile`, `MetalLink`) do not depend on the failing Swift compile, so a build that fails later still leaves a valid `default.metallib`, and a leftover from an earlier run in the same folder passes too. The script printed both lines and set `rc=1` only from the build line. Fixed in `e2e_metal.sh`: after a failed build (swbuild cells, the eight-shader build, the SwiftPM leg) it prints `BUILD FAILED (no assertions ...)` and skips the assertion. Checked with a bundle that still lacked `include`: `sim build rc=1`, `sim BUILD FAILED (no assertions ...)` and no `assertions ok` line for `sim` and `mac`.

## 6. Limits

- The fix is in place for this host. Another `ios-xtool` run now fixes the bundle by itself; any other way of reinstalling the xtool bundle still ships it without `include`.
- Where `mv --exchange` is unsupported (the CI runner), `--replace` falls back to two renames, which leave the path missing for microseconds; the self-test runs that path too.
- Evidence logs: `.data/DynacomSolutions/iNIX/inix-bundle-include/` (`e2e-final.log`, `e2e-broken2.log`).
