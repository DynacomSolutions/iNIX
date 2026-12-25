"""LLVM 14 bitcode writer for the modules llir.py reads (4.INIX-534): a Python port of ValueEnumerator and BitcodeWriter for the subset the Metal front end emits, producing the
bitstream block tree that bitcode.py writes. The output is the per-function library module Apple's metallib linker writes (checked against Xcode's libraries), or the unlinked
module of metal-as.

  Enum        value, type, attribute and metadata numbering (ValueEnumerator.cpp)
  write_module(mod, ...) -> [Block]    identification, module, symtab and strtab blocks
"""
import struct, sys, os
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import bitcode as B
import llir
import metal
from llir import Const


class Unsupported(metal.Unsupported):
    pass


def log2ceil(n): return (n - 1).bit_length() if n > 1 else 0


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# attributes: names to bitcode kind codes (LLVM 14 plus Apple's additions) and the sort order of AttributeSet (enum attributes by name, then integer attributes, then strings)
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
ENUM_ATTR = {"argmemonly": 45, "convergent": 43, "immarg": 60, "inaccessiblememonly": 49, "mustprogress": 70, "nocallback": 71, "nocapture": 11, "nofree": 62, "norecurse": 48,
             "nosync": 63, "noundef": 68, "nounwind": 18, "readnone": 20, "readonly": 21, "willreturn": 61, "writeonly": 52, "noalias": 9, "nonnull": 39}
INT_ATTR = {"align": 1, "dereferenceable": 41}
LINKAGE = {"external": 0, "appending": 2, "internal": 3, "linkonce_odr": 19, "private": 9, "weak_odr": 17, "weak": 16, "linkonce": 18, "extern_weak": 7, "common": 8, "available_externally": 12}
VISIBILITY = {"default": 0, "hidden": 1, "protected": 2}
UNNAMED = {None: 0, "unnamed_addr": 1, "local_unnamed_addr": 2}


def parse_attrs(text):
    """The attribute words of a group or a parameter, as sort keys and bitcode record tails: [(sortkey, [fields...])]."""
    out = []
    toks = []
    i = 0
    while i < len(text):
        if text[i] == " ": i += 1; continue
        if text[i] == '"':
            j = text.index('"', i + 1); k = text[i + 1:j]; i = j + 1
            if i < len(text) and text[i] == "=":
                j2 = text.index('"', i + 2); v = text[i + 2:j2]; i = j2 + 1; toks.append(("kv", k, v))
            else: toks.append(("k", k))
            continue
        j = i
        depth = 0
        while j < len(text) and (text[j] != " " or depth):
            if text[j] == "(": depth += 1
            if text[j] == ")": depth -= 1
            j += 1
        toks.append(("w", text[i:j])); i = j
    k = 0
    while k < len(toks):
        t = toks[k]; k += 1
        if t[0] == "kv": out.append(((3, t[1]), [4] + [ord(c) for c in t[1]] + [0] + [ord(c) for c in t[2]] + [0])); continue
        if t[0] == "k": out.append(((3, t[1]), [3] + [ord(c) for c in t[1]] + [0])); continue
        w = t[1]
        if w == "align": v = int(toks[k][1]); k += 1; out.append(((1, "align"), [1, INT_ATTR["align"], v])); continue
        if w.startswith("dereferenceable("): out.append(((1, "dereferenceable"), [1, INT_ATTR["dereferenceable"], int(w[16:-1])])); continue
        if w.startswith("align "): out.append(((1, "align"), [1, 1, int(w[6:])])); continue
        if w in ENUM_ATTR: out.append(((0, w), [0, ENUM_ATTR[w]])); continue
        raise Unsupported(f"attribute {w!r}")
    return [(k, v) for k, v in sorted(out, key=lambda x: x[0])]


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# the enumerator
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
class Enum:
    def __init__(self, mod):
        self.m = mod
        self.types, self.tid = [], {}
        self.vals, self.vid = [], {}          # module-level values (globals first, then constants); vals[i] = [key, count, obj]
        self.groups, self.group_ids = [], {}  # (index, text) -> id (1-based) in order
        self.lists, self.list_ids = [], {}    # tuple of group ids -> id (1-based)
        self.mds, self.mdmap = [], {}         # metadata objects in enumeration order; mdmap[key] = [ID, F]
        self.fn_index = {}                    # function name -> value id (1-based) for the F tag
        self.run()

    # ---- types ----
    def type_(self, t):
        if t in self.tid: return
        if t[0] == "named":
            self.tid[t] = ~0
            body = self.m.named_types.get(t[1])
            if body is not None:
                for s in body[1]: self.type_(s)
        elif t[0] == "ptr": self.type_(t[1])
        elif t[0] == "fn":
            self.type_(t[1])
            for p in t[2]: self.type_(p)
        elif t[0] in ("vec", "array"): self.type_(t[2])
        elif t[0] == "struct":
            for s in t[1]: self.type_(s)
        if self.tid.get(t) not in (None, ~0): return
        self.types.append(t); self.tid[t] = len(self.types)

    def T(self, t): return self.tid[t] - 1

    # ---- values ----
    def vty(self, obj):
        k = obj[0]
        if k == "g": g = obj[2]; return llir.T_ptr(g.fty, 0) if hasattr(g, "fty") else llir.T_ptr(g.vty, g.addrspace)
        if k == "c": return obj[1].ty

    def value(self, key, obj, ty):
        """EnumerateValue for module-level values and constants."""
        if ty == llir.VOID or ty == llir.META: return
        if key in self.vid: self.vals[self.vid[key] - 1][1] += 1; return
        self.type_(ty)
        if key[0] == "c":
            c = obj
            if c.kind in ("vec", "array", "struct") and not self.is_data(c):
                for e in c.val: self.enum_const(e)
        self.vals.append([key, 1, obj]); self.vid[key] = len(self.vals)

    def is_data(self, c):
        """ConstantDataVector / ConstantDataArray: every element an integer or floating-point literal (not undef or poison)."""
        return c.kind in ("vec", "array") and all(e.kind in ("int", "fp") for e in c.val)

    def const_value(self, c):
        if c.kind == "global": return ("g", c.val)
        return ("c", c.key())

    def enum_const(self, c):
        if c.kind == "bitcast":
            g = self.gobj[c.val[1]]; self.value(("g", c.val[1]), g, self.vty(("g", None, g))); self.value(("c", c.key()), c, c.ty); return
        if c.kind == "global":
            g = self.gobj[c.val]; self.value(("g", c.val), g, self.vty(("g", None, g))); return
        self.value(("c", c.key()), c, c.ty)
        # a global in an aggregate is enumerated through the aggregate's operands (value() recurses on elements; globals inside are not supported)

    def operand_type(self, c):
        """EnumerateOperandType for a constant operand of a function body."""
        self.type_(c.ty)
        if c.kind == "bitcast": self.type_(c.val[0])
        if c.kind in ("vec", "array", "struct") and not self.is_data(c):
            for e in c.val: self.operand_type(e)

    # ---- attributes ----
    def attr_list(self, fattr_text, pattrs, ret_attrs=None):
        """An AttributeList: function attributes (text) and per-parameter attribute word lists. Returns its id (1-based), 0 for none."""
        groups = []
        entries = []
        if fattr_text: entries.append((0xFFFFFFFF, fattr_text))
        if ret_attrs: entries.append((0, ret_attrs))
        for i, at in enumerate(pattrs):
            if at: entries.append((i + 1, " ".join(at)))
        if not entries: return 0
        ids = []
        for idx, text in entries:
            key = (idx, text)
            if key not in self.group_ids: self.groups.append(key); self.group_ids[key] = len(self.groups)
            ids.append(self.group_ids[key])
        t = tuple(ids)
        if t not in self.list_ids: self.lists.append(t); self.list_ids[t] = len(self.lists)
        return self.list_ids[t]

    # ---- metadata ----
    def md_key(self, op):
        k = op[0]
        if k == "str": return ("s", op[1])
        if k == "md": return ("n", op[1])
        if k == "val":
            c = op[2]
            return ("v", self.const_value(c) if c.kind == "global" else c.key(), op[1])

    def md_enum(self, F, op):
        """enumerateMetadataImpl: returns the node id when a new node was inserted and must be traversed."""
        key = self.md_key(op)
        if key in self.mdmap:
            ent = self.mdmap[key]
            if ent[1] != F: self.drop_function(key)
            return None
        ent = [0, F]; self.mdmap[key] = ent
        if key[0] == "n": return op[1]
        self.mds.append(key); ent[0] = len(self.mds)
        if key[0] == "v":
            c = op[2]
            if c.kind == "global": g = self.gobj[c.val]; self.value(("g", c.val), g, self.vty(("g", None, g)))
            else: self.enum_const(c)
        return None

    def drop_function(self, key):
        ent = self.mdmap[key]
        if ent[1] == 0: return
        ent[1] = 0
        if key[0] == "n":
            for op in self.m.md[key[1]][1]:
                k2 = self.md_key(op)
                if k2 in self.mdmap: self.drop_function(k2)

    def md_enumerate(self, F, nid):
        """EnumerateMetadata for a node: the post-order walk with delayed distinct nodes."""
        md = self.m.md
        top = ("n", nid)
        work = []
        delayed = []
        new = self.md_enum(F, ("md", nid))
        if new is not None: work.append([new, 0])
        while work:
            n, i = work[-1]
            ops = md[n][1]
            found = None
            while i < len(ops):
                r = self.md_enum(F, ops[i]); i += 1
                if r is not None: found = r; break
            work[-1][1] = i
            if found is not None:
                if md[found][0] and not md[n][0]: delayed.append(found)
                else: work.append([found, 0])
                continue
            work.pop()
            self.mds.append(("n", n)); self.mdmap[("n", n)][0] = len(self.mds)
            if not work or md[work[-1][0]][0]:
                for d in delayed: work.append([d, 0])
                delayed.clear()

    # ---- the run ----
    def run(self):
        m = self.m
        self.gobj = {g.name: g for g in m.globals}
        self.gobj.update({f.name: f for f in m.funcs})
        for g in m.globals:
            self.value(("g", g.name), g, self.vty(("g", None, g))); self.type_(g.vty)
        for f in m.funcs:
            f.fty = llir.T_fn(f.ret, f.params)
            self.value(("g", f.name), f, self.vty(("g", None, f))); self.type_(f.fty)
            f.alid = self.attr_list(m.attr_groups.get(f.attr_id) if f.attr_id is not None else None, f.pattrs)
        self.first_const = len(self.vals)
        for g in m.globals:
            if g.init is not None: self.enum_const(g.init)
        self.type_(llir.META)
        for name, ids in m.named:
            for i in ids: self.md_enumerate(0, i)
        self.fid = {}
        for f in m.funcs: self.fid[f.name] = self.vid[("g", f.name)] + 1
        for f in m.funcs:
            F = self.fid[f.name]
            for t in f.params: self.type_(t)
            for blk in f.blocks:
                for ins in blk: self.inst_types(f, F, ins)
        self.optimize(self.first_const, len(self.vals))
        self.organize()

    def operands(self, ins):
        """The instruction's value operands in LLVM's operand order, normalised to ('local', key, ty) | ('global', name, ty) | ('const', Const)."""
        def norm(o): return o[:3] if o[0] in ("local", "global") else o[:2]
        op = ins.op
        if op == "br": return [norm(ins.ops[0])] if len(ins.ops) == 3 else []
        if op == "phi": return [norm(a) for a, _ in ins.ops]
        if op == "alloca": return [("const", Const("int", llir.T_int(32), 1))]
        if op == "shufflevector": return [norm(ins.ops[0]), norm(ins.ops[1])]
        if op == "call": return [norm(o) for o in ins.ops] + [("global", ins.callee, llir.T_ptr(self.gobj[ins.callee].fty, 0))]
        return [norm(o) for o in ins.ops]

    def inst_types(self, f, F, ins):
        """The type walk of ValueEnumerator for one instruction: operand types in operand order, then the special cases, then the result type and the callee's function type."""
        for o in self.operands(ins):
            if o[0] == "const": self.operand_type(o[1])
            else: self.type_(o[2])
        if ins.op == "br": self.type_(llir.LABEL)    # the basic-block operands
        if ins.op == "shufflevector": self.type_(llir.T_vec(ins.ty[1], llir.T_int(32)))
        if ins.op == "getelementptr": self.type_(ins.srcel)
        if ins.op == "alloca": self.type_(ins.allocty)
        self.type_(ins.ty if ins.ty is not None else llir.VOID)
        if ins.op == "call":
            g = self.gobj[ins.callee]
            ins.alid = self.attr_list(self.m.attr_groups.get(ins.attr) if ins.attr is not None else None, ins.param_attrs)
            self.type_(g.fty)
        for kind, nid in ins.md: self.md_enumerate(F, nid)

    def lkey(self, f, o):
        """The value-map key of a normalised operand."""
        k = o[0]
        if k == "global": return ("g", o[1])
        if k == "const":
            c = o[1]
            return ("g", c.val) if c.kind == "global" else ("c", c.key())
        n = int(o[1][1:])
        return ("a", f.name, n) if n < len(f.params) else ("i", f.name, n)

    def incorporate(self, f):
        self.n_module = len(self.vals); self.saved_vid = dict(self.vid); self.saved_count = [v[1] for v in self.vals]
        for i, t in enumerate(f.params): self.value(("a", f.name, i), ("arg", i, t), t)
        self.first_fconst = len(self.vals)
        for blk in f.blocks:
            for ins in blk:
                for o in self.operands(ins):
                    if o[0] == "const" and o[1].kind != "global": self.enum_const(o[1])
                if ins.op == "shufflevector": self.enum_const(ins.ops[2][1])
        self.optimize(self.first_fconst, len(self.vals))
        self.cst_end = len(self.vals)
        for blk in f.blocks:
            for ins in blk:
                if ins.ty is not None: self.value(("i", f.name, ins.num), ins, ins.ty)

    def purge(self):
        del self.vals[self.n_module:]
        self.vid = self.saved_vid
        for v, c in zip(self.vals, self.saved_count): v[1] = c

    def optimize(self, start, end):
        if end - start < 2: return
        items = self.vals[start:end]
        items = sorted(items, key=lambda v: (self.tid[self.vty_of(v)], -v[1]))   # stable: by type plane, then frequency
        ints = [v for v in items if self.is_int(v)]; rest = [v for v in items if not self.is_int(v)]
        self.vals[start:end] = ints + rest
        for k in range(start, end): self.vid[self.vals[k][0]] = k + 1

    def vty_of(self, v):
        key, cnt, obj = v
        return self.vty(("g", None, obj)) if key[0] == "g" else obj.ty

    def is_int(self, v):
        if v[0][0] != "c": return False
        t = v[2].ty
        return t[0] == "int" or (t[0] == "vec" and t[2][0] == "int")

    def organize(self):
        order = []
        for k in self.mds:
            ent = self.mdmap[k]
            order.append((ent[1], self.mdorder(k), ent[0], k))
        order.sort()
        self.module_mds = [o[3] for o in order if o[0] == 0]
        self.fn_mds = {}
        for o in order:
            if o[0]: self.fn_mds.setdefault(o[0], []).append(o[3])
        self.mdid = {}
        for i, k in enumerate(self.module_mds): self.mdid[k] = i + 1
        self.nstr = sum(1 for k in self.module_mds if k[0] == "s")
        self.fn_mdid = {}
        base = len(self.module_mds)
        for F, lst in self.fn_mds.items():
            ids = {}
            for i, k in enumerate(lst): ids[k] = base + i + 1
            self.fn_mdid[F] = ids

    def mdorder(self, k):
        if k[0] == "s": return 0
        if k[0] == "v": return 1
        return 2 if self.m.md[k[1]][0] else 3


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# splitting (what the linker keeps for one entry function)
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
import copy


def split(mod, entry):
    """A module holding ENTRY, the declarations and globals it reaches, and the metadata of its kernel entry; source_filename becomes the entry name."""
    keep_f, keep_g, work = {entry}, set(), [entry]
    fmap = {f.name: f for f in mod.funcs}; gmap = {g.name: g for g in mod.globals}

    def consts(c):
        if c is None: return
        if c.kind == "bitcast":
            n = c.val[1]
            if n in gmap and n not in keep_g: keep_g.add(n); consts(gmap[n].init)
        elif c.kind == "global":
            if c.val in gmap and c.val not in keep_g: keep_g.add(c.val); consts(gmap[c.val].init)
            if c.val in fmap and c.val not in keep_f: keep_f.add(c.val); work.append(c.val)
        elif c.kind in ("vec", "array", "struct"):
            for e in c.val: consts(e)
    while work:
        f = fmap[work.pop()]
        for blk in f.blocks:
            for ins in blk:
                if ins.op == "call" and ins.callee not in keep_f: keep_f.add(ins.callee); work.append(ins.callee)
                for o in ins.ops:
                    if o and o[0] == "global":
                        if o[1] in gmap: keep_g.add(o[1]); consts(gmap[o[1]].init)
                        if o[1] in fmap and o[1] not in keep_f: keep_f.add(o[1]); work.append(o[1])
                    elif o and o[0] == "const": consts(o[1])
                    elif isinstance(o, tuple) and o and o[0] == "local": pass
    # function constants: a kernel that reads one keeps the whole set and the constructor
    if any(gmap[n].section == "air.fc_initializer" or n.startswith("_ZL") for n in keep_g):
        keep_g |= {g.name for g in mod.globals}
        for g in mod.globals:
            if g.name == "llvm.global_ctors": consts(g.init)
    for name, ids in mod.named:
        if name == "air.sampler_states":
            for i in ids:
                for op in mod.md[i][1]:
                    if op[0] == "val" and op[2].kind == "global" and op[2].val in gmap: keep_g.add(op[2].val); consts(gmap[op[2].val].init)
    m2 = copy.copy(mod)
    m2.source_filename = entry
    m2.funcs = [f for f in mod.funcs if f.name in keep_f]
    m2.globals = [g for g in mod.globals if g.name in keep_g]
    m2.order = [(k, o) for k, o in mod.order if (k == "func" and o.name in keep_f) or (k == "global" and o.name in keep_g)]
    # metadata: the entry's node in air.kernel / air.vertex / air.fragment / air.mesh, everything else of the named lists as is except the source name
    ENTRY = ("air.kernel", "air.vertex", "air.fragment", "air.mesh", "air.object")
    named = []
    for name, ids in mod.named:
        if name == "air.source_file_name": continue
        if name in ENTRY:
            ids = [i for i in ids if mod.md[i][1] and mod.md[i][1][0][0] == "val" and mod.md[i][1][0][2].kind == "global" and mod.md[i][1][0][2].val == entry]
            if not ids: continue
        if name == "air.function_constants" and not any(n.startswith("_Z") and "MTL_FC_INIT" in n for n in keep_g): continue
        named.append((name, ids))
    m2.named = named
    return m2


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# the writer
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
DROP_KINDS = set()  # 4.INIX-547: kinds a driver library (`metal -o`) leaves out, see msl.compile_library_native


def kind_names(): return [k for k in KINDS if k not in DROP_KINDS]


KINDS = ["dbg", "tbaa", "prof", "fpmath", "range", "tbaa.struct", "invariant.load", "alias.scope", "noalias", "nontemporal", "llvm.mem.parallel_loop_access", "nonnull", "dereferenceable",
         "dereferenceable_or_null", "make.implicit", "unpredictable", "invariant.group", "align", "llvm.loop", "type", "section_prefix", "absolute_symbol", "associated", "callees", "irr_loop",
         "llvm.access.group", "callback", "llvm.preserve.access.index", "vcall_visibility", "noundef", "annotation", "heapallocsite", "air.function_groups"]
BUNDLE_TAGS = ["deopt", "funclet", "gc-transition", "cfguardtarget", "preallocated", "gc-live", "clang.arc.attachedcall", "ptrauth"]
CAST_OP = {"trunc": 0, "zext": 1, "sext": 2, "fptoui": 3, "fptosi": 4, "uitofp": 5, "sitofp": 6, "fptrunc": 7, "fpext": 8, "ptrtoint": 9, "inttoptr": 10, "bitcast": 11, "addrspacecast": 12}
BIN_OP = {"add": 0, "fadd": 0, "sub": 1, "fsub": 1, "mul": 2, "fmul": 2, "udiv": 3, "sdiv": 4, "fdiv": 4, "urem": 5, "srem": 6, "frem": 6, "shl": 7, "lshr": 8, "ashr": 9, "and": 10, "or": 11, "xor": 12}
ICMP = {"eq": 32, "ne": 33, "ugt": 34, "uge": 35, "ult": 36, "ule": 37, "sgt": 38, "sge": 39, "slt": 40, "sle": 41}
FCMP = {"false": 0, "oeq": 1, "ogt": 2, "oge": 3, "olt": 4, "ole": 5, "one": 6, "ord": 7, "uno": 8, "ueq": 9, "ugt": 10, "uge": 11, "ult": 12, "ule": 13, "une": 14, "true": 15}
FMF = {"reassoc": 128, "nnan": 2, "ninf": 4, "nsz": 8, "arcp": 16, "contract": 32, "afn": 64}
# FUNC_CODE
F_DECLAREBLOCKS, F_BINOP, F_CAST, F_EXTRACTELT, F_INSERTELT, F_SHUFFLEVEC, F_RET, F_BR, F_PHI, F_ALLOCA, F_LOAD = 1, 2, 3, 6, 7, 8, 10, 11, 16, 19, 20
F_EXTRACTVAL, F_INSERTVAL, F_CMP2, F_VSELECT, F_CALL, F_GEP, F_STORE = 26, 27, 28, 29, 34, 43, 44


def R(abbrev, *vals): return B.Rec(abbrev, list(vals))
def D(*ops): return B.Define(list(ops))


def zz(v): return v << 1 if v >= 0 else ((-v) << 1) | 1


def fbits(c):
    if c.ty == llir.FLOAT: return struct.unpack("<I", struct.pack("<f", c.val))[0]
    if c.ty == llir.HALF: return struct.unpack("<H", struct.pack("<e", c.val))[0]
    raise Unsupported(f"floating-point constant of type {c.ty}")


class Writer:
    def __init__(self, mod, enum, producer, linked=True):
        self.m, self.e, self.producer, self.linked = mod, enum, producer, linked
        e = enum
        self.NB = log2ceil(len(e.types) + 1)           # bits of a type id
        self.strtab = bytearray()
        self.stroff = {}                               # string -> offset (the StringTableBuilder in RAW mode)

    def add_str(self, s):
        if s not in self.stroff:
            self.stroff[s] = len(self.strtab); self.strtab += s.encode()
        return self.stroff[s]

    # ---- top level ----
    def build(self):
        ident = B.Block(13, 5, [D((0, 1), (3, 0), (4, 0)), R(4, 1), D((0, 2), (2, 6)), R(5, 2, 0)])
        mod = self.module()
        top = [ident, mod]
        sym = self.symtab_blob()
        top.append(B.Block(25, 3, [D((0, 1), (5, 0)), B.Rec(4, [1], bytes(sym))]))
        top.append(B.Block(23, 3, [D((0, 1), (5, 0)), B.Rec(4, [1], bytes(self.strtab))]))
        return top

    def module(self):
        e, m, NB = self.e, self.m, self.NB
        items = [R(3, 1, 2), self.blockinfo(), self.type_block(), self.attr_group_block(), self.attr_block()]
        items += self.module_info()
        items.append(self.constants(0, len(e.vals), True))
        items.append(B.Block(22, 3, [R(3, 6, 0) if False else R(3, 6, i, *[ord(c) for c in k]) for i, k in enumerate(kind_names())]))
        md = self.module_metadata()
        if md is not None: items.append(md)
        self.module_md_block = md
        items.append(B.Block(21, 3, [R(3, 1, *[ord(c) for c in t]) for t in BUNDLE_TAGS]))
        items.append(B.Block(26, 2, [R(3, 1, *[ord(c) for c in "singlethread"]), R(3, 1)]))
        self.fn_blocks = []
        for f in m.funcs:
            if not f.decl: self.fn_blocks.append((f, self.function(f))); items.append(self.fn_blocks[-1][1])
        # module-level value symbol table: function offsets are patched after layout
        vst = B.Block(14, 4, [D((0, 3), (2, 8), (2, 8))] + [R(8, 3, e.vid[("g", f.name)] - 1, 0) for f, _ in self.fn_blocks])
        items.append(vst)
        return B.Block(8, 3, items)

    def blockinfo(self):
        T = self.NB
        it = [R(3, 1, 14), D((1, 3), (2, 8), (3, 0), (1, 8)), D((0, 1), (2, 8), (3, 0), (1, 7)), D((0, 1), (2, 8), (3, 0), (4, 0)), D((0, 2), (2, 8), (3, 0), (4, 0)),
              R(3, 1, 11), D((0, 1), (1, T)), D((0, 4), (2, 8)), D((0, 11), (1, 4), (1, T), (2, 8)), D((0, 2)),
              R(3, 1, 12), D((0, 20), (2, 6), (1, T), (2, 4), (1, 1)), D((0, 56), (2, 6), (1, 4)), D((0, 56), (2, 6), (1, 4), (1, 8)), D((0, 2), (2, 6), (2, 6), (1, 4)),
              D((0, 2), (2, 6), (2, 6), (1, 4), (1, 8)), D((0, 3), (2, 6), (1, T), (1, 4)), D((0, 10)), D((0, 10), (2, 6)), D((0, 15)), D((0, 43), (1, 1), (1, T), (3, 0), (2, 6))]
        return B.Block(0, 2, it)

    def type_block(self):
        e, NB = self.e, self.NB
        it = [D((0, 8), (1, NB), (0, 0)), D((0, 25), (0, 0)), D((0, 21), (1, 1), (3, 0), (1, NB)), D((0, 18), (1, 1), (3, 0), (1, NB)), D((0, 19), (3, 0), (4, 0)),
              D((0, 20), (1, 1), (3, 0), (1, NB)), D((0, 11), (2, 8), (1, NB)), R(3, 1, len(e.types))]
        # abbreviation ids: pointer 4, opaque pointer 5, function 6, anonymous struct 7, struct name 8, named struct 9, array 10
        for t in e.types:
            k = t[0]
            if k == "void": it.append(R(3, 2))
            elif k == "float": it.append(R(3, 3))
            elif k == "half": it.append(R(3, 10))
            elif k == "int": it.append(R(3, 7, t[1]))
            elif k == "meta": it.append(R(3, 16))
            elif k == "label": it.append(R(3, 5))
            elif k == "ptr":
                if t[2] == 0: it.append(R(4, 8, e.T(t[1]), 0))
                else: it.append(R(3, 8, e.T(t[1]), t[2]))
            elif k == "fn": it.append(R(6, 21, 1 if t[3] else 0, e.T(t[1]), *[e.T(p) for p in t[2]]))
            elif k == "vec": it.append(R(3, 12, t[1], e.T(t[2])))
            elif k == "array": it.append(R(10, 11, t[1], e.T(t[2])))
            elif k == "struct": it.append(R(7, 18, 1 if t[2] else 0, *[e.T(s) for s in t[1]]))
            elif k == "named":
                name = t[1]; body = self.m.named_types.get(name)
                chars = [ord(c) for c in name]
                c6 = all(c.isalnum() or c in "._" for c in name)
                it.append(R(8 if c6 else 3, 19, *chars))
                if body is None: it.append(R(3, 6, 0))
                else: it.append(R(9, 20, 1 if body[2] else 0, *[e.T(s) for s in body[1]]))
            else: raise Unsupported(f"type {t}")
        return B.Block(17, 4, it)

    def attr_group_block(self):
        e = self.e
        it = []
        for gid, (idx, text) in enumerate(e.groups, 1):
            fields = []
            for _, f in parse_attrs(text): fields += f
            it.append(R(3, 3, gid, idx, *fields))
        return B.Block(10, 3, it)

    def attr_block(self):
        return B.Block(9, 3, [R(3, 2, *lst) for lst in self.e.lists])

    def module_info(self):
        e, m = self.e, self.m
        out = [R(3, 2, *[ord(c) for c in m.triple]), R(3, 3, *[ord(c) for c in m.datalayout])]
        sections = {}
        maxalign, maxgt = 0, 0
        for g in m.globals:
            maxalign = max(maxalign, g.align); maxgt = max(maxgt, e.T(g.vty))
            if g.section and g.section not in sections: out.append(R(3, 5, *[ord(c) for c in g.section])); sections[g.section] = len(sections) + 1
        for f in m.funcs:
            maxalign = max(maxalign, f.align)
            if f.section and f.section not in sections: out.append(R(3, 5, *[ord(c) for c in f.section])); sections[f.section] = len(sections) + 1
        enc = lambda a: (a.bit_length()) if a else 0   # log2(a) + 1 for a power of two
        gabb = 0
        if m.globals:
            enca = enc(maxalign)
            out.append(D((0, 7), (2, 8), (2, 8), (1, log2ceil(maxgt + 1)), (2, 6), (2, 6), (1, 5), (0, 0) if maxalign == 0 else (1, log2ceil(enca + 1)),
                         (0, 0) if not sections else (1, log2ceil(len(sections) + 1))))
            gabb = 4
        name = m.source_filename
        c6 = all(c.isalnum() or c in "._" for c in name); f7 = all(ord(c) < 128 for c in name)
        out.append(D((0, 16), (3, 0), (4, 0) if c6 else (1, 7) if f7 else (1, 8)))
        sfa = 4 if not gabb else 5
        out.append(R(sfa, 16, *[ord(c) for c in name]))
        for g in m.globals:
            vals = [self.add_str(g.name), len(g.name), e.T(g.vty), (g.addrspace << 2) | 2 | (1 if g.is_const else 0),
                    0 if g.init is None else self.const_id(g.init) + 1, LINKAGE[g.linkage], enc(g.align), sections.get(g.section, 0)]
            simple = g.visibility == "default" and g.unnamed is None and not g.ext_init and g.linkage not in ("internal", "private")   # internal and private are dso_local
            if simple: out.append(R(gabb, 7, *vals))
            else:
                vals += [VISIBILITY[g.visibility], 0, UNNAMED[g.unnamed], 1 if g.ext_init else 0, 0, 0, 0, 1 if g.linkage != "external" or True else 0, self.add_str(""), 0]
                out.append(R(3, 7, *vals))
        for f in m.funcs:
            out.append(R(3, 8, self.add_str(f.name), len(f.name), e.T(f.fty), 0, 1 if f.decl else 0, LINKAGE[f.linkage], f.alid, enc(f.align), sections.get(f.section, 0),
                         VISIBILITY[f.visibility], 0, UNNAMED[f.unnamed], 0, 0, 0, 0, 0, 1 if f.linkage != "external" else 0, 0, self.add_str(""), 0))
        out.append(D((0, 13), (1, 32)))
        out.append(R(sfa + 1, 13, 0))
        self.vstoff_rec = out[-1]
        return out

    # ---- values ----
    def const_id(self, c):
        e = self.e
        if c.kind == "global": return e.vid[("g", c.val)] - 1
        return e.vid[("c", c.key())] - 1

    def constants(self, start, end, is_global):
        e = self.e
        T = self.NB
        it = []
        if is_global:
            nvals = len(e.vals)
            it += [D((0, 7), (3, 0), (1, log2ceil(nvals + 1))), D((0, 8), (3, 0), (1, 8)), D((0, 9), (3, 0), (1, 7)), D((0, 9), (3, 0), (4, 0))]
        cur = None
        for i in range(start, end):
            key, cnt, obj = e.vals[i] if is_global else self.fvals[i]
            if key[0] == "g": continue
            c = obj
            if c.ty != cur: it.append(R(4, 1, e.T(c.ty))); cur = c.ty
            it.append(self.const_rec(c, is_global))
        return B.Block(11, 4, it)

    def const_rec(self, c, is_global):
        k = c.kind
        if k == "int":
            w = c.ty[1] if c.ty[0] == "int" else 32
            v = c.val - (1 << w) if c.val >= (1 << (w - 1)) and w > 1 or (w == 1 and c.val == 1) else c.val
            if c.val == 0: return R(3, 2)
            return R(5, 4, zz(v))
        if k == "fp":
            if c.val == 0.0 and str(c.val)[0] != "-": return R(3, 2)
            return R(3, 6, fbits(c))
        if k == "bitcast": return R(6, 11, 11, self.e.T(c.val[0]), self.e.vid[("g", c.val[1])] - 1)
        if k in ("null", "zero"): return R(3, 2)
        if k == "undef": return R(3, 3)
        if k == "poison": return R(3, 26)
        if k in ("vec", "array") and self.e.is_data(c):
            els = [(e_.val & ((1 << c.ty[2][1]) - 1)) if e_.kind == "int" and c.ty[2][0] == "int" else fbits(e_) if e_.kind == "fp" else 0 for e_ in c.val]
            if c.ty[2][0] == "int": els = [e_.val & ((1 << c.ty[2][1]) - 1) for e_ in c.val]
            return R(3, 22, *els)
        if k in ("vec", "array", "struct"): return R(8 if is_global else 3, 7, *[self.const_id(e_) for e_ in c.val])
        raise Unsupported(f"constant {c}")

    # ---- metadata ----
    def mdref(self, op, F=0):
        """The operand number of a metadata operand: ID + 1 (0 is null)."""
        e = self.e; k = e.md_key(op)
        ent = e.mdmap[k]
        return (e.mdid[k] if ent[1] == 0 else e.fn_mdid[ent[1]][k])

    def md_records(self, keys, F, first_id):
        e, m = self.e, self.m
        recs = []
        for k in keys:
            if k[0] == "s": continue
            if k[0] == "v":
                c = k  # ("v", ckey-or-gkey, ty)
                continue
        return recs

    def strings_blob(self, strs):
        w = B.Writer()
        for t in strs: w.vbr(len(t.encode()), 6)
        w.align()
        lens = bytes(w.b)
        return lens + b"".join(t.encode() for t in strs), len(lens)

    def md_block(self, keys, F, ids, width, abbrev_defs):
        e, m = self.e, self.m
        strs = [k[1] for k in keys if k[0] == "s"]
        it = list(abbrev_defs)
        if strs:
            blob, off = self.strings_blob(strs)
            it.append(B.Rec(self.str_abbrev, [35, len(strs), off], blob))
        return it, strs

    def record_for(self, k, F):
        e, m = self.e, self.m
        if k[0] == "v":
            ty = k[2]; ckey = k[1]
            vid = e.vid[ckey if ckey[0] == "g" else ("c", ckey)] - 1
            return R(3, 2, e.T(ty), vid)
        nid = k[1]; distinct, ops = m.md[nid]
        vals = []
        for op in ops:
            if op[0] == "val" and False: pass
            vals.append(self.mdref(op, F) if True else 0)
        # an empty tuple operand list is the node `!{}`; a null operand does not occur
        return R(3, 5 if distinct else 3, *vals)

    def module_metadata(self):
        e, m = self.e, self.m
        if not e.module_mds and not m.named: return None
        keys = e.module_mds
        self.str_abbrev = 8
        defs = [D((0, 7), (1, 1), (2, 6), (2, 8), (2, 6), (2, 6), (1, 1)), D((0, 12), (1, 1), (2, 6), (1, 1), (2, 6), (3, 0), (2, 6)), D((0, 38), (1, 32), (1, 32)), D((0, 39), (3, 0), (2, 6)),
                D((0, 35), (2, 6), (2, 6), (5, 0))]
        it, strs = self.md_block(keys, 0, e.mdid, 4, defs)
        n_nonstr = [k for k in keys if k[0] != "s"]
        it.append(B.Rec(6, [38, 0, 0]))   # INDEX_OFFSET, fixed afterwards
        idx_positions = []
        for k in n_nonstr:
            it.append(self.record_for(k, 0))
        it.append(B.Rec(7, [39]))         # INDEX, fixed afterwards
        it.append(D((0, 4), (3, 0), (1, 8)))
        for name, ids in m.named:
            it.append(B.Rec(9, [4] + [ord(c) for c in name]))
            it.append(R(3, 10, *[e.mdid[("n", i)] - 1 for i in ids]))
        return B.Block(15, 4, it)

    def function_metadata(self, f, F):
        e = self.e
        keys = e.fn_mds.get(F, [])
        if not keys: return None
        self.str_abbrev = 4
        it, strs = self.md_block(keys, F, None, 3, [D((0, 35), (2, 6), (2, 6), (5, 0))])
        for k in keys:
            if k[0] != "s": it.append(self.record_for(k, F))
        return B.Block(15, 3, it)

    # ---- functions ----
    def function(self, f):
        e, m = self.e, self.m
        F = e.fid[f.name]
        e.incorporate(f); self.fvals = e.vals
        items = [R(3, 1, len(f.blocks))]
        cst = self.constants(e.first_fconst, e.cst_end, False)
        if cst.items: items.append(cst)
        fm = self.function_metadata(f, F)
        if fm is not None: items.append(fm)
        # value ids of this function
        vid = e.vid
        inst_id = len(e.vals) - sum(1 for blk in f.blocks for ins in blk if ins.ty is not None)
        self.inst_id = inst_id
        bbnum = {}   # text block number -> index
        nums = {}
        k = len(f.params)
        for bi, blk in enumerate(f.blocks):
            nums[k] = bi; k += 1
            for ins in blk:
                if ins.num is not None: k += 1
        self.bbidx = nums
        attach = []
        idx = 0
        for blk in f.blocks:
            for ins in blk:
                items += self.inst(f, ins)
                if ins.ty is not None: self.inst_id += 1
                if ins.md: attach.append((idx, ins.md))
                idx += 1
        if attach:
            F_ids = e.fn_mdid.get(F, {})
            recs = []
            for i, mds in attach:
                vals = [i]
                for kind, nid in mds:
                    key = ("n", nid); ent = e.mdmap[key]
                    vals += [self.kind_id(kind), (e.mdid[key] if ent[1] == 0 else F_ids[key]) - 1]
                recs.append(R(3, 11, *vals))
            items.append(B.Block(16, 3, recs))
        e.purge()
        return B.Block(12, 4, items)

    def kind_id(self, kind):
        if kind not in kind_names(): raise Unsupported(f"metadata kind !{kind}")
        return kind_names().index(kind)

    def vref(self, f, o, with_type=True):
        """pushValueAndType: (relative id, [type id if forward]) and whether it was a forward reference."""
        e = self.e; key = e.lkey(f, o); vid = e.vid[key]
        rel = self.inst_id - (vid - 1)
        if vid - 1 >= self.inst_id:   # forward reference: unsigned wrap
            ty = o[2] if o[0] != "const" else o[1].ty
            return [rel & 0xFFFFFFFF, e.T(ty)], True
        return [rel], False

    def vrel(self, f, o):
        e = self.e; key = e.lkey(f, o); return (self.inst_id - (e.vid[key] - 1)) & 0xFFFFFFFF

    def inst(self, f, ins):
        e = self.e; op = ins.op; T = self.NB; out = []
        fm = 0
        for w in ins.flags:
            if w == "fast": fm = 254
            elif w in FMF: fm |= FMF[w]
        if op in ("fadd", "fsub", "fmul", "fdiv", "frem", "add", "sub", "mul", "sdiv", "udiv", "and", "or", "xor", "shl", "lshr", "ashr", "urem", "srem"):
            a, fwd = self.vref(f, ins.ops[0]); vals = a + [self.vrel(f, ins.ops[1]), BIN_OP[op]]
            flags = fm if op[0] == "f" else (2 if "nsw" in ins.flags else 0) | (1 if "nuw" in ins.flags else 0)
            if op in ("sdiv", "udiv", "lshr", "ashr") and "exact" in ins.flags: flags |= 1
            if flags: vals.append(flags)
            ab = 8 if flags else 7
            return [R(ab if not fwd else 3, F_BINOP, *vals)]
        if op in CAST_OP:
            a, fwd = self.vref(f, ins.ops[0]); vals = a + [e.T(ins.ty), CAST_OP[op]]
            return [R(9 if not fwd else 3, F_CAST, *vals)]
        if op in ("icmp", "fcmp"):
            a, fwd = self.vref(f, ins.ops[0]); pred = FCMP[ins.pred] if op == "fcmp" else ICMP[ins.pred]; vals = a + [self.vrel(f, ins.ops[1]), pred]
            if op == "fcmp" and fm: vals.append(fm)
            return [R(3, F_CMP2, *vals)]
        if op == "select":
            a, _ = self.vref(f, ins.ops[1]); b = self.vrel(f, ins.ops[2]); c, _ = self.vref(f, ins.ops[0])
            vals = a + [b] + c
            if fm: vals.append(fm)
            return [R(3, F_VSELECT, *vals)]
        if op == "getelementptr":
            vals = [1 if ins.inbounds else 0, e.T(ins.srcel)]; fwd_any = False
            for o in ins.ops:
                v, fwd = self.vref(f, o[:3] if o[0] != "const" else o[:2] + (o[2],)); vals += v; fwd_any |= fwd
            return [R(13 if not fwd_any else 3, F_GEP, *vals)]
        if op == "load":
            a, fwd = self.vref(f, ins.ops[0][:3] if ins.ops[0][0] != "const" else ins.ops[0][:2]); vals = a + [e.T(ins.ty), (ins.align.bit_length() if ins.align else 0), 0]
            return [R(4 if not fwd else 3, F_LOAD, *vals)]
        if op == "store":
            p, _ = self.vref(f, ins.ops[1][:3] if ins.ops[1][0] != "const" else ins.ops[1][:2]); v, _ = self.vref(f, ins.ops[0][:3] if ins.ops[0][0] != "const" else ins.ops[0][:2])
            return [R(3, F_STORE, *(p + v + [ins.align.bit_length() if ins.align else 0, 0]))]
        if op == "alloca":
            size = llir.Const("int", llir.T_int(32), 1)
            return [R(3, F_ALLOCA, e.T(ins.allocty), e.T(llir.T_int(32)), e.vid[("c", size.key())] - 1, (ins.align.bit_length() if ins.align else 0) | (1 << 6))]
        if op == "ret":
            if not ins.ops: return [R(10, F_RET)]
            a, fwd = self.vref(f, ins.ops[0][:3] if ins.ops[0][0] != "const" else ins.ops[0][:2])
            return [R(11 if not fwd else 3, F_RET, *a)]
        if op == "br":
            if len(ins.ops) == 1: return [R(3, F_BR, self.bbidx[ins.ops[0][1]])]
            return [R(3, F_BR, self.bbidx[ins.ops[1][1]], self.bbidx[ins.ops[2][1]], self.vrel(f, ins.ops[0]))]
        if op == "phi":
            vals = [e.T(ins.ty)]
            for a, bb in ins.ops:
                rel = self.inst_id - (e.vid[e.lkey(f, a)] - 1); vals += [zz(rel), self.bbidx[bb]]
            return [R(3, F_PHI, *vals)]
        if op == "shufflevector":
            a, _ = self.vref(f, ins.ops[0]); return [R(3, F_SHUFFLEVEC, *(a + [self.vrel(f, ins.ops[1]), self.vrel(f, ins.ops[2])]))]
        if op == "insertelement":
            a, _ = self.vref(f, ins.ops[0]); c, _ = self.vref(f, ins.ops[2]); return [R(3, F_INSERTELT, *(a + [self.vrel(f, ins.ops[1])] + c))]
        if op == "extractelement":
            a, _ = self.vref(f, ins.ops[0]); c, _ = self.vref(f, ins.ops[1]); return [R(3, F_EXTRACTELT, *(a + c))]
        if op == "extractvalue":
            a, _ = self.vref(f, ins.ops[0]); return [R(3, F_EXTRACTVAL, *(a + ins.idx))]
        if op == "insertvalue":
            a, _ = self.vref(f, ins.ops[0]); b, _ = self.vref(f, ins.ops[1]); return [R(3, F_INSERTVAL, *(a + b + ins.idx))]
        if op == "call":
            g = e.gobj[ins.callee]
            cc = (1 if ins.tail else 0) | (1 << 15) | ((1 << 17) if fm else 0)
            vals = [ins.alid, cc] + ([fm] if fm else []) + [e.T(g.fty)]
            callee, _ = self.vref(f, ("global", ins.callee, llir.T_ptr(g.fty, 0))); vals += callee
            for o in ins.ops: vals.append(self.vrel(f, o[:3] if o[0] != "const" else o[:2]))
            return [R(3, F_CALL, *vals)]
        raise Unsupported(f"instruction {op}")

    # ---- symbol table (irsymtab) ----
    def symtab_blob(self):
        """irsymtab::build for this module (LLVM 14 layout, version 3). Strings go to the same string table the module records use."""
        m, e = self.m, self.e
        syms, unc = [], []
        order = [("f", f) for f in m.funcs] + [("g", g) for g in m.globals]
        producer = self.add_str(self.producer); psz = len(self.producer.encode())
        tri = self.add_str(m.triple); tsz = len(m.triple.encode())
        src = self.add_str(m.source_filename); ssz = len(m.source_filename.encode())
        cof = self.add_str("")
        for kind, g in order:
            name = self.add_str(g.name); n = len(g.name.encode())
            fl = 0
            local = g.linkage in ("internal", "private")
            decl = getattr(g, "decl", False)
            if decl: fl |= 1 << 3
            if g.linkage in ("linkonce_odr", "linkonce", "weak", "weak_odr"): fl |= 1 << 4
            if not local: fl |= 1 << 10
            if g.name.startswith("llvm.") or g.linkage == "private": fl |= 1 << 11
            if kind == "f": fl |= 1 << 13
            elif g.unnamed == "unnamed_addr": fl |= 1 << 12
            if g.visibility == "hidden": fl |= 1
            if g.section:
                fl |= 1 << 2
                unc.append((0, 0, self.add_str(""), 0, self.add_str(g.section), len(g.section.encode())))
            syms.append((name, n, name, n, 0xFFFFFFFF, fl))
        hdr = struct.pack("<I", 3) + struct.pack("<II", producer, psz)
        nsym, nunc = len(syms), len(unc)
        off_mod = 76; off_sym = 88; off_unc = off_sym + 24 * nsym; end = off_unc + 24 * nunc
        hdr += struct.pack("<IIIIIIIIII", off_mod, 1, off_sym, 0, off_sym, nsym, off_unc, nunc, tri, tsz)
        hdr += struct.pack("<IIIIII", src, ssz, cof, 0, end, 0)
        body = struct.pack("<III", 0, nsym, 0)
        body += b"".join(struct.pack("<IIIIII", *x) for x in syms)
        body += b"".join(struct.pack("<IIIIII", *x) for x in unc)
        return hdr + body


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# driver
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def link_normalise(mod, entry):
    """What Apple's linker does to one entry's module (observed on Xcode's libraries): function-constant initialisers become internal, defined functions come in reverse text order followed
    by the declarations in reverse text order; function-constant globals come with the constructor array first, then the variable pairs by descending index."""
    for g in mod.globals:
        if g.linkage == "linkonce_odr": g.linkage, g.visibility, g.unnamed = "internal", "default", "unnamed_addr"
    # Observed on Xcode's and the Windows linker's output: the linker meets the entry first, then what its body names, in order of last use; the module lists what it met in the
    # reverse order, definitions before declarations. Global variables are met the same way (through instruction operands, then initialisers); `llvm.global_ctors` and the function it
    # names are met last.
    fmap = {f.name: f for f in mod.funcs}; gmap = {g.name: g for g in mod.globals}
    met_f, met_g = [], []

    def see_const(c):
        if c is None: return
        if c.kind in ("global", "bitcast"):
            n = c.val if c.kind == "global" else c.val[1]
            if n in gmap and n not in met_g: met_g.append(n); see_const(gmap[n].init)
            if n in fmap and n not in met_f: met_f.append(n); queue.append(n)
        elif c.kind in ("vec", "array", "struct"):
            for e in c.val: see_const(e)
    queue = [entry]; met_f.append(entry)
    while queue:
        f = fmap[queue.pop(0)]
        last = {}
        for blk in f.blocks:
            for ins in blk:
                if ins.op == "call": last[ins.callee] = ins      # the linker meets callees in order of their last use (4.INIX-540)
        order = [ins for blk in f.blocks for ins in blk]; pos = {id(i): k for k, i in enumerate(order)}
        for c in sorted(last, key=lambda c: pos[id(last[c])]):
            if c not in met_f: met_f.append(c); queue.append(c)
        for blk in f.blocks:
            for ins in blk:
                for o in ins.ops:
                    if o and o[0] == "global" and o[1] in gmap and o[1] not in met_g: met_g.append(o[1]); see_const(gmap[o[1]].init)
                    elif o and o[0] == "const": see_const(o[1])
    for g in mod.globals:
        if g.name == "llvm.global_ctors": see_const(g.init)
    ctors = [g for g in mod.globals if g.name == "llvm.global_ctors"]
    for n in [g.name for g in mod.globals if g.name not in met_g and g.name != "llvm.global_ctors"]: met_g.append(n)   # referenced only from metadata
    for n in [f.name for f in mod.funcs if f.name not in met_f]: met_f.append(n)
    rev = lambda xs: xs[::-1]
    defs = [fmap[n] for n in rev(met_f) if not fmap[n].decl]; decls = [fmap[n] for n in rev(met_f) if fmap[n].decl]
    mod.funcs = defs + decls
    if any(g.section == "air.fc_initializer" for g in mod.globals):   # function constants: the variable and its initialiser constant stay together, the pairs come in reverse text order
        rest = [g for g in mod.globals if g.name != "llvm.global_ctors"]
        mod.globals = ctors + [g for p in [rest[i:i + 2] for i in range(0, len(rest), 2)][::-1] for g in p]
        met_f = [n for n in met_f if True]
    else: mod.globals = ctors + [gmap[n] for n in rev(met_g) if n in gmap and n != "llvm.global_ctors"]
    mod.order = [("global", g) for g in mod.globals] + [("func", f) for f in mod.funcs]
    for name, ids in mod.named:
        if name == "air.function_constants":   # the linker marks every function constant as used
            mod.md = dict(mod.md)
            for i in ids:
                d, ops = mod.md[i]; mod.md[i] = (d, list(ops) + [("val", llir.T_int(1), Const("int", llir.T_int(1), 1))])
    rank = {n: i for i, n in enumerate(("llvm.module.flags", "llvm.ident", "air.version", "air.language_version", "air.compile_options", "air.kernel", "air.vertex", "air.fragment", "air.mesh", "air.object", "air.function_constants", "air.sampler_states"))}
    mod.named = sorted(mod.named, key=lambda x: rank[x[0]])
    return mod


def compile_entry(mod, entry, producer, linked=True):
    m = split(mod, entry)
    m.globals = list(m.globals); m.funcs = list(m.funcs)
    link_normalise(m, entry)
    e = Enum(m)
    w = Writer(m, e, producer)
    top = w.build()
    return top, w


def fix_and_write(top, w):
    """Module offsets: VSTOFFSET and the function entries of the module VST, the metadata index; then the final bytes."""
    import airv29
    mod = [b for b in top if b.bid == 8][0]
    mdb = [b for b in mod.items if isinstance(b, B.Block) and b.bid == 15]
    pos = {}
    B.write(top, pos)
    if mdb: airv29.fix_index(top, mdb[0])
    pos = {}
    data, _ = B.write(top, pos)
    vst = [b for b in mod.items if isinstance(b, B.Block) and b.bid == 14][0]
    fbs = [b for b in mod.items if isinstance(b, B.Block) and b.bid == 12]
    vo = [r for r in mod.items if isinstance(r, B.Rec) and r.vals[0] == 13][0]
    vo.vals = [13, pos[id(vst)] // 32]
    recs = [r for r in vst.items if isinstance(r, B.Rec)]
    for r, fb in zip(recs, fbs): r.vals[2] = pos[id(fb)] // 32
    data, _ = B.write(top)
    return data


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# libraries
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
FUNC_TYPE = {"air.vertex": 0, "air.fragment": 1, "air.kernel": 2, "air.mesh": 7, "air.object": 8}


def entries(mod):
    """[(name, MTLFunctionType)] of the module's entry points in library order: kernels, vertex, fragment, then mesh functions; within a kind, definition order."""
    out = []
    for name, ids in mod.named:
        if name in FUNC_TYPE:
            for i in ids:
                op = mod.md[i][1][0]
                if op[0] != "val" or op[2].kind != "global": raise Unsupported(f"entry node !{i} does not start with a function")
                out.append((op[2].val, FUNC_TYPE[name]))
    rank = {2: 0, 0: 1, 1: 2, 7: 3, 8: 4}
    return sorted(out, key=lambda x: rank[x[1]])


def module_bitcode(text, entry, producer):
    """The linked module for ENTRY from Apple-dialect text: what Apple's metallib linker writes."""
    mod = llir.parse(text)
    top, w = compile_entry(mod, entry, producer)
    return fix_and_write(top, w)


def air_bitcode(text, producer):
    """The whole module as the assembler writes it (text order, no link rewrite): the `.air` file."""
    mod = llir.parse(text)
    e = Enum(mod); w = Writer(mod, e, producer, linked=False)
    top = w.build()
    return fix_and_write(top, w)
