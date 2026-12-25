# 4.INIX-231: texturetool oracle

Verdict: `texturetool` does not exist in Xcode 26.0, so no texturetool oracle can be built. The comparison the row asks for was made against Apple's `TextureConverter` 4.0.200200 in 4.INIX-428, and that is the oracle. No new workflow mode and no new script were added: a mode that runs a missing tool would only repeat the failure below.

## Evidence that texturetool is absent

- macOS VM runner `mac-vm-apple` (macOS 26.0 build 25A354, Xcode 26.0 build 17A324, `/Applications/Xcode_26.app`), run 39847370350 of `apple-tools-oracle.yml` (`mode=texture`, branch `inix-409`; log kept as `docs/research/artifacts/inix-428/mac-job.log`):
  - `xcrun --find TextureConverter` gives `/Applications/Xcode_26.app/Contents/Developer/usr/bin/TextureConverter`.
  - `xcrun --find texturetool` gives `xcrun: error: unable to find utility "texturetool", not a developer tool or in PATH`.
  - `ls .../Developer/usr/bin | grep -i textur` lists `TextureAtlas` and `TextureConverter` only; the same listing of `Toolchains/XcodeDefault.xctoolchain/usr/bin` lists nothing.
- Extracted trees on disk (searched with `find -iname '*texture*'`, SDK `usr/share/man` GL pages ignored):
  - `downloads/xcode-disk-26/sdk-hfstar` (Xcode 26 platform and toolchain layers): no `texturetool`; the only hit outside the SDKs is a clang header.
  - `downloads/xcode-27-cirrus/platform-dev` and `sdks` (Xcode 27.0, 27A266a): nothing.
- The mentions of `texturetool` in the repository are the 4.INIX-170, 4.INIX-232 and 4.INIX-428 notes, and the probe lines in `apple-tools-oracle.yml` and `texture_actool_trace_mac.sh`, none of which find the tool.

## What closes the row

`docs/research/inix-428-texture-oracle.md` compared Wine's TextureConverter with Apple's on decoded pixels and block data, 70 cases: ASTC 4x4, 6x6, 8x8, HDR, BC1 to BC7 and ETC2/EAC. Result: ASTC4x4, ASTC6x6, BC1 and BC5 normal byte-identical, ETC2 and EAC identical but for mip level 3, decoded level 0 equal in most cases, and the key and value data and data format descriptors equal in every case. This covers the three families the row names (ASTC, BC, ETC2).

## Gaps

- The Xcode 27 `usr/bin` and toolchain `bin` are not on disk (only platform and SDK layers were extracted), so `texturetool` in Xcode 27 is unchecked. It is not expected: the macOS 26.0 tool list names only TextureConverter. A future Xcode 27 Mac run would need `xcrun --find texturetool`.
- The 4.INIX-170 PNG outputs in `artifacts/inix-170/` use inputs and options different from the 428 cases (no hash of them matches `wine-ktx2-sha256.json`), so they were not compared; the 428 cases replace them.
- Nothing here was run on the Mac: no dispatch was needed because the earlier run already answers the question.
- No `evidence-v1` JSON was written; the note is the record and no new logic exists.
