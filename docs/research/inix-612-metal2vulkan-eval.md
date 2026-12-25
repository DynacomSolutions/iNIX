# 4.INIX-612: metal2vulkan, built and measured once against the 4.INIX-598 gate

Verdict, for the owner to decide on (nothing here is adopted): metal2vulkan (steelbrain, Rust, commit `219f013`) built offline in about 2 minutes and ran the whole 4.INIX-598 gate on RADV with a Rust port of the same lab program. Against Apple's GPU (Xcode 26.0 and 27.0 captures, which are equal) it gives **54 same, 0 within the ULP bound, 1 different, 0 refused** of 55 cases; iNIX's translator gives 54 same, 1 within the documented 1-ULP bound, 0 different. The one difference is the same case for both, `wide.div_arrays` (a fast-math float divide): metal2vulkan uses the device's native divide, which is up to 2 ULP from Apple's answer (within Metal's own 2.5-ULP allowance), where iNIX divides in double and stays within 1 ULP. Every other byte matches, including the mesh and object draws, fused multiply-add and half division, which iNIX had to fix by hand in 4.INIX-598.

On lavapipe (Mesa 26.1.6) metal2vulkan gives **52 same, 1 within the ULP bound, 2 different, 0 refused** of 55, on both Xcode captures; iNIX gives 54 same, 1 within the bound, 0 different. The two differences are the fused multiply-add cases this document predicted, `fconst.scaled.RB` and `pipeline.scale_add.R`. They come from lavapipe not fusing `a * b + c`, which 4.INIX-598 worked around in iNIX for CPU devices and which metal2vulkan leaves to the device. `wide.div_arrays` stays within the bound on lavapipe, unlike on RADV: it is byte-equal to iNIX's result and at most 1 ULP from the Mac.

On the 4.INIX-540 public-shader corpus (176 Apple-compiled macOS metallibs, 8566 functions) metal2vulkan compiles 8530 functions and runs 8363; iNIX's translator compiles 6350 and its runtime runs 231. The gap is widest outside the compute kernels iNIX was built for: of the 168 fragment functions metal2vulkan runs 154 and iNIX 23.

## What was fetched, and how it was run

- Source: `https://github.com/steelbrain/metal2vulkan/archive/219f01365dc4c8eb346816c405b5b17403793764.tar.gz`. That commit was `master` and `HEAD` on 2026-10-31, and is the commit 4.INIX-598 read. sha256 `1a501b5b23e1cd278eecec3bd89e01e6fddcab5c876805ad5b3bca7b73f5050c` (279 090 768 bytes).
- The tree has no `Cargo.lock`. One was generated, and `cargo vendor` vendored 51 crates in the same fetch, into `/var/tmp/inix-612` only. No other download was made. The crate list, with versions and licences, is in `artifacts/inix-612/source-pin.txt`.
- Everything after the fetch ran with the network off (`unshare -rn`), with `CARGO_NET_OFFLINE` and the vendored sources. The toolchain was rustc 1.98.0: the tree pins 1.98.1, which is not installed, and asks for at least 1.98. Scripts and harnesses live outside the fetched tree, Python ran with `-I`, and paths were passed as arguments.
- The harnesses are not committed (this row commits only this document and small result files). They are kept under `.data/DynacomSolutions/iNIX/inix-612/harness/`:
  - `src/main.rs`: `metalrun612`, the port of `examples/vm-runtime-fixtures/src/metalrun598.swift` to `metal2vulkan-runtime`. It makes the same calls in the same order, with the same RNG and inputs, and prints the same `CASE`/`HEX` lines, so `gate598.py` compares it unchanged.
  - `src/corpus.rs` (`m2v540`) and `inix540run.c`: the two corpus runners.
  - `drive540.py`, `sum540.py`, `divulp.py`, `stages.py`, `resume.py`: the driver, the summary and the checks.
- `/var/tmp/inix-612` (source, vendored crates, build output, 4.3 GB) was deleted at the end.
- The lavapipe run came later, under a second owner approval (2026-10-31) for exactly two fetches, both into `/var/tmp/inix-612b`:
  - The same metal2vulkan archive, which matched the sha256 above, and the 23 crates that `metalrun612` needs, vendored with `cargo vendor --locked` from the kept `harness/Cargo.lock`.
  - Arch's `vulkan-swrast-1:26.1.6-1-x86_64.pkg.tar.zst` from `archive.archlinux.org`, sha256 `d36fab16d875f5152808a4c1f77364dab07628b9fa86d64a16be74982028ff1b` (2 413 186 bytes).
  - <ci-node> held no earlier sha256 for that package version, so that value was recorded at the fetch, not checked against an earlier record. Its `.sig` would have been another download, so the signature was not checked. Its `.PKGINFO` gives the same build date and packager as the installed `vulkan-radeon 1:26.1.6-1`, from the same Mesa build.
  - The package was unpacked, not installed. `VK_DRIVER_FILES` and `VK_ICD_FILENAMES` named a manifest with the absolute path of the unpacked `libvulkan_lvp.so`, and the Vulkan loader's log names that file. <ci-node> has no other lavapipe driver, and the device was llvmpipe. The manifest and scripts sat outside the fetched trees.
  - The build and all runs used `unshare -rn` and offline cargo. `src/main.rs` was unchanged; only the path in the copied `Cargo.toml` moved. The offline build took 118 s.
  - Control: the rebuilt binary on RADV reproduced every `CASE` and `HEX` line of the committed `m2v-radv.log`.

## Gate against the Mac (4.INIX-598 corpus)

Inputs: `artifacts/inix-532/oracle-xcode26` (11 corpus libraries), `artifacts/inix-127/oracle/wide/metal` (27 wide kernels), and the Mac capture `artifacts/inix-598/mac-xcode26.log`, compared by `scripts/metal-linux/gate598.py`. The run against `mac-xcode27.log` gives the same result (`gate-m2v-radv-xcode27.txt`). Mesh and object draws compare with the Mac's vertex-pipeline triangle, as in 4.INIX-598. Device: AMD Radeon RX 9070 XT, RADV (Mesa 26.1.6). The iNIX columns are the committed 4.INIX-598 results (`gate-radv.txt`, `gate-lavapipe.txt`). lavapipe is llvmpipe on LLVM 22.1.8 with 256-bit vectors, the device name in both iNIX's and metal2vulkan's logs.

| | same | within 1 ULP (documented bound) | different | refused |
|---|---|---|---|---|
| iNIX translator, RADV | 54 | 1 | 0 | 0 |
| iNIX translator, lavapipe | 54 | 1 | 0 | 0 |
| metal2vulkan, RADV, default policy | 54 | 0 | 1 | 0 |
| metal2vulkan, RADV, `DevicePolicy::exact_answers()` | 54 | 0 | 1 | 0 |
| metal2vulkan, lavapipe, default policy | 52 | 1 | 2 | 0 |
| metal2vulkan, lavapipe, `DevicePolicy::exact_answers()` | 52 | 1 | 2 | 0 |

`exact_answers()` changes the runtime's ordering and caching choices, not arithmetic: the docs call the device's native arithmetic "the contract". Both policies gave identical bytes. A second run from an empty shader cache also gave identical bytes: 5.1 s cold and 0.8 s warm for all 55 cases, against 4.7 s for iNIX's translator to translate the same 38 libraries.

On lavapipe the same holds. Both policies, a repeat run and a run from an empty shader cache gave identical bytes (1.3 s cold, 0.5 s warm). `mac-xcode26.log` and `mac-xcode27.log` gave identical gate files (`gate-m2v-lavapipe.txt`, `gate-m2v-lavapipe-xcode27.txt`, `gate-m2v-lavapipe-exact-policy.txt`; the raw log is `m2v-lavapipe.log`).

The exact gate lines for both Xcodes:

```
gate598: 52 same, 1 within the documented ULP bound, 2 different or missing, 53 Mac cases
DIFF fconst.scaled.RB: 353 bytes differ in 348 words/pixels; first at byte 8: 0f708fbe (Mac) vs 10708fbe (Linux)
DIFF pipeline.scale_add.R: 338 bytes differ in 336 words/pixels; first at byte 0: ddf1f33f (Mac) vs def1f33f (Linux)
WITHIN-ULP wide.div_arrays: 298 bytes differ in 297 words/pixels; first at byte 0: 2122a4be (Mac) vs 2022a4be (Linux); at most 1 ULP
```

The two different cases, 1024 floats each:

| Case | words that differ from the Mac | largest distance from the Mac |
|---|---|---|
| `fconst.scaled.RB` | 348 | 460 ULP |
| `pipeline.scale_add.R` | 336 | 22 ULP |

These bytes are the unfused answers. All 55 cases are byte-equal to iNIX's own experiment with fusing turned off on lavapipe (`.data/DynacomSolutions/iNIX/inix-598/lvp-none.log`; its gate lines are in `inix-598/contraction-experiments.txt`). Which SPIR-V metal2vulkan emits for these two functions was not read, so this shows the result, not the route to it. metal2vulkan's own notices say arithmetic is the device's (`m2v-lavapipe-notices.txt`). The notices match those on RADV, with two more on lavapipe (`native-half-conversion`, `driver-pipeline-cache-kept`) and one fewer (`shared-in-system-memory`).

Against iNIX's committed lavapipe result, these two cases are the only differences in the 55. Against metal2vulkan's RADV result, the same two and `wide.div_arrays` differ.

`wide.div_arrays`, 1024 quotients of random full-mantissa floats (`div-arrays-ulp.txt`):

| | equal to the Mac | 1 ULP from the Mac | 2 ULP from the Mac | against the exact quotient |
|---|---|---|---|---|
| Apple GPU (the Mac capture) | | | | 727 exact, 297 at 1 ULP |
| iNIX, RADV and lavapipe (divides in double) | 727 | 297 | 0 | 1024 exact |
| metal2vulkan, RADV (native `OpFDiv`) | 849 | 136 | 39 | 725 exact, 299 at 1 ULP |
| metal2vulkan, lavapipe (native `OpFDiv`) | 727 | 297 | 0 | 1024 exact |

Neither translator reproduces Apple's divide, whose rule is still unknown (4.INIX-598). On RADV metal2vulkan is closer to Apple's results case by case, but its worst case is 2 ULP. That is outside the 1-ULP bound the gate allows, so the gate reports this case as different. On lavapipe the device's divide is correctly rounded, so metal2vulkan's bytes equal iNIX's and the case stays within the bound. The divide result therefore depends on the device. Every other case is byte-equal to iNIX's RADV run as well (`m2v-radv.log` against `inix-598/linux-radv.log`).

On creating the pipelines, metal2vulkan printed its precision notes to stderr (`m2v-radv-notices.txt`): `float-tininess-after-rounding`, `device-denormals`, `native-nan-encoding`, `native-dot`, `device-color-conversion`, `device-interpolation` and `shared-in-system-memory`. None of them changed a byte in this corpus.

Per case:

| Case | iNIX, RADV | iNIX, lavapipe | metal2vulkan, RADV | metal2vulkan, lavapipe |
|---|---|---|---|---|
| `argbuf.use_args.A` | same | same | same | same |
| `argbuf.use_args.R` | same | same | same | same |
| `compute.add_arrays.A` | same | same | same | same |
| `compute.add_arrays.R` | same | same | same | same |
| `compute.reduce_sum.A` | same | same | same | same |
| `compute.reduce_sum.R` | same | same | same | same |
| `fconst.scaled.A` | same | same | same | same |
| `fconst.scaled.R` | same | same | same | same |
| `fconst.scaled.RB` | same | same | same | different (at most 460 ULP) |
| `lab.lab_fill.A` | same | same | same | same |
| `lab.lab_fill.R` | same | same | same | same |
| `lab.lab_vertex+probe.fill_colour.A` | same | same | same | same |
| `lab.lab_vertex+probe.fill_colour.R` | same | same | same | same |
| `labios.lab_fill.A` | same | same | same | same |
| `labios.lab_fill.R` | same | same | same | same |
| `mesh.tri_mesh+mesh_frag` | same (vertex triangle) | same (vertex triangle) | same (vertex triangle) | same (vertex triangle) |
| `object.tri_object+tri_mesh_obj+obj_frag` | same (vertex triangle) | same (vertex triangle) | same (vertex triangle) | same (vertex triangle) |
| `pipeline.scale_add.A` | same | same | same | same |
| `pipeline.scale_add.R` | same | same | same | different (at most 22 ULP) |
| `pipeline.tri_vertex+tri_fragment.tex1` | same | same | same | same |
| `pipeline.tri_vertex+tri_fragment.tex4` | same | same | same | same |
| `probe.add_arrays.A` | same | same | same | same |
| `probe.add_arrays.R` | same | same | same | same |
| `render.vtx+frag.flat` | same | same | same | same |
| `render.vtx+frag.gradient` | same | same | same | same |
| `render.vtx+frag.meshtri` | same | same | same | same |
| `shader.add_arrays.A` | same | same | same | same |
| `shader.add_arrays.R` | same | same | same | same |
| `wide.add_chars` | same | same | same | same |
| `wide.add_const` | same | same | same | same |
| `wide.add_float4s` | same | same | same | same |
| `wide.add_halves` | same | same | same | same |
| `wide.add_ints` | same | same | same | same |
| `wide.add_shorts` | same | same | same | same |
| `wide.add_uchars` | same | same | same | same |
| `wide.add_uints` | same | same | same | same |
| `wide.add_ushorts` | same | same | same | same |
| `wide.copy_texture` | same | same | same | same |
| `wide.div_arrays` | within 1 ULP | within 1 ULP | different (at most 2 ULP) | within 1 ULP |
| `wide.div_halves` | same | same | same | same |
| `wide.div_ints` | same | same | same | same |
| `wide.div_uints` | same | same | same | same |
| `wide.mul_arrays` | same | same | same | same |
| `wide.mul_halves` | same | same | same | same |
| `wide.mul_ints` | same | same | same | same |
| `wide.mul_shorts` | same | same | same | same |
| `wide.mul_swapped` | same | same | same | same |
| `wide.mul_uints` | same | same | same | same |
| `wide.scale_floats` | same | same | same | same |
| `wide.scale_ints` | same | same | same | same |
| `wide.sub_arrays` | same | same | same | same |
| `wide.sub_ints` | same | same | same | same |
| `wide.sub_shorts` | same | same | same | same |
| `wide.sub_swapped` | same | same | same | same |
| `wide.sub_uints` | same | same | same | same |

lavapipe matters for one known reason. In 4.INIX-598, lavapipe did not fuse `a * b + c` and split SPIR-V's `Fma`; iNIX now computes the fused value in double on CPU devices. metal2vulkan's ledger says it uses the device's native arithmetic, and the run confirms the prediction: `fconst.scaled.RB` and `pipeline.scale_add.R` differ on lavapipe. The other `fconst.scaled` and `pipeline.scale_add` cases stay the same. This also matters for CI: the runner image has no GPU, and the `metal-linux` job runs this gate on lavapipe. As it stands, metal2vulkan would fail that gate, though the image's lavapipe (Mesa 25.2.8, 4.INIX-598) was not the one measured here.

## The 4.INIX-540 public-shader corpus

The corpus is 192 pinned `.metal` files (`examples/metal-real-corpus/pins.json`). The Mac compiled 176 of them for macOS: those are the 4.INIX-540 oracle metallibs, and all 176 sha256 values are in `artifacts/inix-540/oracle-sha256.txt`. Two of the 176 hold no function. Both translators take these Apple metallibs. iNIX's own MSL front end makes 23 of the 192 files byte-equal to Apple's, so for those files its results are the ones shown here.

How each function was counted, the same for both sides:

- **compiles**: the translator turns the function into SPIR-V. For iNIX, `air2spv.py` writes a module that passes `spirv-val` (taken from its `library.txt`). For metal2vulkan, `Device::compile_function` succeeds on the RADV device, or the function's pipeline state was made. A fragment function compiled alone may ask for its attachments.
- **runs**: a pipeline state and one command complete on RADV.
  - A kernel runs one threadgroup of one thread.
  - A fragment function runs a three-vertex draw into a 32x32 RGBA8 target. It is paired with the first vertex function whose pipeline links: its own library's first, then those of the other libraries in its project.
  - A vertex function counts as run when a fragment function ran with it.
  - Resources are zero-filled: 64 KiB buffers and 16x16 textures. metal2vulkan binds each argument from the function's reflection, with textures of the declared type. iNIX's runtime has no reflection API, so every slot is bound: 31 buffers, 16 RGBA8 textures, 16 samplers and 4 threadgroup slots.
  - Function constants: metal2vulkan gets zero for each declared constant. iNIX uses its specialisation defaults.

"Runs" therefore means the code was accepted and executed without a fault. It does not mean the output was correct, because nothing here has an Apple reference.

| Project | Stage | Functions | iNIX compiles | iNIX runs | metal2vulkan compiles | metal2vulkan runs |
|---|---|---|---|---|---|---|
| Forge | kernel | 11 | 0 | 0 | 11 | 11 |
| GPUImage3 | fragment | 75 | 0 | 0 | 75 | 75 |
| GPUImage3 | vertex | 5 | 1 | 0 | 5 | 4 |
| Inferno | visible (`[[stitchable]]`) | 34 | 0 | 0 | 0 | 0 |
| MetalPetal | fragment | 78 | 21 | 21 | 78 | 77 |
| MetalPetal | kernel | 8 | 4 | 4 | 8 | 8 |
| MetalPetal | vertex | 3 | 3 | 1 | 3 | 3 |
| llama.cpp | kernel | 1064 | 80 | 80 | 1064 | 916 |
| mlx | kernel | 7261 | 6233 | 118 | 7261 | 7261 |
| sample-metal | fragment | 15 | 3 | 2 | 15 | 2 |
| sample-metal | kernel | 4 | 3 | 3 | 4 | 4 |
| sample-metal | vertex | 8 | 2 | 2 | 6 | 2 |
| **all** | | **8566** | **6350** | **231** | **8530** | **8363** |

Reading the counts:

- **iNIX's runtime keeps only the first 256 functions of a library** (`inixmtl.c`, `l->fns = calloc(256, ...)`). The 6331 mlx kernels beyond that were never reachable, although `air2spv.py` translated 5539 of them. This is a small fix, and it is a follow-up.
- **Device losses.** Some dispatches with zero-filled inputs hung the GPU (amdgpu ring timeouts). A lost Vulkan device fails every later command in that process, so the rest of that library was not measured:
  - iNIX lost the device once in each of three mlx libraries (`binary`, `binary_two`, `copy`), which left 573 compiled kernels unmeasured. iNIX has no bounds containment.
  - metal2vulkan lost it on two llama.cpp `kernel_mul_mv_mma_*` kernels, which left 146 of that library's 150 unmeasured.
  - Zero inputs are not what these kernels expect, so a hang is not proof of a translation fault. Apple's GPU was not run with these inputs.
  - The kernel log shows 25 ring timeouts during these runs, and every reset succeeded. 21 of them came from a bug in my resume loop, which re-ran the same hanging metal2vulkan kernel. The loop was stopped, and the GPU answers normally afterwards.
- **sample-metal**: metal2vulkan compiles every render function, but the harness gives no vertex descriptor. A pipeline whose vertex function reads `[[stage_in]]` attributes then fails with `NeedsInput(VertexDescriptor)` or `InvalidDescriptor(VertexAttribute)`, or with `UnwrittenFragmentInputs` when it is paired with the wrong vertex function. iNIX supports no vertex descriptors at all.
- **Inferno**: its 34 functions are `[[stitchable]]` visible functions for SwiftUI and Core Image, not pipeline entry points. Both sides refuse them.
- **iNIX's top refusals** (`corpus540-report.txt`):
  - `bfloat` (719)
  - functions `llparse.py` cannot read (572, "unexpected end of line")
  - modules with helper functions (`module defines [...]`)
  - `spirv-val` failures on its own output: 89 structured-selection exits, 55 `OpUConvert` of equal width, 48 `ConvertUToF` operands. These failures are bugs and refuse every GPUImage3 fragment function.
  - missing intrinsics: `dot`, `fmod`, `fast_saturate`, `get_width_texture_*`, simdgroup shuffles and sums
- **metal2vulkan's only translation refusals**: 4 `NeedsInput(FramebufferFetch)` for functions compiled alone (their pipelines were made), 2 `NeedsInput(VertexDescriptor)`, and the 34 visible functions.

Files:

- `corpus540-summary.tsv`: the table above.
- `corpus540-report.txt`: run categories and the top refusal reasons.
- `corpus540-functions.tsv.gz`: one row per function and side, with the reason and the run detail.
- The raw runner output is in `.data/DynacomSolutions/iNIX/inix-612/corpus-results/res-txt.tgz`.

## Licence terms

- The project is dual-licensed `GPL-2.0-or-later OR LGPL-3.0-or-later`, at the user's choice (`LICENSE`, `LICENSE-GPL-2.0`, `LICENSE-GPL-3.0`, `LICENSE-LGPL-3.0`). Each published crate carries the notice and the three texts.
- The crates linked into the runtime are permissive: `ash`, `libc`, `libloading`, `sha2` and its digest crates, `serde_json`, `memchr`, `itoa` and `zmij`, under MIT, Apache-2.0, ISC or Unlicense. The others vendored here are build-time or test-only, or macOS-only (`objc2*`, `rusqlite` for the validation crate).
- What that would mean for iNIX:
  - Under LGPL-3.0, iNIX can ship metal2vulkan inside its tools if it is a separate shared library (a Rust `cdylib` that users can replace). iNIX must also ship the corresponding source (the pinned tree, any changes, and the vendored crates) and the licence texts.
  - Linking it statically into an iNIX binary that is not under the LGPL would also mean shipping what a user needs to relink it. With Rust, that means object files.
  - The GPL option would put any iNIX binary linked with it under the GPL.
  - iNIX's own `LICENSE` file is still empty, so the remaining question, iNIX's own licence, is the owner's to answer. This is a reading of the terms, not legal advice.
- `crates/metal2vulkan/src/metal/generated.rs` says it was generated from the macOS 27.0 SDK `Metal.framework` headers (enum names and values). This is the same kind of interface data iNIX already handles.

## Build time

| Step | Time | Notes |
|---|---|---|
| Fetch archive + `cargo vendor` (network on, once) | under 2 minutes | 279 MB archive (fixtures included), 51 crates |
| `cargo build --release -p metal2vulkan --features cli -p metal2vulkan-runtime` from clean, offline | 126 s wall | <ci-node>, 128 threads shared with other work; 25 crates |
| Harness (`metalrun612` + `m2v540`, the crates again in another target dir) | 114 s | each binary 30.8 MB, release, not stripped; the CLI is 14.5 MB |

Size of what would be taken on: translator 380 k lines of Rust, AIR front end 82 k, runtime 271 k, not counting `tests/` directories. With the conformance, devtools and validation crates the tree holds 1.69 M lines. iNIX's own translator and runtime are 3.2 k lines (`air2spv.py` 1518, `llparse.py` 472, `inixmtl.c` 746, `inixmtl.h` 98, `Metal.swift` 350).

## Integration cost

What adopting it would take, measured or estimated as stated:

1. **A C ABI.** The runtime is a Rust API only: it has no C header and no `cdylib`. iNIX's lab programs and apps call Metal from Swift through `scripts/metal-linux/runtime/Metal.swift`, which wraps a C core of 54 functions (`inixmtl.h`). Taking metal2vulkan means:
   - writing a small Rust `cdylib` that exports those functions over `metal2vulkan-runtime`;
   - pointing `Metal.swift` at it.

   The API is close to Metal's (same objects, snake-case selectors): the 315-line port of `metalrun598.swift` compiled at the first attempt and passed the gate. Estimate: 3 to 5 days for the shim and the Swift changes, then the 4.INIX-533 and 4.INIX-414 programs as checks.
2. **Toolchain.** The CI runner image would need Rust 1.98 or newer and the vendored crates, plus a 2-minute build, or a cached artefact. Vendoring worked offline as is.
3. **What it removes.** The runtime's dependency on Python, `llvm-dis`, `spirv-as` and `spirv-val` goes away: metal2vulkan "runs no external tool". 4.INIX-598 lists that dependency as a gap. The 256-function cap, the missing reflection and the corpus gaps above go away too.
4. **Runtime behaviour to configure:**
   - shaders are cached under the user's cache directory by default (`ShaderCacheOptions` moves them);
   - precision and degrade notices go to stderr unless a `MessageSink` takes them;
   - a `Shared` buffer on a discrete GPU lives in host-cached system memory, and the runtime announces this.
5. **Upkeep.**
   - Upstream is self-described beta (0.x; API, CLI and SPIR-V may change), has a single author, and 0.2.0 is not on crates.io.
   - Pin by commit and re-vendor on each update.
   - Its `float` divide does not stay within 1 ULP of Apple's (above). Matching iNIX's bound would mean carrying a local change, or asking upstream for an exact-divide policy.
6. **Licence obligations** as above: ship it as a shared library with its source and texts.

## Decision for the owner

| | Keep growing iNIX's translator | Adopt metal2vulkan behind iNIX's `Metal` module |
|---|---|---|
| Gate against Apple (55 cases) | 54 same + 1 within 1 ULP, RADV and lavapipe | 54 same + 1 at 2 ULP, RADV; 52 same + 1 within 1 ULP + 2 different, lavapipe |
| Public corpus, compiled / run | 6350 / 231 of 8566 | 8530 / 8363 of 8566 |
| Fragment functions run | 23 of 168 | 154 of 168 |
| Code to own | 3.2 k lines, licence iNIX's own | about 0.73 M lines upstream (copyleft, beta) plus a shim of a few thousand lines |
| Work ahead | the 4.INIX-598 gap list (switch, atomics, simdgroups, textures, blending, depth, vertex descriptors) and the bugs above: weeks | C ABI shim and Swift retarget: days; fused multiply-add on CPU devices; divide bound on RADV |

This row does not choose. The lavapipe question is now answered: adopting metal2vulkan would mean fixing, or accepting, the two fused multiply-add differences on CPU devices, because the CI gate runs on one.

## Gaps

- **Corpus "runs" use zero inputs.** They show that code is accepted and executes, not that it is correct. Device losses leave 573 iNIX kernels and 146 metal2vulkan kernels unmeasured.
- **Harness simplifications:**
  - no vertex descriptors, which costs metal2vulkan the sample-metal render pairs;
  - pairing takes the first vertex function that links, and only the last pairing error is recorded;
  - visible functions are not exercised through function tables.
- **Not run**: metal2vulkan's own conformance and validation suites, and its iOS libraries (`labios` ran: it is in the gate).

## Follow-ups (for the board)

1. Only if the owner adopts metal2vulkan: exact fused multiply-add on CPU devices, as a local change or an upstream policy, then the gate on lavapipe in the CI runner image (Mesa 25.2.8), which has not been measured.
2. iNIX runtime: lift the 256-function cap in `im_library_create`, and add reflection, so that libraries the size of mlx's are reachable. About half a day.
3. iNIX translator: fix the three `spirv-val` failures that refuse every GPUImage3 fragment function (structured selection exits, `OpUConvert` of equal width, `ConvertUToF` operand types), then `bfloat` and the `llparse` gaps. Do this only if the owner keeps the translator.

## Cleanup

- `/var/tmp/inix-612` was deleted: the fetched source, the vendored crates, both target directories, the shader caches and the corpus work directories.
- `/var/tmp/inix-612b` was deleted: the package, the unpacked driver, the second fetch of the source and crates, the build output and its shader cache. Nothing was installed on the system.
- No process of this row is left running.
- Small results stay in `docs/research/artifacts/inix-612/`. Logs and harness sources stay in `.data/DynacomSolutions/iNIX/inix-612/`.
