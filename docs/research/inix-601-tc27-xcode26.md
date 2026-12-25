# 4.INIX-601: Xcode 26 refusals removed (supersedes the refusal list of inix-600)

`tc27 --xcode=26` now reproduces the committed Xcode 26.0 output (TextureConverter 4.0.200200) for **64 of 68 fixture cases and 14/30/102/36/140 of the 14/30/104/37/150 lab cases (gamma, mips, enc, hdr, curves), 0 written and different**. Xcode 27 counts are unchanged (fixtures 68/0/1, labs 14, 30, 104, 36+1 refused, 141+1 refused). Everything below was found in the Xcode 26 binary (public Cirrus image, llvm-objdump) and the committed labs.

## What Xcode 26 does

- **Float to byte** is a 16-bit detour: `byte = round(v * 65535) >> 8`. Every RGBA8 output (gamma, premultiply, mip levels, normal maps) uses it; Xcode 27 rounds `v * 255`. One rule explains the gamma ramps (14 of 14), all 30 mip chains and the one-off ties (`S = 765` of a box average rounds down, 255 and 510 up). ISPC (BC7) gets bytes truncated (`uint8(255 * v)`, NVTT's ColorBlock).
- **Gamma** is NVTT's own `Surface::toLinear/toGamma` (`powf_11_5`/`powf_5_11`, compiled with fused multiply-add: the pinned NVTT is built with `NV_USE_SSE=0` so the scalar fused code runs) and its `toSrgb`/`fromSrgb` with macOS libm's `powf` (the port from INIX-580) and `fmaf` in `toSrgb`. Float input (EXR) is bit-exact: 6 of 6 curves.
- **Premultiply** applies to level 0 only; the chain filters the straight image. **max_extent** halves with the Kaiser mip filter whatever `--resize_filter` says. **wrap_mode** is honoured in the chain (27 ignores it). Box chains use NVTT's `fastDownSample`.
- **Normal maps**: `n = normalize(2c - 1)`, `c = n * 0.5 + 0.5` (float, `x*x + y*y + z*z`), no `com.apple.image.normalMap` key; BC3 normal maps equal. **RGBM** is the same `ConvertToRgbm` as 27.
- **Compressors**: BC4/BC5 NVTT, EAC_R11 etc2comp, BC1 at Highest `compressor=STB` (stb_dxt in HIGHQUAL mode), BC7 by ISPC on truncated bytes. BC1 chains are fed the unclamped Kaiser levels (cmp-BC1 on swatch.png equal); NVTT BC7 is fed the same and **aborts** (assertion, no file) on a level with a channel outside [0, 1]: the four BC7 fixtures `cmp-BC7`, `-highest`, `-linear`, `-srgb` have 0-byte oracle files.
- **Uninitialised memory in the original**: NVTT's `compressDXT5A` reads `dst->alpha0/1` before assigning them, and `dst` lies in the block buffer of `BlockCompressor.cpp` (`new uint8[size]`). Apple's builds behave as if it were zero; `build.sh` patches a copy of the pinned NVTT to allocate it zeroed (`new uint8[size]()`) in both releases. That made BC4/BC5 equal in 26 (it was 2 bytes of `lab-noise64-BC5`). A first version zeroed only `alpha0/1` and only for `--xcode=26`: in 27 mode the output then followed the heap layout, and on the Intel runners (Xeon W-2145, <ci-node>/<ci-node>) `lab-normal-BC5` (6 bytes of level 2) and `lab-c-BC4-NVTT` (2 bytes of level 3) differed depending on the input path length (CI on PR #608: enc 102 equal, 2 differ; Xcode 26 enc 1 differ); a random-filled buffer reproduces it on AMD, a zeroed one gives 104 and 102 equal at every path length tried.

## Still refused, with the cause

1. Crash cases (Apple wrote no file): BC4/BC5 with `--srgb_format` (SIGSEGV, 8 curves cases), BC7 NVTT with an out-of-range level (4 fixtures, `lab-smooth100-BC7`).
2. BC1 at Highest with a 1x1 mip level (`lab-q-BC1-Highest`, `lab-a-BC1-Highest`): levels 0 to 5 are equal with stb_dxt HIGHQUAL, the single-pixel level writes other endpoints (2 bytes); not found.
3. BC1 with alpha at Fastest (`lab-a-BC1-Fastest`): the binary reads uninitialised stack for the colour indices (INIX-582), not reproducible.
4. BC7 RGBM with a channel above 8 (`lab-rgbm-BC7`): 6 BC7 blocks differ in both releases, an encoder tie.

## The Wine route is deleted

No gate needs it: `scripts/metal-wine/texture27.py` and its runner cell are removed, and `standin.py` runs `TextureConverter` through tc27 only (`INIX_TC27`, `INIX_TC27_XCODE`, default 26); the Windows TextureConverter.exe is not started any more. `textures.py` (the crash guard, kept for the INIX-232/428 evidence scripts) is no longer on the TextureConverter path.
