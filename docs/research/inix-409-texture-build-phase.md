# 4.INIX-409: textures in an app target, and what the TextureConverter options do

Verdict: partial. An app target now converts its textures at build time and the bundle holds the result, for all five platforms, with Swift Build (`swbuild`) and the Wine `TextureConverter` stand-in of 4.INIX-232. The effect of `--gamut_in`, `--gamma_in`, `--gamma_out`, `--alpha_mode`, `--resize_round_mode` and other options on pixel values is measured. The comparison with Apple's own TextureConverter on `mac-vm-apple` is written and dispatched but has not run: the runner pod has no node (section 5). `metal-tt` cannot be made to work under Wine and the reason is now known (section 6).

Evidence: `docs/research/evidence/inix-409-evidence.json`; records in `docs/research/artifacts/inix-409/` (`effects.json`, `quality.json`, `measure.tsv`, `metal-tt-probe.json`, `e2e-texture.log`, `wine-results.txt`, `wine-ktx2-sha256.json`).

## 1. The hook: a "Run Script" build phase

Swift Build has no texture task, so the hook is a shell-script build phase (`com.apple.buildphase.shell-script`) that Swift Build runs as `PhaseScriptExecution`. `scripts/swiftbuild/standins/metal_pif.py --texture A.png [--texture B.exr ...]` adds it to the app target; `TEXTURE_PHASE_SCRIPT` in that file is the script and can be pasted into an Xcode project's phase unchanged.

- Inputs are the sources, outputs are `$(TARGET_BUILD_DIR)/$(UNLOCALIZED_RESOURCES_FOLDER_PATH)/NAME.ktx2`. The script reads `SCRIPT_INPUT_FILE_n` and `SCRIPT_OUTPUT_FILE_n`, so one phase handles any number of textures.
- Format and options are build settings: `TEXTURE_FORMAT` (default `BC7`) and `TEXTURE_FLAGS` (for example `--compressor=ISPC --max_mipmaps=1`). Both are part of what Swift Build hashes, so a change re-runs the phase.
- The script calls `TextureConverter` from `PATH`. Swift Build sets its own `DEVELOPER_DIR` build setting (the host Swift toolchain), so `$DEVELOPER_DIR/usr/bin/TextureConverter` is not found; the stand-in directory is on `PATH` in the e2e run, as for `metal`. A failing run deletes its output (a crash leaves an empty file that would look built).
- Not done: a build rule per file type, and the actool path. Texture sets in `.xcassets` are rejected by the actool stand-in as `unsupported asset type`; what Apple's actool writes for them is not known (section 5).

`scripts/swiftbuild/standins/e2e_texture.sh` builds `examples/metal-pipeline` with `examples/texture-fixtures/odd.png` (100 by 75) and `swatch.png` (64 by 48), checks the bundles and measures. Run: `e2e_texture.sh` with the environment of `e2e_metal.sh`. Result (`e2e-texture.log`, all checks pass, 132 Wine runs all offline):

| Check | Result |
|---|---|
| iOS bundle, each of BC1, BC7 (ISPC), ASTC4x4, ASTC6x6, ASTC8x8, ETC2_RGB8 | `odd.ktx2` and `swatch.ktx2` in the bundle root; level sizes match the block arithmetic; format family as asked; equal to a direct stand-in run apart from one unstable descriptor byte (below) |
| macOS, iOS simulator, tvOS, visionOS | `.ktx2` in `Contents/Resources` (macOS) or the bundle root |
| Unchanged rebuild | no TextureConverter run |
| Source changed | phase runs again, output changes |
| `TEXTURE_FORMAT` BC7 to ASTC6x6 | phase runs again, `vkFormat` 165 |
| `TEXTURE_FLAGS=--max_mipmaps=1 --disable_annotation` | one level |
| Negative: `ASTC4x4` with `--compressor=STB` | build fails with `compressor STB cannot write ASTC4x4`, no `.ktx2` in the bundle |
| Negative: default BC7 (NVTT) on `swatch.png` | build fails (`exit code 3`), no `swatch.ktx2` |
| Negative: no `TextureConverter` in the developer directory | build fails with `command not found` |

Finding: the BC7 NVTT compressor exits 3 with no message on `swatch.png` (flat 8 pixel wide colour blocks) from the second mip level on (`--max_mipmaps=1`, `--compressor=ISPC` and `--compression_quality=Fastest` work). The guard cannot see this (it reads no pixels); the build fails loudly, which is the safe outcome. Finding: in 2 of the 12 builds of one e2e run (`odd.ktx2` of BC1 and of BC7) the flags byte of the KTX2 data format descriptor (offset 15 of the descriptor, the alpha-premultiplied bit, `00` in the build and `01` in the direct run) differed from a direct run of the same command on the opaque RGB `odd.png`; 50 later direct runs (also in parallel) were all identical, and the level data never differed. The tool seems to leave that flag unset sometimes. `texture_measure.py same` compares apart from the descriptor.

### Cost per format (iOS, two textures, 21 051 bytes of PNG)

`measure.tsv`, one build each. Build time is Swift Build with a cold derived data folder; the two stand-in runs add about 3 s to a build of 45 s (47.8 to 48.5 s with textures against 45.1 s without, in the final run; an earlier run varied by 5 s from one format to the next).

| Format | Textures in the bundle | Bundle | PSNR of `swatch.png` (RGB, level 0) |
|---|---|---|---|
| none (baseline) | 0 | 82 318 | |
| BC1 | 8 176 | 90 502 | 47.9 dB |
| BC7 (ISPC) | 15 488 | 97 814 | |
| ASTC4x4 | 15 488 | 97 822 | 68.0 dB |
| ASTC6x6 | 7 760 | 90 094 | 51.0 dB |
| ASTC8x8 | 4 928 | 87 262 | 46.5 dB |
| ETC2_RGB8 | 8 192 | 90 526 | |

(PSNR is of the case compressed by `texture_cases.sh` and decompressed again by TextureConverter's own decompressor; BC7 on `odd.png` is 45.1 dB Fastest, 49.5 dB Production and Highest, 49.9 dB ISPC. `quality.json` has all 18 scored cases.)

## 2. What the options do to pixel values

Cases `conv-*`, `hdr-*` and `resize-*` of `examples/texture-fixtures/cases.txt` convert `swatch.png` (grey ramp, eight flat colours, a colour with an alpha ramp), `odd.png` and `sky.exr` to RGBA8 or RGBA32 float with one level and compare with the plain convert. `effects.json` has maximum and mean differences and 13 probe pixels per case.

| Option | Effect (Wine, TextureConverter 4.0.200200) |
|---|---|
| `--gamut_in=sRGB` | none: output bytes equal to the plain convert |
| `--gamut_in=DisplayP3` | none on the pixels; only the data format descriptor changes (colour primaries byte `01` to `0a`, the DisplayP3 value). No colour conversion. Same for the float EXR |
| `--srgb_format` | pixels unchanged; `vkFormat` 37 to 43 (R8G8B8A8_SRGB) and the transfer byte of the descriptor `01` to `02` |
| `--gamma_in=sRGB` | decodes to linear: grey 128 becomes 55, 64 becomes 13, 32 becomes 3, 252 becomes 249; maximum change 73 |
| `--gamma_in=2.2` | same shape, 56 for 128 (maximum change 72) |
| `--gamma_out=sRGB` | the inverse, encodes: 128 becomes 188, 32 becomes 99 |
| `--gamma_out=2.2` | 128 becomes 187 |
| `--gamma_in=sRGB --gamma_out=sRGB` | identity (0 differences) |
| `--gamma_in=sRGB --gamma_out=2.2` | at most 8 levels from identity |
| `--gamma_out=sRGB` on float EXR | sRGB encode, clamped to 1.0: input 0.127 gives 0.3915 (curve value 0.3914); 1.27 and above give 1.0 |
| `--alpha_mode=Ignore` (default) | alpha forced to 255 |
| `--alpha_mode=Preserve` | alpha kept (0 to 252), colour untouched |
| `--alpha_mode=Premultiply` | alpha kept, colour times alpha: (200, 100, 50) with alpha 64 becomes (50, 25, 12) |
| `--alpha_to_coverage`, `--alpha_reference` | none on a convert to RGBA8 |
| `--scale_range`, `--crop_uniform_content` | none on `swatch.png` (it already spans 0 to 255 and has no uniform border) |
| `--max_extent=N` | halves until the longest side is at most N: 100 by 75 becomes 50 by 37 for 90 and 25 by 18 for 32 |
| `--resize_filter` Box, Kaiser, Mitchell, Triangle | all four give the same 25 by 18 pixels from the smooth gradient `odd.png`; the filters are not told apart by this input |
| `--resize_round_mode` (all seven values) | none. Alone, with `--max_extent=90`, with `--max_extent=64`, with a Box filter and when compressing to BC1: the size stays 100 by 75 (or 50 by 37). The 4.INIX-232 note (observed, not explained) stands: under Wine the option does nothing for 2D PNG input |
| `--mipmap_filter`, `--wrap_mode`, `--disable_annotation`, `--max_mipmaps` | change the file only in the level count, the mip data (three filters, three different chains: 4.INIX-232) and the annotation (`--disable_annotation` is 96 bytes smaller); level 0 pixels of BC1 are the same (42.4 dB) |

`--gamma_in` and `--gamma_out` do what their names say and are inverse; the DisplayP3 gamut is a label, not a conversion.

## 3. Option cases compared with Apple's TextureConverter on macOS

Not run, see section 5. `apple-tools-oracle.yml` has a `mode` input (`tools`, the default and the old behaviour, or `texture`). In `texture` mode a second job runs every line of `examples/texture-fixtures/cases.txt` with the runner's own `xcrun --find TextureConverter` through `scripts/metal-wine/texture_cases.sh` (the same script and the same fixtures that the Wine run uses), prints the tools it finds and the case results, and prints the outputs between markers (`tex.tgz.b64`). `texture_oracle_extract.py LOG OUT` unpacks them and `texture_measure.py compare WINE_DIR OUT/tex` lists, per case, exit codes, byte equality, which KTX2 part differs (header, descriptor, key and value data, levels) and the largest pixel difference. 70 cases (convert option cases, 20 compressed cases, `--mode=examine`).

## 4. The actool texture set probe (same job)

The same job writes three catalogues with a `Wall.textureset` (three guesses at the `Contents.json` keys, because no sample exists in the repository), runs `xcrun actool` for iOS and macOS, and prints the logs, `assetutil --info` of the car and the strings of the AssetCatalogFoundation framework that mention textures. It answers whether Apple's actool takes a texture set at all, which keys it wants, and whether the car holds a compressed texture (and so whether a Linux actool route is worth building). Not run yet.

## 5. Gaps

- **macOS comparison and actool probe.** Run 39847370350 of `apple-tools-oracle.yml` (ref `inix-409`, `mode=texture`) was dispatched at 20:16 UTC and stays queued: the pods `mac-vm-apple-runner-*` are `Pending` with `FailedScheduling`, because the only node they fit (`<mac-host>`, the Apple virtualisation node) is `NotReady`. Two earlier dispatches (queued 19 and 56 minutes) were cancelled to dispatch again with more cases. Nothing from Apple's TextureConverter is recorded here, so no claim is made about how the Wine output compares to macOS. When the node is back, `gh run view 39847370350 --log` feeds `texture_oracle_extract.py` and `texture_measure.py compare` and `make_evidence_409.py --oracle DIR --oracle-run ID` writes `compare.json` into the evidence (follow-up INIX-428).
- **actool path.** Unknown until the probe runs.
- **Runtime.** No Metal device or simulator loaded a converted texture (4.INIX-126); the KTX2 files are read back and checked structurally and by decoding with TextureConverter's own decompressor, not by `MTKTextureLoader`.
- **The hook is a script phase, not a build rule.** A project must list the textures as inputs of the phase (or give a file list); a texture dropped into a folder is not picked up.

## 6. `metal-tt` under Wine

`scripts/metal-wine/metal_tt_probe.py` (runner cell `metal-wine-409-tt-probe`) records the probes in `metal-tt-probe.json`. Result: no way to run it for real work with this package.

- `air-nt.exe` (the translator under `metal-tt`) runs: `--version` prints `AIR-NT 32023.850`, `-archs` lists the Apple, AMD and Intel architectures, `-i` lists the plugins (Apple wrapper, AMD, Intel, the MTLPasses legalizer). `-stop-after metal-script` and `materialize` pass.
- The `translate` stage fails for every back end, with a different text for each: Apple `[AGX] Plugin interface not implemented: AIRNTEmitObject` (and `AIRNTEmitAssembly` for `-S`), then `cannot emit object` or `cannot emit assembly`; AMD (`amdgpu_gfx1030`) and Intel (`intelgpu_icl_1x8x8r7`) load their plugin DLLs and also stop at `cannot emit object` or `cannot emit assembly`. The earlier `cannot emit image` of 4.INIX-232 is the same failure on the metallib route (plus the note `Unsupported function script.`).
- The Apple plugin DLLs export `AIRNTEmitObject`, `EmitExecutableImage` and the rest of the interface, but the Windows build answers each with "not implemented". `+relay`, `+file` and `+loaddll` traces show no missing DLL, file or Wine API on the way: the only misses are the optional `/System/Library/PrivateFrameworks/AGXCompilerCore.framework/EnvVars.txt` (probed dozens of times, never needed) and the Windows runtime DLL names. So the cause is the package, not Wine, and nothing in Wine can fix it. Targets tried: macOS 13, 14, 15 and 26 for g13g, g14g, AMD and Intel; a pre-26 target gets the same stub.
- What stays possible: AIR to AIR/IR work (`metal-opt`, `metal-lld`, `metal-as`), already covered by 4.INIX-232. GPU binary archives (`metal-tt` output) need a Mac.

## Files

- `scripts/swiftbuild/standins/metal_pif.py` (`--texture`, `--texture-flags`, `TEXTURE_PHASE_SCRIPT`, self-test), `scripts/swiftbuild/standins/e2e_texture.sh`.
- `scripts/metal-wine/texture_fixtures.py`, `examples/texture-fixtures/` (inputs and `cases.txt`), `texture_cases.sh`, `texture_measure.py` (`effects`, `quality`, `same`, `compare`, self-test; runner cell `metal-wine-texture_measure-selftest`), `texture_oracle_extract.py` (self-test cell), `metal_tt_probe.py`, `make_evidence_409.py`.
- `.github/workflows/apple-tools-oracle.yml`: `mode` input and the `texture` job.
