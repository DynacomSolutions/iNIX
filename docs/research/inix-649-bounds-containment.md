# 4.INIX-649: bounds containment on the shipping path

Verdict: **ship it, opt-in, off by default.** `INIX_MTL_BOUNDS=1` makes the runtime place every buffer in one arena and the translator clamp every device and constant access into it. A bad address can then no longer page-fault the GPU. Without the variable nothing changes: no arena is created and no clamp is emitted.

With bounds on, all three measurements pass with no device loss:

- the 4.INIX-598 gate;
- the 4.INIX-611 corpus gate;
- the 4.INIX-540 corpus on RADV.

The cost decides the default:

| Kernel | Bounds off | Bounds on | Change |
|---|---|---|---|
| mlx `vv_Addfloat32` (memory-bound) | 5.45 ms | 5.45 ms | within noise |
| `gather` (load issue is the bottleneck) | 1.18 ms | 2.33 ms | +98% |

`gather` is the worst case.

Two further reasons keep the default off. The arena is a fixed reservation that refuses larger buffers. And a clamp turns a crash into a silent wrong answer.

The two corpus-only modes from 4.INIX-613 stay as they were: `INIX_AIR_CONTAIN`, a 64 KiB window, and `INIX_AIR_LOOP_LIMIT`, the watchdog.

## Design

The 4.INIX-613 containment masked every address into a 64 KiB window shared by all buffers. That only works for zero-filled corpus runs. A real program has many buffers of real sizes. The shipping design keeps the property that matters: an address the shader computes always lands in mapped memory.

**Runtime** (`runtime/inixmtl.c`).

- `INIX_MTL_BOUNDS=1` or `2` makes `im_device_create` allocate one `VkDeviceMemory` of `INIX_MTL_BOUNDS_MB` MiB (default 256). It has the same host-visible, coherent memory type as ordinary buffers. One `VkBuffer` spans it, so it has one device-address range.
- Each `IMBuffer` keeps its own `VkBuffer`, bound into the arena at an offset. Offsets come from a first-fit allocator with a coalescing free list, aligned to at least 256 bytes.
- The first and last 256 bytes of the arena (`BOUNDS_GUARD`) are never allocated.
- The runtime checks that each buffer's device address is the arena's address plus its offset. The clamp depends on that. A driver that breaks it gets the buffer refused.
- A buffer that does not fit is refused, with a message naming `INIX_MTL_BOUNDS_MB`. Placing it outside the arena would let the clamp move its legitimate accesses.
- Each draw or dispatch writes the arena's first address and its end minus the guard into two new table slots, `SLOT_LO` (178) and `SLOT_HI` (179), after `SLOT_MATH` (177, 4.INIX-646). The table grows from 178 to 180 entries.
- The translator child gets `INIX_AIR_BOUNDS` to match, so a library translated with the clamp is never run without the arena.

**Translator** (`air2spv.py`). Under `INIX_AIR_BOUNDS`, every load, store and atomic through a device or constant pointer clamps its address: `UMin(UMax(addr, lo), hi)`. This covers every stage: vertex, fragment, kernel, object, mesh, tessellation. Constructor code is the one exception. An address below the arena lands in the low guard. One above it lands in the high guard, which is wider than the widest single access the translator emits. A clamped access therefore never touches a buffer. `INIX_AIR_BOUNDS=2` also records a clamped access in word 1 of the safety flags, the 4.INIX-613 convention, for kernel, vertex and fragment functions. That mode is for diagnosis and corpus runs. `INIX_AIR_CONTAIN` takes precedence if both are set.

**What it does not cover.**

- An access that leaves its own buffer but stays inside the arena reads or writes a neighbour. The synthetic test below shows this. Catching it needs a per-buffer range on every pointer, which costs far more than one clamp per access.
- Word arrays (threadgroup, private and the translator's global words) are not clamped. On AMD they live in LDS, scratch and registers, behind bounded hardware descriptors, and cannot raise a VM page fault.
- Texture and sampler accesses go through descriptors, not raw addresses, and are not part of this row.
- Endless loops are out of scope. `INIX_MTL_FENCE_TIMEOUT_MS` bounds each submit, and `im_device_status` reports the timed-out device. The loop watchdog stays corpus-only.

## Cost

The GPU is an RX 9070 XT (RADV GFX1201) on <ci-node>, which was under other load.

**GPU time** (`bench-radv.txt`, `harness/bench649.c`). Each figure is the median of 15 command buffers of 10 dispatches. Off and on alternated, in four rounds each over two runs:

| Kernel | Bounds off | Bounds on | Change |
|---|---|---|---|
| `vv_Addfloat32` (mlx `binary.metal`), 16 M floats, bandwidth-bound | 5.27-5.64 ms, mean 5.45 | 5.29-5.61 ms, mean 5.45 | within noise |
| `gather` (`harness/gather649.py`), 256 cached loads per thread, 4 M threads | 1.173-1.178 ms | 2.308-2.339 ms | +98% |

The clamp is two 64-bit unsigned compares and selects per access, about six VALU instructions on RDNA. A kernel bound by memory bandwidth hides them. A kernel that does little besides issue loads from cache pays nearly double. Real kernels fall between the two. That spread is why bounds are opt-in.

**Translation** (`spirv-sizes.txt`, `harness/sizes649.py`). This is the whole corpus, 8566 functions:

- **SPIR-V size:** +4.8% in total. Per function the median growth is +18.1%, the 90th percentile +23.1% and the maximum +56.6%.
- **Clamps:** 123483 in total. 80 functions have none. The most in one function is 860.
- **Sweep time:** the three sweeps (plain, bounds, bounds plus watchdog) each took 155-157 s when run side by side (`sweep-wall.txt`).

**Gates.**

| Gate | Bounds off | Bounds on |
|---|---|---|
| 4.INIX-598 (`run-gate-bounds{0,1}.txt`) | PASS, 54 same, 1 ULP, 0 different | PASS, 54 same, 1 ULP, 0 different |
| 4.INIX-611 (`gate611-bounds{0,1}.txt`) | PASS, 208 cases: same 186, near 17, different 2, linux-error 0 | identical |

For the 4.INIX-598 gate, the `CASE`, `HEX` and `RESULT` lines are byte-equal to main's in both modes. The wall time is 26 s off and 21 s on, which is noise on a loaded host.

The 4.INIX-611 gate reports are byte-equal between the two modes. In the raw logs, 207 of 208 cases are byte-equal. The exception is MetalPetal `CLAHERGB2Lightness`, which writes one channel of an RGBA8 target; the Mac refuses it (`mac-error`). Its other channels are undefined, and they differ between two runs with bounds off as well.

## Safety

**Synthetic escape** (`oob-radv.txt`, `harness/oob649.py` and `oob649.c`). This was run only with `INIX_MTL_BOUNDS=2`. The kernel stores to `a + off`, loads the value back and writes it out. The results by offset:

| Offset | Lands | Escape flag | Neighbour buffer |
|---|---|---|---|
| inside `a` | in place | 0 | clean |
| into the neighbour buffer | in the neighbour, uncaught, as designed | 0 | written |
| 1 TiB | high guard | 1 | clean |
| onto address 0 | low guard | 1 | clean |

Every case completed with device status OK. The kernel log shows no amdgpu fault, ring timeout or reset during the test.

**4.INIX-540 corpus on RADV** (`drive.log`, `summary.tsv`, `corpus540-functions.tsv.gz`). This used the 4.INIX-613 harness unchanged, built against this runtime (`docs/research/artifacts/inix-613/harness/`):

- translations made with `INIX_AIR_BOUNDS=2` and `INIX_AIR_LOOP_LIMIT=1048576` (`harness/pretranslate649.sh run`);
- `INIX_MTL_BOUNDS=2` and a 5 s fence;
- one process at a time;
- 4.INIX-613's six-entry deny-list.

Results:

- **Batch:** 4.4 minutes and 0 device losses. The deny-list did not grow. The kernel log has no amdgpu fault, ring timeout or reset; the only kernel event in the window is an unrelated Kubernetes pod OOM.
- **Counts:** 8566 compiled and 8406 run of 8566. 4.INIX-613 had 8131 and 8111, on an older translator. The run states are 8393 ok, 148 watchdog (llama.cpp loops on zero inputs), 16 deferred, 6 denied and 3 failed.
- **Clamps:** 0 functions made an access that left the arena. Under 4.INIX-613's 64 KiB window, 1160 accesses had to be moved. Those overruns now stay inside the 256 MiB arena, so they are not counted.

**The 4.INIX-613 page-fault culprit.** llama.cpp `kernel_cumsum_add_f32` page-faulted RADV in 4.INIX-613 and caused the only ring reset there. It was run again with bounds on (`INIX_MTL_BOUNDS=2`) and a deny-list without it (`reduce-cumsum-bounds2.txt`). All 5 functions of `reduce` ran OK, the kernel log stayed clean, and no access left the arena. Without bounds it was not re-run, and it stays on the corpus deny-list.

## Decision

| | Bounds off (default) | Bounds on |
|---|---|---|
| A wild address | a GPU page fault, which can reset the ring (device loss for every process on the GPU) | lands in a guard, or in a neighbour buffer if it stays inside the arena; no fault |
| GPU cost | none | within noise on a bandwidth-bound kernel, up to +98% on a load-issue-bound one |
| Memory | buffers allocated one by one, no limit beyond the driver's | a fixed `INIX_MTL_BOUNDS_MB` reservation; larger buffers are refused |
| Results of a wrong program | crash | silent wrong values |

Correct Metal programs do not compute wild addresses, and Metal itself does not clamp shader buffer accesses either. Turning the clamp on everywhere would charge every program for the faults of broken ones, would add a memory cap, and would hide bugs as wrong values.

It is worth having for running shaders of unknown quality on a shared GPU, such as a corpus, CI or a first bring-up of a port. There a ring reset costs more than a slow or wrong result. `INIX_MTL_BOUNDS=2` adds the per-function report of clamped accesses for diagnosis.

Not done:

- No automatic arena growth. A second arena would need a second `lo`/`hi` pair per access.
- No per-buffer bounds.
- No `Metal.swift` API: the switch is the environment variable, as for the fence timeout.

## Artifacts

All in `docs/research/artifacts/inix-649/`:

- results: `bench-radv.txt`, `oob-radv.txt`, `spirv-sizes.txt`, `sweep-wall.txt`, `run-gate-bounds{0,1}.txt`, `corpus611-bounds{0,1}.txt`, `gate611-bounds{0,1}.txt`, `drive.log`, `summary.tsv`, `corpus540-functions.tsv.gz`, `reduce-cumsum-bounds2.txt`;
- `harness/`: `pretranslate649.sh`, `sizes649.py`, `oob649.py` and `oob649.c`, `gather649.py` and `bench649.c`.

To repeat the corpus run, build `docs/research/artifacts/inix-613/harness/inix613run.c` against this runtime. Then run `drive613.py` on the `run` sweep with `INIX_MTL_BOUNDS=2` set.

The runtime prints through stdio, and the translator child inherits its unflushed buffer. A program whose stdout is a pipe can see a line printed before a library load repeated once per load. This predates this row: the child calls `freopen` on stdout before `exec`. `bench649.c` flushes to avoid it.
