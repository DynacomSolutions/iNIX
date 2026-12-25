# watchOS texture sets and TextureConverter: the gap of the watchOS resources cell (11.INIX-599)

The watchOS `resources` cell of the capability matrix was partial on two counts: texture sets 50 of 60 probe cars byte-equal (4.INIX-528) and native TextureConverter 56 of 69 (11.INIX-545). Both are closed here or refused with a measured cause. Black-box only: every rule below comes from the committed Mac oracle outputs and from running the Linux writers, nothing from Apple binaries.

## Texture sets: 60 of 60 probe cars in both modes

`scripts/assets/compare_texture_probe_528.py` now takes `--xcode 26|27` (oracle `docs/research/artifacts/inix-528/oracle/probe` for Xcode 26.0, `oracle-xcode27/probe` for 27.0) and fails unless all 60 cars (12 catalogues by 5 platforms, watchOS included) are equal. New runner cell `assets-texture-probe528-xcode26` beside `assets-texture-probe528`.

| Mode | Before | Now |
|---|---|---|
| Xcode 27.0 (actool 25098) | 50 equal, 5 refused, 5 not written (4.INIX-528) | 60 equal (the two 4.INIX-545 rules below had already landed) |
| Xcode 26.0 | 50 equal, 5 refused (`unsupported mip level '1'`), 5 written and different | 60 equal |

The two rules of 4.INIX-545 in `scripts/assets/texturecar.py` were gated to Xcode 27. The Xcode 26.0 oracle shows the same behaviour, so the gate is removed:

- `m-levels` (a mipmap set with level name `"1"`): actool 26 also warns `Unknown mipmap-level value "1"` and drops the level (`oracle/probe/actool/out/m-levels-*/actool.log`).
- `control-image` (a car of image sets alone): the key format has no `dimension2` token in Xcode 26.0 either.

Results: `docs/research/artifacts/inix-599-texture-probe-xcode26.json`, `inix-599-texture-probe-xcode27.json`. All 233 offline runner cells pass with the change.

## TextureConverter: what is left

Current counts are far past the 56 of 69 the cell quoted: Xcode 27.0 and 27.1 fixtures 68 equal, 0 refused, 1 no-oracle (4.INIX-580, 4.INIX-606); Xcode 26.0 was 64 equal, 4 refused (4.INIX-601).

Three of the four Xcode 26 refusals were over-refused. `tc27 --xcode=26` refused every NVTT BC7 mip level with a channel outside [0, 1], because Apple 26 aborts on `cmp-BC7` (swatch.png, rc 134, a 0-byte file). But Apple 26 wrote `cmp-BC7-highest`, `cmp-BC7-linear` and `cmp-BC7-srgb` (odd.png, rc 0). Measured on the unclamped chain: odd.png level 1 overshoots only by float noise (alpha 1.00000024, which is still 255 in 8 bits); swatch.png level 1 runs from -0.025 to 1.027 (8-bit -6 to 262, where Apple's assertion `unq <= 255` fires). With the check skipped, tc27 writes all three byte-equal to Apple 26, and the lab case `lab-smooth100-BC7` (refused by the same rule) becomes equal too. The rule now refuses only beyond 1e-6; overshoot between 1e-6 and one 8-bit step is unmeasured and stays refused.

`scripts/texture-native/ci_oracle.py` (pinned sources, local build):

| Mode | Fixtures (69) | gamma | mips | enc | hdr | curves |
|---|---|---|---|---|---|---|
| 27.0 | 68 / 0 / 0, 1 no-oracle | 14/0/0 | 30/0/0 | 104/0/0 | 36/1/0 | 141/1/0 |
| 27.1 | 68 / 0 / 0, 1 no-oracle | 14/0/0 | 30/0/0 | 104/0/0 | 36/1/0 | 141/1/0 |
| 26.0 | **67 / 1 / 0**, 1 no-oracle (was 64/4/0) | 14/0/0 | 30/0/0 | **103/1/0** (was 102/2/0) | 36/1/0 | 140/10/0 |

`cases26.json` and `lab_expect.json` updated to match.

Still refused. All but one come from Apple giving no reproducible output:

- `cmp-BC7` in Xcode 26: Apple 26 aborts (NVTT assertion, rc 134, 0-byte file). The pinned NVTT hangs on the same input.
- BC4/BC5 with `--srgb_format` in Xcode 26 (8 curves cases): Apple 26 crashes (SIGSEGV, exit 139, no file).
- `lab-a-BC1-Fastest`: Apple reads uninitialised stack, so its output changes from run to run (4.INIX-582, 4.INIX-606).
- `lab-rgbm-BC7` (RGBM with values above 8): 6 BC7 blocks differ in both releases, an encoder tie.
- `lab-q-BC1-Highest` and `lab-a-BC1-Highest`, Xcode 26 only: the one real gap. Apple 26 is deterministic here, but its STB build writes other endpoints for the 1x1 mip level than the pinned `stb_dxt.h` (2 bytes); levels 0 to 5 are equal. Not found from outputs (4.INIX-601). Both cases are equal in Xcode 27.
- `examine-swatch`: `--mode=examine` writes no file, so there is nothing to compare (no-oracle in both releases).

actool spawns no TextureConverter for texture sets on either release (4.INIX-528 trace), so the refusals above do not touch catalogue output.

## Result

The watchOS `resources` cell is `demonstrated`: whole cars and the 60 texture-set probe cars byte-equal in both Xcode modes, with TextureConverter refusals limited to cases where Apple crashes, is nondeterministic or ties, plus the two Xcode 26 BC1 Highest 1x1-level cases. The visionOS `resources` cell names 4.INIX-504 as owner; this row only supplied its stack citations (#618).
