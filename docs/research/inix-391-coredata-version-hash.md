# 4.INIX-391: Core Data version hashes, VersionInfo.plist and hashed mapping models

Update (4.INIX-402): the `.omo` file is written byte for byte and the entity order of E10 and E24 is settled; see `docs/research/inix-402-coredata-omo.md`. The remarks below about both being open are the state of 4.INIX-391.

Verdict: partial, with most of the row delivered. `scripts/appletools/coredata.py` now computes the property and the entity version hashes exactly as Xcode 26.0 does, writes `VersionInfo.plist` byte for byte as `momc` does for 91 of 93 model sets (the four oracle models and 89 generated ones), and writes the real entity version hashes into inferred mapping models. The `<version>.omo` file is not written (follow-up row 4.INIX-402, which also holds the two model sets whose entity order differs).

Evidence: `scripts/appletools/selftest.py` (class `WideCoreData`, 44 tests in the file), oracle data under `examples/appletools-wide-fixtures/` (`vinfo-oracle`, `omo-oracle`, `dictorder-oracle.txt`, `hashprint-oracle.txt`, `taglab-oracle.txt`) and `docs/research/artifacts/inix-127/oracle/logs/hashlab.txt`. The workflow modes that produced them are in `.github/workflows/apple-tools-oracle.yml` (job `coredata-hash`).

## 1. What was done

| Item | Result |
| --- | --- |
| `NSPropertyDescription.versionHash` | Recovered from the disassembly of `CoreData`. `property_hash` reproduces all 111 property hashes of `hashlab.txt` (`test_property_hash_matches_xcode`). |
| `NSEntityDescription.versionHash` | The 4.INIX-127 formula holds; the disassembly settled the one open case, a uniqueness constraint over several properties (names joined by `.`, constraints sorted). Every entity case of `hashlab.txt` matches. |
| Model hashes and checksums | `model_hashes` and `model_checksum` equal the `VersionInfo.plist` of `Types`, `Options`, `Structure` and 021's `Fixture` (`test_model_hashes_match_momc`). |
| `VersionInfo.plist` | Byte equal to `momc` for the four oracle models and for 87 of 89 generated model sets, each in a short and a long source path (`test_version_info_for_generated_model_sets`: 174 of 178 files). The two misses are `E10` and `E24`, pinned as expected misses. |
| Hashes in mapping models | `infer_mapping` writes the real source and destination entity version hashes; the graph, hashes included, equals the `NSMappingModel` that Xcode's Swift API inferred in 4.INIX-021 (`test_inferred_mapping_equals_swift_api`). `mapc` itself still writes zeros and is left to 4.INIX-392. |
| `.omo` | Not written. 89 oracle files are committed for the follow-up; the encoder entry points are named in section 6. |

## 2. How the hash was recovered

The hash is computed by Objective-C methods of `CoreData`, which exists only inside the dyld shared cache of macOS. The cache is not in the local copies of the Cirrus images (they hold the Xcode platforms and SDKs, 62 GB in all), and reassembling a disk image on the shared host is ruled out. The methods were therefore read where they run, on the `mac-vm-apple` runner, with `lldb` (macOS 26.0, Xcode 26.0), through the existing `apple-tools-oracle.yml` workflow, extended with a `mode` input. `cdmethods.swift` lists the methods and their offsets in `CoreData`; `cddis.py` (an lldb script) disassembles them and the code they call, resolves string and selector references and prints symbol names; only text output left the runner. The disassembly is not committed (it is Apple code); the algorithm is described below and pinned by the tests.

`-[NSPropertyDescription _versionHash:inStyle:]` (the common part), `-[NSAttributeDescription _versionHash:inStyle:]` and `-[NSRelationshipDescription _versionHash:inStyle:proxyContext:]` feed a SHA-256 context (`CC_SHA256_Init`, `_Update`, `_Final`) with:

```
base            = SHA-256( name (UTF-8), u16 little endian flags, version hash modifier (UTF-8) )
                  flags: bit 0 optional, bit 1 transient
attribute hash  = SHA-256( base, u32 little endian attribute type (100 .. 1800),
                           byte 1 if allowsExternalBinaryDataStorage, byte 1 if preservesValueInHistoryOnDeletion )
relationship    = SHA-256( base, destination entity name, inverse relationship name,
                           u32 little endian max count, u32 little endian min count,
                           u16 little endian 1 if ordered )
entity hash     = SHA-256( name, abstract byte, parent hash, property hashes in name order,
                           version hash modifier, uniqueness constraints )
```

Each `_versionHash:` first calls the superclass method, so the attribute and relationship hashes start with the base hash as a 32-byte block. Everything the 4.INIX-127 hash lab found not to matter (class name, user info, default value, validation, indexed, Spotlight, cloud encryption, delete rule) is indeed absent from these bodies. The type codes are the `NSAttributeType` values; the transformer name and the value class do not enter the hash.

The layouts were fitted on the SHA-256 inputs the code assembles and pinned by `test_property_hash_matches_xcode` against all 111 hashes. The 4.INIX-127 brute force failed because the flags are a 16-bit word and the attribute and relationship hashes start from the 32-byte base hash, not from the raw name.

Deviation from the row text: the row asked for the disassembly from a Cirrus image via `oras`. The image does not contain the framework as a file (section above), so the runner did it; no Apple login or download was needed, and nothing but text came off the Mac.

## 3. Why VersionInfo.plist was the hard part

The hashes alone do not give the file. `momc` writes it through `NSPropertyListSerialization`, so its bytes depend on Foundation internals that no document describes. Each of the following was measured on the runner (see the workflow modes) and is implemented and tested:

1. **Binary property list layout.** `bplist(root)` writes `bplist00` objects in the order of the writer (a dictionary's keys, then each value with its subtree), with the offset and reference sizes Apple uses. Equal strings are written once only when they are the same object: the writer's `_flattenPlist` collects strings in a set, and in practice it merges tagged pointer strings but not equal strings that are separate objects (mode `momctrace` logs what `momc` hands the writer).
2. **Which strings are one object.** A tagged pointer string (`NSTaggedPointerString`) of equal text is always one object. Strings of up to 7 ASCII characters are tagged, of 8 and 9 characters only when they come from a 64-character alphabet, of 10 and 11 only from a 32-character one (`taglab.m`: 255 character codes by 12 lengths, plus 2069 words, all predicted by `tagged()`). A version name is the result of `[[path lastPathComponent] stringByDeletingPathExtension]`; Foundation returns a path store object (never shared) when the last path component of `<name>.mom` is itself tagged, and a tagged string otherwise. A few longer entity names are shared anyway because the same text is a constant string inside the operating system (`Department`, `Application`, `Organization`, `Description`, `Preferences` were found; `OS_CONSTANTS`). This list cannot be derived offline and is the main weak spot.
3. **Dictionary order.** `NSMutableDictionary` is open addressing with linear probing on `CFStringHash`; it grows right after the insertion that takes it over its capacity (3, 6, 11, 19, 32, 52, 85, 118, 155, 237, 390 keys in 3, 7, 13, 23, 41, 71, 127, 191, 251, 383, 631 buckets) and rehashes in table order. `dict_order` reproduces the key order of all 864 key sets of `dictorder.swift` (1 to 40 keys; `test_dictionary_order_matches_foundation`). `cf_string_hash` reproduces `-[NSString hash]` for all 43 strings of `hashprint.m`, including strings of more than 96 characters, which hash only their first, middle and last 32 characters.
4. **The order of the model versions depends on the source path.** `momc` collects the versions in a dictionary keyed by the absolute source path of each `.xcdatamodel`, in the order the directory lists them, and the order of that dictionary decides the order in `VersionInfo.plist`. The same model compiled from another directory can therefore give another (equally valid) file. `compile_xcdatamodeld` takes the absolute path of the `.xcdatamodeld` (default: the real path); the tests pass the path the runner used. A directory on APFS lists names by the 22-bit CRC-32C of the case-folded UTF-32 name; the highest comes first (fitted on 37 runs, held on 62 more; the direction and the missing terminating NUL are empirical).
5. **The entities pass two dictionaries.** `-[NSManagedObjectModel _entityVersionHashesByNameInStyle:]` enumerates `entitiesByName` into a new dictionary. Feeding the sorted names through `dict_order` twice gives the order for every generated set but `E10` and `E24`. In those two, one pair of colliding names comes out the other way round, so the real order of `entitiesByName` is not fully understood (4.INIX-402).

## 4. Known limits

- Names must be ASCII (`Unsupported` otherwise) and a dictionary may hold up to 390 keys.
- `OS_CONSTANTS` is a list found by experiment, not a rule. A long entity name that happens to be a system string constant and is not in the list will be written twice; the file stays valid, but it is not byte equal to Apple's.
- `E10` and `E24` (10 and 24 entities) differ from Apple's file in the entity order (section 3, item 5).
- The VersionInfo.plist order was measured on one case-insensitive APFS volume of a macOS VM; a case-sensitive volume lists names differently.
- Only the attribute and relationship kinds that `coredata.py compile` accepts have hashes (the same subset as the compiler; fetched properties and derived attributes raise `Unsupported`).

## 5. Tests

`python3 -I scripts/appletools/selftest.py` (registered in `scripts/runner/manifest.json` as `appletools-selftest`):

- `test_property_hash_matches_xcode`: 111 property hashes.
- `test_entity_hash_formula_matches_xcode`: entity cases, including the multi-property uniqueness constraint (it was rejected in 4.INIX-127).
- `test_model_hashes_match_momc`, `test_entity_hash_matches_model_checksum`: model hashes and checksums for six model versions.
- `test_version_info_byte_equal_to_momc`: `Types`, `Options`, `Structure`. `test_cli_writes_momd`: 021's `Fixture`.
- `test_version_info_for_generated_model_sets`: 89 generated sets (`gen_vinfo_lab.py`: 1 to 30 entities, 1 to 29 versions, version and entity names of every alphabet and length) in short and long source paths. 174 of 178 files equal; `E10` and `E24` must differ.
- `test_tagged_strings_match_foundation`: the tagged pointer rule against `taglab-oracle.txt`.
- `test_dictionary_order_matches_foundation`, `test_string_hash_matches_foundation`: the two primitives.
- `test_inferred_mapping_equals_swift_api`: the hashes in the mapping model.
- Negative checks: `test_property_hash_depends_on_every_field` (each field changes the hash), `test_version_info_rejects_what_it_cannot_order` (a non-ASCII name, more than 390 keys and a current version that does not exist are rejected).

## 6. The .omo file, for the follow-up

`-[NSManagedObjectModel _optimizedEncoding:]` builds the file; its helpers are `_writeKKDMappingStrategyIntoData`, `_writeKKDRow2IntoData` and `_writePFEncodedArrayShapeIntoData`, and `_newModelFromOptimizedEncoding:error:` with `_readEntityIntoShellFromData` and `_readPropertyIntoShellFromBytes` read it back (mode `omo` disassembles them). `omolab.swift` calls `_optimizedEncoding:` directly; its output has the same container but is not `momc`'s file (5712 bytes against 5456 for the same model, with other section tables), so `momc` passes options that the direct call does not. The file starts with `momv2$` and a 58-byte constant, then big-endian words and tables; strings are UTF-16LE padded with `0xdeadbeef`; one keyed-archive blob is embedded; every entity and property has a record of `0x20` and its 32 hash bytes (which are now available). 89 oracle files from generated models (1 to 30 entities, 1 to 6 properties) are in `examples/appletools-wide-fixtures/omo-oracle`, named after their model set.

## 7. Reproduce

```
python3 -I scripts/appletools/selftest.py
gh workflow run apple-tools-oracle.yml --ref <branch> -f mode=vinfo      # momc over the generated sets, short and long paths
gh workflow run apple-tools-oracle.yml --ref <branch> -f mode=coredata   # the disassembly of the hash methods
gh workflow run apple-tools-oracle.yml --ref <branch> -f mode=dictlab    # key orders and string hashes
gh workflow run apple-tools-oracle.yml --ref <branch> -f mode=taglab     # tagged pointer strings
```

Runner runs of the final workflow, Xcode 26.0 (17A324), macOS 26.0: [vinfo](https://github.com/DynacomSolutions/iNIX/actions/runs/39733787195), [dictlab](https://github.com/DynacomSolutions/iNIX/actions/runs/39733795483), [taglab](https://github.com/DynacomSolutions/iNIX/actions/runs/39733804641), [coredata](https://github.com/DynacomSolutions/iNIX/actions/runs/39733813573). The `vinfo` run reproduces every committed `VersionInfo.plist`.
