# 10.INIX-715: RealityKit render under dxrun, CoreRE past MPS set-up

Goal: answer softmtl's device and pixel-format queries the way the Mac's device does, get CoreRE through its set-up, then render the
`RealityRenderer` box and scene of 10.INIX-710 and compare the pixels with the Mac (box fnv `398ebe40f9a241f7`, scene fnv `6467b584acba3f2d`).

State: partial.
- **Set-up:** CoreRE gets through set-up, and the background matches the Mac pixel for pixel.
- **Pipelines:** after the Mac-measured device answers and argument reflection for refused functions, CoreRE builds the box's
  `UnlitMaterialDefinition` and the scene's PBR pipeline, and draws with them.
- **Not drawn:** the translator refuses their fragment functions (section 4b), so the box and the sphere are not drawn. Both cases are
  DIFF, and only the objects' pixels differ.

| Check | Linux (dxrun, softmtl, mtlhost on RADV) against the Mac | Class |
|---|---|---|
| RealityKit box, as received from 10.INIX-714 | MPS asserts during CoreRE set-up ("format 81 must be writable"); no frame (`artifacts/inix-715/compare710-baseline.txt`) | **REFUSED** |
| RealityKit box, this row | set-up completes, exit 0; the background matches the Mac pixel for pixel; the box is not drawn (fsUnlit refused, section 4b): its 805 pixels differ, max channel difference 204 | **DIFF** |
| RealityKit scene (`Scene.usdz`), this row | background equal; the sphere is not drawn (fsRealityPbr refused): 60 pixels differ, max channel difference 28 | **DIFF** |
| 598 gate (Mac-built `metalrun598`, `gate598.py`) | 53 same, 0 within the ULP bound, 0 different at 6896e8bf and again after the translator and device-answer changes (`artifacts/inix-715/gate598.txt`) | **EQ** |

## Black-box rules followed

Every device answer here comes from one of two sources: what the Mac's own device reports to our probe program (`scripts/reality/probe715.m`,
run on a Mac oracle through `xctest-oracle.yml` with `scripts/reality/capture715.sh`), or the public Metal API. Nothing else was used:

- No Apple binary was disassembled, decompiled, byte-patched or symbolicated. That covers RealityKit, CoreRE, MetalPerformanceShaders,
  Metal, CoreUI, CoreImage and the dyld shared cache.
- No crash address was mapped to an Apple symbol, and `INIX_SOFTMTL_SYM` was not used.
- MPS internals were not read.
- The CoreRE and MPS shader libraries are only parsed by our translator (`air2spv.py`) as in earlier rows. Only argument and struct
  reflection metadata is used for the reflection answers, and no shader was read by hand.

## 1. Past the MPS assertion: families and pixel format 500

Mac run 42167629884 (`artifacts/inix-715/mac-capture715-xcode26-run42167629884.txt`, Xcode 26, the paravirtual device) reports
`supportsFamily` YES for 1001-1005 (Apple1-5), 2001 and 2002 (Mac1, Mac2) and 3001-3003 (Common1-3). softmtl now answers that list by
default. `INIX_SOFTMTL_FAMILIES` still overrides it. With that list, MPS's format-81 check passes.

Next, CoreRE probes MPS with 8x8 read/write textures in pixel formats 81, 55 and 500. 500 is not a public `MTLPixelFormat`. softmtl now
returns nil from `newTextureWithDescriptor:` (on the device and on heaps) for any pixel format it has no table entry for, and CoreRE carries
on. Nothing about format 500 was taken from MPS.

## 2. sRGB storage

Vulkan has no sRGB storage images, while Metal allows shader writes and read_write access to `RGBA8Unorm_sRGB` (81) and `BGRA8Unorm_sRGB`
(71, 80). Here is how such a texture is handled now:

- `inixmtl.c` creates it with a mutable format and a unorm storage view (`IMTexture.sview`).
- The texture handle carries bit 33.
- `air2spv.py` encodes on `write` and decodes on read_write `read` when that bit is set.

The Mac fixture that measures exact bytes (`srgb715.swift` and `srgb715.metal`) did not run in 42167629884, because the Xcode 26 runner has
no Metal toolchain. It is in the queued Xcode 27 run.

## 3. Reflection, and other host fixes CoreRE needed

CoreRE places its constants by reflection. It calls `newRenderPipelineStateWithDescriptor:options:reflection:error:` and the function's
`reflectionWithOptions:`, then reads each `MTLBufferBinding`'s `bufferStructType` members. Without that reflection, its fragment constants
stayed zero. Now:

- **air2spv.py** emits, from argument metadata only:
  - `arg` lines;
  - `optbuffer SLOT` for an unread or function-constant buffer argument;
  - `bufmember SLOT DEPTH OFFSET SIZE COUNT TYPE NAME` for each struct member, depth first, where COUNT is the array length or 0.
- **mtlwire.h and mtlhost.c** carry the arguments and members in the `MW_FN` reply.
- **softmtl** builds `MTLRenderPipelineReflection`/`MTLComputePipelineReflection`-shaped objects from them: bindings, struct types, struct
  members and array types.

With this in place, the background fragment constants are `(0.0223, 0.0550, 0.1088, 1)`, which matches the Mac's background (BGRA
`1c0e06ff`).

Other host fixes found on the way:

- **Unbound buffer arguments.** One without a function constant now gets a 1 MiB zero buffer, logged once per function. Before, the read
  faulted RADV (GPUVM fault, lost device).
- **Sampler slots.** Samplers are shared by key; CoreRE ran out of the 256 sampler slots without that.
- **Format 260.** `Depth32Float_Stencil8` maps to `VK_FORMAT_D32_SFLOAT_S8_UINT`, with depth-aspect copies.
- **Tracing.** `INIX_MTLHOST_TRACE` is now a level (2 adds render passes, blend state and buffer contents; 3 adds vertex data).
  `INIX_SOFTMTL_TRACE` also logs render pipelines, function look-ups and the selectors a caller checks with `respondsToSelector:` that
  softmtl does not answer.

## 4. Why the frame is black

From `artifacts/inix-715/softmtl-pipelines-functions.txt` and `artifacts/inix-715/mtlhost-refusals.txt`:

1. **CoreRE builds one render pipeline, the background composite.** It is `realityRendererBackgroundDefinition`, with 0 linked functions.
   It looks up `vsUnlit` (27 times) and `fsUnlit` (23 times), the box's `UnlitMaterial`, but never builds a pipeline from them. The host ran
   4 draws, all of them background, and skipped none. softmtl answers those functions' `functionConstantsDictionary` with an empty
   dictionary and `vertexAttributes`/`stageInputAttributes` with empty arrays, which is the likeliest reason CoreRE gives up. What the Mac
   answers is what the queued runs measure.
2. **The host translator refuses the material's functions.** Even once a pipeline is built:
   - `vsUnlit` has an indirect call, a call through a function pointer;
   - `fsUnlit` takes `air.thread_index_in_quadgroup`;
   - `surfaceShader_UnlitMaterial` is a stitchable function with a void result.

   1082 functions are refused across the CoreRE, MPS and mxi libraries. The table in `mtlhost-refusals.txt` groups them by reason.
3. **The background draw covers no pixels.** Clearing the target to magenta first leaves magenta, and blending is off with a full write
   mask. Its view constants (`crWorldToViewArray` and the other `[2]` members) were zero because array members had no `MTLArrayType`.
   That is added now, but the frame did not change, and whether the matrices are filled has not been checked yet.

## 4a. After 20d4d9ad and 25c62825

- **Constants and vertex attributes.** `functionConstantsDictionary` and `vertexAttributes` are now answered from the function's own
  metadata through a new wire op, `MW_FNMETA`:
  - air2spv.py emits `fconst INDEX TYPE NAME` and `vattr LOCATION TYPE NAME` lines, also for a refused function, from its headers with the
    bodies dropped;
  - vsUnlit now reports 9 constants and 15 vertex attributes, and fsUnlit 31 constants.
- **The background draw changed** (`artifacts/inix-715/compare710-meta.txt`). CoreRE now gives it a vertex descriptor: a full-screen quad,
  positions (-1,1) (-1,-1) (1,-1) (1,1), and an indexed triangle list of 6 uint16 indices. The draw now covers two wedges at the left and
  right edges in red, against the Mac's uniform background. Its `entityConstants` and `viewConstants` buffers are still all zero at draw
  time. CoreRE reads the struct members of the reflection (2, 24 and 28 of them), so the Mac's REFL answers for the same members are the
  next comparison.
- **CoreRE still builds no pipeline for vsUnlit and fsUnlit.**
- **Translator.** It now handles `air.thread_index_in_quadgroup` (the subgroup lane & 3), and marks subgroup builtins Flat in fragment
  functions. That clears the VUID-04744 refusals. fsUnlit now stops at a value-ordering refusal ("used before definition") after
  inlining. That one is left to the translator's general ordering work: finding it would mean studying the structure of CoreRE's shader,
  which this row does not do.

## 4b. What the Mac probe showed (run 42195571846), and where the box stands

The probe ran fully on the Mac at 549b0912. Two earlier runs aborted inside our own probe: once on a device getter that throws, once on a
Metal assertion for a depth format. The artefacts are `artifacts/inix-715/mac-probe715-xcode26-run42195571846.txt` and
`mac-seq715-xcode26-run42195571846.txt`.

- **Pipelines.** The Mac builds `UnlitMaterialDefinition` (vsUnlit + fsUnlit, colour format 115), the background pipeline (format 80), and
  for the scene vsRealityPbr + fsRealityPbr. None of them has linked functions.
- **Device answers.** The Mac answers `supportsFunctionPointers` NO. It reports 15 vertex attributes for vsUnlit, as we now do.
- **Reflection.** Its reflection for the view constants is what softmtl now answers: arrays of length 2, stride 64, float4x4 elements.
  Every binding is `argument` YES.
- **Format 500.** During render710, CoreRE on the Mac creates no texture in the private formats 500-552. Our probe's own format test
  creates them, which is all the FMT lines show. On our side CoreRE tries an 8x8 texture in format 500 after its MPS checks. softmtl
  returns nil, and CoreRE carries on.
  - Accepting the format instead stops at MPS's own assertion that "texture format 500 must be writable". MPS sends our objects nothing
    before that assertion, so getting past it that way would need MPS internals, which the brief rules out. The nil answer stays.
- **Answers changed to match the Mac:** separate depth and stencil, texture swizzle, float32 filtering, MSAA 32b, write rounding modes,
  automatic heap type, 8 GiB maximum buffer length. After these, **the background matches the Mac pixel for pixel**. Only the box's 805
  pixels and the sphere's 60 pixels differ (`artifacts/inix-715/compare710-macanswers.txt`).
- **Why CoreRE built no material pipeline.** CoreRE's own log (os_log, `INIX_SOFTMTL_OSLOG=1`) says it: "Shader is flagged to use
  StandardEngineResources but does not declare all required arguments", then "Pipeline data for technique UnlitOpaque failed compilation!".
  The reason was that refused functions reflected no arguments. They now reflect the arguments their metadata declares (`marg` and
  `mmember` lines over `MW_FNMETA`). CoreRE then builds `UnlitMaterialDefinition` and the PBR pipeline and draws with them.
- **Translator changes for the box shaders**, all generic:
  - calls through function pointers, visible function tables and `get_function_pointer` are null, because the device has no function
    pointers (as on the Mac);
  - derivatives outside fragment functions are 0;
  - a switch's successors are part of the block order;
  - a constant vertex step function becomes a stride-0 binding.

  vsUnlit and vsRealityPbr now translate.
- **What still blocks the box:**
  - fsUnlit: after inlining, a helper call passes 12 arguments to a definition with 15 parameters. The translator now refuses that
    explicitly instead of leaving values undefined.
  - fsRealityPbr: a pointer mixes address spaces.

  Finding the cause of either would mean studying the structure of CoreRE's shader, which this row does not do. Both remain translator
  work for a row allowed to do it.

## 5. The Mac probe

`probe715.dylib` goes in with `DYLD_INSERT_LIBRARIES` through `env`. SIP drops `DYLD_*` when it starts `/usr/bin/perl`, which is why the
probe did not load in 42167629884. It wraps the public `MTLDevice`, `MTLTexture`, `MTLHeap`, command buffer and encoder methods, and logs:

- `CALL`: the first call of each kind, and its answer;
- `SEQ`: every encoder and command-buffer call in order;
- `FMT`: texture creation per pixel format;
- `REFL`, `FNREFL`: the reflection the device returns;
- `PIPE`: each render pipeline asked for (label, functions, linked functions);
- `FN`, `FNC`, `FNA`: per function, its constants and vertex attributes.

The same dylib runs under dxrun with softmtl, so both sides are measured the same way.

## 6. Open

- **Mac runs 42164046944 (Xcode 27) and 42172720616 (Xcode 26).** Both are queued, and both check out the branch head, so they run the
  PIPE/FN probe. From their logs: answer `functionConstantsDictionary` and `vertexAttributes` as the Mac does, carried over mtlwire, and
  check the sRGB bytes.
- **Translator:** indirect calls through linked or visible functions, with targets from the pipeline descriptor; `thread_index_in_quadgroup`;
  void stitchable results.
- **Then:** rerun the box and scene, and compare with `reality710.py compare`.

## Reproduce

```sh
# Mac: xctest-oracle.yml with script=scripts/reality/capture715.sh, runner=xcode27 or xcode26
# Linux (render and 598 gate):
DXRUN=.../dxrun DXROOT=/var/tmp/inix-692/root sh scripts/reality/run710.sh WORK MACDIR   # MACDIR from reality710.py extract
```
