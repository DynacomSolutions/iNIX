# 14.INIX-816: QuartzCore's metallib through metal2vulkan beside air2spv

This measures only. 13.INIX-633 stays the owner's decision.

## Input

- File: `System/Library/Frameworks/QuartzCore.framework/default.metallib` of the iOS 27.0 simulator runtime (24A434), 2710220 bytes.
- sha256: `5d59e4e26569b90f3e7e6331be5cf8931aab96718306ee62a72862e4e5192073`.
- The file is not in the repository. It came from an unpacked runtime that row 10.INIX-932 made (`fetchsim.sh`).
- 228 functions: 54 kernel, 29 vertex, 145 fragment.

## Tools

- metal2vulkan: `steelbrain/metal2vulkan` at pin `219f01365dc4c8eb346816c405b5b17403793764`, library API, release build. Licence: `GPL-2.0-or-later OR LGPL-3.0-or-later` (dual, at the user's choice), from the `LICENSE` file and `Cargo.toml` of the repository at the pin.
- `m2v816/`: the small Rust harness. It makes one pipeline for each function and writes the SPIR-V. A kernel that needs attachments gets a tile pipeline. A vertex function gets a render pipeline. The harness finds the vertex descriptor by adding each attribute that the tool names (Float4 first, then other formats). A fragment function is paired with each vertex function in turn until a pipeline links. Function constants get zero values. Profile: `gate-lavapipe.json` of the metal2vulkan repository.
- air2spv: `scripts/metal-linux/census611.py` on the same file (not changed).
- `compare816.py`: joins both results by function name and runs `spirv-val --target-env vulkan1.3` on every SPIR-V file.
- `run816.sh`: the whole run. It checks out the pin in `M2V_SRC` and stops if the checkout or the commit is missing. The build takes about 4 minutes. The run takes about 15 seconds. No Vulkan driver is needed.

## Result

| | metal2vulkan | air2spv |
|---|---|---|
| Translated, `spirv-val` clean | 222 of 228 | 175 of 228 |
| Kernel | 54 of 54 | 8 of 54 |
| Vertex | 29 of 29 | 25 of 29 |
| Fragment | 139 of 145 | 142 of 145 |
| Refused | 6 | 53 |

Overlap: both translate 169. Only metal2vulkan translates 53. Only air2spv translates 6. Neither translates 0.

Refusals of air2spv (same as E5 of `docs/research/inix-render-plan.md`): 44 `air.imageblock`, 6 `pointer mixes {addr64, global}`, 3 `unsupported constant 'getelementptr'`. metal2vulkan translates all 53 of them.

Refusals of metal2vulkan:

- 4 fragment functions (`brim_init_*`, `brim_jump_*`): `UnmatchedVarying`. No vertex function of the library gave a matching pipeline. This may come from the harness pairing and not from the tool.
- 2 fragment functions (`simple_rim_lph`, `simple_rim_lpf`): the SPIR-V fails `spirv-val` (VUID-RuntimeSpirv-Offset-10213, image operand Offset outside a gather).

## Facts and limits

- `spirv-val` needs `--uniform-buffer-standard-layout --scalar-block-layout` for the metal2vulkan output. The gate profile declares both features. Without them, 19 of 224 metal2vulkan files pass. All 175 air2spv files pass without them.
- Pipeline creation on a Vulkan device did not run (no driver in the pod). "Translated" means SPIR-V written and accepted by `spirv-val`. It does not mean the shader runs or gives the right pixels.
- The first harness run had no vertex descriptor search. It gave 96 pipelines of 228. The 18 vertex functions with `[[stage_in]]` failed, and 114 fragment functions then found no vertex partner. That count is a harness result and not a tool result. It is not used here.
- Files: `functions.tsv` (one row per function), `summary.txt`, `m2v.tsv` (raw harness output), `air2spv-census.json`. The SPIR-V files and the metallib are not kept.
