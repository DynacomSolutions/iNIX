# 4.INIX-170: TextureConverter and the Metal binary tools under Wine

Verdict: pass. Apple's `TextureConverter.exe` (4.0.200200) and twelve of the Metal binary tools from Metal Developer Tools 6.2 for Windows run under the same offline Wine 11.19 as 4.INIX-168 and give correct results on x86-64 Linux. Textures compress to valid KTX2 in ASTC, BC and ETC2/EAC formats; the library tools list, disassemble, pack, thin, link and extract. Two input shapes crash or are refused (section 4). No Apple oracle for textures exists, so texture output is checked structurally and by decoding, not byte for byte. Nothing was loaded on Apple hardware.

Evidence: `docs/research/evidence/inix-170-evidence.json`, generated from a clean commit by `scripts/metal-wine/make_evidence_170.py` (it re-runs the chain and requires the committed artifacts to be reproduced byte for byte, except the two dynamic libraries). Run record: `docs/research/artifacts/inix-170/manifest.json` with every output beside it.

## 1. Setup

Same installer, unpacked tree and Wine as 4.INIX-168 (see `docs/research/inix-168-metal-wine.md`; the installer is the owner's copy, never committed). `scripts/metal-wine/run_tools.py` starts every tool as `systemd-run --user --scope` (8 GB soft, 12 GB hard memory) around `unshare -U --map-user=$(id -u) -n timeout 240 wine <launcher>`: a user and network namespace with only a down loopback interface, no sudo. The Wine prefix was a copy of the 168 one so that the `m:` drive link used for recorded source paths did not disturb other work. Paths are relative to the work directory: TextureConverter fails on a mixed `Z:\` plus POSIX path.

`texture.py` is a standard-library helper: deterministic PNG writer, KTX2 reader and layout check, an independent BC1 decoder, PSNR. `tools_selftest.py` (manifest cell `metal-wine-tools-selftest`, offline) re-checks the committed run and that tampering is caught.

## 2. TextureConverter

Inputs are two generated 64 by 64 8-bit PNGs (an opaque RGB gradient and an RGBA gradient). A cold first start takes about 25 s; later runs 3 to 20 s. `TextureConverter.exe --help` lists compressors (ARM, ETC2COMP, ISPC, NVTT, STB), output formats DDS, EXR, H, KTX and KTX2, and five modes (Compare, Compress, Convert, Decompress, Examine); with no `--compressor` it picks one (ARM for ASTC, NVTT for BC and ETC2 in this run).

| Case | Result |
|---|---|
| ASTC 4x4, 6x6, 8x8, 12x12 (ARM); 4x4 with `--compression_quality=Fastest`; 4x4 with ISPC; 4x4 with alpha | valid KTX2, vkFormat 157 to 183 family, 7 mip levels, level sizes equal the block arithmetic; PSNR after the tool's decompressor 43.7, 40.9, 37.6, 29.7, 42.3, 46.4 and 47.4 dB |
| BC1 (NVTT, ISPC, STB), BC3, BC4, BC5, BC7, BC7 `--srgb_format`, BC7 with `--max_mipmaps=1` | valid; BC1 PSNR 38.7, 38.5, 38.5 dB; BC7 45.6; BC3 alpha, BC4 and BC5 exact on a linear ramp |
| ETC2 RGB8 (NVTT and ETC2COMP), ETC2 RGB8A1, EAC R11, RG11, RGBA8 | valid; PSNR 48.7 to 51.9 dB, EAC RGBA8 exact |
| `--build_cubemap` (6 faces), `--build_array` (2), `--build_volume` (2 slices) | KTX2 with 6 faces, 2 layers, depth 2 and correct level sizes |
| `--mode=convert --compression_format=RGBA8` | 8-bit RGBA KTX2, pixels equal the PNG |
| BC7 as `.ktx` and as `.dds` | KTX 1.1 and DDS magic; sizes 5756 and 5636 bytes |
| `--mode=examine`, `--mode=compare` | prints size, format and compressor settings; compare prints RMS, MSE and PSNR and exits 255 when the images differ |
| Second run of ASTC 4x4, BC1, BC7, ETC2 RGB8 | identical bytes |

Checks that are independent of the tool: the KTX2 header and level index are read by our own parser and the level byte lengths are compared with the block arithmetic for every file; BC1 level 0 is decoded by our own decoder and compared with the source (PSNR at least 30 dB, measured by the self-test from the committed file). The other PSNR figures use the tool's own decompressor and prove a round trip, not that Apple's runtime would accept the data. Decompression to RGBA8 only gives RGBA8 for four-channel sources; BC4, BC5, ETC2 RGB8 and EAC R11 and RG11 decode to 1, 2 or 3 channels whatever `--decompression_format` says, and the checker handles that.

`--format=RGBA8` is not an output format: it set a float working format and produced `R32G32B32A32_SFLOAT` (vk 109). The uncompressed output formats are selected with `--compression_format=RGBA8`.

## 3. Metal binary tools

Input: the 4.INIX-168 `compute-macos-m40` AIR and metallib (two kernels). All outputs are in the run record.

| Tool | What was run | Result |
|---|---|---|
| `metal-nm` | metallib, AIR, archive, packed library | both kernels listed with `T`; AIR shows `U air.wg.barrier` |
| `metal-objdump` | `-d` on AIR and metallib | LLVM IR with `target triple = "air64_v28-apple-macosx26.0.0"`; metallib shows `MODULE_LIST`; `--build-table` and `--file-headers` refuse a metallib ("only supported for Mach-O" / "Invalid/Unsupported object file format") |
| `metal-readobj` | `--file-header`, `--symbols` | MTLB header with platform macOS 26.0, `FileSize` equal to the real size, `METALLIB_EXECUTE` or `METALLIB_DYLIB` |
| `metal-vtool`, `metal-size`, `metal-lipo -info`, `metal-config --version` | | platform MACOS 26; section sizes; `air64_v28`; 32023.850 |
| `metal-libtool` | `--static` and `--dynamic` | static: an ar archive that `metal-ar t` and `metal-nm` read; dynamic: an MTLB dylib with both functions; the output differs on every run (a random UUID and hashes), so it is not hashed in the record |
| `metal-pack` | `-stats` on the dylib | writes a valid library (4788 bytes against 4740) with both functions and prints a module table; an executable-type metallib is refused ("cannot find private metadata") |
| `metal-package` | `--all-fallbacks`, `--thin` | prints the GPU fallback chain (`applegpu_g5p: applegpu_g4g`); `--thin` writes the library and exits 2 with "thinned binary only contains AIR architectures" |
| `metal-link` | two AIR files; the same AIR twice | linked AIR written; duplicates are refused ("symbol multiply defined") |
| `metal-source` | `metal -frecord-sources`, `metallib`, `--extract=raw` | the original `compute.metal` comes back byte for byte, with `metal-options.txt` and the working directory (the `m:` drive path) |

`--version` or `--help` also ran for `metal-as`, `metal-dsymutil`, `metal-lld`, `metal-objcopy`, `metal-opt`, `metal-binary-perf`, `metal-nt`, `metal-ranlib`, `metal-strip`, `metal-tt` and the GPU back ends `applegpu-nt`, `amdgpu-nt`, `intelgpu-nt` (all exit 0), but nothing more was done with them (4.INIX-232). `metal-opt` waits on standard input when given no file.

## 4. Failures

| Input | Behaviour |
|---|---|
| `--compression_format=BOGUS` | the tool crashes with a null-pointer page fault (exit 5) instead of an error message |
| `--compressor=STB --compression_format=ASTC4x4` | same crash: STB cannot do ASTC and the tool does not check |
| missing input file | `Error: File nope.png error (read) 2`, exit 255 |

A pipeline must therefore treat any non-zero exit as failure and must not rely on a message; it must also check the compressor and format pair itself. A Vulkan warning ("radv is not a conformant Vulkan implementation") appears on standard error; the run used no display (`DISPLAY` is empty).

## 5. Oracle

`.github/workflows/apple-tools-oracle.yml` has no `texturetool` or Apple TextureConverter step, so no byte comparison was possible. The Windows tool writes KTX2 with its own metadata block (compressor, options and tool version), which `texturetool` on macOS does not necessarily write; an oracle run should therefore compare decoded pixels and block data, not the whole file. Adding the oracle is 4.INIX-231.

## 6. Licence and limits

As in 4.INIX-168: no Apple binary, DLL or header is committed; the repository holds our own generator, scripts, the manifest and the outputs (332 KB of KTX2, DDS, AIR, metallib and archive files produced from our own inputs). The licence grants use "on Windows systems"; whether Wine on Linux counts is not decided here, and redistribution or a hosted service needs legal review.

## 7. Gaps

- No texturetool oracle, so no byte or block comparison with Apple's macOS output (4.INIX-231).
- Only 64 by 64 8-bit inputs: HDR (BC6U, ASTC HDR), EXR, KTX2 and DDS inputs, large or non-power-of-two sizes, normal maps, `--build_mips` and the other alpha and gamut options are untried (4.INIX-232).
- The tools are not called from the build pipeline (texture and asset-catalog processing) and the rest of the launchers were only started, not used (4.INIX-232).
- Nothing was loaded by a Metal device or sampled by a GPU.

Update: the gaps above that concern HDR, EXR, large and non-power-of-two inputs, option coverage, the remaining launchers and pipeline wiring were worked in 4.INIX-232 (`docs/research/inix-232-wine-texture-metal-coverage.md`). The texturetool oracle (4.INIX-231) and loading on a device are still open.
