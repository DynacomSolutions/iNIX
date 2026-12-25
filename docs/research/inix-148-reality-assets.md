# 7.INIX-148: Reality Composer Pro assets without Apple tools

Date 2026-10-18. Verdict: **partial. `.reality` cannot be written on Linux; a plain `.usdz` fallback is built and checked offline. Nothing was loaded by RealityKit.**

## 1. What `.reality` is

Evidence is the Xcode 27.0 MacOSX SDK link stubs (`CoreRE.tbd`, `RealityIO.tbd`); no framework binary and no sample file was available, so internals are inferred from exported symbol names only.

- It is **not USDZ**. CoreRE exports a `RERealityFile*` family (`RERealityFileGetRealityFileHeader`, `...GetMajorVersionNumber`, `...GetOriginPlatform`, `...GetTargetPlatform`, `...CopyConfigurationSetNames`, `...GetAssetDescriptorWithLabel`) and a `RERealityArchive*` family (`ArchiveFromDirectoryWithEnvelope`, `CopyEntryNames`, `CreateDataByReadingEntry`, `UpgradeToEnvelopeV`). So it is a versioned, enveloped archive with a header, named entries, per-asset GUIDs, labels and dependency lists, and per-platform and per-OS-version availability (`REAssetIsAvailableForRealityFileVersion`).
- Entries are RealityKit runtime assets (meshes, textures, materials with a shader-graph archive via `REMaterialAssetGetShaderGraphArchive`, component data), compiled from USD by `RealityIO` (`ImportSession`, deployment-target aware, with compatibility faults per prim path). USD is the input, not the payload.
- `realitytool` is not in the XROS, XRSimulator or MacOSX platform trees (they hold SDKs only) and is not on Linux. The producer is a closed Apple stack (RealityIO, CoreRE, Metal for shader graphs).

## 2. Can OpenUSD on Linux produce a loadable `.reality`?

No. OpenUSD (`usd-core` 26.8 from PyPI, Python 3.14, tested) reads and writes `.usda`, `.usdc` and `.usdz`. It has no RealityKit schema export and no CoreRE envelope. Writing a `.reality` by hand would mean reimplementing an undocumented, versioned binary format that RealityKit validates; not attempted. Any attempt needs a Mac oracle (section 4).

## 3. Fallback: plain USDZ

RealityKit loads USD at runtime (`Entity(contentsOf:)`, `Entity(named:in:)` accept `.usd`, `.usda`, `.usdc`, `.usdz`, and `.reality`); the load converts through the same RealityIO import on device. This is Apple's documented public API behaviour, not tested here.

`scripts/reality/usdz.py` (stdlib only) packs a root layer plus siblings into a USDZ (stored, 64-byte aligned, root layer first) and checks the same rules. Limits: no dependency walk (siblings are passed by hand), no layer flattening, no texture or shader-graph handling, no ARKit compliance check (the PyPI wheel has no `usdchecker`).

Checks run:

```
python3 -I scripts/reality/usdz.py --self-test            -> results [True, True, True, True, True, True]
<usd-core venv>/bin/python -I scripts/reality/usdz.py --self-test   -> 7 True (adds Usd.Stage.Open, defaultPrim "Root")
python3 -I scripts/reality/usdz.py pack Scene.usdz examples/visionos-lab/Assets.rkassets/Scene.usda ; ... check Scene.usdz -> ok
usd-core: Usd.Stage.Open(Scene.usdz) traverses /Root and /Root/Ball
```

The offline cell `reality-usdz-selftest` (manifest) runs the self-test on any host; OpenUSD cross-check runs only if `pxr` is importable.

## 4. What a Mac oracle run must compare

On a macOS VM job (`workflow_dispatch`, output between markers): run `realitytool` (via `xcrun`) on `Assets.rkassets`; record the `.reality` size, header and `RERealityArchive` entry names; load both the `.reality` and the packed `.usdz` with `Entity(contentsOf:)` and compare the entity hierarchy (`Root/Ball`, sphere radius 0.08). A byte-level diff of a Linux-written `.reality` is only meaningful once the format is understood. Tracked by 7.INIX-249.

## 5. Gaps

| Gap | Row |
|---|---|
| Mac oracle run: compile `.rkassets` with `realitytool`, dump the archive entry names and header, load both outputs | 7.INIX-249 |
| Ship the packed USDZ in the visionOS lab bundle (assembler resource step) and extend the inventory row `reality-assets` from `not-run` | 7.INIX-250 |
| Shader graph materials and Metal | 4.INIX-107, 4.INIX-127 |
| Loading on device or simulator | not run anywhere |
