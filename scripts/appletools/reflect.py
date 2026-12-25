"""The reflection section `metal -o` adds to a library (4.INIX-547): one `AIRR` FlatBuffer per function, appended after the bitcode section, listed in the function table by an `RFLT` tag.

What the oracle shows (Xcode 26.0 and 27.0, `metal -o` of every source of the 532 corpus, docs/research/artifacts/inix-547):

  * the library tail is `NAME <u16 length> <library file name> NUL`, `ENDT`, a u32 function count and, per function, a blob `u32 length (itself, `RBUF`, size, zeros, the buffer and `ENDT`), `RBUF`, u32 size, zero
    padding to make the buffer start at a multiple of 8 of the *file*, the FlatBuffer, `ENDT`; RFLT of a function is the offset of its blob from the count word;
  * the FlatBuffer is what the C++ FlatBufferBuilder writes (back to front, vtables shared, strings shared, alignment 4, file identifier AIRR). `FB` below is that builder; every table is added the way flatc
    generates it (children first in field order, then the fields by decreasing size and decreasing field id). The root table holds a 12 byte struct (0, 4, 0), the vector of entries and, in a slot that depends on the
    function type, a vector with the index of the function's name entry; an entry is a table of a 4 byte tag and a body table;
  * the entries follow the AIR metadata of the function: one entry for the function (name, the indexes of its arguments), one per argument (buffer, thread attribute, texture, sampler, stage-in members,
    argument buffer and its members, mesh) and one per function constant. The tag bytes and the body fields of each kind are the `KINDS` table below, read from the oracle.

Anything the table does not cover (an argument kind, a metadata key) raises Unsupported: nothing is guessed.
"""
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import metal


class Unsupported(Exception):
    pass


class FB:
    """flatbuffers::FlatBufferBuilder of the C++ library, enough of it: downward growth, minalign, PreAlign, strings, vectors of scalars and offsets, tables with vtable sharing, Finish with an identifier."""

    def __init__(self):
        self.rev = bytearray(); self.minalign = 1; self.fields = []; self.vtables = []; self.max_voff = 0; self.strings = {}

    size = property(lambda s: len(s.rev))

    def _fill(self, n): self.rev += bytes(n)

    def _pad(self, length, align): return (-(self.size + length)) % align

    def align(self, n): self.minalign = max(self.minalign, n); self._fill(self._pad(0, n))

    def pre_align(self, length, align): self.minalign = max(self.minalign, align); self._fill(self._pad(length, align))

    def push(self, b):
        """b: bytes in memory order; they land at the current front."""
        self.rev += bytes(reversed(b))

    def push_scalar(self, v, w):
        self.align(w); self.push(v.to_bytes(w, "little")); return self.size

    def create_string(self, s, shared=True):
        if shared and s in self.strings: return self.strings[s]
        b = s.encode(); self.pre_align(len(b) + 1, 4); self._fill(1); self.push(b); self.push_scalar(len(b), 4)
        if shared: self.strings[s] = self.size
        return self.size

    def create_vector_u32(self, vals):
        self.pre_align(4 * len(vals), 4)
        for v in reversed(vals): self.push_scalar(v, 4)
        self.push_scalar(len(vals), 4); return self.size

    def create_vector_offsets(self, offs):
        self.pre_align(4 * len(offs), 4)
        for o in reversed(offs): self.align(4); self.push((self.size - o + 4).to_bytes(4, "little"))
        self.push_scalar(len(offs), 4); return self.size

    # tables: fields are (slot, kind, value) with kind u8, u16, u32, off (an offset made before), struct (bytes, 4 aligned)
    def table(self, fields, order=None):
        """order: the slots in the order the generated code adds them within a size class (default: decreasing slot)."""
        start = self.size; self.fields = []
        size_class = {"u8": 1, "u16": 2, "u32": 4, "off": 4, "struct": 4}
        rank = (lambda slot: order.index(slot)) if order else (lambda slot: -slot)
        for slot, kind, v in sorted(fields, key=lambda f: (-size_class[f[1]], rank(f[0]))):
            if kind in ("u8", "u16", "u32"): w = size_class[kind]; self.push_scalar(v, w)
            elif kind == "off": self.align(4); self.push((self.size - v + 4).to_bytes(4, "little"))
            else: self.align(4); self.push(v)
            self.fields.append((self.size, (slot + 2) * 2)); self.max_voff = max(self.max_voff, (slot + 2) * 2)
        loc = self.push_scalar(0, 4)
        vsize = max(self.max_voff + 2, 4); self._fill(vsize)  # the vtable, zero filled, at the front
        vt = bytearray(vsize); struct.pack_into("<HH", vt, 0, vsize, loc - start)
        for off, id_ in self.fields: struct.pack_into("<H", vt, id_, loc - off)
        self.rev[len(self.rev) - vsize:] = bytes(reversed(bytes(vt)))
        use = self.size
        for vo in self.vtables:
            if self._vt(vo) == bytes(vt): use = vo; del self.rev[len(self.rev) - (self.size - loc):]; break
        else: self.vtables.append(use)
        self.rev[loc - 4:loc] = bytes(reversed(struct.pack("<i", use - loc)))
        self.fields = []; self.max_voff = 0
        return loc

    def _vt(self, size_at):
        """The vtable written when the buffer was `size_at` long, in memory order."""
        data = bytes(reversed(self.rev)); pos = len(data) - size_at
        return data[pos:pos + struct.unpack_from("<H", data, pos)[0]]

    def finish(self, root, ident=b"AIRR"):
        self.pre_align(4 + len(ident), self.minalign); self.push(ident); self.align(4); self.push((self.size - root + 4).to_bytes(4, "little"))
        return bytes(reversed(self.rev))


# ---- AIR metadata -> entries ----
def _split(body):
    """Top level operands of the inside of `!{...}`."""
    out, depth, cur, q = [], 0, "", False
    for ch in body:
        if ch == '"' : q = not q
        if not q and ch in "([{": depth += 1
        if not q and ch in ")]}": depth -= 1
        if ch == "," and depth == 0 and not q: out.append(cur.strip()); cur = ""
        else: cur += ch
    if cur.strip(): out.append(cur.strip())
    return out


def _operand(t):
    import re
    m = re.fullmatch(r"i(?:1|8|16|32|64) (-?\d+|true|false)", t)
    if m: return ("i", {"true": 1, "false": 0}.get(m.group(1)) if m.group(1) in ("true", "false") else int(m.group(1)))
    m = re.fullmatch(r'!"(.*)"', t)
    if m: return ("s", m.group(1))
    m = re.fullmatch(r"!(\d+)", t)
    if m: return ("n", int(m.group(1)))
    m = re.fullmatch(r"(?:ptr|.*\*)(?: addrspace\(\d+\))? @(\S+)", t)  # opaque pointers (llvm-dis) and the typed pointers of the text msl.py writes
    if m: return ("sym", m.group(1))
    raise Unsupported(f"metadata operand {t!r}")


def parse_md(text):
    """(rows, named): rows[n] = list of operands of `!n = !{...}`; named[name] = [ids]."""
    import re
    rows, named = {}, {}
    for line in text.split("\n"):
        m = re.match(r"!(\d+) = (?:distinct )?!\{(.*)\}\s*$", line)
        if m:
            try: rows[int(m.group(1))] = [_operand(t) for t in _split(m.group(2))]
            except Unsupported: rows[int(m.group(1))] = None  # a row the reflection never reads (flags, TBAA)
            continue
        m = re.match(r"!([\w.]+) = !\{(.*)\}\s*$", line)
        if m: named[m.group(1)] = [int(x[1:]) for x in _split(m.group(2)) if x.startswith("!")]
    return rows, named


FUNCTION_KINDS = {"air.kernel": (2, 4), "air.vertex": (3, 5), "air.fragment": (1, 2), "air.mesh": (6, 7)}  # named node -> (tag byte 0, slot of the function's vector in the root)
ACCESS = {"air.read": 1, "air.write": 2, "air.read_write": 3, "air.sample": 4}
KEY_ARITY = {"air.location_index": 2, "air.buffer_size": 1, "air.address_space": 1, "air.arg_type_size": 1, "air.arg_type_align_size": 1, "air.arg_type_name": 1,
             "air.arg_name": 1, "air.struct_type_info": 1, "air.read": 0, "air.write": 0, "air.read_write": 0, "air.sample": 0, "air.center": 0, "air.perspective": 0,
             "air.no_perspective": 0, "air.arg_unused": 0, "air.flat": 0, "air.centroid": 0, "air.clip_distance_array_size": 1, "air.depth_qualifier": 1, "air.raster_order_group": 1}

# Each kind of metadata node: (tag bytes, fields). A field is (slot, what, FlatBuffers type); `what` names a value taken from the node: type, name, loc0, loc1 (air.location_index),
# access, asp (address space, left out when 1), bsz (buffer_size), atsz, atal, unused (a 1 when air.arg_unused), gen (the generated name of an interpolant), n (the
# clip distance array size), qual (depth qualifier), one (a constant 1), rt (the render target index), zero (a constant 0), cen / persp (the interpolation as small integers).
# A value that is absent leaves the field out. Kinds not listed here raise Unsupported.
ARG = {  # arguments (the third operand list of the function node): tag byte 2 is 4
    "air.buffer": ([0, 0, 4, 0], [(1, "bsz", "u32"), (2, "loc0", "u32"), (3, "loc1", "u32"), (4, "access", "u8"), (5, "asp", "u8"), (8, "atsz", "u32"), (9, "atal", "u32"), (10, "type", "str"), (11, "name", "str")]),
    "air.texture": ([2, 0, 4, 0], [(1, "loc0", "u32"), (2, "loc1", "u32"), (3, "access", "u8"), (4, "rog", "u32"), (5, "type", "str"), (6, "name", "str"), (7, "unused", "u8")]),
    "air.stage_in": ([9, 0x10, 4, 0], [(1, "loc0", "u32"), (2, "loc1", "u32"), (3, "type", "str"), (4, "name", "str")]),
    "air.sampler": ([1, 0, 4, 0], [(1, "loc0", "u32"), (2, "loc1", "u32"), (3, "type", "str"), (4, "name", "str")]),
    "air.indirect_constant": ([5, 0, 4, 0], [(1, "loc0", "u32"), (2, "loc1", "u32"), (3, "type", "str"), (4, "name", "str")]),
    "air.vertex_input": ([4, 0x20, 4, 0], [(1, "loc0", "u32"), (2, "loc1", "u32"), (3, "type", "str"), (4, "name", "str"), (5, "unused", "u8")]),
    "air.instance_id": ([2, 0x20, 4, 0], [(1, "type", "str"), (2, "name", "str")]),
    "air.vertex_id": ([3, 0x20, 4, 0], [(1, "type", "str"), (2, "name", "str")]),
    "air.base_vertex": ([1, 0x20, 4, 0], [(1, "type", "str"), (2, "name", "str")]),
    "air.base_instance": ([0, 0x20, 4, 0], [(1, "type", "str"), (2, "name", "str")]),
    "air.thread_position_in_grid": ([0, 0x10, 4, 0], [(1, "type", "str"), (2, "name", "str")]),
    "air.threadgroup_position_in_grid": ([2, 0x10, 4, 0], [(1, "type", "str"), (2, "name", "str")]),
    "air.threads_per_threadgroup": ([5, 0x10, 4, 0], [(1, "type", "str"), (2, "name", "str")]),
    "air.thread_index_in_threadgroup": ([7, 0x10, 4, 0], [(1, "type", "str"), (2, "name", "str")]),
    "air.threads_per_grid": ([1, 0x10, 4, 0], [(1, "type", "str"), (2, "name", "str")]),
    "air.threadgroups_per_grid": ([3, 0x10, 4, 0], [(1, "type", "str"), (2, "name", "str")]),
    "air.thread_position_in_threadgroup": ([4, 0x10, 4, 0], [(1, "type", "str"), (2, "name", "str")]),
    "air.simdgroup_index_in_threadgroup": ([14, 0x10, 4, 0], [(1, "type", "str"), (2, "name", "str")]),
    "air.thread_index_in_simdgroup": ([12, 0x10, 4, 0], [(1, "type", "str"), (2, "name", "str")]),
    "air.threads_per_simdgroup": ([13, 0x10, 4, 0], [(1, "type", "str"), (2, "name", "str")]),
    "air.simdgroups_per_threadgroup": ([15, 0x10, 4, 0], [(1, "type", "str"), (2, "name", "str")]),
    "air.quadgroup_index_in_threadgroup": ([18, 0x10, 4, 0], [(1, "type", "str"), (2, "name", "str")]),
    "air.thread_index_in_quadgroup": ([17, 0x10, 4, 0], [(1, "type", "str"), (2, "name", "str")]),
    "air.front_facing": ([1, 0x30, 4, 0], [(1, "type", "str"), (2, "name", "str")]),
    "air.position": ([2, 0x30, 4, 0], [(3, "type", "str"), (4, "name", "str"), (5, "unused", "u8")]),
    "air.point_coord": ([3, 0x30, 4, 0], [(1, "type", "str"), (2, "name", "str")]),
    "air.render_target": ([4, 0x30, 4, 0], [(1, "rt", "u32"), (3, "type", "str"), (4, "name", "str")]),
    "air.render_target_array_index": ([5, 0x30, 4, 0], [(1, "type", "str"), (2, "name", "str")]),
    "air.sample_id": ([6, 0x30, 4, 0], [(1, "type", "str"), (2, "name", "str")]),
    "air.sample_mask_in": ([7, 0x30, 4, 0], [(2, "type", "str"), (3, "name", "str")]),
    "air.viewport_array_index": ([8, 0x30, 4, 0], [(1, "type", "str"), (2, "name", "str")]),
    "air.barycentric_coord": ([13, 0x30, 4, 0], [(1, "cen", "u8"), (2, "persp", "u8"), (3, "type", "str"), (4, "name", "str")]),
    "air.primitive_id": ([14, 0x30, 4, 0], [(1, "type", "str"), (2, "name", "str")]),
    "air.fragment_input": ([0, 0x30, 4, 0], [(1, "gen", "str"), (3, "cen", "u8"), (4, "persp", "u8"), (5, "type", "str"), (6, "name", "str"), (7, "unused", "u8")]),
}
OUT = {  # results (the second operand list): tag byte 2 is 2
    "air.position": ([2, 0, 2, 0], [(3, "type", "str"), (4, "name", "str")]),
    "air.vertex_output": ([4, 0, 2, 0], [(1, "gen", "str"), (4, "type", "str"), (5, "name", "str")]),
    "air.point_size": ([1, 0, 2, 0], [(2, "type", "str"), (3, "name", "str")]),
    "air.clip_distance": ([0, 0, 2, 0], [(1, "n", "u32"), (3, "type", "str"), (4, "name", "str")]),
    "air.render_target_array_index": ([3, 0, 2, 0], [(2, "type", "str"), (3, "name", "str")]),
    "air.viewport_array_index": ([5, 0, 2, 0], [(2, "type", "str"), (3, "name", "str")]),
    "air.render_target": ([0, 0x10, 2, 0], [(1, "rt", "u32"), (2, "zero", "u32"), (5, "type", "str"), (6, "name", "str")]),
    "air.depth": ([1, 0x10, 2, 0], [(1, "qual", "u8"), (2, "type", "str"), (3, "name", "str")]),
    "air.sample_mask": ([3, 0x10, 2, 0], [(1, "type", "str"), (2, "name", "str")]),
}
ASC_ARG = {'air.vertex_id', 'air.base_vertex', 'air.sample_id', 'air.threadgroup_position_in_grid', 'air.render_target_array_index', 'air.threads_per_threadgroup', 'air.primitive_id', 'air.thread_position_in_grid', 'air.point_coord', 'air.viewport_array_index', 'air.front_facing', 'air.base_instance', 'air.thread_index_in_threadgroup', 'air.instance_id'}
ASC_ARG = ASC_ARG | {'air.simdgroups_per_threadgroup', 'air.simdgroup_index_in_threadgroup', 'air.thread_position_in_threadgroup', 'air.threads_per_grid', 'air.quadgroup_index_in_threadgroup', 'air.thread_index_in_quadgroup', 'air.threads_per_simdgroup', 'air.thread_index_in_simdgroup', 'air.threadgroups_per_grid'}
ASC_OUT = {'air.point_size', 'air.render_target_array_index', 'air.sample_mask', 'air.viewport_array_index'}  # kinds whose fields the writer adds in increasing slot order (the others in decreasing order)
TOPOLOGY = {"air.triangle": 3, "air.line": 2, "air.point": 0}
INTERP = {"air.center": 1, "air.centroid": 2, "air.sample": 3}
PERSP = {"air.perspective": 1, "air.flat": 2, "air.no_perspective": 3}
QUAL = {"air.any": 1}  # air.greater and air.less: not observed yet


class Entry:
    def __init__(self, tag, fields, order=None): self.tag, self.fields, self.order = bytes(tag), fields, order  # fields: (slot, "str"|"vec"|"u8"|"u32"|"members", value)


def _values(ops, kind, name):
    """The named values of a node: the index (kinds that start with one) and the key/value pairs after the kind."""
    i = 0
    if ops[0][0] == "i": i = 1
    assert ops[i] == ("s", kind)
    i += 1; v = {}; flags = set()
    # a leading generated name (vertex_output, fragment_input) and the render target operands come before the keys
    if kind in ("air.vertex_output", "air.fragment_input"): v["gen"] = ops[i][1]; i += 1
    if kind == "air.render_target":
        v["rt"] = ops[i][1]; i += 1
        if i < len(ops) and ops[i][0] == "i": v["zero"] = ops[i][1]; i += 1
    if kind == "air.indirect_constant" or kind == "air.buffer": pass
    while i < len(ops):
        k = ops[i]
        if k[0] != "s" or k[1] not in KEY_ARITY: raise Unsupported(f"{name}: metadata operand {k!r} in {kind}")
        n = KEY_ARITY[k[1]]; args = [x[1] for x in ops[i + 1:i + 1 + n]]; i += 1 + n; flags.add(k[1])
        if k[1] == "air.location_index": v["loc0"], v["loc1"] = args
        elif k[1] == "air.buffer_size": v["bsz"] = args[0]
        elif k[1] == "air.address_space": v["asp"] = args[0] if args[0] != 1 else None
        elif k[1] == "air.arg_type_size": v["atsz"] = args[0]
        elif k[1] == "air.arg_type_align_size": v["atal"] = args[0]
        elif k[1] == "air.arg_type_name": v["type"] = args[0]
        elif k[1] == "air.arg_name": v["name"] = args[0]
        elif k[1] == "air.struct_type_info": v["sti"] = args[0]
        elif k[1] == "air.clip_distance_array_size": v["n"] = args[0]
        elif k[1] == "air.arg_unused": v["unused"] = 1
        elif k[1] == "air.raster_order_group": v["rog"] = args[0]
        elif k[1] == "air.depth_qualifier": v["qual"] = QUAL.get(args[0])
    acc = [f for f in flags if f in ACCESS]
    if acc: v["access"] = ACCESS[acc[0]]
    if kind == "air.depth" and v.get("qual") is None: raise Unsupported(f"{name}: depth qualifier")
    ce = [f for f in flags if f in INTERP]; pe = [f for f in flags if f in PERSP]
    if kind in ("air.fragment_input", "air.barycentric_coord"):
        pe = [f for f in flags if f in PERSP]
        if len(pe) != 1 or len(ce) > 1 or (not ce and pe != ["air.flat"]): raise Unsupported(f"{name}: interpolation of {kind}")
        if ce: v["cen"] = INTERP[ce[0]]
        v["persp"] = PERSP[pe[0]]
    elif kind == "air.position" and ("air.center" in flags or "air.no_perspective" in flags):
        if flags & {"air.center", "air.no_perspective"} != {"air.center", "air.no_perspective"}: raise Unsupported(f"{name}: position interpolation")
    elif "air.flat" in flags:
        pass
    return v


def _order(spec): return sorted(sl for sl, _, _ in spec)


def reflect_function(text, name):
    try: return _reflect_function(text, name)
    except (KeyError, IndexError, TypeError, ValueError, AssertionError) as e: raise Unsupported(f"{name}: metadata shape not covered ({type(e).__name__}: {e})")


def _reflect_function(text, name):
    """The AIRR FlatBuffer of function `name` in the module `text` (LLVM IR with AIR metadata)."""
    rows, named = parse_md(text)
    node = None
    for kind, (b0, slot) in FUNCTION_KINDS.items():
        for n in named.get(kind, []):
            if rows[n][0] == ("sym", name): node, fkind = rows[n], kind
    if node is None: raise Unsupported(f"{name}: no air.kernel, air.vertex, air.fragment or air.mesh node")
    fb0, rootslot = FUNCTION_KINDS[fkind]
    outs = [rows[x[1]] for x in rows[node[1][1]]]; ins = [rows[x[1]] for x in rows[node[2][1]]]
    entries = [None]; fconsts = []; holders = {}

    def add(e): entries.append(e); return len(entries) - 1

    def fields(spec, v, strict=True):
        out = []
        for slot, what, ty in spec:
            x = v.get(what)
            if x is None: continue
            out.append((slot, ty, x))
        return out

    def make(table, kind, ops, idx_leading):
        if kind not in table: raise Unsupported(f"{name}: kind {kind}")
        tag, spec = table[kind]; v = _values(ops, kind, name)
        used = {w for _, w, _ in spec} | {"sti", "gen", "n", "rt", "zero", "qual", "cen", "persp"}
        extra = set(v) - used - {"loc0", "loc1"} if False else set()
        return tag, spec, v

    def arg(ops):
        kind = ops[1][1] if ops[0][0] == "i" else ops[0][1]
        if kind in ("air.buffer", "air.indirect_buffer"):
            if kind == "air.buffer":
                tag, spec, v = make(ARG, kind, ops, True)
                if v.get("unused"): raise Unsupported(f"{name}: unused buffer argument")
                if "sti" not in v: return add(Entry(tag, fields(spec, v)))
                # a struct in a buffer: the members (offset, size, type, name) hang off a holder entry that the buffers of the same struct share
                rowsm = rows[v["sti"]]
                if len(rowsm) % 5 or any(rowsm[k][0] != "i" or rowsm[k + 2] != ("i", 0) or rowsm[k + 3][0] != "s" or rowsm[k + 4][0] != "s" for k in range(0, len(rowsm), 5)): raise Unsupported(f"{name}: struct_type_info layout")
                me = add(Entry(tag, None))
                if v["sti"] not in holders:
                    holders[v["sti"]] = add(Entry([1, 0, 8, 0], [(0, "mtabs", [(rowsm[k][1], rowsm[k + 1][1], rowsm[k + 3][1], rowsm[k + 4][1]) for k in range(0, len(rowsm), 5)])]))
                v["holder"] = holders[v["sti"]]
                entries[me].fields = fields(spec + [(6, "holder", "u32")], v)
                return me
            v = _values(ops, kind, name)
            tag, spec = ARG["air.buffer"]; spec = [x for x in spec]
            me = add(Entry([4, 0, 4, 0], None))

            def struct_members(rowsm):
                """A holder entry for the members of an argument buffer's struct; the members that are structs get a holder of their own (depth first)."""
                holder = add(Entry([1, 0, 8, 0], None)); kids = []; i = 0
                while i < len(rowsm):
                    if rowsm[i] == ("s", "air.struct_type_info"):  # a struct member: its node, then offset, size, 0, type, name, air.indirect_argument and a trailing integer
                        sub, off, size, tname, tail = rows[rowsm[i + 1][1]], rowsm[i + 2][1], rowsm[i + 3][1], rowsm[i + 5][1], rowsm[i + 8][1]
                        if rowsm[i + 7] != ("s", "air.indirect_argument") or rowsm[i + 4] != ("i", 0) or rowsm[i + 8][0] != "i": raise Unsupported(f"{name}: struct member layout")
                        kids.append({"kid": None, "off": off, "size": size, "type": tname, "name": rowsm[i + 6][1], "tail": tail, "nested": struct_members(sub)}); i += 9; continue
                    if rowsm[i][0] != "i": raise Unsupported(f"{name}: struct_type_info layout")
                    j = i + 1
                    while rowsm[j][0] != "s" or rowsm[j][1] != "air.indirect_argument": j += 1
                    sub = rows[rowsm[j + 1][1]]
                    if sub[1][1] == "air.indirect_buffer": raise Unsupported(f"{name}: nested argument buffers")
                    if rowsm[i + 1][1] != 8 and rowsm[i + 1][1] != 4 and rowsm[i + 1][1] != 16 and rowsm[i + 1][1] != 32: pass
                    kids.append({"kid": arg(sub), "off": rowsm[i][1], "size": rowsm[i + 1][1], "type": rowsm[j - 2][1], "name": rowsm[j - 1][1], "tail": None, "nested": None}); i = j + 2
                entries[holder].fields = [(0, "members", kids)]
                return holder
            holder = struct_members(rows[v["sti"]])
            v["holder"] = me + 1
            entries[me].fields = fields(spec + [(6, "holder", "u32")], v, False)
            return me
        if kind == "air.mesh":
            info = rows[ops[2][1]]
            if info[0] != ("s", "air.mesh_type_info") or rows[info[2][1]] != [] or info[5][1] not in TOPOLOGY: raise Unsupported(f"{name}: mesh type info")
            v = {}; i = 3
            while i < len(ops):
                k = ops[i]; v[k[1]] = ops[i + 1][1]; i += 2
            me = add(Entry(b"\0\x60\4\0", None)); holder = add(Entry([3, 0, 8, 0], None))
            elems = [out(rows[x[1]]) for x in rows[info[1][1]]]
            entries[me].fields = [(1, "u32", holder), (2, "str", v["air.arg_type_name"]), (3, "str", v["air.arg_name"])]
            entries[holder].fields = [(0, "vec", elems), (2, "u32", info[3][1]), (3, "u32", info[4][1])] + ([(4, "u8", TOPOLOGY[info[5][1]])] if TOPOLOGY[info[5][1]] else [])
            return me
        tag, spec, v = make(ARG, kind, ops, True)
        if kind in ("air.texture",) and v.get("unused"): pass
        elif v.get("unused") and not any(w == "unused" for _, w, _ in spec): raise Unsupported(f"{name}: unused {kind}")
        return add(Entry(tag, fields(spec, v), _order(spec) if kind in ASC_ARG else None))

    def out(ops):
        kind = ops[0][1]
        tag, spec, v = make(OUT, kind, ops, False)
        return add(Entry(tag, fields(spec, v), _order(spec) if kind in ASC_OUT else None))

    top_out = [out(o) for o in outs]
    top_in = [arg(o) for o in ins]
    for c in named.get("air.function_constants", []):
        r = rows[c]
        if r[0][0] != "sym" or r[1][0] != "s" or r[1][1] not in FC_TYPES: raise Unsupported(f"{name}: function constant {r!r}")
        fconsts.append(add(Entry(b"\0\0\x08\0", [(s_, k, x) for s_, k, x in [(0, "str", r[1][1]), (1, "str", r[2][1]), (2, "u32", r[3][1] or None), (3, "u8", 1 if (r[4][1] if len(r) > 4 else 1) else None)] if x is not None])))
    head = [(0, "str", name), (1, "vec", top_out or None), (2, "vec", top_in or None)]
    for ex in node[3:]:  # the optional operands of the function node
        if ex == ("s", "early_fragment_tests"): head.append((3, "u8", 1))
        elif ex[0] == "n" and rows[ex[1]] and rows[ex[1]][0] == ("s", "air.max_work_group_size") and len(rows[ex[1]]) == 2:
            if fconsts: raise Unsupported(f"{name}: a work group size together with function constants (entry order not observed)")
            head.append((6, "u32", add(Entry([3, 0x10, 0, 0], [(0, "u32", rows[ex[1]][1][1])]))))
        else: raise Unsupported(f"{name}: function node operand {ex!r}")
    entries[0] = Entry([fb0, 0, 0, 0], [(s_, k, x) for s_, k, x in head if x is not None])
    return _serialise(entries, rootslot, fconsts)


FC_TYPES = set(metal.MTL_TYPE)  # the types whose MTLDataType code the oracle shows


def _serialise(entries, rootslot, fconsts):
    """Entries are written in index order, each as its body table and then its wrapper (tag and body). The member tables of a holder entry (the members of an argument buffer's struct) are
    written just before the holder's own body; the rows of a plain buffer's struct are written after the buffer's wrapper, before the holder entry that follows it."""
    b = FB(); tabs = []; bodies = {}; tables = {}; done = set()

    def member_body(m):
        if m["nested"] is not None:
            return b.table([(0, "u32", m["nested"]), (2, "u32", m["size"]), (4, "off", b.create_string(m["type"])), (5, "off", b.create_string(m["name"])), (8, "u32", m["tail"])])
        return b.table([*([(1, "u32", m["off"])] if m["off"] else []), (2, "u32", m["size"]), (4, "off", b.create_string(m["type"])), (5, "off", b.create_string(m["name"])), (7, "u32", m["kid"])])

    def body(i):
        e = entries[i]; made = []
        for slot, kind, v in sorted(e.fields, key=lambda f: f[0]):
            if kind == "str": made.append((slot, "off", b.create_string(v)))
            elif kind == "vec": made.append((slot, "off", b.create_vector_u32(v)))
            elif kind == "members": made.append((slot, "off", b.create_vector_offsets([tables[id(m)] for m in v])))
            elif kind == "mtabs": made.append((slot, "off", b.create_vector_offsets(tables[i])))
            else: made.append((slot, kind, v))
        return b.table(made, e.order)

    for i, e in enumerate(entries):
        if e.tag == b"\1\0\10\0" and e.fields and e.fields[0][1] == "members":  # a holder of argument buffer members: the member tables come first
            for m in e.fields[0][2]: tables[id(m)] = member_body(m)
        bd = body(i)
        tabs.append(b.table([(0, "struct", e.tag), (1, "off", bd)]))
        holder = next((v for s_, k, v in e.fields if s_ == 6 and k == "u32"), None) if e.tag == b"\0\0\4\0" else None
        if holder is None or holder in done: continue
        done.add(holder); tables[holder] = []
        for off, size, tname, mname in next(v for s_, k, v in entries[holder].fields if s_ == 0):
            tables[holder].append(b.table([*([(1, "u32", off)] if off else []), (2, "u32", size), (4, "off", b.create_string(tname)), (5, "off", b.create_string(mname))]))
    ev = b.create_vector_offsets(tabs); fv = b.create_vector_u32([0])
    fields = [(0, "struct", struct.pack("<3I", 0, 4, 0)), (1, "off", ev), (rootslot, "off", fv)]
    if fconsts: fields.append((9, "off", b.create_vector_u32(fconsts)))
    return b.finish(b.table(fields))


def driver_drops_heapallocsite(text, entries):
    """Whether the bitcode of a driver library has no `heapallocsite` metadata kind. Measured, not understood: the 88 libraries of Xcode 26 (corpus and probes) split exactly by whether a vertex or a
    mesh function calls one of the conversions or mesh setters below (the kind is missing from every function of such a library, present in every other). entries: [(name, type)]."""
    import re
    for name, ftype in entries:
        if ftype not in (0, 7): continue
        m = re.search(r"define [^\n]*@" + re.escape(name) + r"\(.*?\n}\n", text, re.S)
        if m and re.search(r"@air\.(convert\.f\.f32\.u\.i32|convert\.f\.v4f32\.f\.v4f16|set_index_mesh|set_position_mesh)\(", m.group(0)): return True
    return False


def stage_in(text, name):
    """The stage-in attributes of function `name` as public_md wants them: [(member name, attribute index, read by the function, type name)], or None. A vertex function lists its
    air.vertex_input arguments, a kernel its air.stage_in ones."""
    rows, named = parse_md(text)
    for kind in ("air.vertex", "air.kernel"):
        for n in named.get(kind, []):
            if rows[n][0] != ("sym", name): continue
            out = []
            for x in rows[rows[n][2][1]]:
                ops = rows[x[1]]
                if ops[1] in (("s", "air.vertex_input"), ("s", "air.stage_in")):
                    v = _values(ops, ops[1][1], name); out.append((v["name"], v["loc0"], not v.get("unused"), v["type"]))
            return out or None
    return None


def layer_type(text, name):
    """The type name of the render_target_array_index output of vertex function `name` (the LAYR tag of its table entry), or None."""
    rows, named = parse_md(text)
    for n in named.get("air.vertex", []):
        if rows[n][0] != ("sym", name): continue
        for x in rows[rows[n][1][1]]:
            ops = rows[x[1]]
            if ops[0] == ("s", "air.render_target_array_index"): return _values(ops, "air.render_target_array_index", name)["type"]
    return None
