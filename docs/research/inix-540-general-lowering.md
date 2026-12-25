# 4.INIX-540: a general MSL-to-AIR lowering, measured on real projects

## Corpus

`examples/metal-real-corpus/pins.json` pins 192 `.metal` files (plus headers and LICENSE files) from MetalPetal, GPUImage3, Inferno, sample-metal, Forge, llama.cpp, mlx and the Xcode 26.0 templates, each by commit and licence. The INIX-520 corpus projects held no `.metal` files outside these.
`scripts/appletools/corpus540.py [--front msl|gen]` compiles every file and reports compiled / refused with the reason.

## Front ends

* before: the shape-based snippet matcher of 4.INIX-532 (`msl.py`). It compiles 0 of 192 files (159 stop at the preprocessor, 28 have no top-level kernel it recognises). Saved in `docs/research/artifacts/inix-540/before.json`.
* after: `mslpp.py` (preprocessor), `mslast.py` (parser), `mslsema.py` (types), `gen.py` (lowering with a rule registry), `girb.py` (SSA builder that reproduces the shapes of LLVM -O2 as Apple runs it), then the existing llir, bcw and `metal.pack_multi`. Saved in `after.json`.

## Gate

`scripts/appletools/gate540.py` compiles each file for macosx and iphoneos, for the Xcode 26.0 and 27.0 platform tables, and compares the sha256 of the metallib with the Mac oracle (`scripts/metal-wine/oracle540.sh`, results in `oracle-sha256.txt`).
A source is listed in `verified-files.json` only if all four metallibs are byte-equal; `gen.compile_native` (strict, the default) refuses every other source with the reason "has not been compared byte-for-byte". `verified-rules.json` lists the encoded Apple-compiler behaviours that appear in a byte-equal file; a function using any other rule is refused too.
Selftest class `General540` re-runs the comparison.

## Result

| | compiled | refused |
|---|---|---|
| before (shape matcher) | 0 / 192 (0.0%) | 192 |
| after (general lowering) | 23 / 192 (12.0%), all byte-equal to Xcode 26.0 and 27.0 | 169 |

Seven more files lower without a refusal but are not byte-equal; they are refused by the gate: DarkenBlend, ExclusionBlend, FalseColor, Haze, HighlightsAndShadows, LinearBurnBlend (operand order that Reassociate chooses; an attempt with a rank rule fixed one and broke others), and HighlightAndShadowTint (differs only on iphoneos, Xcode 27).

## Why the rest is refused (top reasons)

syntax not yet parsed (llama.cpp and mlx: bit fields, 42), templates (11), samplers built with parameters (11), macro-generated kernels (9), `if`/`for` statements (no phi/select lowering yet), builtins `step`, `distance`, `smoothstep`, `mod`, user functions, matrices, `packed_float2`, missing headers (ShaderTypes.h), and rules not yet verified against the oracle.

## Cross-check

Windows `metal.exe` under Wine (INIX-525) was used as a fast proxy while developing (`cmp540.py`, `refloop540.py`); the bcw writer reproduces its output for 71 of 91 GPUImage3 functions (63 before the linker's last-use ordering fix in `link_normalise`).
