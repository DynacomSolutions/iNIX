# 4.INIX-613: lift the function cap, add reflection, run the corpus

Verdict: iNIX's Metal runtime now reaches every function of a library and binds arguments from reflection. With the 4.INIX-611 translator merged in, the 4.INIX-540 corpus on RADV goes from 6350 compiled and 231 run to **8131 compiled and 8111 run** of 8566 functions. The counted batch had 0 ring timeouts, 0 page faults and 0 device losses. The 4.INIX-598 gate is unchanged: 54 same, 1 within ULP, 0 different, and all 55 cases are byte-equal to the 4.INIX-598 RADV log. The 4.INIX-611 corpus gate is unchanged as well (see Gate).

Read the 8111 with two limits in mind:

- The run used a corpus-only memory containment, and 1160 of the 8111 made an access that containment moved. Without it, 6951 are known to stay inside their buffers.
- "Run" means "accepted and executed on zero inputs", not "correct". Only the known-answer checks below and the 4.INIX-611 gate compare outputs.

metal2vulkan is not adopted. Its INIX-612 numbers are 8530 compiled and 8363 run, so iNIX is now 399 compiled and 252 run behind it.

## The three spirv-val failures

The brief named three `spirv-val` failure classes: equal-width `OpUConvert` from `constexpr sampler` (55), `ConvertUToF` on `bool` (48) and structured selection exits (89). This row first fixed all three in its own translator. The coordinator then had 4.INIX-611 (PR #632) merged into this branch, and 611 covers all three in its own way: constexpr sampler decoding, bool conversions and joins through a flag (its census steps 4, 8, 10 and 12). The merge keeps 611's fixes and drops this row's. The old versions are not on the branch.

On the merged translator, a sweep of the whole corpus gives `translated 8131 refused 435`, with and without the safety modes below. No refusal is a `spirv-val` or `spirv-as` failure. The top refusals are in `report.txt`.

## Before and after

Same corpus, same 176 libraries, same procedure as INIX-612 (`docs/research/inix-612-metal2vulkan-eval.md` on branch `inix-612`, PR #629), RADV on the RX 9070 XT. The "before" columns are its `corpus540-summary.tsv`: the 4.INIX-598 translator and the 256-function cap.

| Project | Stage | Functions | Before compiled | Before run | After compiled | After run |
|---|---|---|---|---|---|---|
| Forge | kernel | 11 | 0 | 0 | 7 | 7 |
| GPUImage3 | fragment | 75 | 0 | 0 | 75 | 75 |
| GPUImage3 | vertex | 5 | 1 | 0 | 5 | 4 |
| Inferno | visible | 34 | 0 | 0 | 0 | 0 |
| MetalPetal | fragment | 78 | 21 | 21 | 73 | 72 |
| MetalPetal | kernel | 8 | 4 | 4 | 8 | 8 |
| MetalPetal | vertex | 3 | 3 | 1 | 3 | 2 |
| llama.cpp | kernel | 1064 | 80 | 80 | 687 | 686 |
| mlx | kernel | 7261 | 6233 | 118 | 7252 | 7249 |
| sample-metal | fragment | 15 | 3 | 2 | 15 | 2 |
| sample-metal | kernel | 4 | 3 | 3 | 4 | 4 |
| sample-metal | vertex | 8 | 2 | 2 | 2 | 2 |
| **all** | | **8566** | **6350** | **231** | **8131** | **8111** |

By stage, compiled and run, before then after: kernels 6320/205 to 7958/7954, fragments 24/23 to 163/149, vertex 6/3 to 10/8.

Most of the run gain comes from this row: before, mlx compiled 6233 kernels but ran 118, because the runtime saw only the first 256 functions of each library. Most of the compile gain comes from 4.INIX-611. Before the merge, this row's own translator gave 6563 compiled and 6551 run.

The 20 compiled functions that did not run:

- 4 denied kernels (see GPU safety).
- 13 fragments, 12 from sample-metal and 1 from MetalPetal: no vertex function that links writes their varyings.
- 3 vertex functions that no fragment paired with.

Device: `iNIX Metal on Vulkan (AMD Radeon RX 9070 XT (RADV GFX1201))`. All 176 libraries were checked before any GPU work: `drive.log` has "sha256: 176 of 176 libraries equal oracle-sha256.txt".

`oracle-sha256.txt` itself has a fault. Its rows for the 7 paths with spaces lost the words after the first space and the SDK column. Those hashes can only be tested for membership. The driver therefore also requires each library's hash to equal the macOS `RESULT` row, by full path, in `oracle-xcode26.txt`.

## What changed

Runtime (`scripts/metal-linux/runtime`):

- `im_library_create` sizes its function table from the library. mlx's `binary` library now gives 4347 functions.
- Reflection. `air2spv.py` already wrote argument lines into `library.txt`, and the runtime ignored them. They now also carry a buffer's data size, a texture's access and type, and each argument's name. The runtime reads them. `im_function_arg_count` and `im_function_arg` expose them in C. In Swift they are `MTLFunction.arguments` and `makeComputePipelineState(function:options:)` with `.argumentInfo`.
- `INIX_MTL_FENCE_TIMEOUT_MS` bounds each submit. `im_device_status` reports a timed-out or lost device, and such a device runs nothing more. With the variable unset, waits are unbounded as before.

Translator (`scripts/metal-linux/air2spv.py`), on top of 4.INIX-611: the reflection lines above, and the two corpus-only safety modes (see GPU safety). Both modes are off unless their variable is set. The gate and the runtime never set them.

## Known answers

The corpus run only proves code is accepted, so `check613.c` tests the new paths with known answers through the merged translator, with no safety modes (`check613.txt`, `check613: PASS`):

- mlx `binary` keeps 4347 functions, and reflection lists buffers 0, 1 and 2 of one of them with their sizes and names.
- `ss_NaNEqualcomplex64`, a short-circuit CFG: all 12 cases of the MSL source's truth table.
- GPUImage3 `oneInputVertex` + `brightnessFragment` on a real texture: all 64 pixels equal texel + brightness. The coordinates sit a quarter of a texel off centre, and a linear sampler holds bindless index 0, so a wrong sampler would blend.

## GPU safety

An earlier batch, on this row's pre-merge translator, reset the ring once. `kernel_cumsum_add_f32` (llama.cpp `reduce`) divides by a zero input, reads outside its buffer and page-faults, and the gfx ring reset 2 seconds later. Three things came out of that:

- The hang was not in a loop, so the loop limit alone does not protect the GPU. The 4.INIX-612 hangs may be the same kind; that is unproven, because those kernels were not re-run.
- A ring reset can complete the fence with success. The runner printed `run=ok` and exited 0. The driver only noticed the reset in the kernel log, and blamed nobody, because the runner had already journalled the function as finished. That batch was stopped by hand at 140 of 176 libraries, with 1 of the 3 allowed losses used, and none of its counts are used here.
- The kernel log names the process, so the culprit was identified from the page fault, the process ID and the timing, and it went on the deny-list by hand.

The rules, as run:

- **Deny-list on disk** (`deny.txt`, 6 lines). 5 are the INIX-612 hangs: 3 mlx kernels on iNIX, and 2 llama.cpp kernels that hung on metal2vulkan and that iNIX refuses anyway. The sixth is `kernel_cumsum_add_f32`. Every process reads it, and a culprit is added and synced before anything else runs. These kernels were never re-run, even with the protections below. They stay at `run=denied`, so 4 compiled kernels are unmeasured.
- **Write-ahead journal.** `BEGIN` is written before a function touches the GPU, and `END` after.
- **Timeout per dispatch.** The fence timeout is 5 s. A submit slower than 1.5 s also ends the process, because of the silent reset above, and a final empty submit covers the last function of each library.
- **Stop after 3 device losses.** The count is kept in a file that survives a restart. Ring timeouts count, attributed to a process by its ID in the kernel log.
- **One process on the GPU at a time.** Translation ran first on the CPU, so a loss can be pinned on one process.
- **Two corpus-only translator modes**, both off by default and never set by the gate:
  - `INIX_AIR_LOOP_LIMIT=1048576` returns after that many loop iterations and flags the stop. It fired 0 times in the counted batch.
  - `INIX_AIR_CONTAIN=65535` keeps device and constant accesses in the function's 64 KiB window and word-array accesses in their arrays, and flags any access it moved. That flag is what gives the 1160: 916 mlx and 244 llama.cpp kernels.

Counted batch (`drive.log`): 3.6 minutes, 0 losses. The kernel log has no ring timeout and no page fault from 13:55 until after the final gates.

## Differences from the INIX-612 method

- Only the slots a function declares are bound, from reflection. INIX-612 bound every slot.
- Textures match the declared kind: `texture3d`, `texture2d_array` and integer textures get a view of that kind, as the bindless table aliases every image type.
- All buffer arguments point at one 64 KiB window, which is cleared before each function, so a kernel's writes cannot feed the next one.
- Containment and the loop limit, as above. A function stopped by the limit would have been reported as `run=watchdog` and not counted as run. None were.
- Run sequentially, one process at a time.

## Gate

With the final code on RADV:

- `run_gate.sh`: `gate598: 54 same, 1 within the documented ULP bound, 0 different or missing, 53 Mac cases`, `run_gate: PASS`. A diff of the `CASE` and `HEX` lines against `artifacts/inix-598/linux-radv.log` is empty.
- `run_corpus611.sh`: `gate611: 208 cases: same 145, near 57, different 3, linux-error 0, mac-error 1, no-output 2, missing 0`, `run_corpus611: PASS`. That is the same line as 4.INIX-611's committed `artifacts/inix-611/gate-radv.txt`, with the same 3 MetalPetal differences.

lavapipe is not on <ci-node>, so the CI job `metal-linux` covers it. `selftest.py`: 12 tests, OK. They include reflection on a fragment function and the two safety modes.

## Gaps

- 435 functions are still refused, all named in 4.INIX-611's census: `simdgroup_matrix` 8x8 types in llama.cpp and mlx, Inferno's 34 `[[stitchable]]` functions, `ushort2` function constants, and a few argument kinds.
- 1160 runs needed containment, and nothing here says how those kernels behave on real inputs. Real shapes and strides for llama.cpp and mlx are 4.INIX-611's follow-up 3.
- Containment and the loop limit protect corpus runs only. A real program on the shipping path still has no bounds containment, so a bad address can still page-fault the GPU. The fence timeout is available but off by default.
- `MTLArgument` covers name, kind, index, data size, access and texture type name. Struct member layouts are not exposed.

## Files

`docs/research/artifacts/inix-613/`: `summary.tsv`, `report.txt`, `corpus540-functions.tsv.gz`, `drive.log`, `deny.txt`, `check613.txt`, `gate-radv.txt`, `run-gate-radv.txt`, `corpus611-radv.txt`, `txsum.py`, and `harness/` (runner, driver, summary and sweep scripts, so the run can be repeated).
