# 4.INIX-648: llama.cpp and mlx kernels on real shapes

4.INIX-613 ran 1160 llama.cpp and mlx kernels inside a 64 KiB containment window, and checked only that each one finished. This row runs all 1160 again with real shapes, strides and function constants, and without containment. It compares every output byte with the Mac.

## Result

| | Mac (Xcode 26, `mac-vm-apple`) vs Linux (RADV, RX 9070 XT) |
|---|---|
| cases | 1160: 244 llama.cpp, 916 mlx |
| byte-equal | 1148 |
| within 1 ULP (gate611 `near`) | 1 |
| different | 11, all float rounding (below) |
| Linux errors, refusals, device losses | 0 |
| containment or loop limit | off |

These are the numbers on main as of 4.INIX-645 (#685). Main now includes 4.INIX-646 (#668), the runtime's Apple float reciprocal, divide and transcendental functions (`runtime/applef32.bin.z`). Before that merge, the same run gave 890 same, 3 near and 267 different. All 242 fa_vec cases and the mlx float32 `Divide`, `FloorDivide`, `Power` and `LogAddExp` cases were within rounding then, and they are now byte-equal.

All 12 non-equal cases are within the float tolerances of `scripts/metal-linux/diff648.py`, with no NaN on one side only:

- **mlx float binary ops** (11 cases):
  - `ArcTan2` on float32 and float16: up to 310 ULP, 3.1e-6 absolute.
  - `LogAddExp` and `Power` on complex64: up to 3.4e-5 absolute.
  - `Remainder` and `DivMod` on float16 (`fmod`): differ by 2^-10 absolute, the last bit of the operands. This is cancellation after one rounding difference.
  - Metal and Vulkan both allow these differences in transcendental functions.
- **cumsum** (`kernel_cumsum_blk_f32`): differs by at most 1.9e-6, because the prefix sum adds in a different order.

All 242 fa_vec cases (`fa_vec_{f16,f32,q4_0,q4_1,q5_0,q5_1,q8_0}`) are byte-equal. `pad_f32`, every mlx `copy` kernel (general, strided, dynamic offset), every integer and boolean binary kernel, and every comparison kernel are byte-equal.

Details:
- `docs/research/artifacts/inix-648/gate-radv.txt`: per-case gate output.
- `docs/research/artifacts/inix-648/diff-radv.txt`: per-case ULP, absolute and relative differences.
- `docs/research/artifacts/inix-648/mac-xcode26.log.gz`: the Mac capture, from xctest-oracle run 41545686328.

The Linux log is 11 MB, has sha256 `eabdcedb…49f546693`, and is not committed. `run648.sh` reproduces it.

## Translator fix: sub-word threadgroup stores

The first RADV run found NaN in every fa_vec output where the Mac's were finite.

The cause was in `air2spv.py`. A 16-bit or 8-bit store to threadgroup memory, which is a word array, read the word without an atomic and then applied `OpAtomicXor(old ^ new)`. fa_vec loads the query rows into threadgroup memory once per simdgroup, so with `nsg = 2` every half is stored twice with the same value. Both threads read the same old word, so the two XORs cancelled and the field kept its old, uninitialised bits. With `nsg = 1` the output was finite, and setting `nsg` alone was enough to reproduce the bug.

The store is now an atomic AND that clears the field's 0 bits, then an atomic OR that sets its 1 bits. There is no load. Both operations are idempotent, so duplicate stores of one value agree, and neighbouring fields stay safe as before. The selftest `RealShapes.test_subword_threadgroup_stores_are_idempotent` checks the translation of `fx611.metallib:fx_subword`.

Before the fix, 243 llama.cpp cases were wrong (NaN). After the fix, on the pre-merge runtime, every difference was rounding, and on main every fa_vec case is byte-equal.

## Method

- `scripts/metal-linux/plan648.py` writes `docs/research/artifacts/inix-648/plan.txt`. It covers the 1160 kernels 4.INIX-613 listed as `contained` in `corpus540-functions.tsv.gz`, with no skips.
  - **mlx `binary`, `binary_two` and `copy` general kernels**: `gn2` uses shape [2,3,4,13] and int32 strides; `gn4large` uses shape [2,2,3,3,11] and int64 strides. The `a` operand is stored permuted, `b` is broadcast over two dimensions (stride 0), and copies write a permuted destination. The dynamic copies use source and destination offsets. Grid and threadgroup follow mlx's `get_block_dims` and `dispatchThreads`. Each op gets inputs from the range it is defined on (divisors away from 0, `Power` bases positive, shifts below the width).
  - **llama.cpp `fa_vec`**: every template the libraries instantiate. DK, DV and NE are read from the `host_name` lines. Settings: 32 cache items per simdgroup, `nsg = 2`, `nwg = 2` (so the output holds per-workgroup partial results and S/M pairs), 2 heads over 1 KV head, 128 KV rows, an f16 mask in [-2, 0], and attention sinks on the f16 and f32 libraries. Quantised K and V are filled block by block. Threadgroup memory is sized with llama.cpp's own formula, and the arguments use the 192-byte C layout of `ggml_metal_kargs_flash_attn_ext_vec`.
  - **`kernel_cumsum_blk_f32`**: shape (300,3,2,1), 128 threads, block output on.
  - **`kernel_pad_f32`**: source (37,5,3,2) padded on both sides of every dimension.
- `examples/vm-runtime-fixtures/src/metalcorpus611.swift`, the existing corpus runner, gains:
  - `x<hex>` segments for literal argument structs;
  - `r<T>_<lo>_<hi>` segments for typed random inputs (u8 to i64, f16, bf16, f32, bool);
  - a `threads` suffix for `dispatchThreads`.
- **Mac**: `scripts/metal-linux/capture648.sh`, run by `xctest-oracle.yml` on `mac-vm-apple`. It rebuilds the 12 corpus libraries with 4.INIX-540's commands; all 12 sha256 match the 4.INIX-540 oracle. It then runs the plan in chunks of 20. The Mac device is the VM's `Apple Paravirtual device`.
- **Linux**: `scripts/metal-linux/run648.sh WORKDIR LIBDIR`. It checks each library against the 4.INIX-540 oracle hashes, then runs the plan with 4.INIX-613's `run617.py` safety rules: chunks of 5, a 5 s fence timeout, `deny.txt`, a stop after 3 device losses, and the kernel log checked after every chunk. It then runs `gate611.py`; `diff648.py` follows.
  - Translations are shared between chunk processes through the new `INIX_AIR_CACHE`: one entry per library, keyed by the library bytes, the translator sources and the `INIX_AIR_*` environment.
  - `INIX_AIR_JOBS` translates functions in parallel.
  - The whole run takes about 3.5 minutes on <ci-node>, build included.

## Why this is not a CI step

The 12 libraries are 1 to 18 MB each (mlx `binary` is 18 MB, `copy` 10 MB), and 4.INIX-540 deliberately does not commit them. CI has no Metal compiler to rebuild them. The committed Mac log and `run648.sh` let anyone with the 4.INIX-540 libraries re-run the comparison. The translator fix is covered in CI by the selftest and by the existing lavapipe gates.

## Follow-ups

- The 3 mlx bool kernels on 4.INIX-613's deny list, and `kernel_cumsum_add_f32`, are still unmeasured.
- fa_vec ran with `nsg = 2` and `nwg = 2` only. Sparse mode, ALiBi, softcap and kvpad are untested.
