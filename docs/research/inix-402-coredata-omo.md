# 4.INIX-402: the Core Data `.omo` file, byte for byte, and the entity order of VersionInfo.plist

Verdict: done for every model the oracle has. `scripts/appletools/coredata.py` writes `<current version>.omo` exactly as Xcode 26.0's `momc` does for the 89 generated model sets (`omo-oracle`) and for the four wide models (`Types`, `Options`, `Structure`, and 4.INIX-021's `Fixture`, for both deployment targets): 93 files, byte equal. E10 and E24, the two misses of 4.INIX-391, now get the `VersionInfo.plist` of `momc` too (178 of 178 generated files, 610 of 610 hash dictionaries). Features the oracle does not show are rejected with `Unsupported` (section 7).

Evidence: `scripts/appletools/selftest.py` (class `Omo`, 8 tests, and the changed `WideCoreData` and `CoreData` tests; 59 tests in the file), oracle data under `examples/appletools-wide-fixtures/` (`omo-oracle`, `vinfo-oracle`, `linux/momc`) and `docs/research/artifacts/`. The runner runs that produced the disassembly: [lldb refused](https://github.com/DynacomSolutions/iNIX/actions/runs/40175261944), [code and string sections dumped without a debugger](https://github.com/DynacomSolutions/iNIX/actions/runs/40176199977), [selector and symbol names of the stubs](https://github.com/DynacomSolutions/iNIX/actions/runs/40191990782) (macOS 26.5, build 25F71; the oracle is from macOS 26.0 and Xcode 26.0, and the writers of the two builds agree on everything the oracle covers).

## 1. How the code was read

4.INIX-391 read `CoreData` with lldb on `mac-vm-apple`. The runner refused lldb this time (`cannot get permission to debug processes`), so `omodump.m` (mode `omo2` of `apple-tools-oracle.yml`) dumps what a disassembler needs without a debugger: the `__text`, `__cstring`, `__objc_methname`, `__objc_classname`, `__objc_stubs`, `__objc_selrefs` and `__const` sections of `CoreData` (gzip and base64 between markers), the Objective-C methods with their offsets, and, in a second run, the selector behind every `objc_msgSend$...` stub and the symbol behind every `__auth_stubs` entry (`stub -> selector` through `sel_getName`, `dladdr`). The offline disassembly used `llvm-objdump` on the dumped bytes with a small annotator. Nothing of Apple's code is committed, only `omodump.m` and the description below.

The writer is `-[NSManagedObjectModel _optimizedEncoding:]` with `-[NSEntityDescription _writeIntoData:...]`, `-[NSAttributeDescription _writeIntoData:...]`, `-[NSRelationshipDescription _writeIntoData:...]`, `-[NSFetchRequest _writeIntoData:...]`, `_writePFEncodedArrayShapeIntoData` and `_writeKKDMappingStrategyIntoData`. Every claim below was checked against the 93 files.

## 2. The file

Everything is big endian. A record starts at the alignment it needs (4 or 8, filled with zero bytes). The file is one buffer:

| Part | Content |
| --- | --- |
| 64 bytes | `momv2$` and a 58 byte constant (the same in all 94 files) |
| 23 header words | patched at the end; see the table below |
| `0xdeadbeef` x4 | little endian words, they separate the tables |
| table 2, `0xdeadbeef` x2 | count, then per string `u32 length*2, u32 0` and the UTF-16LE text: version hash modifiers, renaming identifiers (an entity's is its name), string default values, value transformer names. Index 0 is the empty string, it stands for nil |
| table 3, `0xdeadbeef` x2 | count, then per string `u64 0, u32 0, u32 length, u64 0` and the UTF-8 text with a NUL: configuration and fetch request template names, entity, class, property, index and value class names, the `_pk`, `_ent`, `_opt` and `_Z<NAME>` columns, decimal defaults |
| table 4, `0xdeadbeef` x2 | count, then per blob `u64 0, u64 0, u32 length, u32 0` and the bytes: the version hashes, the archived version identifier, archived predicates, validation codes and user info. Index 0 is empty |
| strategies, `0xdeadbeef` x2 | count, then the known keys dictionaries (section 3): the entities, the fetch request templates, and per entity its property search mapping, its subentities (if any), its attributes and its relationships |
| properties, `0xdeadbeef` x2 | five counters (attributes, derived attributes, relationships, expressions, fetched properties), then one record per distinct property (section 4) |
| entities, `0xdeadbeef` x2 | the entity count and one record per entity (section 5) |
| fetch requests, `0xdeadbeef` x2 | count and the records of the templates (section 6) |
| tail, `0xdeadbeef` x2 | model flags (7, plus 8 for uniqueness constraints), entity count, template count and one `u64` request index each, configurations, version identifiers, one `u64` zero per entity, the SQL column lists, a final `u64` zero |

The header words (index: meaning): 0 start of the tail, 1 start of the entity count, 2 entity count, 3 start of the property counters, 4 property count, 5 attributes, 6 derived, 7 relationships, 8 expressions, 9 fetched, 10 and 11 strategies (start, count), 12 and 13 table 4, 14 and 15 table 2, 16 and 17 table 3, 18 start of the fetch requests, 19 request count, 20 template count, 21 index count, 22 index element count. A start is the file offset after the separator, before the alignment of the count.

The tail's `ArrayShape` (`_writePFEncodedArrayShapeIntoData`) is: align to 8, 20 zero bytes, the count as `u32`, then one `u64` per item (with a flag word of 1 before it for the validation warning numbers). The configurations come in the iteration order of their dictionary (`dict_order` of the user configurations followed by `PF_DEFAULT_CONFIGURATION_NAME`, as the oracle shows), each as `u32` name index and the shape of its entities; `PF_DEFAULT_CONFIGURATION_NAME` holds all.

## 3. The known keys dictionaries (the trie)

Core Data stores `NSKnownKeysDictionary` key sets as a trie (`NSKnownKeysMappingStrategy1 initForKeys:count:`). Keys are UTF-8 strings. The root splits them by length; a group of keys of one length is split by the byte at the position that tells most of them apart (the first position at which no two neighbouring keys have the same byte, otherwise the position with the most changes between neighbours, earliest on a tie; the elements are taken in the order the dictionary holds them, the sort in the code compares addresses and so changes nothing). A row is `u32 (1 | 8 for a byte row | position << 13), u32 0, u16 low+1, u16 index of the first key, u16 high-1, u16 index of the last key` and, for every value between, a `u16` (the key index, or minus the number of the row below). Rows are numbered depth first (first group, last group, then the middle ones). `kkd_rows` rebuilds all 969 key sets of the 93 files; each strategy is written as 40 zero bytes, the key count, the row count plus one, that many zero `u64`, the rows, and one `u64` per key (its index in table 3).

The order of the keys is the order of the properties of the entity (persistent attributes by name with the ancestors' first, the transient ones, then the relationships: to-one, to-many, ordered to-many).

## 4. Property records

`u32 size` (from the start of the record) and then: `u32` type (2 attribute, 4 relationship), flags, table 2 index of the version hash modifier, table 4 index of the version hash, entity index, table 3 index of the name, the validation block (0, or 1 and two shapes: the predicates and the warnings), the extra block (0, or 1, a `u64` 0, and the minimum and maximum as `u64`: integers, string lengths, or the bits of a double), the user info index, the ordinal of the property in its entity. Flags: 2 transient, 4 optional, 0x20 Spotlight, 0x100 ordered, 0x200 maximum, 0x400 minimum, 0x800 external storage, 0x1000 preserved on deletion, 0x8000 cloud encryption (indexed and syncable do not show).

An attribute continues with the table 2 index of its value transformer, the type code, the table 3 index of the value class (the custom class of a transformable attribute), the default value (0, or 1 and the value: a `u32` for 16 and 32 bit integers and booleans, a `u64` for 64 bit integers and doubles, a `u32` for floats, the table 3 index of the decimal's string, the table 2 index of a string) and flags (1 maximum, 2 minimum, 4 external, 0x10 preserved, 0x40 cloud encryption). A relationship continues with the destination entity index, 1 and the index of the inverse, the maximum count, the minimum count and the delete rule.

## 5. Entity records

`0xebfeedda` (`da ed fe eb`), the size, the table 2 index of the modifier, the table 4 index of the hash, the table 3 indexes of the class and the name; a byte 1 and the index of the super entity or a byte 0; the index of the root entity; a byte 1, the strategy of the subentities, their count and their indexes as `u64`, or a byte 0; the strategy of the property search mapping; one `u64` zero per property; one `[0, index of the property]` per property, but for a property of an ancestor `[1]` and a row (`u64` index of the property, ordinal in this entity, 28 zero bytes), because the sub entity holds a proxy of it; the 18 property ranges; the entity flags (`0xC`, plus 1 abstract, 0x20 Spotlight, 0x100 external data, 0x800 and 0x1000 when the entity, an ancestor or a descendant has uniqueness constraints); eight `u64` zero; the renaming identifier, the Spotlight display expression, the indexes (count; per index name, partial predicate, element count and per element property, collation 0, 1 for ascending and 0; element 0), the uniqueness constraints (count and a shape of the property names each), the user info blob, the flattened subentities (count and shape), the entity ordinal, the attribute and relationship strategies and the magic again.

The ranges are 18 `(location, length)` pairs over the property order (a persistent attributes, t transient ones, then relationships): 0 all, 1 the attributes, 2 and 4 the relationships, 3 and 15 the persistent attributes, 5 the transient ones, 6 the to-one relationships, 7 the unordered and 8 the ordered to-many ones, 9 all to-many ones, 16 the end of the persistent attributes; the rest are empty at the end.

## 6. SQL columns, fetch requests, archives

The SQL column list of an entity is the keys of a `NSSQLEntity` table in table order. The table has power-of-two size, starts with 4 slots and grows to `4 << flsl((limit - 1) / 3)` when `limit = 3 << flsl(count / 3)` keys are in; the slot of a key is Bob Jenkins' mix of the 32 bit `CFStringHash`; it uses linear probing. It is filled with `_pk`, `_ent`, `_opt`, then the persistent attributes in the order of a table filled with them by name, then every relationship, each to-one one followed by `_Z<NAME>` and, when its inverse is ordered, `_Z_FOK_<NAME>`. `sql_property_order` reproduces the five lists of the oracle with 4 to 18 columns.

A fetch request template is written as `0xbeefcafe`, the size, 24 zero bytes, 1, the entity index, the table 4 index of the archived predicate, 28 zero bytes, 0x146 and the magic. Archives are `NSKeyedArchiver` data in the layout of Apple's binary plist writer; `bplist` shares class names, constant keys and small integers by value (a class name and an equal key are different objects). `archive_string`, `archive_number`, `archive_regex`, `archive_dict` and `archive_fetch_predicate` write the five shapes the oracle holds and equal its blobs.

## 7. What is not covered, and why

`Unsupported` is raised (and compile notes `no <version>.omo` on stderr; `strict_omo` raises) for:

- hierarchies other than the oracle's: the flattened subentities are collected in a `CFSet` of entity objects, which hands them out in the order of their addresses; the two orders in the oracle (3 and 2 members) are pinned in `FLATTENED`, a general rule is not derivable from the model;
- defaults of Date, Binary, UUID, URI or Transformable attributes (already rejected by the parser);
- a user info value equal to one of its keys (the archive would share the string object), and a negative fractional Decimal limit.

4.INIX-468 (section 10) settled the rest of the earlier list: uniqueness constraints without inheritance, many-to-many and bounded relationships, user info with other than one entry, Float, Decimal and Date limits, and transient attributes with relationships are now written byte for byte. The order of the subentities is refused for good (section 10).

Each of these needs a new oracle model (compiled with `momc`, as mode `vinfo` does for the generated sets) and the matching rule above; none changes the format.

## 8. Why E10 and E24 differ, and the entity order

`-[NSManagedObjectModel entityVersionHashesByName]` creates its dictionary with `initWithCapacity:` (`_entityVersionHashesByNameInStyle:` in the disassembly) and enumerates the entities of a known keys dictionary, that is in the sorted order of its key array. A dictionary created with a capacity starts in the table that holds that many keys instead of growing from one slot, and two colliding names (E10: Thing and User; E24: Leaf and Twig) land in different slots. `entity_order` therefore passes the sorted names through four dictionaries: two that grow (the model's entities and their copy, 4.INIX-391's rule) and two created with the capacity. Grow, capacity, grow, capacity fits all 610 hash dictionaries as well; the data cannot tell the two apart, the first is documented.

## 10. 4.INIX-468: the features that were refused

One `mode=omo3` run of apple-tools-oracle.yml ([run 40235692741](https://github.com/DynacomSolutions/iNIX/actions/runs/40235692741), `momc` of Xcode 26.0 on macOS 26) compiled the 43 models of `scripts/appletools/gen_omo_lab.py` three times each (129 `.omo` files). 32 models are committed in `examples/appletools-wide-fixtures/omo-lab-oracle` and the Linux writer equals all of them (selftest `Omo.test_feature_models_byte_equal`). What the oracle showed:

- Uniqueness constraints (U01 to U06): no new rule; only the refusal was removed. Constraint shapes keep the order of the model.
- Relationships (R01 to R09): many-to-many and bounded ones need no new field except the minimum count, which is the second count in the relationship record (and in the property hash, where `min_count` was already defined). `maxCount="1"` on a to-many relationship stays to-many (R09).
- SQL column order: the string table 3 gets the relationship columns in the order of a dictionary, and the SQL column list puts, for an entity, the foreign key columns (`_Z<NAME>`, `_Z_FOK_<NAME>`) first, then the to-many names, then the to-one names, before the table is filled. Two entities with three relationships fit (T03); `_sql_keys` carries a `shortcut:` note, a model with more relationships could still tell another rule.
- User info (I01 to I07): the keys are the dictionary order (`dict_order`) of the sorted keys, and the values follow in the same order; 0 to 13 entries match.
- Limits (L01 to L07): a Float limit is stored as the bits of a double. A Decimal limit is cut to its integer part first (1.5 gives 1, 99.99 gives 99). A Date limit (`minDateTimeInterval`, `maxDateTimeInterval`) is rounded down to whole minutes (123456.5 gives 123420, -5000 gives -5040, 1000000 gives 999960), then the bits of a double. Negative fractional Decimal limits: see 10a. The minute rule rests on three points.
- Transient with relationships (T01 to T03): the property order of 4.INIX-402 (persistent attributes, transient, then relationships) is right; no change besides the SQL column order above.
- Order of the subentities: not stable. The same model compiled in three processes gave different orders for 10 of the 11 hierarchies (H01, H02, H04 to H10 and T04; only H03 agreed three times). A CFSet of object addresses depends on the heap layout, so no byte-equal rule exists. The writer keeps raising Unsupported for every hierarchy but the pinned one (and that one is one sample, not proof). Runs: `omo-lab-oracle/unstable/`.

Reproduce: `gh workflow run apple-tools-oracle.yml --ref <branch> -f mode=omo3`, then `extract_oracle.py` over the log.

### 10a. 4.INIX-478: the `.mom` and the remaining limit cases

One `mode=mom4` run ([run 40248654582](https://github.com/DynacomSolutions/iNIX/actions/runs/40248654582)) printed the `.mom` and `.omo` of L01 to L10 and C01, C02 (momc once each). Files: `omo-lab-oracle/mom/*.mom`, `L08` to `L10` `.omo`, `C01.omo`, `C02.omo` (in `refused/` until 4.INIX-481).

- The parser removal had left the Linux `.mom` wrong for Decimal and Date limits (L03 to L06, L08 to L10 differed from momc; Float L01, L02, L07 were right). Fixed: a Decimal limit is cut toward zero (1.5 gives 1, -1.5 gives -1, -0.25 gives 0, -99.99 gives -99) and stored as an integer in the predicate; a Date limit is a `valueForKey:` `timeIntervalSinceReferenceDate` key path compared with the minute-rounded value, warnings 1640 (minimum) and 1630 (maximum). The same truncation gives the `.omo` of the negative fractions (L08, L09) and negative Float and Date limits (L10), byte equal.
- Equality of the `.mom` was of the decoded object graph (`coredata.graph`) here; section 11 (4.INIX-481) makes it byte for byte.
- SQL column order: C01 (6 relationships, names shared by two entities) and C02 (7, self-referencing) are NOT reproduced by the 4.INIX-468 rule; only the order of colliding slots differs (`peer`/`tags`; `friends` after `parent` and `_ent`). No insertion order from group permutations, dictionary order or interleaving matched all 34 models. `_sql_keys` raised Unsupported for an entity with more than three relationships until section 11 found the rule.

## 11. 4.INIX-481: byte-equal `.mom` and the SQL columns of many relationships

Offline, from the committed oracle: the 20 momc `.mom` files (L01 to L10, C01, C02, Options, Structure and Types in two versions each, Fixture in two) and the 37 `.omo` files of `omo-lab-oracle`. `selftest.py` has 65 tests; `test_mom_equals_momc_byte_for_byte` checks all 20 `.mom` files and `test_feature_models_byte_equal` all 37 `.omo` files, C01 and C02 now among them (the files moved out of `refused/`).

### The `.mom` is momc's bytes

`compile_model` now writes the archive with `apple_archive(root, mom=True)` (the writer of the mapping models) instead of the graph-only `archive`. What the 20 files showed:

- Conditional references. Core Data archives `NSEntity`, `NSDestinationEntity`, `NSInverseRelationship`, `NSSuperentity`, `NSManagedObjectModel` and the back references of the fetch indexes with `encodeConditionalObject:`: the object gets its number at the first reference, but its contents are written where it is archived unconditionally (the `NSEntities`, `NSSubentities` and `NSProperties` dictionaries). That is why the entity `Leaf` of Structure has its number before `Base` has contents. `Cond` marks these fields.
- Key order per class. The numbers of the objects below an object give the order in which momc's archiver got the keys; the dictionary key order of the plist follows from `dict_order` of that insertion order. `MOM_ORDER` holds one order per class, found by a search that satisfies both for all 20 files. The orders are not unique for keys that carry no object number (flags, counts), so a combination of keys no file has could still differ.
- `NSSelfExpression` is one object for the whole archive (predicates and key paths share it). Min and max of one attribute have their own expression, comparison and operator objects.
- Two number types. Core Data's own integers (`NSFlagsKey`, `_P`, `NSMaxCount`, `NSDeleteRule`, `NSAttributeType`, fetch offset, limit and batch size) and the integers of Foundation's expressions and operators (`NSExpressionType`, `NSOperatorType`, `NSVariant`, `NSModifier`, `NSOptions`, `NSFetchIndexElementType`, `NSResultType`, `NSAllocationType`) and every NSNumber object (limits, defaults, warning codes) are different CFNumber types: the plist writer does not share a 0 of the first kind with a 0 of the second. A Float default is a four byte real.
- Long strings. The class name of an attribute and the key path `timeIntervalSinceReferenceDate` are new strings for each attribute; a tagged name (`NSNumber`) is the one shared string. Nine classes hold their name twice in the class record (`NSAttributeDescription`, `NSComparisonPredicateOperator`, `NSDecimalNumberPlaceholder`, `NSEntityDescription`, `NSFetchIndexDescription`, `NSFetchIndexElementDescription`, `NSFetchRequest`, `NSManagedObjectModel`, `NSRelationshipDescription`) and the relationship class its `NSPropertyDescription` as an own string.
- Dictionary order. Entities and subentities: `dict_order` of the names put in sorted. Properties of an entity: the attributes sorted, then the relationships sorted (all 29 entities of the oracle). Configurations and fetch request templates use the same rule (one of each in the oracle).
- Not derivable: the members of a configuration are an `NSSet` of entity objects, handed out in the order of their addresses, as the flattened subentities of the `.omo`. The one set in the oracle (Structure, `Base`, `Leaf`, `Twig`: momc gave `Leaf`, `Base`, `Twig` for both versions) is pinned in `CONFIG_SETS`; any other set is written in the order of the model file and may differ from momc.

The Linux `.mom` files under `examples/appletools-wide-fixtures/linux/` (`momc/` and `bisect/`) are rewritten; the ones in `momc/` are now equal to momc's.

### SQL column order for many relationships

C01 (6 relationships, shared names) and C02 (7, self-referencing) differed from the 4.INIX-468 rule only in the collisions of the column table (the table, its size and its hash were right). The order the columns are put in:

1. `_pk`, `_ent`, `_opt`, then the persistent attributes in the order of an earlier table filled with them sorted (as before).
2. The relationships by rank. A relationship has the rank 1 when its inverse is ordered, 3 when one end is to-one and the other to-many, 5 when both ends are alike (to-one with to-one, to-many with to-many). Within a rank the names are sorted. The foreign key columns of a to-one relationship (`_Z<NAME>`, plus `_Z_FOK_<NAME>` when the inverse is ordered, sorted by column name) go in just before the names of their rank.

That reproduces T03, which has three relationships of the three kinds, and C01 and C02, and so all 19 entities with relationships. The old rule (foreign keys, then to-many names, then to-one names) is the special case that the earlier models could not tell from this one. How it was found: the order of every one of the 37 columns of C01 and C02 was read from the `.omo`, a search over groups, permutations and dictionary orders found hundreds of insertion orders for the three hard entities, and only the rank rule held for all of them at once. What the oracle does not pin: the ranks of to-many with a to-one inverse, of ordered to-many and of a to-one with an ordered inverse (they fit rank 1 or 3, and several other values), and the place of the foreign key columns of ordered kinds. Those combinations are written with the rule above.

Two more things C02 needed:

- A relationship that is its own inverse (`friends`) has an empty inverse name in the property version hash (SHA-256 of the name, flags, destination `Tree`, no inverse, counts); with the name the hash, and so the entity hash and the `.omo`, differed. `property_hash` callers pass an empty inverse for such a relationship. No VersionInfo oracle covers it.
- The strings of the SQL columns reach the string table in the order of a dictionary that holds every column: the foreign key columns sorted, the three bookkeeping names sorted, the relationship names in column order, then the attributes sorted. The 4.INIX-468 order (bookkeeping and relationship columns only, no attributes) was one of several that fit the simpler models.

Gaps: no further Mac run was needed and none was dispatched. A model with ordered relationships next to unordered ones, or with relationship kinds the oracle lacks, could still need another oracle run (`mode=omo3` with new sets in `gen_omo_lab.py`); the subentity order and the configuration set order stay address dependent.

## 12. 4.INIX-492: the 4.INIX-481 rules against 11 new sets

`mode=mom5` of apple-tools-oracle.yml ([run 40676197403](https://github.com/DynacomSolutions/iNIX/actions/runs/40676197403) and a second run, [40676826387](https://github.com/DynacomSolutions/iNIX/actions/runs/40676826387), byte-identical) compiled N01 to N11 of `gen_omo_lab.py` once each with Xcode 26's momc: to-many with a to-one inverse (N01), ordered to-many (N02, N03), to-one with an ordered inverse (N02, N04), seven relationships of mixed kinds (N04), relationships that are their own inverse, to-many, to-one and ordered (N05 to N08), and configurations with other members (N09 to N11). Files: `omo-lab-oracle/N*.omo`, `mom/N*.mom`, `vinfo/N*.plist`. Selftest: 66 tests; `test_mom_equals_momc_byte_for_byte` (31 files), `test_feature_models_byte_equal` (48 `.omo` files) and `test_version_hashes_of_relationship_kinds` (11 VersionInfo hash sets).

What the run confirmed and what it corrected:

- Confirmed: the `.mom` rules of section 11. 30 of 31 `.mom` files were byte-equal at the first try (all of N01 to N09 and N11); `MOM_ORDER`, the number types and the class names needed no change.
- Confirmed: the self-inverse hash (empty inverse name) for to-many (N05), to-one (N06), ordered to-many (N07) and the mixed N08. All 11 VersionInfo hash sets equal momc's.
- Corrected: the SQL column rank rule of section 11 (inverse ordered 1, one-to-many 3, alike 5) was wrong for four of the new entities. In N01 a to-one with a to-one inverse (`coachOf`) goes in before a to-many with a to-one inverse (`fans`), and the order columns `_Z_FOK_` go in after the names of to-one with to-one inverse. A search for the universal precedences of the kinds over all 79 entities with relationships found no contradiction and 2496 total orders of the nine kinds. The code (`SQL_KIND_ORDER`) takes one of them: first the kinds that involve an order column (ordered to-many with an ordered inverse, ordered to-many with a to-one inverse, to-one with an ordered inverse, to-many with an ordered inverse), then to-one with a to-many inverse, to-one with to-one, to-many with a to-one inverse, unordered to-many with to-many, ordered to-many with an unordered to-many; the foreign key column of a to-one kind just before the names of its kind; the order columns last. Still not pinned by the oracle: where the order columns go between the names of to-one with to-one and the end, and the relative order of kinds the precedences leave open (the 2496 orders).
- Corrected: the string table order of the `_` names (the dictionary of section 11) is not the column order. 4.INIX-481's order fitted the old models only; no grouping into bookkeeping names, foreign key columns, relationship names and attributes fits C02 and N08 both. `SQL_STRING_ORDER` is found by a search that fits the 51 models (the attributes after everything else and one kind before them is all the oracle forces); it is a fit, not a reading of Apple's code.
- Corrected: the members of a configuration are written in the order of the model file, also in the `.omo` (N11: `Three` lists `Alpha`, `Mid`, `Zed`, momc keeps it). N10's `All` (A to E) came out as A, D, B, E, C in the `.mom`; it is pinned in `CONFIG_SETS` next to the Structure set, as an address dependent order. `Left` and `Right` kept the model order.

Gaps: the string order and the open kind orders are fits; a model with an ordered relationship kind next to kinds that the 79 entities never combine could differ. `mode=mom5` can print more sets.

## 13. 4.INIX-496: the column order from the properties order, and what stays open

Four more `mode=mom6` runs ([40693805595](https://github.com/DynacomSolutions/iNIX/actions/runs/40693805595), [40711350741](https://github.com/DynacomSolutions/iNIX/actions/runs/40711350741), [40717098871](https://github.com/DynacomSolutions/iNIX/actions/runs/40717098871), [40719219681](https://github.com/DynacomSolutions/iNIX/actions/runs/40719219681)) compiled 62 probe models (P01 to P09, Q01 to Q16, S01 to S25, V01 to V12 of `gen_omo_lab.py`; relationship counts up to eight, all nine kinds, many attributes). The first round was designed to split the 2496 orders of the kinds of 4.INIX-492: `design.py` (not committed) picked entities from random ones so that the 2496 candidates predicted different column tables, 10 probes were enough. All 2496 failed. What the oracle showed instead:

- There is no table of kinds. The SQL columns of an entity are put into the column table in this order: `_ent`, `_pk`, `_opt` (not `_pk`, `_ent`, `_opt`; the empty entity of Q03 shows it), the attributes in the order of a table filled with them sorted, then the relationships in the order of a table filled with their names in the order of `-[NSEntityDescription properties]` (to-one, to-many, ordered to-many; each by name): a to-one relationship's foreign key `_Z<NAME>` first and then its name, a to-many relationship's name; last the order columns `_Z_FOK_<NAME>`. That fits 110 of 110 models in everything but the order of two or more order columns.
- The string table: the `_` names reach it in the order of a dictionary filled with `_ent`, `_pk`, `_opt`, the attributes sorted, the relationships in properties order (the foreign key first), then the order columns. Of 216 variants (attribute, relationship, order column and bookkeeping orders, foreign key before or after the name) one fits the probes, so `SQL_STRING_ORDER` of 4.INIX-492 is gone: this one is derived, not fitted to a kind table.
- The `.mom` dictionary of the properties of an entity is filled case insensitively: attributes first, then relationships, each in `nsort` order (`yadqsae` before `yPz`, Q12). The properties order of the `.omo` stays case sensitive (`pK` before `pja`, Q04).
- The 4.INIX-492 claims are corrected: the 2496 orders and the string order were fits to a model that does not hold.
- Not found: the order of the order columns when an entity has two or more (to-one relationships with an ordered inverse). 29 oracle entities have them; for 23 of them name order, case-insensitive name order, the order of the inverse names or the properties order fits, for none of the keys all 29 (hashes of names, of inverse names, of the foreign key names with every table size, dictionary orders and the dictionary of the other entity were tried; `mix32(inverse) & 15` fits the 18 entities of the first three rounds for the column table and `& 7` for the dictionary, and fails V01 to V08). `_fok_order` refuses such an entity (`Unsupported`), so 28 of the 110 oracle models have no `.omo` from Linux; the other 82 are byte equal, and all 110 `.mom` and VersionInfo hash sets are right. The probes V* are in the repository for the next attempt.
- Not address dependent, but unresolved: the order columns. The configuration set order (4.INIX-492) and the subentity order stay pinned or refused.

## 14. 4.INIX-505: the order columns, read from Apple's code

Gaps first: none open for the order columns. Not tested here (see section 15 for both): names that are not ASCII and entities with 1366 or more SQL keys. Also not tested: the `_modelHasPrecomputedKeyOrder` path of CoreData (it is for a runtime model that was loaded from an `.omo`, not for momc, which compiles without one). The Mac was an oracle only: Linux computes the order and needs no macOS.

The 4.INIX-496 key search (names, hashes, dictionary orders) could not find the rule because it is not a key. It is two tables. Section 13's guess at the cause was wrong. What the code does (macOS 26.x, `CoreData` of the arm64e dyld cache, read with `scripts/sdk/dyldcache.py`; the disassembly and the Objective-C method map are not committed, the addresses below are in that image):

- `-[NSSQLModel _generateModelWithError:]` (`1881cc6a0`) builds every `NSSQLEntity` and then calls the property pass of each entity (`188016c18`). That pass is what creates the `NSSQLForeignOrderKey` of a to-one relationship whose inverse is ordered (`-[NSSQLRelationship _setForeignOrderKey:]`, `188018560`; it is added to the entity by `18801865c`, named `_Z_FOK_<NAME>`, and put into the entity's table last). So an order column is created in the order the pass visits the to-one relationships.
- Which order that is depends on `NSSQLModel._brokenHashVersion` and `_modelHasPrecomputedKeyOrder`. For a model that momc compiles (both zero) the pass copies the keys of `_odiousHashHackStorage` (the open addressing table of section 6 and `sql_property_order`) in table order into a second table, built by `188017828` and filled by `188018008`, and then visits the properties in the slot order of the second table. That second table is the old NSDictionary kind: a prime number of buckets chosen from the key count (count below 5, 9, 18, 30, 48, 77, 124, 200, 323, 522, 844 gives 5, 11, 23, 41, 67, 113, 199, 317, 521, 839, 1361 buckets), slot = hash modulo buckets, linear probing in insertion order. Its hash (`188018264`) is the CFStringHash of the section 5 for names of up to 23 characters; a longer name hashes its first 8 and its last 16 characters, with the same 4-character groups, and then `(h << (n & 31)) + h` in 32 bits.
- The keys it holds are the ones that exist before the order columns: `_ent`, `_pk`, `_opt`, the attributes, a to-one relationship's `_Z<NAME>` and its name, a to-many relationship's name; `len(seq)` of `_sql_keys(attrs, rels, False)` is the count.

`coredata._fok_order(attrs, rels)` does this. The order serves both the column table (`_sql_keys`) and the dictionary of the string table (`_sql_string_sequence`). The refusal is gone.

Evidence:

- The 110 models of 4.INIX-496 (the 28 that were refused included): `omo_bytes` equals momc's `.omo` for all 110, and the 29 entities fit with one rule. The first guess (one table, `mix32` of the names) fitted at most 98.
- One more `mode=mom6` run of the 14 probes W01 to W14 ([40739660772](https://github.com/DynacomSolutions/iNIX/actions/runs/40739660772); the sets are `PROBES5` of `gen_omo_lab.py`): 2 to 7 order columns, 3 to 55 SQL keys (11 to 113 buckets), names of 3 to 112 characters. The first reading of the hash for names over 23 characters (the first 16 and the last 16 characters) gave 9 of the 14 `.omo` right; the plain CFStringHash gave 10; the disassembly read again (first 8, last 16) gave 14 of 14, and the `.mom` and the VersionInfo hashes also equal momc's. The W* files are in `examples/appletools-wide-fixtures/omo-lab-oracle/`, so the repository holds 124 models; `python3 -I scripts/appletools/selftest.py` (66 tests, all pass) checks all of them.
- Corrected: section 13's "the order columns have no key" and "28 of 110 have no `.omo`".

## 15. 4.INIX-522: non-ASCII names and entities with 1365 or more SQL keys

Gaps first:

- Superseded by section 16: the non-ASCII `.omo` is written now (a stale buffer, not a function of the name alone). It was: the `.omo` stays refused (`omo_bytes` raises `Unsupported`), on purpose. Apple's `.omo` does not hold the name: it holds a converted string that is not a function of it (the entity or attribute `\u00e9` gives `E`, `\u65e5` and `\u00df` give `E`, `e` + U+0301 gives `ea`, `abe`+acute gives `ab`, `Caf\u00e9` gives `CafD`, an emoji entity name gives `PF` in one model and `_Z` in another; Z05 to Z32 in `examples/appletools-wide-fixtures/utf16-oracle/`). It looks like the bytes of a failed `getCString` conversion that the code does not clear; a Linux writer cannot reproduce that, so it refuses with the name in the message.
- momc itself exits 1 on many non-ASCII models (33 of the 49 X and Z sets, 16 compile: `-[NSSQLEntity _generateInverseRelationshipsAndMore]` raises on a nil object, or `NSKnownKeysDictionary` does not know an entity). The rule is not understood: it is not the character (a single `\u65e5` or emoji entity passes), not the count, and not collisions alone (names equal up to case or NFC/NFD fail, but so do 80 and 110 unit entity names together and ring models with a CJK entity). Those models are not modelled; the Linux compile writes the `.mom` and `VersionInfo.plist` and prints that the `.omo` is refused. It does not claim to know that momc would fail. `momc-exit.txt` lists every run.
- Names equal up to case or canonical equivalence (`Strasse` and `STRASSE`; `Caf\u00e9` NFC and NFD) are refused by `nsort`: momc fails on some, and the order of the rest differs from the code point order (Z27, Z37).
- Dictionary growth is read to 4543 keys (11959 buckets still in the table, not used); beyond 4543 names in one dictionary and 9349 SQL keys the writer refuses.
- The `.omo` of the Y sets was compared by sha256 and size (the full files are 100 KB to 1.1 MB); the repository holds the digests, not the files.


Read from the arm64e dyld cache of the Cirrus image (`scripts/sdk/dyldcache.py os-dmg`, then `cat` of the `.map` and `dump` of the CoreFoundation `__TEXT`; the 7 GB `os.dmg` and the dump were deleted afterwards):

- `_CFStrHashCharacters` (`1805423bc` and the `CFStringHash` path at `180547058`) has a 16-bit branch that is the 8-bit one with `ldrh` on the unichars: the same constants (`67503105`, `16974593`, `66049`, `257`), the same 96 unit cut-off and the same 32/32/32 windows, counted in UTF-16 units. An astral character is two units; there is no normalisation, so NFC and NFD names hash differently. `coredata.cf_string_hash` now hashes `_units(s)`.
- CoreData's second table hash (`188018264`) copies the name with `-getCharacters:range:` into a `unichar` buffer (`ldrh`) and hashes it with the same constants: up to 23 units the CFStringHash, longer names the first 8 and the last 16 units. `coredata._x_hash` does the same on the units.
- The bucket table of `188017828` (`188321a58`, 42 entries) with the class limits in the 32-bit table at `1883219b0`: a key count `n` takes the first row whose limit is above it. The earlier rows of `SQL_BUCKETS` were right except the edge of the 2207 class: it ends at 1365 (`cmp w20, #0x555`), not 1366. Rows added (`SQL_BUCKETS`): below 2208 keys 3571 buckets, below 3572 5779, below 5779 9349, below 9350 15121; counts beyond that are still refused.
- The `.mom` of an entity whose class name is not ASCII holds the class name as its own object (the entity name is a different object), numbered before `NSSubentities` (Z05); `apple_archive` does that for a non-ASCII class name.
- NSDictionary growth: the two tables of CFBasicHash in CoreFoundation (`180757668` buckets, `180757870` capacities) continue the rows of `DICT_SIZES` past 390 keys: 1087/672, 1723/1065, 2803/1732, 4523/2795 and 7351/4543.

Results (momc on `mac-vm-apple`, Xcode 26.0; `mode=mom6` runs 40821913092, 40831932122, 40839690751 and 40849908267, `mode=dictlab` run 40823901119):

- `cf_string_hash`: 79 non-ASCII strings of 4 to 302 UTF-16 units (NFC and NFD, CJK, astral, Latin-1, mixed) equal `-[NSString hash]` (`hashprint-oracle2.txt`). The first version missed 32 of them: the three leading terms of a group are `w` register sums that wrap at 32 bits (only reachable above U+00FF), the fourth is added in 64 bits.
- `dict_order`: 19 key sets (6 of non-ASCII keys, 13 of 391 to 2796 keys) equal Foundation's order (`dictorder-oracle3.txt`).
- Y01 to Y15 (entity with 401 to 4001 attributes and 0 to 4 ordered to-many inverses, 1364 to 4009 SQL keys, edges 1364/1365/1366, 2207/2208, 3571/3572): `.mom`, `.omo` and `VersionInfo.plist` are byte-equal to momc's, 45 of 45 (`y-sha256.txt`). With the old table (edge 1366, last row 2207) Y06, Y07, Y10, Y11, Y13 and Y14 are refused.
- Z05, Z06, Z13 to Z19, Z21, Z22, Z24, Z25, Z32 (momc exit 0, 14 models): `.mom` and `VersionInfo.plist` byte-equal; `.omo` refused. Z27 and Z37 refused (order unknown).

## 16. 4.INIX-536: the string a non-ASCII .omo holds, and why momc fails on non-ASCII names

Gaps first:

- The failure rule is a fitted model, not a full re-implementation of the trie: it reproduces the exit status of 62 of 62 Xcode 26 momc runs (X, Z and K sets), but only because of one extra guard. K04 (an attribute with a non-ASCII name next to three relationships) fails in momc where the model finds every key; the writer therefore refuses every entity that has relationships and a non-ASCII property name, including the cases that would pass. The nil object in `-[NSSQLEntity _generateInverseRelationshipsAndMore]` is not explained for K04 (the position `objects[9]` in the log does not match the order of either hash table I can compute).
- The `dictlab` run on Xcode 27 stopped after 13 of the 19 key sets of `dictorder-keys3.txt` (the helper dies on the 2000-key set, as the 4000-key one did on Xcode 26); the 13 it printed, the 127 hashes and the 864 earlier sets equal `dict_order` and `cf_string_hash`.
- For Xcode 27 the `.omo` and `VersionInfo.plist` of the 14 compilable Z models and of Y01 to Y15 were compared from the run logs (equal, the `.mom` with `INIX_COREDATA_XCODE=27`); the repository holds only the exit statuses of Xcode 27 (`utf16-oracle/momc-exit-xcode27.txt`), not its files.

Read from the arm64e dyld cache of the Cirrus image (`scripts/sdk/dyldcache.py os-dmg`, the 7 GB extract deleted afterwards):

- The string table 3 of `-[NSManagedObjectModel _optimizedEncoding:]` (`1881668f0` to `188166958`) copies each name into a 4 KB stack buffer with `-getBytes:maxLength:usedLength:encoding:options:range:remainingRange:` (UTF-8), where `maxLength` is the string's length in UTF-16 units, stores a NUL at `[length]`, and appends `length + 1` bytes of the buffer. A name with a character of more than one UTF-8 byte is converted only as far as it fits in `length` bytes; the bytes after it are whatever the buffer held, i.e. the previous string (table 2's UTF-16 text, written by the same buffer, or earlier names). The length written is the unit count, not the byte count. That is why a name gave `E` (e acute: `c3 a9` needs 2 bytes, the buffer holds 1 byte of it, the rest is stale) and `CafD`. `coredata._StaleBuffer` models the buffer; with it the 14 compilable Z models are byte-equal, 14 of 14, and a name of 1024 units or more (malloc, content unknown) is refused.
- Table 2 (UTF-16) uses the unit count too: `u32 length * 2` is `2 * len(_units(t))`.
- `NSKnownKeysDictionary` (`1880046c8` builds, `188008544` searches) is a trie built from the UTF-8 bytes of the keys: the root splits the keys by `strlen`, every node below it by the byte at the first position where its keys differ; a node holds `min = first byte + 1`, `max = last byte - 1`, a link below, a link above and a table of the bytes in between (zero when no key has that byte, which means the first key of the node). The search uses `CFStringGetCStringPtr` (NULL for a non-ASCII string) and then `-length` and `-characterAtIndex:`, so a non-ASCII key is searched by UTF-16 units against a trie of bytes. The lookup `-[NSSQLEntity _properties]` objectForKey: then returns nil, and the array built from the table has a nil object. `coredata._trie_finds` is that search; `check_momc_accepts` runs it over the entity names, the properties of every entity and the SQL keys of every entity with relationships, and raises `Unsupported` where momc fails.

Results (Xcode 26.0 momc, runs 40821913092, 40831932122, 40839690751, 40849908267, 40878569388; Xcode 27.0 momc, runs 40874772154, 40874777679, 40878575979):

- 62 X, Z and K models: `check_momc_accepts` predicts the exit status of momc, 62 of 62 (41 fail, 21 compile). Xcode 27 gives the same status on the 67 Y, Z and K sets it ran.
- Xcode 27: dictlab hashes (127) and dictionary orders (864 + 13 sets) equal Foundation's; Y01 to Y15 and the 14 Z models equal the Linux writer's `.omo` and `VersionInfo.plist`, and `.mom` with `INIX_COREDATA_XCODE=27`.

## 17. 4.INIX-541: the known-keys trie, exact

Gaps first:

- `objects[N]` of the exception log (the position of the first nil object) is explained to within one slot only: for the 23 failing models where I could compute the order of the second table (`_x_hash` buckets), the failing key sits at slot N - 1 in 6 cases (K04: 8, log 9), at N in 7, and elsewhere in 10 (the offsets 2 and 3 of M10, M17, M19 are not explained). The failing KEY is explained for all 47 failing models, because `check_momc_accepts` is exact on exit status, but not its index in the array.
- None open for fetch request, configuration, index and uniqueness names (F sets below); fetch requests whose predicate key is the non-ASCII property of a larger model are covered only by F09 (a single entity).

What the builder does (CoreData `1880046c8` builds, `1880053c8` picks the position of a node, `188004aac` writes the node, `188008544` searches):

- The root splits the keys by their length in UTF-8 bytes. A node below it splits its keys by the byte (unsigned) at one position: `1880053c8` reads, for every position, the signed bytes of all keys, sorts them and counts the distinct values; it takes the first position where all keys differ at once, otherwise the first position with the most distinct values (not the first position where they differ, which was the model of section 16).
- A node stores `min = smallest value + 1` and `max = largest value - 1` as 16-bit numbers, a link for a value below `min`, a link for a value above `max` and a table of the values in between that has an entry for the value of every group but the first and the last; the other entries stay 0. A link below zero is a node, a link of zero or more a leaf: its index plus the first leaf of the node. So: a value not above the smallest goes to the first group, not below the largest to the last group, equal to a group's value to that group, and a value in a gap reads entry 0, which is the first key of the node in the order the keys were given (the sorted names): M01 to M03 (`x`, `xx`, `xxx` next to `Caf\u00e9`: the gap value 4 gives the first key, `Caf\u00e9`, since `C` sorts before `x`) compile, M14 (`a`, `a\u00e9`: gap value 2 gives `a`) does not.
- The search value is `-length` (UTF-16 units) at the root and `-characterAtIndex:` below it for a string with no C string pointer, i.e. a non-ASCII one.

`coredata._trie_finds` is that search, `check_momc_accepts` runs it over the entity names, the properties of every entity and the SQL keys of every entity with relationships. It reproduces the exit status of momc for 81 of 81 models (K04, the miss of section 16, was the position rule). The guard of section 16 (refuse every entity with relationships and a non-ASCII property name) is gone.

Probes on both sides of the rule (`gen_omo_lab.py`, M sets): M01 to M09 entity `x` * n next to `Caf\u00e9` (fails only for n = 4, where the lengths 4 and 5 give the search value 4 the group of `xxxx`), M10 to M19 attribute names (`\u00e9` next to `x`, `xx`, `xxx`, `xxxx`; `a\u00e9` next to `a`, `a` `b`, `abc`; `\u00e9` next to `a` `b` and `abc` `def`; `\u65e5` next to `x`).

F sets (runs 40903803987 on Xcode 26, 40903810309 on Xcode 27): a non-ASCII fetch request name (F01, F02, F11), configuration name (F03, F04, F12) or fetch index name (F05, F06) compiles and the writer is byte-equal on both Xcodes, after two fixes: the placeholder at index 0 of the string table (empty string, `cbz` skips the conversion, so the buffer keeps its old content: the first name of table 3 was `E` where the writer wrote NULs) and the order of the fetch request templates (Foundation's case-insensitive sort, `nsort`, not the code point order). A uniqueness constraint on a non-ASCII attribute next to a second property (F08) and a fetch request on a non-ASCII property (F09) make momc fail; F07 (one attribute, one constraint) and F10 (an index on the attribute) compile. `check_momc_accepts` predicts F08 through the property dictionary and F09 by the predicate key. Xcode 27: identical exit statuses and byte-equal files (`utf16-oracle/xcode27/F*`). The `dictlab` run on Xcode 27 with a helper run per set (40889769142) printed all 19 sets of `dictorder-keys3.txt` and equals `dict_order` and the Xcode 26 run (`dictorder-oracle3-xcode27.txt`).

Results: Xcode 26.0 momc (mom6 run 40890597640, M sets; K sets 40878569388): 47 of the 81 models fail, 34 compile; `check_momc_accepts` agrees 81 of 81. Xcode 27.0: the exit statuses of the 67 earlier sets are identical (`momc-exit-xcode27.txt`), and the Xcode 27 files of the 16 compilable Z models and the sha256 of Y01 to Y15 are now fixtures (`utf16-oracle/xcode27/`), compared in `test_xcode_27_non_ascii_and_many_keys_byte_equal` with the Xcode 27 version numbers.

## 9. Reproduce

```
python3 -I scripts/appletools/selftest.py                                   # 66 tests
gh workflow run apple-tools-oracle.yml --ref <branch> -f mode=omo2         # the dumps of CoreData (omodump.m)
gh workflow run apple-tools-oracle.yml --ref <branch> -f mode=vinfo        # momc over the generated sets (the .omo files are in the log)
```
