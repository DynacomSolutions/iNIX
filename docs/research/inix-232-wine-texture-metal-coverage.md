# 4.INIX-232: wider TextureConverter and Metal tool coverage under Wine, wired into the pipeline

Verdict: pass for everything Wine can do, with one tool that cannot work. TextureConverter 4.0.200200 under the offline Wine of 4.INIX-168 and 4.INIX-169 compresses HDR (BC6U, BC6S, ASTC HDR) from Radiance HDR and OpenEXR, takes KTX2 and DDS inputs, handles non-power-of-two and 1536 by 1024 images, normal maps, `--build_mips`, alpha, gamut, gamma, mipmap-filter and flip options, and every output is read back and checked. Seven more Metal tools do real work (`metal-as`, `metal-opt`, `metal-lld`, `metal-strip`, `metal-objcopy`, `metal-binary-perf`, `metal-dsymutil`). `metal-tt` runs but cannot emit a GPU image (section 4). A new guard refuses the compressor and format pairs that crash the tool, and TextureConverter is now a stand-in in the developer directory, called from `scripts/metal-wine/pipeline.py`. Nothing was compared with `texturetool` (4.INIX-231) and nothing was loaded on Apple hardware (4.INIX-126).

Evidence: `docs/research/evidence/inix-232-evidence.json`; run record `docs/research/artifacts/inix-232/manifest.json` with every output up to 200 KB beside it (the 1536 by 1024 textures are recorded by hash and size only); end-to-end log `docs/research/artifacts/inix-232/e2e-textures.log`.

## 1. Setup and how it is checked

Same cache, prefix and `unshare -U --map-user=UID -n` wrapper as 4.INIX-169, so the parallel calls and the 20 s kept-alive Wine server of 4.INIX-200 apply (the run uses six calls at once). `scripts/metal-wine/run_232.py` generates its own inputs (`texture.py`: PNG, Radiance HDR, OpenEXR float and half, a KTX2 writer), runs all cases and checks them in `verify`, which works offline from the manifest and the kept files. `tools232_selftest.py` (runner cell `metal-wine-232-selftest`, so it runs in `ci.yml`) re-verifies the committed record, proves six kinds of tampering are caught, and checks the guard against every recorded row.

Checks that do not trust the tool's own decoder:

- level sizes of every KTX2 against the block arithmetic (BC6H and ASTC HDR families were added to the table);
- `--flip_y` and `--flip_x` outputs equal the mirrored plain conversion, pixel for pixel;
- `--build_mips` from seven PNGs: every level equals the input image of that size;
- the three mipmap filters give three different level chains;
- HDR: BC6U and ASTC HDR textures are decompressed to 32-bit float and compared with the generated ramp (red 0 to 8, green 0 to 2, blue 0.5). The worst error is 0.28 for BC6U, 0.38 for ASTC 4x4 HDR and 1.25 for ASTC 6x6 HDR on the red channel; green and blue stay within 0.16. The bounds in `run_232.py` are 0.5 (1.5 for 6x6) and 0.25.

## 2. Compressor and format matrix

All six compressor settings by 43 format names (the 42 formats of the help text plus `PVRTC1_4bpp` and `BOGUS`), 258 runs, in `manifest.json`:

| Compressor | Formats that work | Everything else |
|---|---|---|
| ARM | 14 ASTC sizes, 14 ASTC HDR sizes (28) | exit 5 |
| ETC2COMP | EAC_R11, EAC_RG11, EAC_RGBA8, ETC2_RGB8, ETC2_RGB8A1 (5) | exit 5 |
| ISPC | ASTC 4x4 to 8x8 (8), BC1, BC3, BC4, BC5, BC6U, BC7, ETC2_RGB8 (15) | exit 5; no HDR ASTC, BC2, BC6S, EAC |
| NVTT | BC1 to BC5, BC6S, BC6U, BC7, EAC_R11, EAC_RGBA8, ETC2_RGB8 (11) | exit 5; no EAC_RG11, no ETC2_RGB8A1, no ASTC |
| STB | BC1, BC3, BC4, BC5 (4) | exit 5 |
| Auto | 41 of 43 (picks ARM, NVTT or ETC2COMP) | `PVRTC1_4bpp` and `BOGUS`: exit 5 |

`textures.guard` encodes exactly this table. The self-test requires the guard to refuse each pair that failed and to allow each that worked. Other refusals in the guard, each measured:

- BC7 from a float source (`.exr`, `.hdr`) exits 3 with no message and no file; `--rgbm_encoding` makes it work.
- EXR output exits 0, prints `Error: EXR File format does not support ...` and writes nothing, except `--mode=convert --compression_format=RGBA16 --max_mipmaps=1`, which writes a half-float EXR. `ok_output` therefore also looks for an `Error:` line and a missing or empty file, not only the exit code.
- `--mipmap_filter=Mitchell` is rejected by the tool (Box, Kaiser, Triangle only); the help text lists Mitchell only for resize.
- Several inputs without `--build_array`, `--build_cubemap`, `--build_volume` or `--build_mips` exit 255.
- Decompress: the default decompressor tries the GPU and fails under Wine (exit 255); `--decompressor=NVTT` crashes on ASTC input (exit 5), so use ARM for ASTC and NVTT for BC.
- A KTX 1 (`.ktx`) input cannot be recompressed (exit 255); PNG, KTX2 and DDS uncompressed inputs can.

## 3. Texture cases (`manifest.json`, section `texture`)

| Area | Result |
|---|---|
| HDR | BC6U from `.hdr`, float and half `.exr` (NVTT and ISPC); BC6S; ASTC 4x4, 6x6, 12x12 HDR (vkFormat 1000066000 + size index); RGBA32 and RGBA16 float KTX2; float KTX2 recompressed to BC6U and ASTC HDR. A float source takes the tool through half precision: the float KTX2 differs from the EXR by up to 0.002 near 8.0 |
| Sizes | 100 by 75 (BC7, ASTC 6x6, ETC2): 7 levels, level sizes include partial blocks. 1536 by 1024: BC7 and ASTC 8x8 (`--compression_quality=Fastest`) and BC1 with STB, 11 levels, 2.0 MB, 0.5 MB and 1.0 MB. `--max_extent=32` resizes to 32 by 32. `--resize_round_mode=NextPowerOfTwo` alone left 100 by 75 (observed, not explained) |
| Normal maps | BC5 and ASTC 4x4 with `--normal_map` |
| Mips | `--build_mips` from 7 PNGs equals the inputs level by level; `--max_mipmaps=3` gives 3 levels |
| Alpha, gamut, gamma | `--alpha_mode=Premultiply`, `--alpha_to_coverage`, `--alpha_weight`, `--gamut_in=DisplayP3` and `sRGB`, `--gamma_in/out=sRGB`, `--srgb_format` (BC7 sRGB, vk 146), `--scale_range`, `--crop_uniform_content`, `--rgbm_encoding`: all accepted and the output layout is valid. Their effect on pixel values was not measured, except that `--disable_annotation` is 96 bytes smaller and `--disable_multithreading` is byte-identical |
| Containers | DDS output (RGBA8 and BC6U); KTX2 and DDS inputs recompressed to BC7 and ASTC 6x6 |

## 4. Metal tools used for real work (`manifest.json`, section `metal`)

Input: the 4.INIX-168 `compute-macos-m40` AIR and metallib, `render-macos.air` and `compute-ios.air`.

| Tool | What was done | Result |
|---|---|---|
| `metal-objdump` then `metal-as` | AIR to LLVM IR text (header lines cut), IR text back to AIR | `rt.air` lists both kernels with `metal-nm`; a binary AIR given to `metal-as` is refused ("expected top-level entity") |
| `metal-opt` | `--O2` AIR to AIR, `-S` text, `-passes=instcombine,simplifycfg -S` | both kernels survive; an unknown pass name is refused |
| `metal-lld` | `--macos_version_min 26.0` AIR to a macOS metallib; two AIR files into one library; `--ios_version_min 26.0` for iOS (17.0 is too old for AIR 2.8: the file is ignored with a warning); `--compress-sections`; `--create-static-library`; no version flag | libraries parse with our MTLB reader, header platform macOS 26 or iOS 26, functions from both inputs; without a version flag (or with a target older than the AIR file) the tool exits 0, prints `ignoring file ..., file AIR version (2.8) is bigger than the one of the target`, and writes a library with no functions, so a caller must check the function list |
| `metal-strip` | `-S`, `--compress-sections=all` | functions kept |
| `metal-objcopy` | `--compress-sections`, `--output-target=irobject` (metallib to AIR), `--keep-symbol=add_arrays` | the kept-symbol file has only `add_arrays` |
| `metal-binary-perf` | `--module-load`, `--reflection-load`, `--script-load` on a metallib | prints the three timing tables; an AIR file is refused ("bad magic number") |
| `metal-dsymutil` | `--version`; `--dump-debug-map` on AIR | version prints; AIR is "not recognized as a valid object file" (it wants Mach-O with DWARF) |
| `metal-tt` | `-h`; translate to `applegpu_g14g` | help prints; translation fails: `air-nt.exe: error: plugin '.../wrapper-nt.dll' cannot emit image`, `applegpu-nt.exe command failed`. The GPU back end (`applegpu-nt`) needs the Apple GPU plugin, which the Windows package leaves as a stub. Recorded as an expected failure, not a pass |

## 5. Pipeline

- `scripts/swiftbuild/standins/TextureConverter.py` and a `TextureConverter` launcher in the developer directory (`make_developer_dir.py --standins`, with the Wine, installer, cache and 7-Zip settings baked in). It runs `textures.guard`, then the offline Wine run, then `ok_output`; a refusal prints `TextureConverter: error: ...` and exits 1 without starting Wine.
- `scripts/metal-wine/pipeline.py --texture-format F --texture-out DIR [--texture-arg=--normal_map] SRC...` (and `build_textures()` as a library) writes one KTX2 per source, in parallel, and re-checks the level sizes. This is the harness route for the 5.INIX-026 style media probes and the 4.INIX-022 asset work; Swift Build itself has no texture task to hook, so no `swbuild` run applies.
- `scripts/metal-wine/e2e_textures.sh` (BC7 including a non-power-of-two image, ASTC 6x6, BC6U from EXR, ASTC 4x4 HDR from HDR, BC5 normal map; three refusals; all Wine runs offline) passes: see `e2e-textures.log`.

## 6. Limits and gaps

- No `texturetool` oracle (4.INIX-231), so output is checked structurally and by decoding, never against Apple's macOS bytes.
- `metal-tt` cannot translate AIR to a GPU binary under Wine; `applegpu-nt`, `amdgpu-nt` and `intelgpu-nt` were not run for real work either.
- Option effects (gamut, gamma, alpha modes) are accepted and produce valid files, but their numeric effect on pixels was not measured.
- No texture goes into an `.app` bundle or asset catalogue yet: that needs a Swift Build task or an actool integration (follow-up INIX-409).
- Nothing was loaded by a Metal device (4.INIX-126). Wine use still needs the licence review noted in 4.INIX-168.
