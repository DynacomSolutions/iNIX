# INIX-547: the reflection section of default.metallib, and Apple's icns resampler

Row 4.INIX-547 (gap 2 and gap 1 of docs/research/inix-544-catalyst-actool.md). Branch `inix-547`, stacked on `inix-544`.

## 1. Summary

| Part | Result |
|---|---|
| Reflection section of a driver library (`metal -o`) | Written without any Apple tool. Every function of every oracle library is byte-equal: Xcode 26.0 98 libraries / 262 functions, Xcode 27.0 150 libraries / 304 functions, whole files byte-equal (98 of 98 and 150 of 150), UUID included. |
| The 70 libraries of the 532 corpus (10 sources, 7 platforms) from MSL source | Byte-equal on Xcode 26.0 and 27.0 (140 of 140) with `msl.compile_library_native(..., driver=(name, None))`. |
| Library UUID | Computed (section 4): SHA-256 prefix with the version 3 bits, over the header words, the function modules, the file name and the reflection buffers. |
| icns resampler | Pinned to premultiplied linear-light sRGB, Lanczos-3 with the kernel scaled by the reduction, edges clamped, halving chain, unclamped signed intermediates, composite on white in gamma space. Not byte-exact: 90 to 98 percent of the pixels equal, differences are one or two levels (7 at worst on noise). Scaled entries are therefore refused unless `INIX_ICNS_APPROXIMATE=1`. |

Reproduce: `python3 -I scripts/appletools/bytes_547.py` and `python3 scripts/appletools/selftest.py Native547`.

## 2. What `metal -o` adds (the format)

Oracle: `scripts/metal-wine/oracle547.sh`, run by `.github/workflows/xctest-oracle.yml` (`script=`, `runner=xcode26|xcode27`). For each source it runs `metal -c` and then the driver link `metal -o X-driver.metallib X.air`, which is what Swift Build runs for `default.metallib`. Sources: the 10 sources of 4.INIX-532 on 7 platforms, the 54 wide kernels of 4.INIX-530 (Xcode 27 only), and 16 probe sources written for this row (`examples/metal-reflection-probes/`, buffers, textures, argument buffers, stage-in, interpolants, render outputs, function constants, mesh topologies). Data: `docs/research/artifacts/inix-547/oracle-xcode26` (98 files) and `oracle-xcode27` (150 files); runs 40935980125 (Xcode 26) and 40931693439 (Xcode 27), logs beside them.

Differences from the `metallib` tool output (4.INIX-532):

* Header and function table: the function tags are in the order NAME TYPE HASH OFFT VERS [LAYR] MDSZ RFLT. After the last entry comes a dynamic section `HDYN`, `RLST`, `UUID` (each a 16 byte payload: offset and size of the two tail ranges, the library UUID) before `ENDT`. Empty metadata blocks hold their own total length (8) instead of the tag length (4). The header sizes follow.
* Tail after the bitcode section: `NAME <file name of the library> NUL`, `ENDT`, a u32 function count, and per function a blob `u32 length`, `RBUF`, `u32 size`, zero padding so the FlatBuffer starts at a multiple of 8 of the file, the FlatBuffer (`AIRR`), `ENDT`. RFLT of a function is the offset of its blob from the count word.
* The FlatBuffer is what the C++ FlatBufferBuilder writes (`scripts/appletools/reflect.py` class `FB`): back to front, 4 byte alignment, shared strings, vtable deduplication, children first. The root table holds a 12 byte struct (0, 4, 0), the vector of entries and, in a slot that depends on the function type (kernel 4, vertex 5, fragment 2, mesh 7), a vector with the index of the function's own entry. Function constants add a second vector in slot 9.
* An entry is a table of a 4 byte tag and a body table. The tag bytes and fields of each kind are the tables `ARG`, `OUT` and `FUNCTION_KINDS` in reflect.py (about 40 kinds: buffers, textures, samplers, thread attributes, vertex and fragment inputs and outputs, interpolation, render targets, depth, argument buffers with nested structs, mesh). Entry order follows the order of the AIR metadata. Some kinds add their fields in increasing slot order (`ASC_ARG`, `ASC_OUT`), the rest in decreasing order; this is the generated flatc code of the writer and was read from the oracle.
* Public metadata of a function (the block between the function table and the bitcode): `CNST` for function constants as before; `VATT` and `VATY` (names with attribute index and a 0x80 flag when the function reads the attribute, and the MTLDataType of each) for the stage-in attributes of a vertex function or kernel; `LAYR` (in the table entry, after VERS) holds the MTLDataType of `render_target_array_index` (uint 0x21, ushort 0x29).
* Bitcode: the driver link writes the module without the metadata kind `heapallocsite` for exactly those libraries that contain a vertex or mesh function calling `air.convert.f.f32.u.i32`, `air.convert.f.v4f32.f.v4f16`, `air.set_index_mesh` or `air.set_position_mesh` (measured over all 98 + 150 libraries: no exception; the reason is not known). `msl.compile_library_native(driver=...)` applies the rule (`reflect.driver_drops_heapallocsite`).

Not covered (raises `reflect.Unsupported` or `metal.Unsupported`, never guessed): metadata kinds that are not in the tables, a depth qualifier other than `any`, function constant types without a measured MTLDataType, mesh libraries with a primitive-data type, a function that has a work group size and function constants at the same time, stage-in together with function constants, topologies other than triangle, line and point.

## 3. Evidence

* `python3 -I scripts/appletools/bytes_547.py`: Xcode 26: corpus 70 of 70 libraries byte-equal; reflection 262 of 262 functions equal, 0 refused, 0 different; whole files 98 of 98. Xcode 27: corpus 70 of 70; reflection 304 of 304; whole files 150 of 150.
* `python3 scripts/appletools/selftest.py Native547`: 3 tests. The earlier tests (`Native534`, `LinuxFrontEnd532`, `Metal`, `Xcode27Metal`, `ByteEqual414`) still pass: 28 tests, OK.
* Evidence record: `docs/research/evidence/inix-547-evidence.json`.

## 4. The library UUID

Measured on the Mac (`relink identical: False` in the log of run 40935980125): linking the same `.air` twice under the same output name gives the same bytes, under another output file name another UUID, and an air file that was only renamed gives the same UUID. So the UUID is a function of the library content including the file name stored in the tail.

The function was found by running `air-lld` (the real linker behind `metal -o`; `usr/bin/metal` is a launcher, `-###` shows the command, run 40942307344) from a re-signed copy with an interposer dylib that logs every `CC_SHA256_Init/Update/Final` call (`scripts/metal-wine/oracle547_sha.sh`, run 40947512886, logs in `docs/research/artifacts/inix-547`). The library is made with one SHA-256 over the updates, in this order:

1. the platform word (u16, 0x8001 on the Xcode 26 and 27 libraries), the library version major and minor (u16 each), the file type (u8, 0), the OS byte (u8, 0x81 macOS, ...);
2. the bitcode module of every function as stored (wrapper, padded to 16 bytes);
3. the file name of the library, as given on the command line, without the NUL (the file name is the one in the tail, so the output name, not the path);
4. the reflection FlatBuffer of every function.

The UUID is the first 16 bytes of the digest with byte 6 = (b & 0x0F) | 0x30 and byte 8 = (b & 0x3F) | 0x80. The same run hashes each function module on its own (the per function HASH tag of the table; not new). `metal.library_uuid` implements it; `bytes_547.py` computes the UUID for all 248 oracle libraries (no value is taken from the oracle) and every file is byte-equal. The earlier negative search (SHA-256 over file slices) failed because the digest is over these pieces, not over a contiguous range.

## 5. The icns resampler

Probe runs: the 544 runs (`/var/tmp` logs, not committed) and the `r1` run of this row (`scripts/catalyst-lab/vm_icns.sh`, probes `r1024-*` lines, `a1024-*` alpha blocks, `a256-*`), sources regenerated by `scripts/catalyst-lab/probes.py`. Findings:

* actool ignores a marketing image whose size is not exactly 1024 px (it prints a warning), so only 1024 px sources probe the ic13/ic07 chain; the probes `r256-*`, `r512-*`, `a256-*` are not measurements.
* Colour: linear light with the sRGB transfer function. Filtering in gamma space, or flattening on white before filtering, is far off (up to 49 levels on the line probes).
* Alpha (new in this row): the colour is premultiplied in linear light, the premultiplied colour and the alpha are filtered together, the filtered colour is divided by the filtered alpha, encoded to sRGB and composited over white in gamma space with the filtered alpha clamped to [0, 1]. Where the filtered alpha overshoots 1 (Lanczos ringing at a hard edge) the division uses 2 - alpha. On the `a1024-*` block probes (alpha ramps): 79 to 93 percent equal, never more than one level off. On the disc probe the rim error drops from 60 to 2 levels (the 544 model flattened on white first; the red 252 above the disc colour 240 at the rim is the ringing).
* Kernel: Lanczos-3 whose support scales with the reduction (radius 3 r, r = in / out), weights normalised per output pixel, samples at pixel centres `(j + 0.5 - c) / r` with `c = (i + 0.5) in / out`. Beyond the edge the edge pixel repeats; the 544 model mirrored, which is wrong (single stage 40 to 28: 83 percent equal with mirroring, 95.7 percent with clamp, never more than one level off).
* Chain: 1024 to 512 to 256 to 208 (ic13), 1024 to 512 to 256 to 128 (ic07), 40 to 28 in one stage (ic11); two passes (rows, columns) per stage; the intermediates are not clamped and not quantised (8, 10, 12, 16 bit stage outputs in linear or sRGB, half precision, 8 to 16 bit fixed point weights, an sRGB lookup table with interpolation all measured worse or no better).
* Residual: every stage comes out 0.07 percent darker in linear light than the normalised kernel gives (`STAGE_GAIN = 0.9993`; per row and per column the gain is constant, 0.998 over three stages with a row to row spread of 0.0002, and independent of the level), so the final code is lower by up to 0.1 code unit. Applying the gain lifts the noise probes from 67 to 89 percent exact at three stages and the single stage from 95.7 to 98.7 percent; the remaining differences are all one level. The origin of the factor is not found; it is not a weight quantisation, a transfer function lookup table, a kernel normalisation (integral 0.99706 gives 91 percent), or an intermediate precision.
* Results with the model (`INIX_ICNS_APPROXIMATE=1`, `scripts/assets/selftest_catalyst.py --full`): ic13 and ic07 pixels equal to actool: noise 92 percent, checker 93, disc 98, gradient 90; largest difference on an opaque pixel 1 to 2 for the structured probes and 7 for noise (ic07).

Decision: `icnscat.render` refuses a scaled entry (`IcnsError`, "Apple's resampler is not reproduced byte for byte") unless `INIX_ICNS_APPROXIMATE=1` is set; the near-equal output stays available and the self-test checks the 85 percent bound. One-colour icons (the lab's) need no scaling and stay byte-equal. Follow-up: the stage gain (see above). The Mac can answer it directly the way the UUID was answered: run actool with an interposer on the CoreGraphics or vImage scale entry points, or read the kernel code of the framework (IconServices / CoreUI) that scales.

## 6. Files

* `scripts/appletools/reflect.py`: FlatBufferBuilder emulation and the metadata to entries generator, `stage_in`, `layer_type`, `driver_drops_heapallocsite`.
* `scripts/appletools/metal.py`: `pack_multi(..., driver=(name, reflections, uuid or None))`, `library_uuid`, `public_md` with VATT/VATY, LAYR.
* `scripts/appletools/msl.py`: `compile_library_native(..., driver=(name, uuid or None))`; CLI `compile SRC OUT [platform] --driver NAME [--uuid HEX]`.
* `scripts/appletools/bcw.py`: `DROP_KINDS`.
* `scripts/appletools/bytes_547.py`, `selftest.py` (`Native547`).
* `scripts/metal-wine/oracle547.sh`, `oracle547_bin.sh`, `oracle547_sha.sh`, `examples/metal-reflection-probes/*.metal`.
* `scripts/assets/icnscat.py` (clamp edges, refusal), `scripts/assets/selftest_catalyst.py`, `scripts/catalyst-lab/probes.py` (resampler probes).
