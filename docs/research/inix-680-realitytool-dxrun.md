# 10.INIX-680: realitytool and RealityKit load under dxrun

Goal: run the checks of `.github/workflows/reality-oracle.yml` (realitytool compile, `.reality` inspect, USDZ pack, RealityKit load) on Linux
under dxrun, so that the workflow can leave `RETAINED` in `scripts/ci/no_mac_runners.py`.

Result: compile, inspect and USDZ pack are covered. RealityKit load is still refused, so reality-oracle.yml stays in `RETAINED`. `RETAINED`
exists only on open PR #743 (branch inix-595), not on main, so this row does not edit it.

All work was black-box: no Apple binary was disassembled, decompiled or patched. Backtrace addresses were mapped to images with the text
map `System/Library/dyld/dyld_shared_cache_arm64e.map` only.

## 1. Root and commands

Root: the macOS 26.6.2 Data volume plus Xcode 27 from the Cirrus tart images, built with `scripts/darwinuser/sysvol.py many` from
`scripts/darwinuser/root/data.txt`. This row adds to data.txt:

- `closure .../Xcode_27.app/Contents/Developer/usr/bin/realitytool $ROOT`
- the three `Platforms/{MacOSX,iPhoneOS,XROS}.platform/Library/Developer/AssetRuntime` trees (section 2).

Compile, per platform `xros`, `macosx`, `iphoneos`:

    DXRUN=/var/tmp/inix-680/bin/dxrun DXROOT=/var/tmp/inix-680/root sh scripts/darwinuser/run.sh 900 \
      /Applications/Xcode_27.app/Contents/Developer/usr/bin/realitytool compile examples/visionos-lab/Assets.rkassets \
      --output-reality out-<p>/Scene.reality --platform <p> --deployment-target 26.0

Inspect and compare:

    python3 -I scripts/reality/reality680.py inspect out-xros/Scene.reality > dxrun-xros.txt
    python3 -I scripts/reality/reality680.py compare dxrun-xros.txt docs/research/evidence/inix-249-oracle.txt

## 2. Finding: the agent's environment comes from RuntimeEnvironment.plist

realitytool hands the compile to `realitytoolAgent-AssetRuntime`. It builds that agent's environment from
`Platforms/<P>.platform/Library/Developer/AssetRuntime/RuntimeEnvironment.plist` (the same file for MacOSX, iPhoneOS and XROS). The plist adds
`DYLD_FRAMEWORK_PATH` and `DYLD_LIBRARY_PATH` entries under `$(HOST_TARGETED_PLATFORM_PATH)/System/AssetRuntime/...`, including `usr/lib/usd`.

Without the file in the root:

- the macosx and iphoneos agents failed to load `libusd_ms` ("Failed to find '/AssetRuntime/' in DYLD_LIBRARY_PATH");
- xros fell back to spawning through CoreSimulator, which fails with no simulator service.

With the file, all three platforms compile locally on the host AssetRuntime. No simulator is needed.

## 3. Compile results

All three compiles exit 0 and write a 98943-byte `.reality`, the same size as the Xcode 26 Mac oracle (`inix-249-oracle.txt`, sha256
`cbf699a4…5225`). Captures: `docs/research/artifacts/inix-680/dxrun-{xros,macosx,iphoneos}.{reality,txt}`.

| field | dxrun (Xcode 27) | oracle (Xcode 26.0, Mac) | class |
|---|---|---|---|
| entry names, order, methods | same | | EQ |
| Mesh_0.compiledmesh csize/usize | 92020/317861 | 92020/317861 | EQ |
| Scene_0.compiledscene | 372/561 | 385/577 | EQ-VERSION |
| Material_0.compiledmaterial | 334/308 | 332/306 | EQ-VERSION |
| header.json minVersion, targetPlatform, metadata, id | same | | EQ |
| frameworkVersion | 453.7.5 (xros), 453.2.1 (iphoneos), 453.1.1 (macosx) | 403.0.26.7.7 | EQ-VERSION |
| originPlatform | RealityFilePlatformMacOS | RealityFilePlatformVisionOS | EQ-VERSION |
| assetMap.json | adds GUID, externalSource, typeName | | EQ-VERSION |

`compare` for xros: `EQ=16 EQ-VERSION=13`, no DIFF. macosx and iphoneos give the same (checked by the selftest).

Run-to-run: two xros compiles on one host (`dxrun-xros.txt`, `dxrun-xros-run2.txt`) have identical compiled payloads and differ only in the
assetMap GUIDs (224 bytes), so the archive sha256 differs per run. Byte equality with the oracle is therefore impossible in principle,
quite apart from the Xcode version. `originPlatform` is MacOS because the agent runs on the host AssetRuntime (section 2).

Cells (`scripts/runner/manifest.json`, offline, platform visionOS):

- `reality-dxrun680-selftest`: `reality680.py selftest` (inspect reproduces the captures; no DIFF against the oracle; GUID-only run
  variation; mutated mesh size, minVersion and prim path are DIFF).
- `reality-dxrun680-compare`: `reality680.py compare dxrun-xros.txt inix-249-oracle.txt`.

## 4. dxrun fix: 16 KiB page tails

Darwin arm64 pages are 16 KiB, the host's 4 KiB. Past the end of a mapped file Darwin reads zeros to the end of the 16 KiB page; Linux
raises SIGBUS from the next 4 KiB page. swift-frontend (building the loader, section 6) read a word past the end of the Combine and
RealityKit `.swiftmodule` files and got SIGBUS at a 4 KiB boundary. `zero_tail` in `scripts/darwinuser/dxrun/bsd.c` backs that tail with
anonymous zero pages in both `mmap` paths.

## 5. Xcode 26 gap

The oracle uses Xcode 26.0. Under dxrun Xcode 26's realitytool:

- exits 70 without the platform Info.plists (fetched);
- then segfaults (rc 139) after CoreSimulator fails, for xros and macosx. The root's `/Library/Developer/PrivateFrameworks/CoreSimulator`
  is Xcode 27's, and the tool expects service 1171.7.
- Xcode 26 has no `XROS.platform/System/AssetRuntime`, so its xros compile needs a visionOS simulator in any case.

Xcode 27 is used instead; the version-dependent fields are classed EQ-VERSION above.

## 6. RealityKit load: refused

The workflow's loader (`work/main.swift`, copy in `artifacts/inix-680/loader-main.swift`) imports RealityKit, calls `Entity(contentsOf:)`
and dumps the tree. Under dxrun:

- swift-frontend compiles it (after section 4) with `-prebuilt-module-cache-path $T/usr/lib/swift/macosx/prebuilt-modules/27.0`, using the
  toolchain's `usr/lib/clang`, `usr/lib/swift/macosx` and `usr/lib/swift/apinotes` trees and a `usr/lib/swift/clang -> ../clang/21` link;
- `ld -arch arm64 -platform_version macos 26.0 27.0 -syslibroot $SDK -lSystem -L $SDK/usr/lib/swift -L $T/usr/lib/swift/macosx -rpath /usr/lib/swift`
  links it (rc 0, 65496 bytes);
- running it on the `.reality` alone, or on the USDZ and the `.reality`, traps (within 4 seconds for the `.reality` alone) with `brk #1` (SIGTRAP, rc 133), right after
  `-[MTLIOAccelServiceGlobalContext init]: IOServiceAddMatchingNotification failed`. Log: `artifacts/inix-680/dxrun-load-reality.txt`.

The trapping pc is in CoreRE, called from RealityFoundation, from `Entity(contentsOf:)`'s async task. RealityKit's loader needs a Metal
device, and the root has no IOAccelerator service, so CoreRE stops at its own assertion before any entity is read. Getting past this needs a
Metal device under dxrun (an IOAccelerator service backed by a host GPU or a software device). That is a separate piece of work, not a
fix within this row.

## 7. Coverage

| reality-oracle.yml check | Linux cell | status |
|---|---|---|
| realitytool compile | dxrun compile (section 3); `reality-dxrun680-compare`, `reality-dxrun680-selftest` | covered (Xcode 27; Xcode 26 gap, section 5) |
| `.reality` inspect | `reality680.py inspect`, `reality-dxrun680-selftest` | covered |
| USDZ pack | `scripts/reality/usdz.py`, `reality-usdz-selftest` | covered |
| RealityKit load | none | refused: CoreRE traps without a Metal/IOAccel device (section 6) |

reality-oracle.yml stays in `RETAINED` until RealityKit load has a Linux cell.

Later: 10.INIX-692 (`inix-692-realitykit-load-dxrun.md`) gave the load a Linux cell (2 EQ, 0 DIFF) and deleted the workflow.
