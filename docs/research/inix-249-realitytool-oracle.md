# 7.INIX-249: Mac oracle for `realitytool`

Date 2026-10-22. Verdict: **`realitytool` is in Xcode 26.0 and compiled `Assets.rkassets` to a `.reality`. RealityKit loaded the `.reality` and the plain USDZ (7.INIX-148) with the same hierarchy.** Run on the macOS VM (Xcode 26.0, build 17A324, macOS 26.0). It is a VM without a GPU, not a device. No Xcode 27 or visionOS 27 runtime was needed.

Workflow `.github/workflows/reality-oracle.yml`, runs 39648634892 (compile), 39657237172 (load, entry headers), 39670291806 (header.json and assetMap.json). Compile and load output is identical across runs.

## 1. Tool

`/Applications/Xcode_26.app/Contents/Developer/usr/bin/realitytool`, subcommands `create-schema`, `compile`, `image`. Command that worked:

```
xcrun realitytool compile examples/visionos-lab/Assets.rkassets --output-reality out/Scene.reality --platform xros --deployment-target 26.0
```

Exit 0. stderr only `IOServiceMatchingfailed for: AppleM2ScalerParavirtDriver` (no GPU in the VM). Other options: `--schema-file`, `--derived-data`, `--use-metal {true,false,auto}` (default false), `--reduced-texture-file-size`. Platforms: appletvos, appletvsimulator, iphoneos, iphonesimulator, macosx, xros, xrsimulator.

## 2. The `.reality` file

98943 bytes, sha256 `cbf699a42452a775eda3ff68b6c122a768a0e27a718b337ce85fa70b11db5225`. It is a zip-shaped container (`PK\x03\x04` local headers, 64-bit-style version 0x2d), but `unzip -l` cannot list it: it prints only a `RAD` banner, and `file` reports compression method 0xffff8063. Entries, in file order:

| Entry | Method | Compressed | Size |
|---|---|---|---|
| `assets/Scene_0.compiledscene` | 0x8063 | 385 | 577 |
| `assets/Material_0.compiledmaterial` | 0x8063 | 332 | 306 |
| `assets/Mesh_0.compiledmesh` | 0x63 | 92020 | 317861 |
| `assetMap.json` | stored | 692 | 692 |
| `header.json` | stored | 224 | 224 |
| `.align/` | stored | 0 | 0 (padding via extra field) |

Each local header has a 56-byte extra field. Methods 0x63 and 0x8063 are private (probably a chunked codec, entries show a `CHNK` marker and `cCA01` tag); not decoded.

`header.json` (verbatim):

```
{"versionInfo":{"id":"com.apple.RealityKit","frameworkVersion":"403.0.26.7.7","originPlatform":"RealityFilePlatformVisionOS"},"minVersion":15,"metadata":{},"targetPlatform":"RealityFilePlatformAll","restrictedSeedVersion":0}
```

`assetMap.json` (first 692 bytes were stored; the log line was cut after `"certifiedFreeOfChangeSceneActions":true,`): one scene `Scene_0.compiledscene` named `Scene.usda`; three assets: the scene (internalDependencies [1,2]), the material and the mesh, both with metadata `cdm:primpath` and `Engine/RE-debugName` = `/Root/Ball`.

## 3. Loading (`Entity(contentsOf:)`, VM, no GPU)

Both loads succeeded and printed the same shape; `visualBounds` extents 0.16 x 0.16 x 0.16 (radius 0.08):

```
Scene.usdz:    ""   > Root > Ball [ModelEntity, model=true]
Scene.reality: Root > Root > Ball [ModelEntity, model=true]
```

Difference: `.reality` load returns an entity named `Root` that wraps the prim `Root`, so the path is `Root/Root/Ball`. The USDZ returns an unnamed wrapper, so `Root/Ball`. Compare by the inner `Root/Ball`.

## 4. Decision: is a Linux `.reality` writer worth attempting?

Not yet. The container is readable (zip-like, JSON header and asset map, stored), but the three payloads are compiled runtime assets in private codecs (scene, material, mesh) with an unknown chunk format. A writer would need those reverse engineered, plus per-OS `minVersion` rules. The plain USDZ already loads with the same hierarchy, so 7.INIX-250 should ship the USDZ. A byte-level oracle for a future writer now exists (hash above, `evidence/inix-249-evidence.json`).

## 5. Gaps

- Only one tiny scene (a sphere with default material); no textures, shader graphs or custom components were compiled.
- Codecs 0x63 and 0x8063 not decoded; asset map tail beyond `certifiedFreeOfChangeSceneActions` not captured.
- Loaded on a GPU-less macOS VM, not a device or visionOS simulator; rendering was not checked.
- Xcode 27 `realitytool` not run (not needed to answer the row).
