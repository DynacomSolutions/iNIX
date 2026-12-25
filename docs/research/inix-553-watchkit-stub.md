# INIX-553: WatchKit stub copy on Linux (Mach-O reader for Swift Build)

Task: 3.INIX-553. Date 2026-10-30. Follows 3.INIX-537 (`inix-537-corpus-builds.md`, #556): Alamofire and Kingfisher watchOS apps stopped at `unable to create tasks to copy stub binary: can't determine architectures of binary`. No claim of complete Xcode compatibility is made here.

## 1. Gaps first

- **The Linux-built watchOS app bundle has the same paths as Xcode's in every cell that Xcode 26.0 and Xcode 27.0 build, and the WatchKit stub is byte-equal** (section 4).
- Xcode refuses the ad hoc device cell (`watchos`, `CODE_SIGN_IDENTITY=-`): `"WatchApp" has entitlements that require signing with a development certificate` (rc 65). Linux builds it. The refusal is recorded, not matched (`REFUSED` in `watch553.py`). Follow-up 2.
- Device builds on Linux have no `UIDeviceFamily` in either Info.plist. Xcode writes `[4]`. The synthesized Swift SDK (`SDKRegistry.synthesizedSDK`) has no `DeviceFamilies`, so Swift Build does not add the key. Follow-up 1.
- `BuildMachineOSBuild` is written only by Xcode (as in 3.INIX-537).
- The extension binary differs: Linux swiftc and ld64.lld are not Apple's swiftc and ld. The main executable of the app (the stub) is byte-equal in the unsigned cells. Signed cells differ only in the rcodesign ad hoc signature and in `CodeResources`, which seals the differing files.
- The corpus watchOS targets no longer stop at the stub. They stop at the next step:
  - Alamofire `watchOS Example WatchKit App`, Xcode 27 SDKs: deployment target 6.0 is below the SDK range 9.0 to 27.0.x. Xcode 27 also stops here (3.INIX-537 section 5).
  - Alamofire, Xcode 26 SDKs: actool stand-in `image set holds no image`. Follow-up 3.
  - Kingfisher `Kingfisher-watchOS-Demo`, both lanes: `unsupported asset symbol generation for watchOS (INIX-141 stand-in)`. Follow-up 3.

  Both build descriptions plan `CopyAndPreserveArchs` of the SDK's `WK` to `_WatchKitStub/WK` with `-extract arm64`, and the copy of the main binary. No corpus watchOS app bundle was finished, so none was compared with Xcode.
- Patch 0014 applies on the stable and beta lanes of `rebase.py check`. On beta, 0007 still fails; that is the known 3.INIX-531 gap, not this patch.
- The installed `swift-build` driver is unchanged (patches 0001 to 0013). Only `swbuild` and `SWBBuildServiceBundle` were rebuilt with 0014. Follow-up 4.
- `lipo` is a Linux stand-in for `-extract`, `-info` and `-archs` only. It refuses thin input, fat64 headers and any other command line.
- Xcode 26 and Xcode 27 `lipo -extract` differ. Xcode 27 writes an x86_64 slice at 2^12 even when the input entry says 2^14; Xcode 26 keeps 2^14. The stand-in takes the Xcode version from the developer directory and follows each. Only x86_64 was observed; i386 is assumed to behave the same, and other CPU types keep the input alignment. The WatchKit stub copy extracts one slice, so this does not change the stub.

## 2. What changed

- `scripts/swiftbuild/patches/0014-SWBUtil-read-slice-architectures-and-LC_BUILD_VERSION-wi.patch` (only `Sources/SWBUtil/MachO.swift` and its tests). Patch 0006 already read fat files, the file type, LC_UUID, linked dylibs and the Swift ABI version without Darwin APIs. 0014 adds:
  - `cputype` and `cpusubtype` of each slice, and `arch` through `portableArchitectureName` (arm64, arm64e, arm64e.x1, arm64_32, x86_64, x86_64h, i386 and the 32-bit ARM names; the subtype is masked with `0x00ffffff`). The Darwin path is unchanged.
  - `buildVersions()` from `LC_BUILD_VERSION` (`0x32`) and `LC_VERSION_MIN_*` (`0x24`, `0x25`, `0x2F`, `0x30`). For an x86 or x86_64 slice, `LC_VERSION_MIN_*` gives the simulator platform, as on Darwin.
  - Tests in `MachOPortableTests`: WatchKit stub shapes (arm64 plus x86_64 simulator, arm64_32 plus arm64 device, UUID per slice) and the version-min commands.

  The architecture table is in `MachO.swift` and not in `Architecture.swift`, because upstream changed `Architecture.swift` on the beta snapshot (arm64e.x1) and a patch there does not apply.
- `build_swbuild.sh` applies 0014 by default.
- `scripts/swiftbuild/standins/lipo.py`: `lipo SRC -output DST -extract A [-extract B ...]` writes a fat file as Apple's lipo does:
  - slices keep the order of the input file, not the order of the `-extract` options;
  - offsets are aligned to `2^align`, padded with zeros, and nothing follows the last slice;
  - `align` is the input entry's, except that Xcode 27 uses 2^12 for x86_64 (and, by assumption, i386).

  A first version sorted the slices as cctools `create_fat` does (arm64 family last). That matched all six Xcode 26 probes, but not the Xcode 27 watchOS stub, whose input order is arm64, arm64e, arm64_32. Input order matches all twelve probes.

  It is in the developer directory (`make_developer_dir.py`). `--xcode-version-plist` bakes `INIX_XCODE_VERSION` into its launcher. Its self-test is the runner cell `swiftbuild-standins-lipo-selftest`.
- `make_developer_dir.py` also copies the asset modules that actool imports for watchOS and visionOS (`watchcar.py`, `visioncar.py`, `vtexture.py`, `colourdm2.py`, `lzfse.py`). Before, Kingfisher's watchOS target failed with `ModuleNotFoundError: No module named 'watchcar'`.
- `embeddedBinaryValidationUtility.py` accepts the unsigned form `BUNDLE -info-plist-path PLIST`, which Swift Build runs when `CODE_SIGNING_ALLOWED=NO`.
- Fixture `examples/xcodeproj-watch`:
  - WatchApp (`watchapp2`) embeds WatchExt (`watchkit2-extension`, one `WKApplicationDelegate`);
  - `WATCHOS_DEPLOYMENT_TARGET = 9.0`, the Xcode 27 SDK minimum. `watchkit2-extension` is a deprecation error from watchOS 9.2 on (`watchOSShared.xcspec`), so the fixture cannot use a newer target.
- `scripts/xcodeproj-ingest/oracle553.sh` (Mac, our fixture only) and the `watch553` suite of `xcodebuild-oracle.yml`. Jobs: `watch553` on `mac-vm-apple` (Xcode 26) and `watch553-27` on `[apple-builder, apple-xcode27]`.
  - The script builds four cells: watchsimulator (arm64) and watchos (arm64_32), each ad hoc and unsigned.
  - It prints the bundle tree with sha256, the Info.plist files, the Mach-O detail of the stubs and the unsigned stub bytes.
  - It runs six `lipo -extract` probes on the SDK `WK`.
- `scripts/xcodeproj-ingest/watch553.py`:
  - `build` runs `to_pif.py`, then `swbuild_sandboxed.sh` (bubblewrap, no network).
  - `compare` checks paths, stub bytes, the main executable, Info keys and the lipo probes per cell. Each difference needs a reason in `REASONS` or `INFO_KEYS`, or the gate fails.
  - Runner cell `xcodeproj-watch553-selftest`.

## 3. Toolchain

`.data/DynacomSolutions/iNIX/toolchains/swift-build-patched` (never cleaned):

- `swbuild` `d9d8604f186976bc46a4a6c761d86f0a269ffd4c379b95352901d16240f6dfa9` and `SWBBuildServiceBundle` `b93ae99115d079956518c5115469575fb62770d4727f0818342a2c237bd0fe1b`.
- They were built twice with `build_swbuild.sh`, at different work paths bind-mounted at `/mnt`. Both builds are IDENTICAL (1692 s).
- The previous binaries are kept as `swbuild.prev-084bdf31`, `SWBBuildServiceBundle.prev-67d6c8d9` and `build_swbuild.sh.prev-084bdf31`. `SHA256SUMS` and `README.md` are updated.

`rebase.py check` (`docs/research/evidence/inix-553/rebase-stable.json`, `rebase-beta.json`):

| Lane | Tag | 0014 | Other |
|---|---|---|---|
| stable | `swift-6.4.1-RELEASE` (no newer tag) | applies | all apply |
| beta | `swift-6.4.x-DEVELOPMENT-SNAPSHOT-2026-10-23-a` | applies; builds; `MachOPortableTests` 6 tests pass | 0007 no longer applies (3.INIX-531) |

## 4. Fixture against Xcode

Linux builds ran in `sandbox.sh` with the Xcode 26 SDKs (`version.plist` 26.0 / 17A324, as the oracle's `DTXcodeBuild`) and the Xcode 27 SDKs. Compare output: `docs/research/evidence/inix-553/compare.json`.

### 4.1 Xcode 26 (run 40972375390, `mac-vm-apple`, Xcode 26.0)

| Cell | Xcode | Paths | Stub | Main executable | Info keys that differ |
|---|---|---|---|---|---|
| watchsimulator ad hoc | rc 0 | equal (14) | byte-equal `61bbeba4…` | signature only | BuildMachineOSBuild |
| watchsimulator unsigned | rc 0 | equal (10) | byte-equal `61bbeba4…` | byte-equal | BuildMachineOSBuild |
| watchos ad hoc | refused, rc 65 (development certificate) | | | | |
| watchos unsigned | rc 0 | equal (10) | byte-equal `24c19f90…` | byte-equal | BuildMachineOSBuild, UIDeviceFamily |

All six `lipo -extract` probes are byte-equal with Xcode's lipo. The probes are `arm64,x86_64` and `x86_64,arm64` on the simulator stub, and `arm64,arm64_32`, `arm64_32,arm64`, `arm64,arm64e,arm64_32` and `arm64_32,arm64e` on the device stub. Gate: pass.

### 4.2 Xcode 27 (run 40972385450, `apple-builder`, `apple-xcode27`)

Xcode 27.0 (27A266a). The SDK stubs are the same files as in the Cirrus SDKs used on Linux: watchsimulator `2136cff9…` and watchos `84524e04…`.

| Cell | Xcode | Paths | Stub | Main executable | Info keys that differ |
|---|---|---|---|---|---|
| watchsimulator ad hoc | rc 0 | equal (14) | byte-equal `1e83f2ac…` | signature only | BuildMachineOSBuild |
| watchsimulator unsigned | rc 0 | equal (10) | byte-equal `1e83f2ac…` | byte-equal | BuildMachineOSBuild |
| watchos ad hoc | refused, rc 65 (development certificate) | | | | |
| watchos unsigned | rc 0 | equal (10) | byte-equal `9c90e62e…` | byte-equal | BuildMachineOSBuild, UIDeviceFamily (`[4]`) |

All six `lipo -extract` probes are byte-equal after the stand-in change (section 2). Before it, all six differed. Gate: pass for both lanes.

## 5. Corpus

Built in `sandbox.sh` only, from the 3.INIX-537 pins (`corpus_build.py`). Nothing from the corpus ran on the host or the Mac.

| Project | Target | Xcode 26 SDKs | Xcode 27 SDKs |
|---|---|---|---|
| Alamofire | watchOS Example WatchKit App | actool stand-in: `image set holds no image` | deployment target 6.0 below 9.0 (Xcode 27 errors too) |
| Kingfisher | Kingfisher-watchOS-Demo | `unsupported asset symbol generation for watchOS (INIX-141 stand-in)` | same |

Before this task, both stopped at `can't determine architectures of binary`.

## 6. Mac runs

- `xcodebuild-oracle`, suite `watch553`: 40972375390 (Xcode 26, `mac-vm-apple`, success) and 40972385450 (Xcode 27, `[apple-builder, apple-xcode27]`, success). Logs: `.data/DynacomSolutions/iNIX/inix-553/oracle-<run>.log`.
- 40967153045, 40967158299, 40968274555 and 40968280340 were my own queued runs of an earlier fixture (deployment target 10.0, which `watchkit2-extension` refuses). I cancelled them before they started.

## 7. Follow-ups

1. `UIDeviceFamily` on device builds: give the synthesized Swift SDK the `DeviceFamilies` of the real SDK (patch 0001 area).
2. Ad hoc device builds of a watchOS app: Swift Build on Linux builds them and Xcode refuses them. Decide if Linux should refuse them too.
3. actool watchOS coverage: empty image sets (Alamofire, Xcode 26) and Swift asset symbols for watchOS (Kingfisher).
4. Rebuild the `swift-build` driver with 0014 (`build_driver.sh`, `PATCH_MAX=0014`), if the driver path ever needs slice architectures.
5. Rebase 0007 on the beta snapshot (3.INIX-531).
6. lipo: add an oracle probe where the input order is not the cctools order and an i386 slice, to confirm the order rule and the x86 alignment rule.
