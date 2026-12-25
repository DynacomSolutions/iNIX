# 4.INIX-127: widened Metal, Core Data and Core ML oracle and prototypes

Verdict: partial, with most of the row delivered. The oracle now holds 27 Metal kernels, three Core Data models with two versions each, ten Core ML networks and packages, and `mapc` runs. On Linux, the Core ML compiler is byte-identical to `coremlc` for all ten, the Core Data compiler's object graph equals `momc`'s for all six model versions, the Metal front end equals `metal` and `metallib` after canonicalisation for all 27 kernels, and a `mapc` equivalent equals `mapc` for the one form it accepted. Apple's frameworks, on the macOS VM, loaded the Linux-built Core Data, Core ML and mapping model files. Metal still rejects Linux-built libraries (4.INIX-246). Not done: the property version hash (so no `VersionInfo.plist`), the `.omo` writer, and `mapc` for mappings that carry property mappings.

Evidence: `docs/research/evidence/inix-127-evidence.json` (made by `scripts/appletools/make_evidence_127.py`). Reference output and logs: `docs/research/artifacts/inix-127/oracle/`. Fixtures: `examples/appletools-wide-fixtures/`. Prototype changes: `scripts/appletools/` (`metal.py`, `coredata.py`, `coreml.py`, `selftest.py`, `extract_oracle.py`, `make_linux_outputs.py`, `make_evidence_127.py`).

## 1. How the oracle was run

`.github/workflows/apple-tools-oracle.yml` (extended, dispatched with `--ref inix-127` on `mac-vm-apple`): [run 39693175501](https://github.com/DynacomSolutions/iNIX/actions/runs/39693175501), Xcode 26.0 (17A324), macOS 26.0. Ten earlier dispatches on the same branch (one cancelled while queued) were used to find the working inputs for `mapc`, the hash lab and the load step; the committed output is from the last one. The original job (fixtures inline) is unchanged apart from a checkout step, and still runs first. The new steps check out the repository and run the tools on the committed fixtures:

- `metal -c` and `metallib` for each kernel, for `macosx` and `iphoneos`;
- `momc` for each model directory;
- `genmap.swift` writes `.xcmappingmodel` inputs, and `mapc` compiles them (section 5);
- `coremlc compile` for each `.mlmodel` and `.mlpackage`;
- `load.swift` loads every Apple-built output, then every Linux-built output (`examples/appletools-wide-fixtures/linux`), one process per file, and prints one `ACCEPT` or `REJECT` line each (`oracle/logs/load-apple-built.txt`, `load-linux-built.txt`): 75 of 75 Apple-built files were accepted; of the Linux-built files 29 were accepted, 2 rejected (both Metal), none crashed;
- `hashlab.swift` builds entities and properties in code and prints their `versionHash` values (`oracle/logs/hashlab.txt`).

The files are printed to the job log as Base64 and extracted with `scripts/appletools/extract_oracle.py`, which also overwrites the runner's absolute source path inside AIR files with `x` characters of the same length, and keeps the three marked log sections.

The Core ML sources were written on Linux with coremltools 9.0 (`pip`), which imports on Linux but cannot compile or predict there (section 4). `scripts/appletools/author_coreml.py` is the authoring script; it is not run by the self-test and not a build input.

## 2. Metal

Fixtures (`examples/appletools-wide-fixtures/metal`, 27 files): `- * /` on `float` (INIX-021 had `+`); `+ * /` on `half`; all four operators on `int` and `uint`; `+ - *` on `short` and `+` on `ushort`; `char`, `uchar` and `float4` addition; operands in swapped source order (`b[i] OP a[i]`); a `constant` scalar argument (`add_const`, `scale_floats`, `scale_ints`); and a `texture2d` read and write kernel (`copy_texture`).

What Apple's output adds to INIX-021:

- Integer arithmetic carries `nsw` on `int` add, sub and mul, and no flag on `uint`, `short`, `ushort`, `char` and `uchar` (the narrow types are promoted and truncated). `int` division is `sdiv`, `uint` division `udiv`; `short` and `char` division was not run.
- Floating point operators all carry `fast`. For `+` and `*`, LLVM writes the operand loaded second first (`fadd %9, %7`); for `-` and `/` the source order is kept. This holds when the source operands are swapped.
- The TBAA tree has four nodes for `float`, `half`, `int` and `short`, and three for `char` and `float4`, which hang under `omnipotent char`. This shifts the number of every alias-scope node after it. `float4` loads use `align 16`.
- A `constant float &k` argument becomes `ptr addrspace(2) noundef readonly align 4 captures(none) dereferenceable(4)` with `air.buffer_size` in the argument metadata; its alias scope is numbered like the buffers'.
- The texture kernel is a different template (`air.read_texture_2d.v4f32` and `air.write_texture_2d.v4f32`, one `alias.scope` domain). `metallib` lists the three declarations in the order write, read, sampler and renumbers their attribute groups; the prototype does the same.

`scripts/appletools/metal.py` now parses a kernel (device buffers in and out, `constant` scalar references, `thread_position_in_grid`, one statement `out[i] = x OP y;`, or a texture copy) instead of matching one regular expression, and writes the AIR from those facts. For all 27 kernels and both SDKs the produced AIR and metallib are equal to Apple's after the canonical comparison (metadata resolved to trees; compiler ident and source path ignored), and the library header fields equal. Anything outside the verified shapes raises `Unsupported` (modulo, `double`, mixed element types, extra statements, `uint2` indices, division on 8 and 16-bit integers). General MSL stays impossible with open tools (INIX-021 section 2).

Runtime: the 54 Apple-built libraries all load and build a pipeline on the VM (`Apple Paravirtual device`). Two Linux-built libraries (`sub_arrays`, `scale_floats`) were rejected with `XPC_ERROR_CONNECTION_INTERRUPTED`, as in 4.INIX-126. This row did not look into why; 4.INIX-246 owns it.

## 3. Core Data

Models (`examples/appletools-wide-fixtures/*.xcdatamodeld`, each with a second version):

- `Types`: all 13 attribute types (Integer 16, 32, 64, Decimal, Double, Float, String, Boolean, Date, Binary, UUID, URI, Transformable with and without a secure transformer), scalar and object forms, defaults.
- `Options`: default values, minimum, maximum and regular-expression validation, transient, indexed, external binary storage, preserve after deletion, Spotlight, cloud encryption, `syncable="NO"`.
- `Structure`: an abstract base, inheritance three levels deep, fetch indexes (single and compound), uniqueness constraints, user info, an ordered to-many relationship with the Deny rule, a configuration, and a fetch request template.

`scripts/appletools/coredata.py` compiles all of these. Compared with `momc`, the object graph is equal for all six model versions. The graph comparison now also tells apart a number stored inline from a number stored as an archive object, and the class chain of every class record. Both mattered, and neither was visible to the graph comparison of INIX-021:

- `NSKeyedArchiver` stores a number it encodes as an object (`NSDefaultValue`, `NSConstantValue`, every entry of `NSValidationWarnings`) as a separate entry in `$objects`, and a primitive (`NSMinCount`, `NSFlagsKey`) inline. With inline numbers, Core Data accepted the file but loaded no entities for any attribute with a validation predicate (bisected with `linux/bisect/Options-<attribute>.mom`; ten single-attribute models, three failed before the fix, all load now).
- `NSDecimalNumber` stores its 16-byte mantissa inline; as an object reference, the unarchiver aborts with "critical NSDecimalNumber archived data is wrong size". Class chains such as `NSDecimalNumberPlaceholder` and `NSComparisonPredicate` have to match exactly.
- `momc` shares one `NSSelfExpression` between predicates; the prototype writes separate objects, which Core Data accepts.

Runtime on the macOS VM: all 16 Linux-built `.mom` files (six model versions, ten single-attribute) load, with the entities, properties, indexes and uniqueness constraints that Apple's own build has. Core Data computes `versionHash` itself when it loads a model, and the hashes it printed for the Linux-built models equal those for the Apple-built ones (for example `Options` entity `Opt`: `e84f92b4...a7f8` both ways). So the object graphs are equivalent for Core Data's purposes, and the missing hash in `VersionInfo.plist` is the only gap.

Not covered, and rejected with `Unsupported`: `Integer 8`, R-tree and non-binary fetch index types, fetch requests other than `key == "text"`, entity user info on attributes, element IDs, and sort descriptors. Relationships still need an inverse and one of the four delete rules; Nullify, Cascade and Deny are in a compiled model of the oracle, No Action is not.

## 4. Core ML

Fixtures (`examples/appletools-wide-fixtures/coreml`): `Bias`, `NoBias`, `Wide` (8 to 4), `Tall` (3 to 5), `Deep` (8 to 16 to 4 with ReLU), `DeepNoBias`, `DeepMixed` (bias in the first layer only), `Odd` (3 to 5 to 2), and two ML Program packages (`MLProg` 4 to 3, `MLProgBig` 4 to 32, both `linear` then `relu` at iOS 16, nonzero bias and float32 weights).

`scripts/appletools/coreml.py` now compiles all ten byte for byte (every file of every `.mlmodelc`). What the larger oracle shows:

- Neural network weights file: a count, then an `(id, size)` pair per blob. Blobs are, per layer, `[gap, bias, gap, weights]` for a layer with bias and `[gap, weights]` for a layer without. Bias and weights start on a 64-byte boundary; the bias region is 16 bytes per output, the rest of it zero; each `gap` entry is the alignment padding before the next blob (for the first layer: from the end of the table). The net JSON refers to blob ids, not offsets.
- Apple writes the layer dictionaries in the hash order of the key set. Four key sets are known (bias or not, output layer or not) and `layer_shapes` has two orders (`y, x` and `x, r0, y`). A key set not seen is rejected, not guessed.
- A ReLU after an inner product is fused (`has_relu`); the fused intermediate blob is named `r0`. `modelDimension` in the analytics file is the number of layers in the specification, activations included (3 for `Deep`: two inner products and a ReLU).
- ML Program: `model.mil` is text (`program(1.0)`, the compiler build info, one `main<ios16>` function, each constant either as a hexadecimal float literal or as a `BLOBFILE` reference into `weights/weight.bin`, which is copied unchanged). `metadata.json` lists `Ios16.linear` and `Ios16.relu`. `coremldata.bin` carries a different preamble (`0x1f6`, specification 5) and ends with `502, 0`.

coremltools 9.0 on Linux: `ct.convert(..., convert_to="mlprogram")` stops at "BlobWriter not loaded" and at `_ModelPackage` (native libraries are not built for Linux). `author_coreml.py` therefore uses a pure Python stand-in for the weight blob writer (32-byte header, 64-byte aligned records with magic `0xDEADBEEF`) and for the package layout (`Manifest.json` with fixed identifiers, `Data/com.apple.CoreML/model.mlmodel` and `weights/weight.bin`). `coremlc` accepted both packages, and `MLModel` loaded and ran both compiled models, so the stand-in blob format is the real one.

Runtime on the VM: all 10 Apple-built and all 10 Linux-built `.mlmodelc` load and run a prediction; the predictions are the same for each pair, for example `Deep` gives `32.4844, -2.3125, 24.1094, -43.1719` both ways. The `.mlpackage` form is loaded via `MLModel.compileModel(at:)` for the Apple build and as a compiled `.mlmodelc` for the Linux build.

Not covered: other layer types, activations other than ReLU, other data types and flexible shapes, ML Program operations other than `linear` and `relu`, updatable models.

## 5. mapc and mapping models

`mapc` opens the `xcmapping.xml` inside a `.xcmappingmodel` bundle as a Core Data XML persistent store whose model is Xcode's own `XDDevMappingModel` (`IDEModelFoundation.framework/Resources/XDDevMappingModel.momd`). The entities are `XDDevMappingModel` (source and destination model paths and data), `XDDevEntityMapping`, `XDDevAttributeMapping` and `XDDevRelationshipMapping`. `genmap.swift` builds such a store with that model and `NSXMLStoreType`. `sourceModelData` and `destinationModelData` must hold the XML of the two `xcdatamodel/contents` files (with a compiled `.mom` in them, `mapc` reports "cdtool: Failed to parse model XML"). The transient `sourceModel` and `destinationModel` must be set to something to pass validation; the real model objects crash `mapc`.

Results from the runner:

- Entity mappings without attribute or relationship mappings compile. `mapc` writes an `NSMappingModel` keyed archive with the mapping name, the source and destination entity names, no version hashes (`$null`), no user info, mapping type 0 (undefined whatever `mappingTypeName` holds: `Copy`, `NSCopyEntityMappingType` and `NSTransformEntityMappingType` all gave 0), and the default source expression (`FETCH(FUNCTION($manager, "fetchRequestForSourceEntityNamed:predicateString:", "Thing", "TRUEPREDICATE"), $manager.sourceContext, NO)`). With no entity mappings it writes an empty model.
- Every mapping with attribute mappings that the runner built was refused: `Attribute Mapping "ThingToThing".str -- destination entity doesn't have property named str`, although `Types 2` has `str`. Neither the model path variants (relative, absolute, empty) nor the property name changed this. Cause not found.

`coredata.py mapc <X.xcmappingmodel> <out.cdm>` reproduces the first case: the graph equals `mapc`'s for `MapBare`, `MapEmpty` and the three type-name variants, and `NSMappingModel(contentsOf:)` read the Linux-built `MapBare.cdm` and `MapEmpty.cdm`. A mapping that has property mappings raises `Unsupported`. The inferred mapping model (INIX-021) is also loaded now: `Types.cdm` is read by `NSKeyedUnarchiver`; `NSMappingModel(contentsOf:)` does not read that form (the Swift API archive is a plain keyed archive, `mapc` output is not), so the load step falls back to the archive.

## 6. Entity version hash and the `.omo`

Core Data identifies a model version by the 32-byte `versionHash` of each entity. The hash lab (`hashlab.swift`: 107 entities and 111 properties built in code) shows what it depends on and what it ignores. Fitting the printed hashes gave the entity formula, implemented in `coredata.py entity_hash` and checked by `test_entity_hash_formula_matches_xcode`:

```
entity hash = SHA-256( name, byte(abstract), parent entity hash (sub-entities only),
                       property hashes in property-name order (a sub-entity lists the inherited ones too),
                       version hash modifier (UTF-8, none if empty), names of the unique properties )
model checksum = Base64( SHA-256( entity hashes in entity-name order ) )
```

The model checksum rule holds for every `VersionInfo.plist` in the oracle (INIX-021's two versions and the new ones). Transient properties are not part of the entity hash. These do not change a property hash or an entity hash: the class name, user info, renaming identifier, default value, min and max validation, `indexed`, Spotlight indexing, cloud encryption, the secure transformer name, and the delete rule of a relationship. These do: name, type, optional, transient (the property hash only), ordered, min and max count, the version hash modifier, external binary storage, preserve after deletion, and the inverse relationship's name.

The property hash itself was not recovered by 4.INIX-127 (4.INIX-391 recovered it from the disassembly of `CoreData`, see docs/research/inix-391-coredata-version-hash.md). Candidate byte layouts (the name in UTF-8 or UTF-16 with and without a terminator, the type code and the flags in 1, 2, 4 and 8 bytes of either byte order, the `_P` flag word, strings such as `NSString`) were tried against four property hashes with sequences of up to seven pieces, several hundred million hashes in all; none matched. A decompilation of `CoreData` (the dyld cache is not on the host) is the likely route. So `VersionInfo.plist` and the hashes inside a mapping model cannot be produced from a model source.

`.omo` (`momv2$`): a big-endian container. The 6-byte magic is followed by a 58-byte constant string, then big-endian 32-bit words: total size of the body, then a table in which word 1 is the number of entities and word 3 the number of own properties (checked on four files), each section being an offset and a count. Names are UTF-16 little-endian, padded with `0xdeadbeef` (stored `efbeadde`). After the string tables each entity and property has a record `00 00 00 20 00 00 00 00` followed by its 32 hash bytes (7 records for `Fixture 2`, 16 for `Types 2`: entities plus properties). The section layout is not decoded and no writer was attempted; with the property hash missing, the records could not be filled in anyway.

## 7. Capability matrix

| Tool | Linux compile | Against the oracle | Not reproduced |
|---|---|---|---|
| metal | 27 kernels: `+ - * /`, nine element types, constant argument, texture copy | AIR and metallib equal after canonicalisation, macOS and iOS | general MSL; other statements |
| metallib | container and link step, as before | header fields equal, module equal | loading: Linux-built libraries rejected (4.INIX-246) |
| momc | six model versions, 13 attribute types, validation, indexes, uniqueness, inheritance, configuration, fetch request | graph equal, including inline or object numbers and class chains | `VersionInfo.plist` (property hash), `.omo` |
| mapc | entity mappings without property mappings | graph equal | mappings with property mappings (mapc itself refused them); version hashes |
| coremlc | neural network with inner product and ReLU, any size, with or without bias; ML Program `linear` and `relu` | byte-identical, ten of ten | other layers, operations and types |

Apple's frameworks, on the macOS VM, accepted: all Linux-built `.mom` (16), `.mlmodelc` (10, with predictions equal to Apple's), and mapping models (3). They rejected: two Linux-built metallibs.

## 8. Reproduce

```
python3 -I scripts/appletools/selftest.py -v          # 35 tests; Metal tests skip without llvm-as and llvm-dis
python3 -I scripts/appletools/make_linux_outputs.py examples/appletools-wide-fixtures/linux
python3 -I scripts/appletools/make_evidence_127.py docs/research/evidence/inix-127-evidence.json <run url>
gh workflow run apple-tools-oracle.yml -R DynacomSolutions/iNIX --ref <branch>
python3 -I scripts/appletools/extract_oracle.py run.log docs/research/artifacts/inix-127/oracle   # from `gh run view --log`
```

## 9. Gaps and follow-up rows

- Property version hash: needs `CoreData` disassembly; without it `VersionInfo.plist`, `.omo` and mapping model hashes stay out of reach. Follow-up row 4.INIX-391.
- `mapc` with property mappings: cause of the refusal unknown. Follow-up row 4.INIX-392.
- Metal load of Linux-built libraries: 4.INIX-246 (unchanged).
- Not run: iOS-family Core ML or Core Data loads (macOS VM only), Metal dispatch, `momc --iphoneos-deployment-target` variants beyond INIX-021's, Core ML on other compute units.
