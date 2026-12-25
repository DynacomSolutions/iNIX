# 10.INIX-710: softmtl runs compute and draw work on the 598 Vulkan path

Goal: make softmtl, the software Metal device of 10.INIX-692, run real compute and draw work. It does this by sending the work to the
4.INIX-598 path (AIR to SPIR-V with `air2spv.py`, then Vulkan through `inixmtl.c`). Then compare a Metal compute and draw test, and a minimal
headless RealityKit render, with the Mac.

Result:

| Check | Linux (dxrun, softmtl, mtlhost on RADV) against the Mac | Class |
|---|---|---|
| Metal compute and draw: the Mac-built `metalrun598` (46 dispatches, 7 draws, an argument buffer, function constants, textures, samplers) | 53 of 53 cases byte-equal to the Mac capture of the same binary (`gate598.py`, tolerance 0) | **EQ** |
| RealityKit `RealityRenderer`, a red unlit box, 64x64 offscreen, pixels read back | no pixels: MetalPerformanceShaders asserts during CoreRE's set-up, before the first frame | **REFUSED** |
| RealityKit `RealityRenderer`, `Scene.usdz` (the visionos-lab sphere), same camera | not reached: the box case already stopped the process | **REFUSED** |

Pixel equality for RealityKit is out of reach in this row. Section 5 gives the exact gap.

All of this is black-box work: public headers, the documented Metal API, Apple's public `.swiftinterface` for the RealityRenderer
declarations, and observed output (stderr, the misses softmtl logs, MPS's own assertion text). No Apple binary was disassembled, decompiled,
patched or symbolicated. No address was mapped to an Apple symbol.

## 1. The bridge

softmtl is an arm64 Darwin dylib that runs inside a process under dxrun (qemu-user on this x86_64 host). Vulkan is on the Linux side. The
bridge is a small request/reply protocol over two FIFOs in a host directory (`scripts/darwinuser/softmtl/mtlwire.h`):

- `mtlhost` (`mtlhost.c`, built by `hostbuild.sh` with `inixmtl.c` compiled in) is a Linux process. It makes `DIR/req` and `DIR/resp` and
  serves one client after another.
- softmtl (`bridge.c`) connects when `INIX_SOFTMTL_GPU=DIR` is set. dxrun passes host paths that are not in the Darwin root through, so
  `open()` on the FIFOs works with no dxrun change.
- Without `INIX_SOFTMTL_GPU`, softmtl behaves as in 10.INIX-692: no shaders run, and dispatches and draws are counted and reported as not
  executed.

What goes over the wire:

- **Objects are made on the host when softmtl makes them.** Libraries (translated once, at `newLibrary*`), functions (with their constant
  values), compute and render pipelines, buffers, textures and samplers each get an id. A buffer's `gpuAddress` is then its Vulkan device
  address, and a texture's or sampler's `gpuResourceID` is its bindless index. Argument buffers written on the Darwin side therefore hold the
  values the translated shaders read, which is the 4.INIX-598 memory model.
- **Argument encoders** come from the layout mtlhost reads from the function's AIR (`im_function_argbuf_*`). softmtl had none before.
- **Function constants.** `MTLFunctionConstantValues` has no public getters. softmtl wraps its three public setters at load time to keep a
  copy of each value. The object handed out is of a subclass (`MTLFunctionConstantValuesInternal`, observed by asking an instance for its
  class), so that class's own setters are wrapped too.
- **Contents stay on the Darwin side.** Each compute or render encoder records a segment of commands and the resources it touches
  (`set*Buffer`, `set*Texture`, render targets, index buffers, `useResource`). At commit, in order with the blit work that softmtl still
  does on the CPU, one `MW_RUN` sends the segment's resources, runs the commands with one `IMCmd` on the host, and copies the resources back.
  With the bridge, command buffers of one queue run in commit order on a serial queue, as Metal runs them.
- **Commands carried:** compute pipeline, buffers (and offsets), bytes, textures, samplers, threadgroup memory, `dispatchThreadgroups`,
  `dispatchThreads`; a render pass with one colour target and optional depth (load, store, clear), render pipeline (blend state, vertex
  descriptor, depth format), vertex and fragment buffers, bytes, textures and samplers, depth state, blend colour, `drawPrimitives` and
  `drawIndexedPrimitives`. `inixmtl.c` gained `im_cmd_draw_indexed` for the indexed draw, and its buffers now carry the vertex and index
  usage bits. It also gained `im_library_refusal`, so mtlhost can say which functions the translator refused and why.
- **Nothing runs wrong code.** A pipeline that mtlhost cannot make is still handed out, as the Mac would hand it out. Its dispatches and draws
  are skipped, with a `softmtl: gpu: not executed: ... with pipeline X: reason` line. A segment that touches a resource mtlhost does not have
  (an unsupported pixel format, a texture view in another format, a multisample texture) is not run, and the reason is printed. State the
  runtime fixes (viewport, scissor, culling, depth bias) is noted once as ignored. Every run ends with a summary line: runs, dispatches,
  draws, failed runs, skipped and uncarried work.

Regression: the 10.INIX-692 RealityKit load (`reality692.py compare`) is still 2 EQ, 0 DIFF with this softmtl, both without the bridge and
with it. With the bridge the load commits no compute or render work (summary: 0 runs).

A first smoke test, a host-clang ObjC program doing one `add_arrays` dispatch under dxrun, gave the right sums. This was the first compute
dispatch from a Darwin process under dxrun to run on a GPU.

## 2. Metal compute and draw: EQ

The test is `examples/vm-runtime-fixtures/src/metalrun598.swift`, the 4.INIX-598 program. It runs every corpus kernel and draw with fixed
inputs and prints every output buffer and render target in full. To run the very same program on both sides, the Mac oracle builds it with
`xcrun swiftc` and prints the arm64 executable as base64 in the job log (`scripts/reality/capture710.sh`). `reality710.py extract` turns it
back into a file, and Linux runs that binary under dxrun with softmtl and the bridge (`scripts/reality/run710.sh`).

- Mac: run 42145303366 (`xctest-oracle.yml`, `script=scripts/reality/capture710.sh`, `runner=xcode27`, Xcode 27 on the paravirtual device).
  Capture: `artifacts/inix-710/mac-metalrun598-xcode27.txt`. Binary sha256 `b354a648117917e092e73831df1964d753edcc23bea2f8154b6c1c82d56a6eb2`.
- Linux: `artifacts/inix-710/dxrun-metalrun598.txt`. The device is "iNIX software Metal device (softmtl, shaders on Vulkan: iNIX Metal on
  Vulkan (AMD Radeon RX 9070 XT (RADV GFX1201)))", and the summary is 53 runs on mtlhost (46 dispatches, 7 draws), 0 failed, 0 skipped.
- `gate598.py` gives 53 same, 0 within the ULP bound, 0 different (`artifacts/inix-710/gate598-xcode27.txt`). The same capture also equals the
  committed 4.INIX-598 Mac capture `inix-598/mac-xcode27.log` in all 53 cases.

Covered:

- compute kernels in three libraries;
- threadgroup memory and barriers (`reduce_sum`);
- bool and float function constants (`fconst.scaled`);
- an argument buffer holding a buffer, a constant and a texture (`argbuf.use_args`, through the new argument encoder and `useResource`);
- every integer width, half, float and float4 (the 27 wide kernels);
- texture read and write (`copy_texture`);
- seven vertex and fragment draws into 32x32 BGRA8 targets, with 1x1 and 4x4 textures, samplers and `setVertexBytes`/`setFragmentBytes`.

The first run had three DIFF cases (`fconst.scaled.*` all zero), because the constants were set on the subclass. Wrapping that class
fixed them, and no case needed a tolerance.

Mesh and object draws (`drawMeshThreadgroups`) are not carried by the bridge. metalrun598 runs them only with `INIX_598_MESH=1`, so they
are not among the 53 cases.

## 3. The RealityKit render and its Mac oracle

`scripts/reality/render710.swift` uses `RealityRenderer`, public since macOS 15, to draw into a 64x64 `bgra8Unorm` shared texture with no
window. Settings: background colour (0.1, 0.2, 0.3), tone mapping off, no antialiasing, a 60-degree perspective camera at (0, 0, 1) looking
at the origin. It renders up to `R710_FRAMES` frames, stops when two frames in a row are byte-equal, and prints the pixels.

There are two cases:

- `box`: a 0.4 m `ModelEntity` box with `UnlitMaterial(color: .red)`, rotated 30 degrees about (1, 1, 0). It needs no lights.
- `scene`: `Entity(contentsOf: Scene.usdz)`, the visionos-lab sphere, packed as in 10.INIX-692 (sha1 928ab2b1…).

The program also prints the GPU families the device claims (`R710 FAMILIES`).

The Mac renders both, headless, on the paravirtual GPU (run 42145303366, `artifacts/inix-710/mac-render710-xcode27.txt`):

- `box`: stable after 2 frames, fnv `398ebe40f9a241f7`, 805 of 4096 pixels unlike the background;
- `scene`: stable after 2 frames, fnv `6467b584acba3f2d`, 60 pixels unlike the background.

The Xcode 26 runner (run 42148635140, macOS 26.5, `artifacts/inix-710/mac-render710-xcode26.txt`) gives the same pixels in both cases
(`reality710.py compare` between the two: EQ, largest channel difference 0). Its metalrun598 capture is byte-equal to Xcode 27's. The
paravirtual device claims GPU families 1001 to 1005 (Apple1 to Apple5), 2001 and 2002 (Mac1, Mac2) and 3001 to 3003 (Common1 to Common3).

`reality710.py compare OURS ORACLE` classes each case of the oracle:

- **EQ** when every channel of every pixel is within `--tol` (default 2) of the Mac's, except at most `--frac` (default 0) of the pixels;
- **DIFF** when the case ran and its pixels fall outside that;
- **REFUSED** when our side has no pixels for it.

It prints the largest channel difference, the pixels over the tolerance and the mean absolute difference.

## 4. RealityKit under dxrun: REFUSED

With the bridge, `render710` (the Mac-built binary, sha256 `83d18f1b…`) gets further than the 10.INIX-692 device would allow:

- CoreRE loads its 834 functions;
- MPSImage loads its 1837 functions, and mtlhost translates what it can;
- CoreRE makes its pipelines.

Then the process stops (exit 134, `artifacts/inix-710/dxrun-render710.txt`) on an MPS assertion, before any command buffer reaches mtlhost:

    MetalPerformanceShaders/MPSImage/Filters/MPSImageUnaryKernel.mm:354: failed assertion `Destination ... texture format 81  must be writable.

Format 81 is `MTLPixelFormatBGRA8Unorm_sRGB`. softmtl's texture trace shows CoreRE making three 8x8 textures of that format with usage
`shaderRead | shaderWrite`. An MPS unary kernel then refuses to write them.

softmtl claims only the portable families and Mac2. The assertion depends on the GPU families the device claims. The tests, with
`INIX_SOFTMTL_FAMILIES` (new) and listed in `artifacts/inix-710/family-experiments.txt`, show:

- Claiming Apple1 and Apple2 (either one alone is not enough) gets past it. CoreRE then probes R32Float textures and makes 8x8 textures of
  pixel format **500**, which is not in the public `MTLPixelFormat.h`. MPS asserts on those in the same way.
- Claiming Apple1 to Apple7 gives the same result.
- Claiming Apple8 and higher makes `[MPSImageBilinearScale initWithDevice:]` fail with "Failed to get MPSDevice". MPS wants a real Apple GPU
  for that.

- Claiming exactly the Mac's list (Apple1 to Apple5, Mac1, Mac2, Common1 to Common3) also stops on the format-500 assertion. It does so
  too when the observed private queries `supportsTextureWriteRoundingMode:` and `supportsComputeCompressedTextureWrite` are answered YES.

So the families alone do not explain the Mac's path. The Mac's paravirtual device takes another path: its log has
`IOServiceMatchingfailed for: AppleM2ScalerParavirtDriver` where dxrun has `AppleM2ScalerCSCDriver`, and it renders. What MPS checks beyond
the families cannot be found from public headers and observed output alone. Disassembling MPS to find out is outside this row's rules.

Answering YES to `supportsTextureWriteRoundingMode:` with softmtl's own families did not change the format-81 assertion either. Neither
answer was kept in softmtl.

## 5. The gap to RealityKit pixel equality

Two gaps, one after the other:

1. **The MPS set-up path.** CoreRE's set-up asks MPS to write sRGB and private-format textures. MPS lets it only on a device that claims
   Apple GPU families, and a device that claims them takes paths that need a real Apple GPU (`MPSDevice`) or private pixel formats such as 500.
   Even past the assertion, mtlhost could not make the sRGB storage texture: Vulkan has no sRGB storage images, and `inixmtl.c` refuses it
   ("pixel format 81 cannot be a shader-write texture on this device").
2. **The shaders.** Of CoreRE's 834 functions the translator takes **71** (763 refused), and of MPSImage's 1837 it takes **426**
   (`artifacts/inix-710/mtlhost-refusals.txt`). The main refusals, counted over the distinct functions of both libraries:
   - 1228: sampling with offset, bias, level or gradient arguments;
   - 210: `addrspacecast` constants;
   - 95: float constants the parser does not read;
   - 54: `air.viewport_array_index` arguments (layered and vertex-amplified rendering);
   - 42: constexpr sampler states whose fields are not measured yet;
   - smaller groups: integer texel types, `gather`, `is_function_constant_defined`, stitchable functions (RealityKit's geometry modifiers and
     shader graph), cube textures.

   These are the "wider corpus" gaps that 4.INIX-598 named. A RealityKit frame draws with CoreRE's material and mesh shaders, so pixels need
   most of this list closed, not a few functions.

The bridge also lacks things a RealityKit frame uses: multiple colour attachments, MSAA, mipmaps (level 0 only), cube and 1D textures,
texture views in another format, mesh draws, indirect draws and indirect command buffers, and heaps and residency sets as resource groups.
Heap resources are made one by one and go over the wire only when bound or `useResource`d.

## 6. Running it

    sh scripts/darwinuser/softmtl/build.sh $SDK /var/tmp/inix-710/softmtl.dylib      # SDK: the root's MacOSX.sdk
    sh scripts/darwinuser/softmtl/hostbuild.sh /var/tmp/inix-710/mtlhost
    # the Mac side: xctest-oracle.yml, script=scripts/reality/capture710.sh; then
    gh run view RUN --log > mac.log; python3 -I scripts/reality/reality710.py extract mac.log MACDIR
    DXRUN=... DXROOT=... XV=27 sh scripts/reality/run710.sh WORK MACDIR

`run710.sh` builds both parts and starts mtlhost (bounded, killed by its PID at the end). It runs metalrun598 and render710 under dxrun and
writes `gate598.txt` and `compare710.txt`. To use a bridge by hand, start `mtlhost DIR` and set `INIX_SOFTMTL_GPU=DIR` for the dxrun
process. `INIX_MTLHOST_TRACE=1` logs each request. mtlhost always logs each library's translated and refused counts.

New manifest cells:

- `metal-dxrun710-gate`: `gate598.py` on the committed Mac and dxrun captures;
- `reality-dxrun710-selftest`: `reality710.py selftest`, which checks the comparison on synthetic images and the committed captures.

## 7. Limits

- The Mac oracle is the paravirtual GPU of the macOS VM, not Apple silicon's own GPU, as in 4.INIX-598. 4.INIX-598 found the Xcode 26 and 27
  captures equal for the corpus.
- The bridge copies whole resources in and out for each segment. That is right for these tests and slow for real frames. A shared-memory
  transport (host-pointer import into Vulkan) would remove the copies.
- The RealityKit run here is the macOS RealityKit of the root (Xcode 27 image), as in 10.INIX-692. It is not a visionOS simulator.
