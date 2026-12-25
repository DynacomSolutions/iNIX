# 4.INIX-533: Linux-written metallibs on the Metal runtime (macOS VM and simulators)

Verdict: all 70 Linux-written libraries of each Xcode release (the output of 4.INIX-532, byte-equal to Xcode's) are accepted by `makeLibrary(data:)`. On the macOS VM and in the iOS and tvOS simulators (iOS 27.0 and 26.0, tvOS 27.0 and 26.0) every compute, render and function-constant pipeline state is created and every dispatch or draw with a known result matches. Limits found: the simulator needs the simulator-targeted library; its GPU has no argument buffers and no mesh pipelines; mesh draws crash the VM's paravirtual GPU for Xcode's own library too.

Evidence: `docs/research/artifacts/inix-533/runner-log-xcode26.txt` (Mac run 40869551575, Xcode 26.0, macOS 26.5, iOS 26.0 simulator) and `runner-log-xcode27.txt` (run 40869555900, Xcode 27.0, iOS 27.0 simulator). Libraries: `artifacts/inix-533/linux/xcode26|xcode27/<source>-<platform>.metallib`, written by `scripts/appletools/gen_533.py` through `msl.compile_library` (140 files, each checked byte-equal to the Xcode output of 4.INIX-532 when written). Tool: `examples/vm-runtime-fixtures/src/metalload533.swift`; runner script `scripts/metal-wine/load533.sh` (workflow `xctest-oracle.yml`, `script=`, `runner=xcode26|xcode27`); the tool is built for macOS and for the iOS and tvOS simulator SDKs and run with `xcrun simctl spawn`, one process per library.

## What each load did

| Where | Libraries | Result |
|---|---|---|
| macOS VM (`Apple Paravirtual device`, argument buffers tier 1), `*-macosx` | 10 per release | all load; 10 compute kernels, the function-constant kernel (with values), the argument-buffer kernel (encoder, textures), render pairs `tri_vertex`+`tri_fragment` (pixel equals the texel) and `vtx`+`frag`: pipelines made, results equal the CPU result; mesh pipeline `tri_mesh`+`mesh_frag` is created |
| macOS VM, mesh draw | 1 per release | the process segfaults in `drawMeshThreadgroups` for the Linux-written library and for Xcode's own `mesh-macosx.metallib` alike (paravirtual GPU limit, not the library) |
| iOS 27.0 simulator (`Apple iOS simulator GPU`), `*-iphonesimulator` | 10 | all load, all pipelines made, kernels (`add_arrays`, `scale_add`, `lab_fill`, `reduce_sum`, `scaled` with constants) and both draws match |
| tvOS 27.0 simulator, `*-appletvsimulator` | 10 | same as iOS: 10 of 10 exit 0 |
| iOS simulator, `*-iphoneos` (device-targeted) | 10 | `makeLibrary(data:)` accepts, but every pipeline fails: `CompilerError 2 "Target OS is incompatible: library was not compiled for the simulator"` |

Xcode 26.0 and its iOS 26.0 simulator give the same results with the 26 libraries.

## Is the simulator's Metal good enough?

For compute, render and function constants: yes. The kernels and the full-screen draw give the same bytes as the VM's GPU. For features that need hardware, no: `argumentBuffers=0` (the argument-buffer kernel builds its pipeline but `makeArgumentEncoder` traps, so the dispatch is skipped), mesh pipelines assert `not supported in the simulator`, and the device-targeted library is refused (the build must use the `-simulator` triple, now produced by the Linux route: OS byte 0x87/0x88/0x8c, `air64_v29-apple-ios27.0.0-simulator`). Mesh and argument buffers can be run only on the macOS VM, and on it mesh draws crash; they stay at pipeline creation.

## Gaps

- Nothing ran on a physical device (Thomas has an iPhone only; last resort).
- Mesh draw, and the visionOS simulator, are not covered (visionOS simulators are parked, 10.INIX-485).
- The vertex-only pipeline for `lab_vertex` could not be made (Metal requires a void vertex function when rasterisation is off); it is not exercised.
- Results compare with a CPU result for five kernels, the function-constant kernel, the argument-buffer kernel (macOS only) and two draws; the rest of each library is loaded and its pipelines created only.
