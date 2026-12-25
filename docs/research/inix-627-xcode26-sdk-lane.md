# INIX-627: the Xcode 26 SDK set for the lane 26 bundle compare

Task: 4.INIX-627, a follow-up from 4.INIX-618 (PR #639). Date 2026-11-03. Gate: the Linux bundles are equal to the Xcode 26 and Xcode 27 oracles, or refused with a reason, 0 WRONG. The Mac is an oracle only.

## 1. What was missing

4.INIX-618 built `examples/xcodeproj-watch-ib` on Linux against the `/var/tmp/inix-608/sdks` bundle, which holds watchOS 27 SDKs only. Lane 27 was `equal`. Lane 26 stayed `differs`, and not for the storyboard:

- the `DT*` keys of both Info.plists (`DTPlatformBuild`, `DTPlatformVersion`, `DTSDKBuild`, `DTSDKName`, `DTXcode`, `DTXcodeBuild`) were the 27 ones;
- the WatchKit stub `_WatchKitStub/WK` (and the `WatchApp` copy of it) came from the watchOS 27 SDK.

No reason was added to the table for this, since it would hide a real input mismatch. The lane needed an Xcode 26 SDK set.

## 2. The SDK set

No new download was needed. The Xcode 26.0 tree is already extracted, from the public Cirrus Labs tart image, with no Apple login and no Mac:

- Pin `xcode-26-cirrus` in `scripts/sdk/xcode_images.py`: `ghcr.io/cirruslabs/macos-tahoe-xcode:26`, manifest `sha256:49c83cf0...edeaa95`, Xcode 26.0 (17A324), the build of the `mac-vm-apple` oracle runner. Extracted by 3.INIX-568 (`lazy_xcode.py extract --pin xcode-26-cirrus --app Xcode_26.app`) into `downloads/xcode-26-cirrus`.
- `meta/version.plist`: `CFBundleShortVersionString` 26.0, `ProductBuildVersion` 17A324.
- `sdks/`: all nine platforms at 26.0, among them `WatchOS.sdk` (`watchos26.0`, tree sha256 `508298e3...85d8d188`, 7258 files) and `WatchSimulator.sdk` (`watchsimulator26.0`, tree sha256 `d45a96e4...cd96b75ba1`, 6883 files), from `inspect.json`.

Lane 27 uses `downloads/xcode-27.0-cirrus` (Xcode 27.0, 27A266a, the build of the `apple-xcode27` oracle runner; the image `macos-tahoe-xcode:27` of the pin `xcode-27-cirrus`, kept beside the 27.1 tree since 5.INIX-518), not 27.1, so that `DTXcode` and `DTXcodeBuild` match that oracle.

## 3. Building a lane

`scripts/xcodeproj-ingest/watch567_lane.sh LANE TREE WORK [CELLS]` (new) does what 3.INIX-568's lane bundles do, then builds:

1. For a tree other than 27.0: `scripts/ci/darwin_bundle.py --tree TREE` writes a base bundle of the lane's own SDKs; 27.0 uses the installed `~/.swiftpm` bundle.
2. `make_swift_sdk.py --xcode-sdks TREE/sdks`, then `make_developer_dir.py --standins --xcode-sdks TREE/sdks --xcode-version-plist TREE/meta/version.plist`. The SDK bundle and developer directory are mostly symlinks (about 11 MB).
3. `watch567.py build --lane LANE` of the bundle cells (`ib-watchsimulator`, `ib-watchos`, `assets-watchsimulator`, `assets-watchos`) in `sandbox.sh`, with `XCODE_VERSION_PLIST` of the tree.

```
INIX_DOWNLOADS=DL INIX_TOOLCHAINS=TC systemd-run --user --scope -p IOWeight=10 timeout 3600 scripts/xcodeproj-ingest/watch567_lane.sh 26 xcode-26-cirrus WORK
INIX_DOWNLOADS=DL INIX_TOOLCHAINS=TC systemd-run --user --scope -p IOWeight=10 timeout 3600 scripts/xcodeproj-ingest/watch567_lane.sh 27 xcode-27.0-cirrus WORK
python3 -I scripts/xcodeproj-ingest/watch567.py compare --linux WORK/linux --oracle 26=LOG26 --oracle 27=LOG27 \
  --xcode-sdks 26=DL/xcode-26-cirrus/sdks --xcode-sdks 27=DL/xcode-27.0-cirrus/sdks \
  --xcode-version 26=DL/xcode-26-cirrus/meta/version.plist --xcode-version 27=DL/xcode-27.0-cirrus/meta/version.plist \
  --cells ib-watchsimulator,ib-watchos,assets-watchsimulator,assets-watchos --out OUT.json
```

`watch567.py compare --cells` (new) scopes the gate to those cells, the Xcode version settings and the actool probes, and prints the bundle counts. The lipo probes are left out of a scoped compare: their `-create` and `-thin` inputs need Xcode's `MacOSX.platform/Developer/usr/lib/libXCTestSwiftSupport.dylib`, which only the Xcode 27 download keeps (`platform-dev`), and 3.INIX-567 already holds them byte-equal on both Xcodes. Without `--cells` the compare is unchanged.

## 4. Oracle runs

| Run | Xcode | What |
|---|---|---|
| 41066324918 | 26.0 (17A324) | `xcodebuild-oracle.yml` suite `watch567`, round 6 of 3.INIX-567 |
| 41066329951 | 27.0 (27A266a) | the same |
| 41581479383 | 26.0 (17A324) | suite `watch567` again, from main 1f1e59c5, for this row |
| 41581482850 | 27.0 (27A266a) | the same |

The fixtures (`examples/xcodeproj-watch-ib`, `examples/xcodeproj-watch-assets`) and `oracle567.sh` have not changed since #599, so round 6 still applies; the fresh runs confirm it.

## 5. Results

Evidence: `evidence/inix-627/compare-r6.json` (round 6), `evidence/inix-627/compare-fresh.json` (the fresh runs) and `evidence/inix-627/compare-swapped.json` (the control below). `watch567_lane.sh` was checked by rebuilding lane 26 into a fresh work directory: the same 4 equal on run 41581479383.

| Cell | Xcode 26.0 | Xcode 27.0 |
|---|---|---|
| `ib-watchsimulator` | equal | equal |
| `ib-watchos` | equal | equal |
| `assets-watchsimulator` | equal | equal |
| `assets-watchos` | equal | equal |
| total | 4 equal, 0 refused, 0 WRONG | 4 equal, 0 refused, 0 WRONG |
| `XCODE_VERSION_*` | equal | equal |
| actool with Alamofire's command lines | 2/2 byte-equal | 2/2 byte-equal |

The same on the round 6 and the fresh oracles.

- Same paths on both sides (12 for `ib-*`, 10 for `assets-*`). `Base.lproj/Interface.plist` and the WatchKit stub are byte-equal on both lanes.
- The only byte differences are the ones with a reason in `watch567.REASONS`: the two Info.plists (`BuildMachineOSBuild`, compared key by key) and the extension binary (Linux swiftc and ld64.lld).
- The only Info.plist key difference is `BuildMachineOSBuild` (`25F71`), which Xcode alone writes. Every `DT*` key now matches on lane 26.

**Control.** The same Linux bundles with the lanes swapped (lane 26 output against the Xcode 27 oracle and the other way round) give 0 equal and 4 WRONG on each lane, gate `fail`: the six `DT*` keys and the bytes of `WatchApp` and `_WatchKitStub/WK` differ, with no reason. So the compare does see the SDK set, and lane 26 is equal because of the Xcode 26 SDKs, not by accident.

## 6. Limits

- The SDK set is Cirrus Labs' repackaging of Xcode 26.0, trusted by the image digest pinned in `xcode_images.py`, not by an Apple signature (as for every Cirrus tree, 2.INIX-006 section 7).
- The scoped compare leaves out the lipo probes (section 3). A lane 26 run of them would need the Xcode 26 `platform-dev` tree, which nothing here needs yet.
