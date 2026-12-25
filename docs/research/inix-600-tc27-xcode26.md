> Superseded in part by docs/research/inix-601-tc27-xcode26.md (4.INIX-601): most refusals listed here are gone.

# 4.INIX-600: `tc27 --xcode=26`, and the Wine route retired as a gate

`tc27 --xcode=26` writes what Apple's Xcode 26.0 TextureConverter (4.0.200200, macOS 26.5) writes, for every case it can reproduce byte for byte, and refuses the rest with its cause (exit 3, nothing written). The behaviour was read from the Xcode 26 binary of the public Cirrus image (`macos-tahoe-xcode:26`, `Developer/usr/bin/TextureConverter`, disassembled with llvm-objdump; nothing ran on a Mac) and checked against the committed Xcode 26 oracle: the 69 fixture cases (`docs/research/artifacts/inix-528/oracle/tex`) and the five labs (`docs/research/artifacts/inix-584/oracle-xcode26/lab-*`, run 41098514163).

## What Xcode 26 does differently (from the binary and the labs)

- Version strings `4.0.200200` in `KTXwriter` and `TC_Version`.
- The 26 binary has **no `PixelBuffer` class**: gamma, premultiply, RGBM and normal maps are NVTT's own `nvtt::Surface::toLinear/toGamma/toSrgb/toLinearFromSrgb/toRGBM` over `nv::FloatImage` with `nv::powf_11_5`/`powf_5_11`, whose polynomials and table are NVTT 2.1.2's (the same constants as the pinned source). Xcode 27 replaced them (INIX-580). One gamma option on 8-bit input is therefore a different byte table: measured on the 256-value ramp into `gamma_lut26.h`.
- BC4 and BC5 run `compressor=NVTT` (27: ISPC); EAC_R11 runs `compressor=ETC2COMP` (27: NVTT); BC1 at Highest runs `compressor=STB`; BC7 Fastest and `compressor=ISPC` run an older ISPC Texture Compressor release.
- Box mip chains use NVTT's `fastDownSample` (odd rows are averaged in), not the block average of 27.
- BC4/BC5 with `--srgb_format` crash the 26 tool (SIGSEGV, exit 139, no file): tc27 refuses these cases.

## Result against the committed Xcode 26 oracle (equal / refused / different)

Fixtures: **31 / 37 / 0**, 1 without oracle (of 69). Labs: gamma 8/6/0, mips 0/30/0, enc 77/27/0, hdr 32/5/0, curves 24/126/0. The Wine route reproduced 24 of the fixture cases; tc27 reproduces those 24 and 7 more (the three ASTC sizes among them), so every case the Wine route could do, tc27 does.

Refused with a cause (the code says which): premultiply (every non-trivial pixel differs), gamma with compression or chains or float input, mixed gamma curves, `max_extent`, RGBA8 mip chains (the 26 resampler differs in the low bits: 15 percent of the bytes of level 1 and up), compressed chains of images with a varying alpha, a non-power-of-two side and alpha_mode other than Preserve (NVTT BC1/BC7/BC3 levels 1 and 2), normal maps, RGBM, BC4/BC5 (2 bytes of `lab-noise64-BC5`), BC7 by ISPC, BC1 at Highest.

## Consumers switched

`scripts/metal-wine/standin.py` (the `TextureConverter` launcher of the pipelines) now runs `tc27 --xcode=26` when `INIX_TC27` names a built binary. A refused case is an error, not a silent Wine run; `INIX_TC27_WINE_FALLBACK=1` lets Wine take it as a cross-check that no gate needs. `texture27.py` keeps its table check of the committed outputs; its Wine route is no longer a gate. The texture oracle gate (`scripts/texture-native/ci_oracle.py`, CI job `texture-oracle`) compares tc27 with the Xcode 27 and Xcode 26 fixtures and labs (`lab_expect.json`, `cases26.json`).

## Network off

`scripts/ci/texture-inputs.sh` keeps the pinned sources (PINS, fetch.sh layout, `.git` removed) as one registry artefact keyed by their hash; the `texture-oracle` job pulls it and `ci_oracle.py` builds from `INIX_TC27_SRC`. Proven here with the network off (`unshare -rn`): build from the vendored sources and the whole gate (fixtures and labs of both releases) passed, 115 s.
