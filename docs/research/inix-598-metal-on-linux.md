# 4.INIX-598: Metal on Linux (AIR to SPIR-V on Vulkan, and a Metal shim)

Verdict: Metal libraries now run on Linux with no macOS present. `scripts/metal-linux/air2spv.py` translates each AIR function of a metallib to Vulkan SPIR-V, and a small Metal runtime over Vulkan (`scripts/metal-linux/runtime`: C core plus a Swift module named `Metal`) runs them. The lab programs build unchanged against that module and run on a real GPU (RADV, RX 9070 XT) and on lavapipe (CPU), also inside the unprivileged CI runner image. Gate result against Apple's GPU (Xcode 26.0 and 27.0 on macOS 26.5, paravirtual device, both captures equal): of 53 captured cases, 52 match byte for byte on both Linux devices and the last (`wide.div_arrays`, a fast-math float divide) is within 1 ULP everywhere; the mesh and object draws match the Mac's vertex-pipeline triangle byte for byte. RADV and lavapipe now give identical bytes in all 55 cases.

Evidence: `docs/research/artifacts/inix-598/` (Mac captures `mac-xcode26.log` and `mac-xcode27.log`; Linux runs `linux-radv.log` and `linux-lavapipe.log`; gate outputs `gate-radv.txt`, `gate-lavapipe.txt`, `gate-xcode27-radv.txt`, `run-gate-*.txt`; `linux-radv-metalload533.log`; `contraction-experiments.txt`). Mac runs: `xctest-oracle.yml` with `script=scripts/metal-linux/capture598.sh` on the branch: run 41104374901 (xcode26, success; log `mac-xcode26.log`) and run 41104380635 (xcode27, success; log `mac-xcode27.log`; every case equal to Xcode 26). Programs: `examples/vm-runtime-fixtures/src/metalrun598.swift` (new: every kernel and draw with fixed inputs; prints every output buffer and render target in full), plus the existing `metalrun.swift` (4.INIX-414) and `metalload533.swift` (4.INIX-533), unchanged except one explicit clear colour.

## Existing work, evaluated first

| Project | What it is | Why it was not used |
|---|---|---|
| SPIRV-LLVM-Translator (Khronos) | LLVM IR to SPIR-V for OpenCL (Kernel capability) | Emits OpenCL SPIR-V: Physical addressing, unstructured control flow, no Vulkan `Shader` capability, no vertex, fragment or mesh stages. Vulkan cannot load it. |
| LLVM's SPIR-V backend (`spirv-unknown-vulkan1.3`) | Vulkan SPIR-V from LLVM IR, with a structuriser | Built for HLSL front-end IR: resources must be `target("spirv.*")` handles from `llvm.spv.*` intrinsics, entry points need `hlsl.*` attributes. AIR's argument metadata, address spaces 1-7, `air.*` intrinsics, vertex output structs, mesh handles and payloads would all have to be rewritten first; vertex, fragment and mesh interfaces are immature there. |
| metal2vulkan (steelbrain, Rust, GPL-2.0+ or LGPL-3.0+, beta, commit 219f013 of 2026-10-29) | AIR to SPIR-V and a Metal-shaped API on Vulkan in Rust (about 1.7 M lines with tests; its own count is 958 of 2135 Metal API items; compute, render, tessellation, tile and mesh) | Read, not run. It is far broader than the translator here, so the choice between adopting it and growing this one is open (see Decision for the owner). Not adopted here: its licence is copyleft (iNIX ships tools, and the iNIX `LICENSE` file is empty, so compatibility cannot be judged yet), it is self-described beta, its runtime is a Rust API rather than Metal's names (the lab programs would need a Swift layer over it), and its Metal-versus-Vulkan results are not published. The build was attempted and stopped by the session's permission check on running fetched code, so no result here compares it with Apple's GPU. |
| Indium / Iridium (darlinghq, C++, 0BSD, last commit 2023-04-11) | Metal on Vulkan in C++ with an AIR to SPIR-V library (Iridium) | Dormant since 2023. A search of its source finds no `air.mesh` or `air.object` handling; its tests are basic compute and rendering programs. Read, not run. |
| metal2vk (joshuaswarren) | MSL source through clang OpenCL mode and clspv | Starts from source, not metallibs; compute only; by its own wiki nothing had run on a GPU. |
| MoltenVK, SPIRV-Cross | Vulkan on Metal, SPIR-V to MSL | The opposite direction. |

So the translator and runtime here are new, small and standard-library-only (Python 3 for the translator; C and Swift for the runtime), built around what iNIX already has (`metal.parse` for the container).

Order of work, for the record: the brief asked for this evaluation first. The translator and runtime were built first and the evaluation of metal2vulkan, Indium and metal2vk was done afterwards, so it did not shape the design. The first two rows rest on knowledge of those tools plus a web search; they were not tried on AIR.

## Decision for the owner

The translator here handles what the corpus uses and refuses the rest. metal2vulkan claims much more. Keeping this translator means growing it (Gaps below) under a licence iNIX controls; adopting metal2vulkan means taking a copyleft Rust dependency and writing a Swift layer. Before that choice, one bounded run of metal2vulkan on this corpus against the Mac captures would give a measured answer; that run needs approval to build fetched code.

## How it works

Translator (`air2spv.py`, with `llparse.py`):

1. `metal.parse` splits the metallib; each function's bitcode goes through `llvm-dis` (LLVM 17 or newer reads AIR's typed-pointer bitcode and prints opaque pointers; tested with LLVM 18, 21 and 22) and `llparse` reads the text.
2. Memory model. Device and constant pointers (address spaces 1 and 2) are 64-bit GPU addresses (`PhysicalStorageBuffer64`); loads and stores go through `OpConvertUToPtr`. Argument buffers therefore work as on Apple GPUs: a buffer member is an address, a texture member is a bindless index. Threadgroup, private (`alloca`), program-scope and payload memory are arrays of 32-bit words addressed by byte offsets. `getelementptr` becomes integer arithmetic from the AIR data layout (`float3` is 16 bytes).
3. Resources. Each stage reads a table of 175 64-bit entries (31 buffers, 128 textures, 16 samplers; 180 since 4.INIX-613, 4.INIX-646 and 4.INIX-649 added two for the safety modes, one for the tables of Apple's float functions and two for the bounds clamp) whose address is in push constants. Textures and samplers are indices into one bindless descriptor set (sampled images, samplers, storage images).
4. Control flow. Phis go through Function variables; the CFG gets a fresh loop header, continue block and merge block per natural loop and a fresh merge block per selection (immediate post-dominator inside the enclosing loop), then is emitted in structural reverse postorder. Irreducible flow, loops that leave to two different blocks, and `switch` are refused.
5. Stages. Kernels: built-ins from Vulkan's (`GlobalInvocationId` and so on); threads per threadgroup and threadgroup memory sizes are specialisation constants (`LocalSizeId`), so one module serves every dispatch shape; a kernel without barriers returns early outside the grid so `dispatchThreads` with a partial threadgroup works. Function constants are specialisation constants with the Metal index as SpecId (`MTL_FC_INIT` globals and the `air.static_init` copy are honoured). Vertex outputs and fragment inputs are matched by AIR name at pipeline creation (the runtime patches `Location`). Mesh: positions and indices are staged in workgroup memory, then after a barrier `SetMeshOutputsEXT` and a copy loop write the outputs (Metal lets `set_primitive_count` come after `set_vertex`; Vulkan does not). Object: the payload is `TaskPayloadWorkgroupEXT`; the function ends in `EmitMeshTasksEXT` with the grid that `set_threadgroups_per_grid` stored.
6. `spirv-as` and `spirv-val --target-env vulkan1.3` check every module. Anything outside the model raises `Unsupported` with a reason; the runtime reports it at pipeline creation, so nothing runs wrong code.

Runtime (`runtime/inixmtl.c`, `runtime/Metal.swift`, `runtime/build.sh`): Vulkan 1.3 with bufferDeviceAddress, descriptor indexing, dynamic rendering, maintenance4 and (when present) VK_EXT_mesh_shader. All buffers are host-visible (`storageModeShared`), images stay in `GENERAL` layout, a full memory barrier follows every command, the viewport is flipped so Metal's NDC map to the same pixels. Pipelines are specialised on first use per threadgroup shape, threadgroup memory and topology. The Swift module covers what the lab programs call: device, libraries (data or URL), functions and constant values, compute, render and mesh pipeline descriptors and states, buffers, 2D textures (`replace`, `getBytes`), samplers, argument encoders, command queues, command buffers, compute and render encoders. `INIX_MTL_DEVICE` picks a device by name; `VK_DRIVER_FILES` selects lavapipe.

## Gate

`scripts/metal-linux/run_gate.sh WORKDIR` builds the runtime and the three lab programs, runs `metalrun598` (with mesh and object), compares it with `mac-xcode26.log` through `gate598.py`, checks the 4.INIX-414 hashes and runs `metalload533` with its mesh draw.

| Group | Cases | RADV (RX 9070 XT) | lavapipe (Mesa 26.1.6) |
|---|---|---|---|
| Corpus kernels (4.INIX-532 libraries): `add_arrays` in three libraries, `reduce_sum`, `scaled` with function constants (two settings), `lab_fill` (macOS and iOS libraries), `scale_add`, `use_args` (argument buffer); inputs A (exact) and R (random full-mantissa) | 19 | 19 same | 19 same |
| Wide kernels (4.INIX-127): int, uint, short, ushort, char, uchar, half, float, float4 add, sub, mul, div, scale; `copy_texture` (texture read and write) | 27 | 26 same, `div_arrays` within 1 ULP | 26 same, `div_arrays` within 1 ULP |
| Vertex and fragment, offscreen 32x32 RGBA8, every pixel: `tri_vertex`+`tri_fragment` sampling 1x1 and 4x4 textures, `vtx`+`frag` flat, gradient and the mesh test triangle, `lab_vertex`+`fill_colour` (A and R) | 7 | 7 same | 7 same |
| Mesh (`tri_mesh`+`mesh_frag`) and object+mesh (`tri_object`+`tri_mesh_obj`+`obj_frag`), compared with the Mac's `vtx`+`frag` triangle | 2 | 2 same | 2 same |
| 4.INIX-414 `metalrun` hashes (committed in `inix-414/runner-log.txt`) | 3 | 3 equal | 3 equal |
| 4.INIX-533 `metalload533`, mesh draw included | 12 runs | `SUMMARY ok` | `SUMMARY ok` |

`run_gate: PASS` on both (`run-gate-radv.txt`, `run-gate-lavapipe.txt`). The Mac's own mesh step crashed with exit 139 (segmentation fault), as in 4.INIX-533: the macOS VM's paravirtual GPU cannot draw mesh shaders, so Linux now runs a check the Mac fleet cannot.

## Mismatches and what they mean

Three kinds of difference turned up and two are fixed (`contraction-experiments.txt` has the runs before the fixes):

1. Fused multiply-add. Apple's compiler fuses `a * b + c` under fast math (`fconst.scaled` with a bias, `pipeline.scale_add`). RADV fused on its own, lavapipe did not, and lavapipe also lowers SPIR-V's `Fma` to a separate multiply and add. The translator now fuses every fast `fmul` feeding an `fadd` or `fsub` (`INIX_AIR_CONTRACT=fuse`, the default) and marks other float arithmetic `NoContraction`; on CPU devices the runtime asks for the fused value to be computed in double (`INIX_AIR_FMA=wide`: the product of two floats is exact in double, so only rare double rounding could differ). Both devices then match the Mac in 348 and 336 words that differed by 1 ULP.
2. Half division. Apple divides halves exactly (all 1024 equal to a float divide rounded to half); RADV used a half reciprocal and differed in 242 values. Half division is now done in float and rounded back.
3. Float division (open, bounded). Metal's fast float divide on the Apple GPU is not correctly rounded: against the exact quotient it was equal in 727 of 1024 values and 1 ULP away in 297. Its rule was not found (reciprocal-then-multiply matches 926, one Newton step 955; truncated reciprocals do worse). Metal allows 2.5 ULP here. Linux now divides floats in double when the device has `shaderFloat64` (`INIX_AIR_DIV=wide`), which gives the exact quotient, so Linux is always within 1 ULP of the Mac; before that RADV's native divide was up to 2 ULP away. `gate598.py` reports this case as `WITHIN-ULP` and lists it in `ULP_CASES`; any other difference fails the gate. A program whose results depend on the last bit of a fast-math divide will see it.

Other notes: denormal flushing (`air.compile.denorms_disable`) is not forced; no input here has denormals. One line changed in `metalload533.swift`: its mesh check wanted transparent black outside the triangle but relied on the default clear colour, whose alpha is 1 in Metal, so the check now sets the clear colour it expects. Without that it failed on Linux, and it never ran on the Mac.

## Coverage

Translated and run: 19 of the 19 functions in the corpus libraries (`argbuf`, `compute`, `fconst`, `lab`, `labios`, `mesh`, `object`, `pipeline`, `probe`, `render`, `shader`) and all 27 wide kernels; every SPIR-V module passes `spirv-val --target-env vulkan1.3`. Stages: kernel, vertex, fragment, mesh, object. Features exercised: device and constant buffers, `setBytes`, threadgroup memory and barriers, function constants (bool and float), argument buffers holding buffers and a texture, 2D texture read, write and sample, samplers, vertex-to-fragment varyings, mesh payloads, `dispatchThreads` and `dispatchThreadgroups`, integer types of every width, half and float4.

From the Mac programs' side, what the Mac fleet ran for 4.INIX-533 and 4.INIX-414 now runs on Linux with the same programs, and the object and mesh shaders of 4.INIX-535 run on Linux for the first time anywhere in the fleet.

## Containers

The CI runner image (Ubuntu 24.04, unprivileged, no GPU) was used as a pod (`inix598-ci`, the 4.INIX-525 pod spec): `apt-get install mesa-vulkan-drivers libvulkan-dev llvm spirv-tools` (Mesa 25.2.8 lavapipe on LLVM 20, llvm-dis 21, SPIRV-Tools 2025.1) plus the Swift runtime libraries, the pinned Swift 6.4.1 toolchain (sha256 `7d246c71...`). The self-test passed (8 tests, corpus included), the shim and programs built, and `metalrun598` gave 55 of 55 cases with bytes equal to the lavapipe run on <ci-node> (Mesa 26.1.6 on LLVM 22). That pod run was before the contraction and division fixes above; the final code runs in the same image as the CI job. `.github/workflows/metal-linux.yml` is that recipe as a CI job (path-filtered, because it downloads a 1 GB toolchain).

## Gaps and follow-ups

- Translator: `switch`, loops with several exit targets (multi-level `break`), atomics, simdgroup operations other than barriers and IDs, textures other than 2D float, sampling with offsets, bias, level or gradients, vertex descriptors (`stage_in` vertex attributes), mesh primitive outputs and non-position mesh vertex outputs, sub-word stores to threadgroup or payload memory: all refused with a reason today. INIX-540's public-shader corpus is the right measure for the next step.
- Runtime: blit encoders, heaps, events, indirect draws, depth and stencil, blending, multiple render targets, MSAA, mipmaps, 3D/cube/array textures, private storage mode, completion handlers. Library translation shells out to Python and LLVM tools; a native translator (Go, like the rest of `inix`) would remove those runtime dependencies.
- Floating point: see Mismatches. Denormal flushing (`air.compile.denorms_disable`) is not forced; the inputs here have no denormals.
- Mesh and object shaders have no Apple-GPU reference anywhere in the Mac fleet (VM crashes, simulator refuses). Their gate is the same triangle drawn through a vertex pipeline on the Mac.

## ETA

This row: done when the PR is green (the CI job `metal-linux` runs the self-test and the full gate on lavapipe in the runner image).

Follow-ups, named for the board:

- Metal on Linux, wider corpus: run INIX-540's public shaders through the translator and close the gaps above in order of use; about 2 to 3 weeks of translator and runtime work for the common Metal features (switch, atomics, simdgroup functions, more texture types and sampling, blending and depth).
- Metal on Linux, decide on metal2vulkan: one bounded build and run on this corpus against `mac-xcode26.log` (needs approval to build fetched code), then keep or replace the translator; about 1 day.
- Metal on Linux, Mac retirement: switch the 4.INIX-533 and 4.INIX-535 Mac checks to `run_gate.sh` in CI once the corpus follow-up lands; the Mac capture (`capture598.sh`) remains the oracle for new cases.
