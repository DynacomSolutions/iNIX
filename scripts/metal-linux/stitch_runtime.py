"""Compile runtime Metal stitching descriptors and link them into a staged AIR function."""
import json
from pathlib import Path
import struct

import air2spv
import llparse
import metal

INPUT = 1 << 31
VOID = (1 << 32) - 1
MAX_ITEMS = 1024
MAX_BYTES = 64 * 1024 * 1024


class Records:
    def __init__(self, data):
        if len(data) > MAX_BYTES:
            raise air2spv.Unsupported("stitch input exceeds 64 MiB")
        self.data = memoryview(data)
        self.offset = 0

    def take(self, size):
        end = self.offset + size
        if end > len(self.data):
            raise air2spv.Unsupported("truncated stitch records")
        result = self.data[self.offset:end]
        self.offset = end
        return result

    def word(self):
        return struct.unpack("<I", self.take(4))[0]

    def count(self, minimum=0):
        count = self.word()
        if not minimum <= count <= MAX_ITEMS:
            raise air2spv.Unsupported(f"invalid stitch item count {count}")
        return count

    def blob(self):
        return bytes(self.take(self.word()))

    def name(self, size=None):
        size = self.word() if size is None else size
        if not 0 < size <= 255:
            raise air2spv.Unsupported("invalid stitch function name length")
        name = bytes(self.take(size)).decode()
        if any(c.isspace() or c in "\0/\\" for c in name):
            raise air2spv.Unsupported("invalid stitch function name")
        return name

    def finish(self):
        if self.offset != len(self.data):
            raise air2spv.Unsupported("trailing stitch records")


def metallib_functions(data):
    library = metal.parse(data)
    return {function["name"]: function["bitcode"] for function in library.get("functions", [library])}


def compile_graph(records, functions, modules):
    length, count, output = records.word(), records.count(1), records.word()
    name = records.name(length)
    inputs, returns, nodes, bitcodes = {}, [], [], set()
    for i in range(count):
        function, nargs = records.word(), records.count()
        if function >= len(functions):
            raise air2spv.Unsupported(f"stitch graph {name} has missing function index {function}")
        symbol, bitcode = functions[function]
        if bitcode not in modules:
            modules[bitcode] = llparse.parse(air2spv.disasm(bitcode))
        module = modules[bitcode]
        target = module.funcs.get(symbol)
        if target is None or target.section or symbol not in air2spv.visible_symbols(module):
            raise air2spv.Unsupported(f"stitch graph {name} requires a visible definition for {symbol}")
        if nargs != len(target.params):
            raise air2spv.Unsupported(f"stitch graph {name} arguments do not match {symbol}")
        arguments = [records.word() for _ in range(nargs)]
        for ref, (ty, _) in zip(arguments, target.params):
            if INPUT <= ref < INPUT + MAX_ITEMS:
                if inputs.setdefault(ref, ty) != ty:
                    raise air2spv.Unsupported(f"stitch graph {name} has conflicting types for input {ref - INPUT}")
            elif ref >= i or returns[ref] == llparse.VOID or returns[ref] != ty:
                raise air2spv.Unsupported(f"stitch graph {name} has invalid argument for {symbol}")
        returns.append(target.ret)
        nodes.append((symbol, arguments))
        bitcodes.add(bitcode)

    if output != VOID and output >= count:
        raise air2spv.Unsupported(f"stitch graph {name} has invalid output")
    output = None if output == VOID or returns[output] == llparse.VOID else output
    selected = [bitcode for bitcode in modules if bitcode in bitcodes]
    # Check conflicts and call dependencies within the selected modules now.
    linked = modules[selected[0]]
    if len(selected) > 1:
        linked_air = air2spv.link_stitch_air(selected[0], selected[1:])
        linked = llparse.parse(air2spv.disasm(linked_air))
    air2spv.validate_stitched_constants(linked, {})
    air2spv.validate_stitched_calls(linked, [symbol for symbol, _ in nodes])
    return name, nodes, output, selected


def compile_library(records, out):
    libraries = [metallib_functions(records.blob()) for _ in range(records.count(1))]
    functions, function_names = [], set()
    for _ in range(records.count(1)):
        library, name = records.word(), records.name()
        if library >= len(libraries) or name not in libraries[library]:
            raise air2spv.Unsupported(f"missing stitch function {name}")
        if name in function_names:
            raise air2spv.Unsupported(f"duplicate stitch function {name}")
        function_names.add(name)
        functions.append((name, libraries[library][name]))
    names, modules, graphs = set(), {}, []
    for _ in range(records.count(1)):
        name, nodes, output, selected = compile_graph(records, functions, modules)
        if name in names:
            raise air2spv.Unsupported(f"duplicate stitch graph {name}")
        names.add(name)
        graphs.append((name, nodes, output, selected))
    records.finish()

    # Each graph refers to the same module table by index.
    module_ids = {bitcode: i for i, bitcode in enumerate(modules)}
    remaining = MAX_BYTES - 4 - sum(4 + len(bitcode) for bitcode in modules)
    if remaining < 0:
        raise air2spv.Unsupported("stitched library exceeds 64 MiB")
    with (out / "modules.bin").open("wb") as table:
        table.write(struct.pack("<I", len(modules)))
        for bitcode in modules:
            table.write(struct.pack("<I", len(bitcode)))
            table.write(bitcode)
    lines = []
    for i, (name, nodes, output, selected) in enumerate(graphs):
        filename = f"graph{i}.json"
        graph = json.dumps({
            "name": name, "nodes": nodes, "output": output,
            "modules": [module_ids[bitcode] for bitcode in selected],
        }).encode("ascii")
        remaining -= len(graph)
        if remaining < 0:
            raise air2spv.Unsupported("stitched library exceeds 64 MiB")
        (out / filename).write_bytes(graph)
        lines.append(f"function {name} visible {filename}\n")
    (out / "library.txt").write_text("".join(lines))


def compile_stage(records, out):
    stage = records.name()
    stage_library = metallib_functions(records.blob())
    bitcode = stage_library.get(stage)
    if bitcode is None:
        raise air2spv.Unsupported(f"missing stitch stage {stage}")
    module = llparse.parse(air2spv.disasm(bitcode))
    tables = [[records.blob() for _ in range(records.count(1))]
              for _ in range(records.count(1))]
    graphs, libraries = {}, {}
    for _ in range(records.count(1)):
        table = records.word()
        if table >= len(tables):
            raise air2spv.Unsupported("invalid stitch module table index")
        graph = json.loads(records.blob())
        ref = graph["name"] + air2spv.VISIBLE_REF_SUFFIX
        if ref not in module.decls:
            raise air2spv.Unsupported(f"stitch graph {graph['name']} requires a visible function declaration in {stage}")
        if ref in graphs:
            raise air2spv.Unsupported(f"duplicate stitch graph {graph['name']}")
        nparams = len(module.decls[ref][1])

        def index(value):
            if value < INPUT:
                return nparams + value
            arg = value - INPUT
            if arg >= nparams:
                raise air2spv.Unsupported(f"stitch graph {graph['name']} has unavailable input {arg}")
            return arg

        nodes = tuple((symbol, tuple(index(arg) for arg in args)) for symbol, args in graph["nodes"])
        output = graph["output"]
        graphs[ref] = air2spv.StitchGraph(nodes, None if output is None else index(output))
        for index in graph["modules"]:
            if not isinstance(index, int) or not 0 <= index < len(tables[table]):
                raise air2spv.Unsupported("invalid stitch module index")
            libraries.setdefault(tables[table][index], None)
    linked = []
    if records.offset < len(records.data):
        visible_libraries = read_visible_libraries(records, stage_library)
        linked = read_visible_functions(records, visible_libraries, libraries)
    records.finish()
    lines = air2spv.translate_one((stage, bitcode, out), stitch_graphs=graphs, linked_visible=linked,
                                  stitch_libraries=tuple(bc for bc in libraries if bc != bitcode), strict=True)
    (out / "library.txt").write_text("\n".join(lines) + "\n")


def read_visible_libraries(records, stage_library=None):
    count = records.word()
    if not 1 <= count <= MAX_ITEMS + 1:
        raise air2spv.Unsupported("invalid visible library count")
    libraries = [] if stage_library is None else [stage_library]
    libraries.extend(metallib_functions(records.blob()) for _ in range(count - len(libraries)))
    return libraries


def read_visible_functions(records, libraries, modules):
    symbols = {}
    for _ in range(records.count(1)):
        library, name = records.word(), records.name()
        if library >= len(libraries) or name not in libraries[library] or name in symbols:
            raise air2spv.Unsupported(f"invalid or duplicate linked visible function {name}")
        symbols[name] = None
        modules.setdefault(libraries[library][name], None)
    linked = []
    for symbol in symbols:
        size = records.word()
        linked.append((records.name(size) if size else symbol, symbol))
    return linked


def compile_visible_stage(records, out):
    stage = records.name()
    libraries = read_visible_libraries(records)
    bitcode = libraries[0].get(stage)
    if bitcode is None:
        raise air2spv.Unsupported(f"missing visible table stage {stage}")
    modules = {bitcode: None}
    linked = read_visible_functions(records, libraries, modules)
    records.finish()
    lines = air2spv.translate_one((stage, bitcode, out), linked_visible=linked,
                                  stitch_libraries=tuple(bc for bc in modules if bc != bitcode), strict=True)
    (out / "library.txt").write_text("\n".join(lines) + "\n")


def compile(mode, source, out):
    with Path(source).open("rb") as stream:
        size = stream.seek(0, 2)
        if size > MAX_BYTES:
            raise air2spv.Unsupported("stitch input exceeds 64 MiB")
        stream.seek(0)
        data = stream.read(size + 1)
        if len(data) != size:
            raise air2spv.Unsupported("stitch input size changed")
        records = Records(data)
    out = Path(out)
    out.mkdir()
    if mode == "--stitch-lib":
        compile_library(records, out)
    elif mode == "--visible-stage":
        compile_visible_stage(records, out)
    else:
        compile_stage(records, out)
