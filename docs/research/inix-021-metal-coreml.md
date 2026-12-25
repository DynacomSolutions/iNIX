# 4.INIX-021: Metal, Core ML and Core Data model compilation

Verdict: partial. Reference output exists for every tool. On Linux, the Core ML compiler is byte-identical to `coremlc` for the oracle shape, the Core Data compiler produces object graphs equal to `momc`'s for a small model subset, and the Metal library container is reproduced byte for byte. General MSL compilation is impossible with open tools. Nothing was loaded by Metal, Core Data or Core ML.

Evidence: `docs/research/evidence/inix-021-evidence.json` (generated from the committed tree by `scripts/appletools/make_evidence.py`, with the reference run under `oracles`). Capability matrix: `docs/research/artifacts/inix-021/matrix.json`.

## 1. Reference output (oracle)

`.github/workflows/apple-tools-oracle.yml` (PR #62) ran once on the `mac-vm-apple` runner: [run 39033163965](https://github.com/DynacomSolutions/iNIX/actions/runs/39033163965), Xcode 26.0 (17A324), macOS 26.0, 29 s. The workflow has no inputs: the fixtures are inline and are committed under `examples/appletools-fixtures/`. The Metal Toolchain is a separate download since Xcode 26; `xcodebuild -downloadComponent MetalToolchain` worked on the runner. The artefact upload does not register on this runner, so the files were printed to the job log and extracted by `scripts/appletools/extract_oracle.py` into `docs/research/artifacts/inix-021/oracle/` (22 files; the tool log is `docs/research/artifacts/inix-021/tool-log.txt`). Every file of the second run was identical to the first (`diff -r r1 r2` empty), so the tools are deterministic for these inputs.

Tool versions: `metal` 32023.830 (metalfe-32023.830.2), target `air64-apple-darwin25.0.0`; `metallib` is AIR-LLD 32023.830; `momc` writes `CDMCompilerToolVersion` 24299 and `CDMCompilerXcodeVersion` 260000; `mapc` gave only its usage text (no `.xcmappingmodel` fixture was run); `coremlc` has commands compile, generate, metadata, version, variant and upgrade.

Three AIR files embedded the absolute source path on the runner. It was overwritten in place by a same-length neutral path before committing; the Linux comparison ignores that string anyway. The original SHA-256 values are `4b405872d7cc540c01518df9abf81757a5ff0f3d2591e3dfe21ce8cfa078c6d9` (`shader-macosx.air`), `895c4eb1bd9799cd1d7e93e32d754d5524ef5a7a1d0336a40cefcbbad92c9eb3` (`shader-iphoneos.air`) and `afec614c54b44d3965d3604d3be8390777509d3fa91edfdf02ac72baf37ec73f` (`shader-macosx-metal3.air`). The oracle is comparison data only, never a build input.

## 2. Metal

What the oracle shows. `metal -c` writes an AIR file: LLVM bitcode in a 20-byte wrapper (`0x0B17C0DE`), target `air64_v28-apple-macosx26.0.0` (`-ios26.0.0` for iphoneos), with `air.kernel`, `air.version` and `air.language_version` metadata. Host `llvm-dis` 22.1.8 reads it. `metallib` (the AIR linker) rewrites the module: it drops `air.source_file_name`, sets `source_filename` to the function name and renumbers and reorders the metadata; the instructions are unchanged. `-std=metal3.0` changes only the language version in the metadata (3.0 instead of 4.0) and drops the `noundef` parameter attributes. macOS and iphoneos differ only in the triple and the library header.

The MTLB container (parsed in `scripts/appletools/metal.py`): a 16-byte start (magic, platform word, library version 2.9, file type, OS byte 0x81 macOS or 0x82 iOS, OS major), then nine little-endian 64-bit fields (file size, function table offset and size, public and private metadata offset and size, bitcode offset and size), a function table (`NAME`, `TYPE` 2 for a kernel, `HASH` the SHA-256 of the whole bitcode section including its padding to 16 bytes, `MDSZ`, `OFFT`, `VERS` for AIR 2.8 and Metal 4.0, `ENDT`), two empty metadata blocks and the wrapped bitcode. `pack` rebuilds both oracle libraries byte for byte from their own bitcode.

Linux routes evaluated:

| Route | Result |
|---|---|
| LLVM upstream (`clang`, `llc` 22.1.8) | Registered targets include `nvptx`, `amdgcn` and `spirv`, but no AIR target. `clang` cannot compile MSL. |
| Apple's `metal` front end | Closed; macOS and Windows only. |
| SPIRV-Cross, Naga, Tint, Metal Shader Converter | Not run here. They translate other shader languages to MSL text or to Metal IR; none produces AIR from MSL, and the converter is a macOS and Windows binary. |
| `metal-cpp` | Host API headers only. |
| LLVM IR written by hand or by a template | Works for AIR as a format: `llvm-as` 22 writes the wrapper itself for the `air64` triple, and the packer builds the metallib. Needs a front end for any real MSL. |
| Apple's Windows Metal tools under Wine | Not tested; row 4.INIX-107 (blocked on the owner, needs an Apple sign-in). |

Result: compiling arbitrary MSL on Linux with open tools is impossible. The prototype (`metal.py compile`) handles exactly the fixture kernel shape (three float buffers, `out[i] = a[i] + b[i]`, `thread_position_in_grid`; other operators, types and attributes raise an error): the front end is a template taken from Apple's AIR, so it proves the back half only. The produced AIR and library are equal to Apple's after a canonical comparison (metadata resolved to trees, so numbering and order do not matter; the compiler ident and the absolute source path are ignored) for both macosx and iphoneos, and the library header fields match. The bitcode bytes differ because the host LLVM writes them; whether Apple's runtime accepts LLVM 22 bitcode is unverified (needs a Mac and a Metal device). The `fadd` operand order and the metadata layout of `-`, `*`, `/`, other types and other address spaces are not in the oracle, hence rejected.

## 3. Core Data

Oracle: `momc Fixture.xcdatamodeld` writes `Fixture.mom`, `Fixture 2.mom`, `Fixture 2.omo` (only the current version), and `VersionInfo.plist`. `--iphoneos-deployment-target 17.0` changes nothing. A `.mom` is an `NSKeyedArchiver` binary property list; `plistlib` reads it, including `UID`s. The objects: a model (`NSEntities`, compiler versions, `NSVersionIdentifiers`), entities, `NSAttributeDescription` and `NSRelationshipDescription` with back references to entity, destination and inverse.

`scripts/appletools/coredata.py compile` writes `.mom` files for entities with `representedClassName`, optional or required String attributes and relationships (to-one, to-many, the four delete rules, inverse required). The archive flags follow the oracle: `_P` 241 for required and 243 for optional members, `NSAttributeType` 700 for String, delete rules from the public enumeration (Nullify 1 and Cascade 2 are in the oracle; Deny 3 and No Action 0 are not, as is a required relationship). Everything else (other attribute types, fetch indexes, uniqueness, subentities, configurations, fetch requests, user info, other elements) raises `Unsupported`.

Compared to `momc`, both fixture versions have an equal object graph: UID numbering and dictionary order are ignored, because `momc` writes dictionaries in `NSDictionary` hash order, which this tool does not reproduce, so the bytes differ. Not reproduced: `VersionInfo.plist` and the 32-byte entity version hashes (an undocumented hash of the entity definition; a mapping model also embeds them), and the `.omo` (a big-endian `momv2$` binary with `0xdeadbeef` padding and UTF-16 names, not reverse engineered). Core Data identifies model versions by these hashes, so a Linux `.momd` without them is incomplete even though the graph is right; no runtime check was made.

Mapping models. `NSMappingModel.inferredMappingModel` ran through `swift infer.swift` and produced `inferred.cdm` (keyed archive; a copy mapping `IEM_Copy_Author`, a transform `IEM_Transform_Book` with the added `isbn`). `coredata.py infer` rebuilds that graph from the two model sources; equal to the oracle once the four version-hash fields are masked. `mapc` itself printed only its usage: no `.xcmappingmodel` input was run, so `mapc` is neither compiled nor compared.

## 4. Core ML

Oracle: `coremlc compile Tiny.mlmodel` writes `Tiny.mlmodelc` with `coremldata.bin`, `model.espresso.net` and `.shape` (JSON), `model.espresso.weights` (a blob table, then float32 data at 0xC0), `metadata.json`, `model/coremldata.bin`, `neural_network_optionals/coremldata.bin` and `analytics/coremldata.bin`. The analytics file stores the SHA-256 (Base64) of the net, shape and weights files and of the source `.mlmodel`. `coremldata.bin` holds the specification's feature description bytes followed by `a2 06 00`.

`scripts/appletools/coreml.py` is a pure-Python protobuf reader plus a writer. For the oracle shape (a specification-version-1 neural network with one 2x2 inner-product layer, one input, one output, zero bias) the eight files are byte-identical to `coremlc`'s. Names and weight values are free. Anything else raises `Unsupported`: nonzero bias (where the blob stores it is not in the oracle), other layers or sizes, ML Program, `.mlpackage`, flexible shapes.

coremltools 9.0 (PyPI, pinned in a scratch venv) imports on Linux and reads and writes specifications, but `compile_model` and `predict` fail with "only support on macOS 10.13 or higher" because its native libraries are not built for Linux. So it is not a compiler route; it is only a way to author a `.mlmodel`.

## 5. Capability matrix

| Tool | Compiled on Linux | Structurally equal to the oracle | Impossible or not reproduced on Linux |
|---|---|---|---|
| metal (MSL to AIR) | the fixture kernel shape only (template) | yes for that shape, after canonical comparison | general MSL: no open front end |
| metallib (AIR to library) | container pack and parse (general); link step for the fixture | container byte-exact from Apple's bitcode; module equal after canonicalisation; bitcode bytes differ | loading or validating: needs a Metal device |
| momc | `.mom` for String attributes and relationships | graph equal for both versions, bytes differ | `VersionInfo.plist`, version hashes, `.omo` not reproduced |
| mapc | inferred mapping model only | graph equal with version hashes masked | `.xcmappingmodel` not run; hashes not reproduced |
| coremlc | one-layer neural network | byte-identical (8 of 8 files) | ML Program, `.mlpackage`, other layers not covered; coremltools compile is macOS only |

The columns are not exclusive: a row can be compiled and equal for a subset and impossible or unreproduced for the rest.

## 6. Reproduce

```
python3 -I scripts/appletools/selftest.py -v          # 35 tests since 4.INIX-127; the Metal prototype tests skip without llvm-as and llvm-dis
python3 -I scripts/appletools/metal.py compile examples/appletools-fixtures/Shader.metal out.metallib macosx
python3 -I scripts/appletools/coredata.py compile examples/appletools-fixtures/Fixture.xcdatamodeld out.momd
python3 -I scripts/appletools/coreml.py examples/appletools-fixtures/Tiny.mlmodel outdir
python3 -I scripts/appletools/make_evidence.py docs/research/evidence/inix-021-evidence.json docs/research/artifacts/inix-021/matrix.json
python3 -I scripts/appletools/extract_oracle.py run.log docs/research/artifacts/inix-021/oracle   # from `gh run view --log`
```

The self-test is in `ci.yml`. It compares against committed reference output only; no network, SDK or Mac is needed.

## 7. Gaps and follow-up rows

- 4.INIX-126: load Linux-built outputs on the macOS VM runner (Metal `makeLibrary(data:)`, `NSManagedObjectModel(contentsOf:)`, `MLModel(contentsOf:)`) to turn "equal graph" into "accepted by Apple's runtime".
- 4.INIX-127: done (partial), see `docs/research/inix-127-metal-coredata-coreml-wide.md`: wider oracle and prototypes, the entity version hash formula, a `mapc` equivalent for mappings without property mappings. The property version hash, the `.omo` writer and `mapc` for property mappings remain (4.INIX-391, 4.INIX-392).
- Reverse engineering the entity version hash and the `.omo` format; both need more oracle data than this run holds.
- 4.INIX-107 (Wine, Windows Metal tools) stays with the owner.
