# 4.INIX-534: a Wine-free assembler and linker

Verdict: Linux now writes the `.air` and the `.metallib` with no `metal-as`, no `metallib` and no Wine. 194 of 194 libraries are byte-equal to Xcode's: the 140 of 4.INIX-532 (10 sources, 7 platforms, Xcode 26.0 and 27.0) and the 54 wide-kernel libraries of 4.INIX-530 (27 kernels, macOS and iOS 27). The `.air` files are canonically equal to Xcode's (40 of 40 sampled). Everything outside the subset is refused. A whole gate run takes 11 s; the old route took about 45 minutes under Wine.

Evidence: `docs/research/artifacts/inix-534/bytes-equal.json`; gate `python3 -I scripts/appletools/bytes_534.py` ("194 of 194 metallib files byte-equal"); tests `scripts/appletools/selftest.py` class `Native534`.

## Pieces (scripts/appletools)

- `llir.py`: parser for the text `msl.py` and `metal.py` write (Apple's typed-pointer dialect): types, globals, functions with parameter and call-site attributes, instructions (binary, cast, compare, select, GEP, load, store, alloca, ret, br, phi, shufflevector, insert/extract element and value, call), metadata nodes. A form it does not know is a `ParseError` (a subclass of `metal.Unsupported`).
- `bcw.py`: a port of LLVM 14's `ValueEnumerator` and `BitcodeWriter` for that subset, onto `bitcode.py`'s bitstream tree:
  - type, value, constant, attribute-group and metadata numbering, including the delayed-distinct-node walk and the constants' sort by type and use count;
  - blockinfo, type, attribute, module, constants, metadata (strings blob, index), metadata kinds, bundle tags, sync scopes, function, attachment, value symbol table;
  - the `irsymtab` (symbol flags, uncommon section names) and the string table;
  - the module offsets (VSTOFFSET, function entries) and the metadata index.
- Linker behaviour, taken from Xcode's libraries and written down in `bcw.link_normalise`/`split`: one module per entry (its callees, globals and the function-constant group, `source_filename` = the entry name); definitions then declarations, both in reverse text order; the function-constant initialisers become `internal unnamed_addr`; the constructor array first, then the variable pairs by falling index; named metadata in the order `llvm.module.flags`, `llvm.ident`, `air.version`, `air.language_version`, `air.compile_options`, the entry lists, `air.function_constants`; each function constant gets `i1 true`.
- `msl.compile_library_native` and `metal.compile_msl(writer="native")`: parse, write per entry, pack with `metal.pack_multi` (library order: kernels, vertex, fragment, mesh functions).
- No AIR 2.8 to 2.9 rewrite is needed any more: the 2.9 module is written directly (`airv29.py` stays for the Wine route).

## Refused

Unknown instructions (`switch`, atomics, inline assembly, indirect calls), types outside the subset, unknown attributes and metadata kinds, constant expressions, forward references other than phi operands, and any value-numbering mismatch in the text. The self-test covers six of these.

## Limits

- The subset is what `msl.py` and `metal.py` emit. A new front-end shape (4.INIX-535, object shaders) adds records the writer has to learn; until a Xcode oracle exists for them they are refused.
- The `.air` file is the module as written in text order. It is canonically equal to Xcode's, not byte-equal (as in 4.INIX-414: Xcode's front end writes another constant and metadata order); only the library ships.
- The Windows tools are no longer needed to write libraries; Apple's own `metallib` remains the oracle for new shapes.
