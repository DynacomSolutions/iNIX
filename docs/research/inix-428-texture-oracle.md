# 4.INIX-428: Apple's TextureConverter and actool texture sets against the Wine stand-in

Verdict: pass for the comparison and the flag byte, decision for the actool route. Apple's own TextureConverter 4.0.200200 (Xcode 26.0, macOS 26.0, `mac-vm-apple`) ran all 70 cases of `examples/texture-fixtures/cases.txt`. The Wine stand-in matches it byte for byte in 33 of 42 convert cases (the other 9 differ in one pixel by one level, or in the rounding of a float), in the data format descriptor of every case, and in the key and value data of every case; compressed level data matches in 4 of 25 cases and otherwise differs in some mip levels. The unstable descriptor byte of 4.INIX-409 is an uninitialised read in the Windows build and is now normalised by the stand-in. Apple's actool compiles a `.textureset`, with keys now known, but it does not call TextureConverter and its ASTC data is not TextureConverter's.

Evidence: `docs/research/evidence/inix-428-evidence.json`; records in `docs/research/artifacts/inix-428/` (`compare.json`, `flag-wine.json`, `astc-match.json`, `actool-summary.json`, `mac-probe/`, `mac-results.txt`, `wine-results.txt`, `mac-ktx2-sha256.json`, `wine-ktx2-sha256.json`, `e2e-texture.log`, `measure.tsv`). Runs of `apple-tools-oracle.yml` on the macOS VM (all `success`): 39847370350 (`mode=texture`, 4.INIX-409's queued run), 39899561722 (its cases were repeated by the next run and are not in the record), 39900992041, 39908228060, 39910986529, 39913104635 (`texture-probe`), 39915508369 (`texture-trace`).

## 1. Wine against macOS, case by case

`texture_cases.sh` ran on the runner with `xcrun --find TextureConverter` (`/Applications/Xcode_26.app/Contents/Developer/usr/bin/TextureConverter`, version 4.0.200200, the same as the Windows `TextureConverter.exe`) and under Wine with the stand-in; `texture_measure.py compare` lists the result. 94 result lines (70 cases and 24 decodes of the compressed cases).

| Question | Result |
|---|---|
| Exit codes | equal in 93 of 94. The one case that differs is the 4.INIX-409 finding `cmp-BC7` (NVTT, `swatch.png`): Wine exit 3 with no message, macOS exit 134 (SIGABRT) with `NVTT assertion failed "unq <= 255"` in `bc7/avpcl_utils.cpp`, line 106. The compressor aborts on both; the Windows build exits 3. The guard of 4.INIX-232 cannot see it (it reads no pixels) |
| KTX2 header, data format descriptor, key and value data (writer string, `TC_Options`) | equal in all 67 pairs of files, after the premultiplied bit fix of section 2 |
| Convert cases (RGBA8 and RGBA32 float, 42 pairs) | 33 byte-identical: every gamma, gamut, `--srgb_format`, alpha, `--scale_range`, `--crop_uniform_content`, `--resize_filter`, `--resize_round_mode` case and `hdr-base` and `hdr-gamut-p3`. 9 differ: 8 `resize-ext-*` (`--max_extent=90` downsample 100 by 75 to 50 by 37) in **one** pixel by one level (`(181,111,128)` against `(181,111,127)`), and `hdr-gamma-out-srgb` (442 float values, largest difference 6e-8) |
| Compressed cases (25 pairs) | byte-identical: ASTC4x4, ASTC6x6, BC1, BC5 normal map. The other 21 differ in one to six mip levels (level 0 in 10 of them): ASTC8x8, ASTC4x4 HDR, BC3, BC4, BC5 and BC6U (one or two small levels), EAC and ETC2 (level 3), every BC7 case, and every BC1 case on `odd.png` (100 by 75, not a multiple of four; all of them carry one option, so the option and the size are not told apart; the plain BC1 of the 64 by 48 `swatch.png` and BC5 normal on `odd.png` are identical). Decoded level 0 is the same in most (largest difference between the two builds: BC1 on `odd.png` 6/4/6 levels in 34 of 7 500 pixels, BC7 sRGB 3 levels in 228, BC7 ISPC 1 level in 3 188, RGBM BC7 2 levels in 44) |
| Decoded textures (`dec/`) | ASTC4x4, ASTC6x6, BC1, BC5 normal, ETC2 and EAC decode to identical files; the rest follow the compressed data |
| `--mode=examine` | same text; the Windows build writes CR LF line ends |

Reading: the options the build phase of 4.INIX-409 depends on (gamut, gamma, sRGB, alpha, the max extent) behave on macOS as measured under Wine; the numbers of `inix-409-texture-build-phase.md` (section 2) hold for Apple's build. Differences left are floating-point: libm and SIMD in the compressors of the Windows (x86-64) and macOS (arm64) builds, and in the resampling filter of `--max_extent`. Also true of macOS: `--resize_round_mode` has no effect on the sizes 100 by 75 or 50 by 37 (all seven values equal to `None`), and the four `--resize_filter` values give the same 25 by 18 result for the gradient `odd.png`. It is therefore not a Wine defect. Not covered, because the Windows package lacks them: PVRTC, `--gamut_out`, HEIC, TIFF and WebP inputs (the macOS tool lists them in `--help`).

## 2. The flag byte (descriptor offset 15, alpha premultiplied)

In 4.INIX-409 two builds out of 12 wrote `00` where a direct run of the same command wrote `01`. Findings (`flag-wine.json` for Wine, `mac-probe/flag.txt` for macOS):

- Apple's macOS build writes **0** in this bit in 66 of the 68 textures of the 70 cases and **1** only in the two `--alpha_mode=Premultiply` cases; the probe of 24 output path lengths, two formats and a single-threaded run gave 0 every time (`mac-probe/flag.txt`).
- The Windows build under Wine writes 0 or 1 for the same command depending on the environment and nothing else: a run of `swatch.png` to ASTC4x4 gave `000000101111` and `000000100001` over environments padded by 0, 1, 2, 4, 8, 16, 32, 64, 128, 256, 512 and 1024 bytes (two runs). The same command is stable while the environment is unchanged, so the build step of 4.INIX-409 (an environment with the build settings) and the direct run (another environment) differed. It also followed the way the input was named: `examples/texture-fixtures/swatch.png` gave 0 and the absolute path of the same file gave 1. Convert mode, `odd.png` and `swatch.png` alike showed it, and the direct runs of an unchanged command were stable.
- A value that changes with the size of the environment and the spelling of a path, and with no option but `--alpha_mode`, reads memory that nobody set: the Windows build does not write the bit when the source is not premultiplied and the descriptor buffer is not cleared. The two results measured with `WINE_HEAP_ZERO_MEMORY=1` and with the image file execution option `GlobalFlag` 0x20 and 0x70 did not change, so the Wine heap's fill is not the source. The variable is not located in the binary; the cause is stated as an uninitialised read from this behaviour only.
- Fix: the stand-in (`standin.py`, `textures.set_premultiplied_flag`) now writes the bit to the value Apple's build writes: 1 for `--alpha_mode=Premultiply`, else 0. After it the descriptors of all 67 comparable pairs equal Apple's, and `e2e_texture.sh` compares the build output with a direct run byte for byte again (the descriptor-tolerant `texture_measure.py same` of 4.INIX-409 stays for comparing against other sources).

## 3. actool and `.textureset`

actool 24127 (Xcode 26.0) compiles a texture set; the folder layout and keys, found from the framework strings and the probe matrix (`actool-summary.json`, 277 case and platform runs):

```
X.xcassets/Wall.textureset/Contents.json        {"info":{...},"properties":{"interpretation":"color"|"data","origin":STRING},
                                                  "textures":[{"idiom":"universal","filename":"Wall.mipmapset"}]}
X.xcassets/Wall.textureset/Wall.mipmapset/Contents.json
                                                {"info":{...},"levels":[{"filename":"odd.png","mipmap-level":"base"},
                                                                         {"filename":"half.png","mipmap-level":"mipmap-level-1"}]}
```

- A texture set holds a **mipmap set** folder (`.mipmapset`); `images`, `textures`, `data` directly in the set, and any other spelling were silently ignored with `rc=0` and no car. A mip level file is `base` or `mipmap-level-N`; `"1"` and `"level-1"` give `unassigned child`. The level files must end in `.png` (`.jpg` not tried); `.ktx`, `.ktx2` and `.dds` are refused ("does not have a valid extension"), so TextureConverter output cannot be fed to actool.
- `properties.interpretation`: `color` (default, `Color (Premultiplied)`, pixel format `RGBA8 Unorm sRGB`) or `data` (`Data`, `RGBA8 Unorm`, linear). A number or another word is "invalid content ... should be a string" or ignored. `origin` and `pixel-format` as strings are accepted and change nothing observable in `assetutil`. A `pixel-format` key inside the texture entry changes the format to the linear one for any value.
- The car holds a **Texture Rendition** (layout 1007 metadata and one 1008 rendition per level and graphics class) with a full mip chain: from one level actool makes all levels down to 1 by 1 (100 by 75 gives 7 levels), and a given level 1 (50 by 37) replaces the generated one. Level 0 and 1 are LZFSE, smaller levels uncompressed. On iOS, tvOS and visionOS there are three sets of renditions: no graphics class (RGBA8), APPLE1 (RGBA8) and **APPLE2: ASTC 4x4 sRGB**. macOS and watchOS get RGBA8 only (watchOS: a slightly larger first level).
- CoreUI knows BC1-BC7 and ASTC 4x4 and 8x8 formats (strings), but no property reaches them: the only compressed output observed is the automatic ASTC 4x4 for graphics class APPLE2.
- actool does **not** run TextureConverter: no `TextureConverter`, `texturetool` or `astcenc` process appears in the 2 074 process lines captured every 20 ms during five runs; the only helpers are the asset catalogue agents (`AssetCatalogSimulatorAgent`, `AssetCatalogAgent-AssetRuntime`), so the compression is in those. Its ASTC 4x4 data is also not what TextureConverter makes: `astc-match.json` compressed the same `odd.png` under 240 option sets (compressor, quality, channel weighting, alpha mode, sRGB handling) and none is byte equal; the closest differs in 6 909 of 7 600 bytes.

Update 2026-10-25: 7.INIX-460 wrote the texture rendition writer and compared 46 actool cars (`docs/research/inix-460-texture-sets.md`); the stand-in compiles `.textureset` now.

Decision (with the evidence above): **do not route `.textureset` through the TextureConverter stand-in.** A Linux actool route would be a separate texture rendition writer: the RGBA8 renditions are lossless and LZFSE is already available (`scripts/assets/lzfse.py`, `visioncar.py` writes 1007 and 1008 for visionOS), so RGBA8 plus a generated mip chain is feasible, and the ASTC APPLE2 rendition could be left out (CoreUI falls back to the RGBA8 class, not observed) or encoded with a different ASTC encoder (not byte equal to Apple's). The actool stand-in keeps refusing `.textureset` with `unsupported asset type` until that row exists. Build-time conversion of textures stays the script phase of 4.INIX-409; its KTX2 output is for apps that load files, while a texture set serves `MTKTextureLoader(name:)` from the car.

## 4. Gaps

- Nothing loaded a converted texture or an actool texture rendition (4.INIX-126).
- The mip chain filter and the premultiplication that actool applies are not reproduced here; nothing in this record writes a texture set car on Linux.
- `texturetool` is not on the runner (`xcrun: error: unable to find utility "texturetool"`); 4.INIX-231 (texturetool oracle) stays as it is.
- The Windows build's uninitialised read is neutralised for the descriptor bit only; other uninitialised bytes, if any, would show as byte differences in `compare.json` (none in the descriptors, key and value data or headers of 67 pairs).

## Files

- `scripts/metal-wine/texture_cases.sh`, `texture_measure.py` (`compare` now lists the equal levels), `texture_oracle_extract.py`, `textures.py` (`set_premultiplied_flag`), `standin.py`, `tools232_selftest.py` (cases for the flag), `texture_flag_probe.py`, `texture_probe_mac.sh`, `texture_actool_trace_mac.sh`, `texture_actool_summary.py`, `texture_astc_match.py`, `make_evidence_428.py`.
- `.github/workflows/apple-tools-oracle.yml`: `mode` now `tools`, `texture`, `texture-probe` and `texture-trace`.
- `scripts/swiftbuild/standins/e2e_texture.sh`: byte comparison with the direct run.
