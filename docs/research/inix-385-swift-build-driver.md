# INIX-385: pinned, reproducible rebuild of the patched swift-build driver

Task: 2.INIX-385. Date 2026-10-22. x86-64 Linux (Arch), Swift 6.4.1 host toolchain. Nothing ran on a device or simulator. Builds on 3.INIX-077 (patches 0001 to 0010, 0003 is the SwiftPM plumbing), 3.INIX-227 (pinned `swbuild`) and 2.INIX-211 (rootless offline cell).

## 1. Result

**Pass.** The patched SwiftPM `swift-build` driver of 3.INIX-077 is rebuilt from pinned sources by `scripts/swiftbuild/build_driver.sh`; two complete builds (fresh clones) are bit-identical. It sits at a stable path with a README, the offline-rebuild harness points at it, the 2.INIX-012 manifest is regenerated, the 2.INIX-211 offline cell is rerun with it, and the SwiftPM legs of `e2e_metal.sh` run with it.

| Item | Value |
|---|---|
| Install path | `.data/DynacomSolutions/iNIX/toolchains/swift-build-patched/` (README: do not clean up) |
| `swift-build` sha256 | `2da15f6d094af576d99fa43fdc35c94cb915412b378b2c1c18261812cb159c33` (build 1 and build 2; patches 0001 to 0010, see the update below) |
| `swbuild` sha256 | `01d99b5bc45450bc61c87ec4e66fa25ae0e2b7d7063e47efca6ebe8e1b399420` (the 3.INIX-227 pin, copied with `SWBBuildServiceBundle` and the resource bundles it loads) |
| Sources | `swiftlang/swift-build` and `swiftlang/swift-package-manager`, tag `swift-6.4.1-RELEASE`, commits `495f7280` and `f0065c5a` (checked by the script) |
| Patches | `scripts/swiftbuild/patches/0001` to `0010` (0003 applies to SwiftPM, the rest to Swift Build) |
| Dependencies | `scripts/swiftbuild/swift-build-driver.Package.resolved` (the root `Package.resolved` of the 3.INIX-077 SwiftPM tree, every dependency pinned by revision), used with `--force-resolved-versions` |

**Update (3.INIX-397).** The installed `swift-build` (2da15f6d) is the build of patches 0001 to 0010. Patch 0011 changes `Ld.xcspec`, which the installed toolchain carries as a run-time resource (`SwiftBuild_SWBUniversalPlatform.{bundle,resources}`, sha256 `f31b4db3...`, equal to the 0011 build output), so it takes effect without a rebuild. A rebuild with 0001 to 0011 is not installed because it is not yet provably reproducible (INIX-407): at WORK `.../rb/work` two runs gave `af8a4439` (x2) and `af8a4439` plus `ac83bb76` (148 bytes differ, section not mapped); at WORK `.../rb/workA` four builds over two runs gave `c5ce2c7d`. Two runs at different WORK paths (`workA`, `workB`, same sizes) differ in 32 978 148 bytes: `.debug_names` 13.4 M, `.debug_str` 10.2 M (the embedded WORK path), `.debug_line` 9.0 M, `.debug_info` 172 k, `.debug_str_offsets` 134 k, `.swift_modhash` 34 k, `.note.gnu.build-id` 20, `.rodata` 285. The hash therefore depends on the build path; only a fixed path (as the script uses) is reproducible.

## 2. Reproducibility: what it took

Same recipe, fresh clone each time, same build path (the path is embedded in the binary). The first two builds differed in 23 142 bytes, all in `.swift_modhash`, `.debug_info` and the build id. Four attempts:

1. Plain: differ (`.swift_modhash` 13 643 bytes, `.debug_info` 9 480, build id 19).
2. `SWIFT_DETERMINISTIC_HASHING=1 SOURCE_DATE_EPOCH=1700000000` (dictionary order): differ.
3. Plus every source and checkout file set to the epoch after `swift package resolve`: differ in `.debug_info` at a few hundred places, each a DWO id; the cause is the mtime of the `module.modulemap` files that SwiftPM writes for C targets during planning, which Clang records in each `.pcm`.
4. Plus a second build: keep the generated modulemaps with the epoch mtime, delete the build products and the build database, build again (SwiftPM leaves an unchanged modulemap alone). Only this build is kept. Result: identical, twice.

The script sets the first two and does the third and fourth. Without the fourth, the same inputs give a different binary.

## 3. Repointing and manifest

- `scripts/offline-rebuild/cells.sh`: `SWB` defaults to `toolchains/swift-build-patched/swift-build` (was `scratch/inix-077/swift-build-0002`). `run.sh` binds that directory into the sandbox (was `scratch/inix-077`), `scan_strace.py` classifies it as `manifest:patched-swift-build`, `make_evidence.py` hashes it.
- `scripts/offline-rebuild/inputs.py`: the two source entries are pinned by tag commit (new kind `git-commit`, no hash, since the old tree hashes covered patched trees under `downloads/inix-077`); patches 0001 to 0010; the dependency pins and the build script as files; the driver, `swbuild` (sha256 01d99b5b, 3.INIX-227) and `SWBBuildServiceBundle` as files. The old `patched-swift-build-binary` entry is gone.
- `docs/research/artifacts/inix-012-inputs.json` regenerated with `inputs.py generate`: 58 entries, 0 missing, `inputs.py verify` ok. The SwiftPM dependency trees (swift-syntax, swift-argument-parser, Go modules) moved to `toolchains/offline-rebuild/deps`: `scratch/inix-012/deps` was pruned by the cluster 287 clean-up. `acquire.sh` re-fetched them and the tree hashes equal the 2.INIX-012 ones (`fc862a1e`, `0e8ad903`, `73ffd765`), as does `Package.resolved` (`dad228ca`). Patch 0006 differs from the 2.INIX-012 manifest because 3.INIX-191 changed it after.
- A self-test case covers the `git-commit` kind in `inputs.py --self-test`.

## 4. Offline cell rerun (2.INIX-211)

The image of 2.INIX-211 was gone with the scratch. `image.py build` was run again from the `requested` list of the old `index.json` (the 2.INIX-113 strace logs it came from no longer exist) and gave the same tar: 10 368 files, 691 261 440 bytes, sha256 `aede4821d65385b66b47e1d5c3e5acc9dac38ac20fe56701f73b61f67080b6a2`, equal to the 2.INIX-211 value.

`S=<scratch> IMG=<image> MAP=1 CANON=1 run.sh KC swb-sample-ios-debug`, then KD the same way (bubblewrap, loopback only, `IOWeight=10` scope):

- `rc.tsv`: `swb-sample-ios-debug 0` in both runs.
- `compare.py KC KD`: `{'identical': 5}` (SampleCLI, the resource bundle Info.plist, data.json, two Localizable.strings).
- `image.py verify`: 0 host reads outside the image in both runs.
- `scan_strace.py`: `flagged_host_executables {}`, `network_inet_attempt_count 0`, the driver counted as `manifest:patched-swift-build`.
- SampleCLI sha256 `998f070d91de8586e42ea3ae47fdb938642ca4617daee773bbc9a8fb67ba975b`; Mach-O arm64.

The 2.INIX-211 products (SampleCLI `db2796d2...`) are not comparable: that run used the unpinned rebuild, and the Info.plist since gained the 3.INIX-388 DT keys.

A first attempt crashed with `could not load resource bundle` because the install lacked the `SwiftBuild_*.resources` folders next to `swift-build` (SwiftPM names them `.resources`, `swbuild` has `.bundle`); the install now holds both.

## 5. `e2e_metal.sh` with `SWIFT_BUILD_BIN`

Run unchanged (3.INIX-390 edits the file) from the 385 worktree with `SWBUILD`, `SWIFT_BUILD_BIN=<install>/swift-build`, `SWIFT_SDKS_PATH` and `BUNDLE` (a `make_swift_sdk.py --xcode-sdks` copy), the verified Metal cache, no installer. `e2e rc=0`, no `SKIPPED` line. Decisive lines:

```
spm build rc=0
spm assertions ok
spm-neg build rc=1
spm-neg ok
spm-nostandin build rc=1
spm-nostandin ok
all 42 wine runs offline ok
```

The five swbuild platform cells, the eight-shader build (45.85 s), the three environment negatives and the five direct cells also passed in the same run.

## 6. Limits

- The build needs the network for the clones and the pinned dependency fetch; the pins are by tag and by revision, not mirrored.
- Reproducibility was shown on this host and toolchain, and with a fixed build path.
- The rerun cell compares two runs of the new driver; it is not compared with any run of the lost 3.INIX-077 binary.
- `build_driver.sh` is checked by running it (IDENTICAL), not by a unit test.
