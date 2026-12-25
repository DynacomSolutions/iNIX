"""General MSL -> AIR lowering (4.INIX-540): preprocessor (mslpp), parser (mslast), types (mslsema), an SSA builder that produces LLVM -O2 shapes (girb), then the module is assembled with
msl.assemble and written as bitcode by bcw (4.INIX-534). What the lowering cannot model raises Unsupported with the construct named; nothing is guessed.

  python3 -I scripts/appletools/gen.py text    <file.metal> [platform] [-I dir]... [-D name=value]...     the AIR text
  python3 -I scripts/appletools/gen.py compile <file.metal> <out.metallib> [platform] [-I dir]...         the library

Rules: every place where the lowering encodes a behaviour of Apple's compiler that was read off an oracle output calls `rule("id")`. A rule is *verified* when a corpus file that uses it
compiles byte-equal to the Mac oracle (scripts/appletools/corpus540.py --verify writes docs/research/artifacts/inix-540/verified-rules.json). In strict mode (the default) a function
that uses an unverified rule is refused, so a compiled file is one whose every encoded behaviour has been checked.
"""
import json, os, re, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import metal, mslpp, mslast, mslsema as T, girb, llir, msl
from mslast import Node
from mslsema import Sema

Unsupported = metal.Unsupported
ROOT = os.path.join(HERE, "..", "..")
VERIFIED = os.path.join(ROOT, "docs/research/artifacts/inix-540/verified-rules.json")
VERIFIED_FILES = os.path.join(ROOT, "docs/research/artifacts/inix-540/verified-files.json")


class Refuse(Unsupported):
    pass


def refuse(msg, node=None):
    ln = getattr(node, "line", None)
    raise Refuse(f"{msg}" + (f" (line {ln})" if ln else ""))


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# MSL types to LLVM types
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def llscalar(t):
    n = t[0]
    if n == "float": return girb.FLOAT
    if n == "half": return girb.HALF
    if n == "bool": return girb.I1
    if n in ("int", "uint"): return girb.I32
    if n in ("short", "ushort"): return girb.I16
    if n in ("char", "uchar"): return girb.I8
    refuse(f"scalar type {n}")


def lltype(t):
    if t[0] == "vec": return girb.vec(t[1], llscalar(t[2]))
    if t[0] == "struct": return ("named", f"struct.{t[1]}")
    if t[0] in T.SCALAR_NAMES and t[0] != "void": return llscalar(t)
    if t[0] == "void": return girb.VOID
    refuse(f"type {t} has no register form")


def suffix(t):
    """The type suffix of an air intrinsic: f32, v3f16."""
    sc = t[2] if t[0] == "vec" else t
    s = {"float": "f32", "half": "f16", "int": "i32", "uint": "i32", "short": "i16", "ushort": "i16", "char": "i8", "uchar": "i8"}[sc[0]]
    return f"v{t[1]}{s}" if t[0] == "vec" else s


def round_to(t, v):
    if t[0] == "half": return struct.unpack("<e", struct.pack("<e", v))[0]
    if t[0] == "float": return struct.unpack("<f", struct.pack("<f", v))[0]
    return v


def parse_num(text):
    """(python value, MSL scalar type) of a numeric literal."""
    t = text
    if re.fullmatch(r"0[xX][0-9a-fA-F]+[uU]?", t): return int(t.rstrip("uU"), 16), (T.UINT if t[-1] in "uU" else T.INT)
    suf = t[-1] if t[-1] in "fFhHuUlL" else ""
    body = t[:-1] if suf else t
    if suf in ("l", "L"): refuse("long literal")
    if suf in ("h", "H"): return float(body), T.HALF
    if suf in ("f", "F"): return float(body), T.FLOAT
    if suf in ("u", "U"): return int(body), T.UINT
    if re.fullmatch(r"\d+", body): return int(body), T.INT
    return float(body), T.FLOAT


BUILTIN_CONSTS = {"M_PI_F": (3.14159274101257324, "float"), "M_PI_H": (3.140625, "half"), "M_E_F": (2.71828174591064453, "float"), "M_PI_2_F": (1.57079637050628662, "float"),
                  "M_2_PI_F": (0.636619746685028076, "float"), "FLT_MAX": (3.4028234663852886e38, "float")}
SWIZ = {"x": 0, "y": 1, "z": 2, "w": 3, "r": 0, "g": 1, "b": 2, "a": 3}
RO = "mustprogress nofree nosync nounwind readnone willreturn"            # a pure intrinsic declaration
RO_CALL = "nounwind readnone willreturn"
SAMPLE_DECL = "argmemonly convergent mustprogress nofree nounwind readonly willreturn"
SAMPLE_CALL = "argmemonly convergent nounwind readonly willreturn"
DEFAULT_SAMPLER = (34901797601017929, 0)


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# values
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
class Op:
    """An rvalue: MSL type plus an SSA value (scalars, vectors) or a field map (structs)."""
    __slots__ = ("ty", "val", "fields")
    def __init__(self, ty, val=None, fields=None): self.ty, self.val, self.fields = ty, val, fields


class Mem:
    """A location reached through a pointer parameter: the pointer Val (typed pointer to the root), the root's MSL type, the member path, the MSL type at the end."""
    __slots__ = ("ptr", "root_ty", "path", "ty", "space", "root_align", "arg")
    def __init__(self, ptr, root_ty, path, ty, space, root_align, arg): self.ptr, self.root_ty, self.path, self.ty, self.space, self.root_align, self.arg = ptr, root_ty, path, ty, space, root_align, arg


class TexRef:
    __slots__ = ("val", "ty", "arg", "name", "used")
    def __init__(self, val, ty, arg, name): self.val, self.ty, self.arg, self.name, self.used = val, ty, arg, name, set()


class SamplerRef:
    __slots__ = ("state",)
    def __init__(self, state): self.state = state


class Gen:
    def __init__(self, ast, platform, src, strict=True):
        self.ast, self.platform, self.src, self.strict = ast, platform, src, strict
        self.sema = Sema()
        self.ctx = msl.Ctx(platform, src)
        self.funcs = {}
        self.consts = {}
        self.rules_used = set()
        try: self.verified = set(json.load(open(VERIFIED)))
        except OSError: self.verified = set()
        self.samplers = []        # distinct sampler state words, in order of first use
        self.collect(ast.items)

    def rule(self, rid):
        self.rules_used.add(rid)
        if self.strict and rid not in self.verified: refuse(f"rule '{rid}' has not been verified against the Mac oracle")

    def collect(self, items):
        for it in items:
            k = it.kind
            if k == "struct":
                fields = []
                for f in it.fields:
                    if f.dims: refuse(f"array member {it.name}.{f.name}")
                    fields.append((f.name, self.sema.resolve(f.ty), f.attrs))
                self.sema.structs[it.name] = fields
            elif k == "alias":
                try: self.sema.aliases[it.name] = self.sema.resolve(it.ty)
                except Unsupported: pass
            elif k == "namespace": self.collect(it.items)
            elif k == "globals":
                for v in it.vars: self.global_var(v)
            elif k == "func": self.funcs.setdefault(it.name, []).append(it)

    def global_var(self, v):
        quals = v.ty.quals
        if any(a[0] == "function_constant" for a in v.attrs): refuse("function constants")
        if "constant" not in quals and "constexpr" not in quals: refuse(f"global variable {v.name} is not constant")
        ty = self.sema.resolve(v.ty)
        if ty[0] == "sampler": return
        if v.dims: refuse(f"global array {v.name}")
        if v.init is None: refuse(f"global {v.name} without initialiser")
        self.consts[v.name] = (ty, v.init)

    def sampler_global(self, state):
        if state not in self.samplers: self.samplers.append(state)
        i = self.samplers.index(state)
        return "__air_sampler_state" + (f".{i}" if i else "")


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# the function lowering
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
class FnGen:
    def __init__(self, g, node):
        self.g, self.node, self.sema, self.ctx = g, node, g.sema, g.ctx
        self.env = {}                    # local name -> Op / Mem / TexRef / SamplerRef
        self.fn = None
        self.args = []                   # (llvm type, MSL-level description) per LLVM argument
        self.stores = 0
        self.tex = []                    # TexRef in argument order
        self.buffers = []                # (arg index, Mem)
        self.decls = {}                  # callee -> (text, flags)
        self.slots = {}; self.nslot = 0   # declaration order: conversions first, wrapper functions in pre-order of their calls, the texture sample last
        self.has_call = False
        self.scope_nodes = None
        self.dep_flags = set()           # properties of the body used to infer function attributes
        self.depth = 0

    # ---- constants and conversions ----
    def const(self, ty, v):
        sc = T.scalar_of(ty)
        if sc[0] in ("float", "half"): c = girb.const_fp(llscalar(sc), round_to(sc, float(v)))
        elif sc == T.BOOL: c = girb.const_int(girb.I1, 1 if v else 0)
        else: c = girb.const_int(llscalar(sc), int(v))
        if ty[0] == "vec": return Op(ty, girb.const_vec(lltype(ty), [c] * ty[1]))
        return Op(ty, c)

    def convert(self, op, to, node=None):
        fr = op.ty
        if fr == to: return op
        if fr[0] == "struct" or to[0] == "struct": refuse(f"conversion between {fr} and {to}", node)
        if T.lanes(fr) != T.lanes(to):
            if T.lanes(fr) == 1 and to[0] == "vec":
                s = self.convert(op, T.scalar_of(to), node)
                return Op(to, self.fn.splat(s.val, to[1]))
            refuse(f"conversion from {fr} to {to}", node)
        fs, ts = T.scalar_of(fr), T.scalar_of(to)
        if fs == ts: return Op(to, op.val)
        lt = lltype(to); v = op.val
        if fr[0] == "vec":
            self.g.rule("convert.vector")
            code = lambda s: "f" if s[0] in ("float", "half") else ("u" if s[0] in T.UNSIGNED else "s")
            name = f"air.convert.{code(ts)}.{suffix(to)}.{code(fs)}.{suffix(fr)}"
            self.declare(name, f"declare {girb.tstr(lt)} @{name}({girb.tstr(girb.vec(fr[1], llscalar(fs)))}) local_unnamed_addr #FA", RO, RO_CALL)
            return Op(to, self.fn.call(name, lt, [v], RO, RO_CALL, fast=True, key=("conv", id(v), str(to))))
        if fs[0] in ("float", "half") and ts[0] in ("float", "half"):
            return Op(to, self.fn.cast("fpext" if T.BITS[fs[0]] < T.BITS[ts[0]] else "fptrunc", v, lt))
        if fs[0] in ("float", "half"): return Op(to, self.fn.cast("fptoui" if ts[0] in T.UNSIGNED else "fptosi", v, lt))
        if ts[0] in ("float", "half"): return Op(to, self.fn.cast("uitofp" if fs[0] in T.UNSIGNED else "sitofp", v, lt))
        if ts == T.BOOL: return Op(to, self.fn.cmp("ne", v, girb.const_int(v.ty, 0), fp=False))
        if T.BITS[fs[0]] == T.BITS[ts[0]]: return Op(to, v)
        if T.BITS[fs[0]] < T.BITS[ts[0]]: return Op(to, self.fn.cast("zext" if fs[0] in T.UNSIGNED or fs == T.BOOL else "sext", v, lt))
        return Op(to, self.fn.cast("trunc", v, lt))

    def declare(self, name, text, flags, call_flags, slot=None):
        self.decls.setdefault(name, (text, flags, call_flags))
        self.slots.setdefault(name, -1 if name.startswith("air.convert") else 10**9 if name.startswith("air.sample_texture") else slot)

    # ---- arithmetic ----
    def arith_type(self, a, b, node=None):
        ta, tb = a.ty, b.ty
        if ta[0] in ("struct", "tex", "sampler", "ptr", "ref") or tb[0] in ("struct", "tex", "sampler", "ptr", "ref"): refuse("arithmetic on non-numeric values", node)
        if ta[0] == "vec" and tb[0] == "vec":
            if ta != tb: refuse(f"mixed vector types {ta} and {tb}", node)
            return ta
        if ta[0] == "vec": return ta
        if tb[0] == "vec": return tb
        names = (ta[0], tb[0])
        if "float" in names: return T.FLOAT
        if "half" in names: return T.HALF
        if "uint" in names: return T.UINT
        return T.INT

    def binary(self, op, a, b, node=None, mark=None):
        rt = self.arith_type(a, b, node)
        sc = T.scalar_of(rt); isf = sc[0] in ("float", "half")
        # a scalar operand of a vector operation is converted to the vector's element type first (so a float literal stays exact in half)
        # clang's implicit conversion of the left operand is part of the left operand's code, so it comes before the right operand's instructions
        if mark is not None and a.ty != rt:
            self.fn.ins_at = mark; a = self.convert(a, rt, node); self.fn.ins_at = None
        else: a = self.convert(a, rt, node)
        b = self.convert(b, rt, node)
        mn = {"+": "fadd", "-": "fsub", "*": "fmul", "/": "fdiv"} if isf else {"+": "add", "-": "sub", "*": "mul", "/": "udiv" if sc[0] in T.UNSIGNED else "sdiv"}
        if op not in mn: refuse(f"operator {op}", node)
        return Op(rt, self.arith(mn[op], a.val, b.val, isf, sc))

    def arith(self, mn, x, y, isf, sc):
        f = self.fn
        if isf and mn == "fsub" and y.is_const:
            ny = self.negate_const(y)
            if ny is not None:
                self.g.rule("instcombine.fsub_const")
                return f.binop("fadd", x, ny, fast=True)
        if isf and mn == "fdiv" and y.is_const:
            r = self.recip_const(y)
            if r is not None:
                self.g.rule("instcombine.fdiv_const")
                return f.binop("fmul", x, r, fast=True)
        return f.binop(mn, x, y, fast=isf, nsw=(not isf and sc[0] == "int" and mn in ("add", "sub", "mul")))

    def negate_const(self, c):
        s = girb.splat_of(c)
        if s is not None:
            n = self.negate_const(s)
            return girb.const_vec(c.ty, [n] * c.ty[1]) if n is not None else None
        v = girb.cval(c)
        if v is None or c.data[0] not in ("fp", "zero"): return None
        return girb.const_fp(c.ty, -v)

    def recip_const(self, c):
        s = girb.splat_of(c)
        if s is not None:
            n = self.recip_const(s)
            return girb.const_vec(c.ty, [n] * c.ty[1]) if n is not None else None
        v = girb.cval(c)
        if v is None or v == 0 or c.data[0] != "fp": return None
        return girb.const_fp(c.ty, round_to(("half",) if c.ty == girb.HALF else ("float",), 1.0 / v))

    # ---- expressions ----
    def ev(self, n):
        m = getattr(self, "ev_" + n.kind, None)
        if m is None: refuse(f"expression {n.kind}", n)
        return m(n)

    def ev_paren(self, n): return self.ev(n.e)

    def ev_num(self, n):
        v, ty = parse_num(n.text)
        return self.const(ty, v)

    def ev_bool(self, n): return self.const(T.BOOL, 1 if n.value else 0)

    def ev_id(self, n):
        if n.name in self.env: return self.read(self.env[n.name], n)
        if n.name in BUILTIN_CONSTS:
            v, t = BUILTIN_CONSTS[n.name]
            return self.const(T.S(t), v)
        if n.name in self.g.consts:
            ty, init = self.g.consts[n.name]
            op = self.ev(init)
            return op if op.ty == ty else self.convert(op, ty, n)
        refuse(f"unknown name {n.name}", n)

    def read(self, x, n=None):
        if isinstance(x, Mem): return self.load_mem(x, n)
        if isinstance(x, (TexRef, SamplerRef)): refuse("a texture or sampler used as a value", n)
        return x

    def ev_cast(self, n):
        return self.convert(self.ev(n.e), self.sema.resolve(n.ty), n)

    def ev_un(self, n):
        a = self.ev(n.e)
        if n.op == "+": return a
        if n.op == "-":
            sc = T.scalar_of(a.ty)
            if sc[0] in ("float", "half"):
                if a.val.is_const:
                    ng = self.negate_const(a.val)
                    if ng is not None: return Op(a.ty, ng)
                self.g.rule("fneg")
                return Op(a.ty, self.fn.raw("fneg", lltype(a.ty), [a.val], {"fast": "fast"}, ("fneg", self.fn.ck(a.val))))
            refuse("integer negation", n)
        refuse(f"unary {n.op}", n)

    def ev_bin(self, n):
        if n.op in ("+", "-", "*", "/"):
            l = self.ev(n.left); mark = self.fn.mark(); r = self.ev(n.right)
            return self.binary(n.op, l, r, n, mark)
        if n.op in ("<", ">", "<=", ">=", "==", "!="):
            a, b = self.ev(n.left), self.ev(n.right)
            rt = self.arith_type(a, b, n)
            if rt[0] == "vec": refuse("vector comparison", n)
            a, b = self.convert(a, rt, n), self.convert(b, rt, n)
            if T.scalar_of(rt)[0] in ("float", "half"):
                p = {"<": "olt", ">": "ogt", "<=": "ole", ">=": "oge", "==": "oeq", "!=": "une"}[n.op]
                return Op(T.BOOL, self.fn.cmp(p, a.val, b.val))
            u = T.scalar_of(rt)[0] in T.UNSIGNED
            p = {"<": "ult" if u else "slt", ">": "ugt" if u else "sgt", "<=": "ule" if u else "sle", ">=": "uge" if u else "sge", "==": "eq", "!=": "ne"}[n.op]
            return Op(T.BOOL, self.fn.cmp(p, a.val, b.val, fp=False))
        refuse(f"operator {n.op}", n)

    # ---- members, swizzles, memory ----
    def ev_lazy(self, n):
        if n.kind == "paren": return self.ev_lazy(n.e)
        if n.kind == "id" and n.name in self.env: return self.env[n.name]
        if n.kind == "member": return self.member(n)
        return self.ev(n)

    def ev_member(self, n): return self.read(self.member(n), n)

    def member(self, n):
        base = self.ev_lazy(n.base)
        if isinstance(base, Mem):
            if base.ty[0] == "struct":
                for i, (fname, fty, _a) in enumerate(self.sema.structs[base.ty[1]]):
                    if fname == n.name:
                        if base.path: refuse("nested struct member", n)
                        return Mem(base.ptr, base.root_ty, base.path + [i], fty, base.space, base.root_align, base.arg)
                refuse(f"{base.ty[1]} has no member {n.name}", n)
            base = self.load_mem(base, n)
        if isinstance(base, (TexRef, SamplerRef)): refuse("member of a texture or sampler", n)
        if base.ty[0] == "struct":
            if n.name not in base.fields: refuse(f"no member {n.name}", n)
            return base.fields[n.name]
        if base.ty[0] == "vec": return self.swizzle(base, n.name, n)
        refuse(f"member access on {base.ty}", n)

    def swizzle(self, base, name, n):
        idx = [SWIZ.get(c) for c in name]
        if None in idx or max(idx) >= base.ty[1]: refuse(f"swizzle .{name} of {base.ty}", n)
        sc = base.ty[2]
        if len(idx) == 1: return Op(sc, self.fn.extract(base.val, idx[0]))
        if idx == list(range(base.ty[1])): return base
        return Op(T.vec(len(idx), sc), self.fn.shuffle(base.val, None, idx))

    def offset_of(self, sty, i):
        off = 0
        for k, (fname, fty, _a) in enumerate(self.sema.structs[sty[1]]):
            s, a = T.size_align(fty, self.sema); off = (off + a - 1) // a * a
            if k == i: return off
            off += s
        raise AssertionError

    def load_mem(self, m, node=None):
        f = self.fn; t = m.ty
        if t[0] == "struct": refuse("whole-struct load", node)
        if t == T.BOOL: refuse("bool in memory", node)
        if m.path:
            idx = [girb.const_int(girb.I64, 0)] + [girb.const_int(girb.I32, i) for i in m.path]
            ptr = f.gep(m.ptr, ("named", f"struct.{m.root_ty[1]}"), idx)
            off = self.offset_of(m.root_ty, m.path[0])
        else:
            ptr, off = m.ptr, 0
        al = m.root_align if off == 0 else min(m.root_align, off & -off)
        md = self.load_md(m)
        key = ("ld", f.ck(ptr), self.stores if m.space != "constant" else 0)
        return Op(t, f.raw("load", lltype(t), [ptr], {"align": al, "md": md}, key))

    def load_md(self, m):
        """alias.scope / noalias / tbaa of a load through argument M.arg."""
        self.g.rule("load.metadata.constant_struct_member")
        sc = self.scopes()
        t = m.ty
        md = []
        if T.is_scalar(t) and m.path: md.append(("tbaa", self.tbaa_member(m)))
        elif T.is_vec(t) and t[1] == 3:
            self.g.rule("load.vector3_member_char_tbaa")
            root = self.ctx.md.node('!{!"Simple C++ TBAA"}'); char = self.ctx.md.node(f'!{{!"omnipotent char", !{root}, i64 0}}')
            md.append(("tbaa", self.ctx.md.node(f"!{{!{char}, !{char}, i64 0}}")))
        elif T.is_vec(t): self.g.rule("load.vector_member_no_tbaa")
        md.append(("alias.scope", sc["own"][m.arg])); md.append(("noalias", sc["others"][m.arg]))
        return md

    def tbaa_member(self, m):
        ctx = self.ctx; sname = m.root_ty[1]
        root = ctx.md.node('!{!"Simple C++ TBAA"}'); char = ctx.md.node(f'!{{!"omnipotent char", !{root}, i64 0}}')
        def tnode(t):
            if t[0] in ("float", "half", "int", "uint", "bool"): return ctx.md.node(f'!{{!"{ {"uint": "int"}.get(t[0], t[0]) }", !{char}, i64 0}}')
            return char
        members = []
        for i, (fname, fty, _a) in enumerate(self.sema.structs[sname]):
            members.append(f"!{tnode(fty)}, i64 {self.offset_of(m.root_ty, i)}")
        st = ctx.md.node(f'!{{!"_ZTS{len(sname)}{sname}", ' + ", ".join(members) + "}")
        return ctx.md.node(f"!{{!{st}, !{tnode(m.ty)}, i64 {self.offset_of(m.root_ty, m.path[0])}}}")

    def scopes(self):
        """Alias-scope metadata of the function: one scope per pointer argument, one for all textures, one for all samplers."""
        if self.scope_nodes is not None: return self.scope_nodes
        ctx = self.ctx; fname = self.node.name
        dom = ctx.md.distinct(f'!{{§, !"air-alias-scopes({fname})"}}')
        own, others = {}, {}
        scope = {}
        for ai, kind in self.pointer_args:
            label = {"buf": f"air-alias-scope-arg({ai})", "tex": "air-alias-scope-textures", "smp": "air-alias-scope-samplers"}[kind]
            key = (kind, ai) if kind == "buf" else (kind, 0)
            if key not in scope: scope[key] = ctx.md.distinct(f'!{{§, !{dom}, !"{label}"}}')
        for ai, kind in self.pointer_args:
            key = (kind, ai) if kind == "buf" else (kind, 0)
            own[ai] = ctx.md.node(f"!{{!{scope[key]}}}")
            others[ai] = ctx.md.node("!{" + ", ".join(f"!{v}" for k, v in scope.items() if k != key) + "}") if len(scope) > 1 else None
        self.scope_nodes = {"own": own, "others": others, "all": scope}
        return self.scope_nodes

    # ---- calls ----
    def ev_call(self, n):
        fnn = n.fn
        if fnn.kind == "typename": return self.construct(self.sema.resolve(fnn.ty), n.args, n)
        if fnn.kind == "member": return self.method(fnn, n)
        if fnn.kind == "id":
            if fnn.name in self.g.funcs: return self.inline_call(fnn.name, n)
            return self.builtin(fnn.name, n)
        refuse("indirect call", n)

    def construct(self, ty, args, n):
        if ty[0] == "struct": refuse("struct constructor", n)
        if ty[0] == "sampler": refuse("sampler constructor outside a declaration", n)
        if ty[0] in T.SCALAR_NAMES and ty[0] != "void":
            if len(args) != 1: refuse("scalar constructor with several arguments", n)
            return self.convert(self.ev(args[0]), ty, n)
        if ty[0] != "vec": refuse(f"constructor of {ty}", n)
        sc, N = ty[2], ty[1]
        ops, marks = [], []
        for a in args: ops.append(self.ev(a)); marks.append(self.fn.mark())
        f = self.fn; added = [0] * len(ops)
        def at(k, thunk):
            # clang emits each argument's conversion and the element insertion right after the argument's own code
            f.ins_at = marks[k] + sum(added[:k + 1]); before = len(f.cur.insts)
            try: return thunk()
            finally: added[k] += len(f.cur.insts) - before; f.ins_at = None
        if len(ops) == 1 and ops[0].ty[0] != "vec":
            return Op(ty, self.fn.splat(self.convert(ops[0], sc, n).val, N))
        if len(ops) == 1 and ops[0].ty[0] == "vec":
            if ops[0].ty[1] != N: refuse(f"vector constructor from {ops[0].ty}", n)
            return self.convert(ops[0], ty, n)
        parts = []
        for k, o in enumerate(ops):
            if o.ty[0] == "vec":
                if T.scalar_of(o.ty) != sc: o = at(k, lambda o=o: self.convert(o, T.vec(o.ty[1], sc), n))
                parts.append(("v", o))
            else: parts.append(("s", at(k, lambda o=o: self.convert(o, sc, n))))
        if sum(p[1].ty[1] if p[0] == "v" else 1 for p in parts) != N: refuse(f"constructor {ty} with the wrong number of components", n)
        if all(k == "s" for k, _ in parts):
            self.g.rule("construct.scalars")
            cur = girb.const_undef(lltype(ty))
            for i, (_, o) in enumerate(parts): cur = at(i, lambda cur=cur, o=o, i=i: f.insert(cur, o.val, i))
            return Op(ty, cur)
        # a vector followed by scalars: widen with undefined lanes, then insert the scalars
        if parts[0][0] == "v" and all(k == "s" for k, _ in parts[1:]):
            self.g.rule("construct.vector_then_scalars")
            first = parts[0][1]
            cur = at(0, lambda: f.shuffle(first.val, None, list(range(first.ty[1])) + [None] * (N - first.ty[1]), widen=True))
            for i, (_, o) in enumerate(parts[1:], first.ty[1]): cur = at(i - first.ty[1] + 1, lambda cur=cur, o=o, i=i: f.insert(cur, o.val, i))
            return Op(ty, cur)
        refuse(f"constructor {ty} from this mix of vectors and scalars", n)

    def method(self, fnn, n):
        base = self.ev_lazy(fnn.base)
        if isinstance(base, TexRef):
            if fnn.name == "sample": return self.sample(base, n)
            refuse(f"texture method {fnn.name}", n)
        refuse(f"method {fnn.name}", n)

    def sample(self, tex, n):
        self.g.rule("texture.sample.2d")
        args = n.args
        if len(args) != 2: refuse("sample with options", n)
        smp = self.ev_sampler(args[0])
        coord = self.ev(args[1])
        sc = tex.ty[2]
        if coord.ty != T.vec(2, T.FLOAT): refuse(f"sample coordinate of type {coord.ty}", n)
        if tex.ty[3] != "sample": refuse("sample on a non-sampleable texture", n)
        tex.used.add("sample")
        rt = T.vec(4, sc)
        sty = girb.vec(4, llscalar(sc)); res = ("struct", (sty, girb.I8), False)
        name = f"air.sample_texture_2d.{suffix(rt)}"
        self.ctx.add_type("%struct._texture_2d_t = type opaque"); self.ctx.add_type("%struct._sampler_t = type opaque")
        TEXP = "%struct._texture_2d_t addrspace(1)*"; SMPP = "%struct._sampler_t addrspace(2)*"
        self.declare(name, f"declare {{ {girb.tstr(sty)}, i8 }} @{name}({TEXP} nocapture readonly, {SMPP} nocapture readonly, <2 x float>, i1, <2 x i32>, i1, float, float, i32) local_unnamed_addr #FA",
                     SAMPLE_DECL, SAMPLE_CALL)
        if smp.state is None: refuse("sampler parameters", n)
        gname = self.g.sampler_global(smp.state)
        smpval = girb.Val(girb.ptr(("named", "struct._sampler_t"), 2), "const", ("bitcast", gname, ("array", 2, girb.I64), girb.ptr(("array", 2, girb.I64), 2)))
        call = self.fn.raw("call", ("struct", (sty, girb.I8), False), [tex.val, smpval, coord.val, girb.const_int(girb.I1, 1), girb.const_zero(girb.vec(2, girb.I32)), girb.const_int(girb.I1, 0),
                                                                    girb.const_fp(girb.FLOAT, 0.0), girb.const_fp(girb.FLOAT, 0.0), girb.const_int(girb.I32, 0)],
                           {"callee": name, "flags": SAMPLE_DECL, "calleeattrs": SAMPLE_CALL, "md": [], "argtext": [f"{TEXP} nocapture readonly", f"{SMPP} nocapture readonly", "<2 x float>", "i1", "<2 x i32>", "i1", "float", "float", "i32"]})
        self.has_call = True; self.dep_flags.add("convergent_call")
        return Op(rt, self.fn.raw("extractvalue", sty, [call], {"idx": 0}, ("ev", id(call))))

    def ev_sampler(self, a):
        if a.kind == "id" and a.name in self.env and isinstance(self.env[a.name], SamplerRef): return self.env[a.name]
        refuse("sampler expression", a)

    def inline_call(self, name, n):
        refuse(f"call of user function {name}", n)

    # builtin -> (AIR name, argument count, f32 variant is spelled fast_*, result is the scalar of the argument type)
    MATH = {"sqrt": ("sqrt", 1, True, False), "rsqrt": ("rsqrt", 1, True, False), "sin": ("sin", 1, True, False), "cos": ("cos", 1, True, False), "floor": ("floor", 1, True, False),
            "fract": ("fract", 1, True, False), "abs": ("fabs", 1, True, False), "fabs": ("fabs", 1, True, False), "pow": ("pow", 2, True, False), "powr": ("powr", 2, True, False),
            "fmod": ("fmod", 2, True, False), "atan2": ("atan2", 2, True, False), "min": ("fmin", 2, True, False), "max": ("fmax", 2, True, False), "fmin": ("fmin", 2, True, False),
            "fmax": ("fmax", 2, True, False), "clamp": ("clamp", 3, True, False), "mix": ("mix", 3, False, False), "dot": ("dot", 2, False, True), "sign": ("sign", 1, False, False)}
    MATH_DECL = "mustprogress nofree nosync nounwind readnone willreturn"
    MATH_CALL = "nounwind readnone willreturn"

    def builtin(self, name, n):
        if name not in self.MATH: refuse(f"builtin {name}", n)
        slot = self.nslot; self.nslot += 1
        air, cnt, fastable, to_scalar = self.MATH[name]
        if len(n.args) != cnt: refuse(f"builtin {name} with {len(n.args)} arguments", n)
        args = [self.ev(a) for a in n.args]
        vt = next((a.ty for a in args if a.ty[0] == "vec"), None)
        ty = vt or args[0].ty
        if T.scalar_of(ty)[0] not in ("half", "float"): refuse(f"builtin {name} on {ty}", n)
        conv = []
        for a in args:
            if a.ty != ty:
                if a.ty[0] == "vec" or T.scalar_of(ty) != a.ty: refuse(f"builtin {name} with mixed argument types", n)
                a = Op(ty, self.fn.splat(a.val, ty[1]))
            conv.append(a)
        self.g.rule("builtin.math." + name)
        sc = T.scalar_of(ty)
        lname = "air." + ("fast_" if fastable and sc == T.FLOAT else "") + air + "." + suffix(ty)
        lt = lltype(ty); rt = lltype(sc) if to_scalar else lt
        self.declare(lname, f"declare {girb.tstr(rt)} @{lname}({', '.join([girb.tstr(lt)] * cnt)}) local_unnamed_addr #FA", self.MATH_DECL, self.MATH_CALL, slot)
        return Op(sc if to_scalar else ty, self.fn.call(lname, rt, [c.val for c in conv], self.MATH_DECL, self.MATH_CALL, fast=True))

    # ---- statements ----
    def stmt(self, s):
        k = s.kind
        if k == "block":
            for x in s.body: self.stmt(x)
        elif k == "decl":
            for v in s.vars: self.local(v)
        elif k == "expr": self.expr_stmt(s.e)
        elif k == "return": self.ret(s)
        elif k == "empty": pass
        else: refuse(f"statement {k}", s)

    def local(self, v):
        ty = self.sema.resolve(v.ty)
        if v.dims: refuse("local arrays", v)
        if ty[0] == "sampler":
            if v.ctor or v.init: refuse("sampler with parameters", v)
            self.g.rule("sampler.default")
            self.env[v.name] = SamplerRef(DEFAULT_SAMPLER); return
        if ty[0] in ("tex", "ptr", "ref"): refuse(f"local of type {ty}", v)
        if v.init is None and v.ctor is None:
            self.env[v.name] = self.undef(ty); return
        if v.ctor is not None:
            self.env[v.name] = self.construct(ty, v.ctor, v) if ty[0] != "struct" else refuse("struct constructor", v); return
        init = v.init
        if init.kind == "brace": refuse("brace initialiser", v)
        op = self.ev(init)
        self.env[v.name] = op if op.ty == ty else self.convert(op, ty, v)

    def undef(self, ty):
        if ty[0] == "struct":
            return Op(ty, fields={fname: self.undef(fty) for fname, fty, _a in self.sema.structs[ty[1]]})
        return Op(ty, girb.const_undef(lltype(ty)))

    def expr_stmt(self, e):
        if e.kind == "assign": return self.assign(e)
        if e.kind in ("postinc", "preinc"): refuse("increment statements", e)
        self.ev(e)

    def assign(self, e):
        tgt = e.lhs
        rhs = self.ev(e.rhs) if e.op == "=" else None
        if tgt.kind == "id" and tgt.name in self.env and isinstance(self.env[tgt.name], Op):
            cur = self.env[tgt.name]
            if e.op != "=":
                rhs = self.binary(e.op[0], cur, self.ev(e.rhs), e)
            self.env[tgt.name] = rhs if rhs.ty == cur.ty else self.convert(rhs, cur.ty, e); return
        if tgt.kind == "member":
            base = self.ev_lazy(tgt.base)
            if isinstance(base, Op) and base.ty[0] == "struct":
                cur = base.fields.get(tgt.name)
                if cur is None: refuse(f"no member {tgt.name}", e)
                if e.op != "=": rhs = self.binary(e.op[0], cur, self.ev(e.rhs), e)
                base.fields[tgt.name] = rhs if rhs.ty == cur.ty else self.convert(rhs, cur.ty, e); return
        refuse("assignment target", e)

    def ret(self, s):
        if s.e is None:
            self.retval = None; return
        op = self.ev(s.e)
        rt = self.ret_ty
        self.retval = op if op.ty == rt else self.convert(op, rt, s)


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# entry points
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def mangle(t):
    return {"float": "f", "half": "Dh", "int": "i", "uint": "j"}.get(t[0]) if t[0] != "vec" else f"Dv{t[1]}_" + mangle(t[2])


def _lower_entry(self, g):
    """FnGen.lower: build the function, its metadata, and queue the text on the module context."""
    node, sema, ctx = self.node, self.sema, self.ctx
    kind = [q for q in node.quals if q in ("kernel", "vertex", "fragment", "mesh", "object")]
    if len(kind) != 1: refuse("function without exactly one of kernel/vertex/fragment", node)
    kind = kind[0]
    if kind not in ("fragment",): g.rule(f"entry.{kind}")
    ret = sema.resolve(node.ret)
    self.ret_ty = ret
    self.pointer_args = []
    args, mdin, argdesc = [], [], []        # LLVM argument types, metadata strings, the printed parameter text
    fn = girb.Fn(node.name, lltype(ret) if ret[0] != "void" else girb.VOID, [], [])
    fn.structs = {f"struct.{k}": ("struct", tuple(lltype(t) for _, t, _a in v), False) for k, v in sema.structs.items()}
    self.fn = fn
    arg_vals = []

    def new_arg(llty, text_attrs=""):
        v = girb.Val(llty, "arg"); v.data = len(arg_vals); arg_vals.append(v); argdesc.append((llty, text_attrs)); return v

    for p in node.params:
        ty = sema.resolve(p.ty); at = {a[0]: a[1] for a in p.attrs}
        if "stage_in" in at:
            if kind != "fragment": refuse(f"[[stage_in]] in a {kind} function", p)
            if ty[0] != "struct": refuse("stage_in of a non-struct", p)
            fields = {}
            for fname, fty, fattrs in sema.structs[ty[1]]:
                v = new_arg(lltype(fty))
                fields[fname] = Op(fty, v)
                idx = len(arg_vals) - 1; fa = {a[0]: a[1] for a in fattrs}
                tn = T.type_name(fty)
                if "position" in fa:
                    mdin.append((idx, v, f'!{{i32 {idx}, !"air.position", !"air.center", !"air.no_perspective", !"air.arg_type_name", !"{tn}", !"air.arg_name", !"{fname}"UNUSED}}'))
                elif "user" in fa:
                    mdin.append((idx, v, f'!{{i32 {idx}, !"air.fragment_input", !"user({fa["user"][0]})", !"air.center", !"air.perspective", !"air.arg_type_name", !"{tn}", !"air.arg_name", !"{fname}"UNUSED}}'))
                else:
                    g.rule("fragment_input.generated")
                    mdin.append((idx, v, f'!{{i32 {idx}, !"air.fragment_input", !"generated({len(fname)}{fname}{mangle(fty)})", !"air.center", !"air.perspective", !"air.arg_type_name", !"{tn}", !"air.arg_name", !"{fname}"UNUSED}}'))
            self.env[p.name] = Op(ty, fields=fields)
        elif ty[0] == "tex":
            g.rule("param.texture2d")
            ctx.add_type("%struct._texture_2d_t = type opaque")
            ptr = girb.ptr(("named", "struct._texture_2d_t"), 1)
            v = new_arg(ptr); idx = len(arg_vals) - 1
            ref = TexRef(v, ty, idx, p.name); self.tex.append(ref); self.env[p.name] = ref
            self.pointer_args.append((idx, "tex"))
            loc = int(at["texture"][0])
            mdin.append((idx, v, ("TEX", ref, loc)))
        elif ty[0] == "ref" and ty[2][0] == "struct" and ty[1] == "constant":
            g.rule("param.constant_struct_ref")
            sty = ty[2]; sz, al = T.size_align(sty, sema)
            ctx.add_type(f"%struct.{sty[1]} = type {{ " + ", ".join(girb.tstr(lltype(t)) for _, t, _a in sema.structs[sty[1]]) + " }")
            ptr = girb.ptr(("named", f"struct.{sty[1]}"), 2)
            v = new_arg(ptr); idx = len(arg_vals) - 1
            self.env[p.name] = Mem(v, sty, [], sty, "constant", al, idx); self.pointer_args.append((idx, "buf"))
            loc = int(at["buffer"][0])
            mdin.append((idx, v, ("CBUF", sty, sz, al, loc, p.name)))
        elif ty[0] in ("sampler",): refuse("sampler parameters", p)
        else: refuse(f"parameter {p.name} of type {ty}", p)
    fn.args = arg_vals
    # the body
    self.retval = None
    for s in node.body.body: self.stmt(s)
    if ret[0] != "void":
        if self.retval is None: refuse("no return value", node)
        fn.do_ret(self.pack_ret(self.retval, ret))
    else: fn.do_ret()
    return self.finish(kind, ret, argdesc, mdin, arg_vals)


def _pack_ret(self, op, ty):
    if ty[0] == "struct": refuse("struct return", None)
    return op.val


def _finish(self, kind, ret, argdesc, mdin, arg_vals):
    ctx, fn = self.ctx, self.fn
    # parameter texts
    ptxt = []
    for i, (llty, _) in enumerate(argdesc):
        v = arg_vals[i]; t = girb.tstr(llty)
        info = [m for m in mdin if m[0] == i]
        spec = info[0][2] if info else None
        if isinstance(spec, tuple) and spec[0] == "TEX":
            ref = spec[1]
            self.g.rule("attrs.texture_arg")
            if self.f32_vector_built_from_undef():
                refuse("a float vector is built from scalars: whether Apple's attribute inference marks the texture argument readonly is not modelled")
            ptxt.append(f"{t} nocapture readonly %{i}" if ref.used <= {"sample", "read"} else f"{t} nocapture %{i}")
        elif isinstance(spec, tuple) and spec[0] == "CBUF":
            _, sty, sz, al, loc, nm = spec
            ptxt.append(f'{t} nocapture noundef readonly align {al} dereferenceable({sz}) "air-buffer-no-alias" %{i}')
        else: ptxt.append(f"{t} %{i}")
    def md_text(ins):
        parts = []
        for k, v in ins.attrs.get("md", []): parts.append(f"!{k} !{v}")
        return (", " + ", ".join(parts)) if parts else ""
    def callattr(ins): return msl.call_attr(ins.attrs["calleeattrs"]) if ins.attrs.get("calleeattrs") else ""
    girb.combine(fn)
    girb.dce(fn)
    body = girb.fn_text(fn, md_text, "", callattr=callattr)
    # function attributes
    flags = self.infer_flags()
    width = self.legal_width(ret, argdesc)
    rtxt = girb.tstr(fn.ret)
    text = f"{msl.cmt(flags)}\ndefine {rtxt} @{self.node.name}({', '.join(ptxt)}) local_unnamed_addr #FA {{\n" + "\n".join(body) + "\n}\n"
    ctx.func(text, flags, width)
    # Apple's order: the math declarations in first-use order, the texture sample declaration after them
    for name, (dtext, dflags, dcall) in decl_order(self.decls, self.slots): ctx.decl(name, dtext, dflags, dcall)
    # metadata of the entry
    outs, ins = [], []
    tn = T.type_name(ret)
    if kind == "fragment": outs.append(f'!{{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"{tn}"}}')
    for idx, v, spec in mdin:
        if isinstance(spec, str): ins.append(spec.replace("UNUSED", ', !"air.arg_unused"' if v.uses == 0 else ""))
        elif spec[0] == "TEX":
            ref, loc = spec[1], spec[2]
            access = {"sample": "air.sample", "read": "air.read", "write": "air.write", "read_write": "air.read_write"}[ref.ty[3]]
            ins.append(f'!{{i32 {idx}, !"air.texture", !"air.location_index", i32 {loc}, i32 1, !"{access}", !"air.arg_type_name", !"texture2d<{ref.ty[2][0]}, {ref.ty[3]}>", !"air.arg_name", !"{ref.name}"}}')
        elif spec[0] == "CBUF":
            _, sty, sz, al, loc, nm = spec
            mem = []
            for i, (fname, fty, _a) in enumerate(self.sema.structs[sty[1]]):
                fs, fa = T.size_align(fty, self.sema); mem.append(f'i32 {self.offset_of(sty, i)}, i32 {fs}, i32 0, !"{T.type_name(fty)}", !"{fname}"')
            sti = ctx.md.node("!{" + ", ".join(mem) + "}")
            ins.append(f'!{{i32 {idx}, !"air.buffer", !"air.buffer_size", i32 {sz}, !"air.location_index", i32 {loc}, i32 1, !"air.read", !"air.address_space", i32 2, '
                       f'!"air.struct_type_info", !{sti}, !"air.arg_type_size", i32 {sz}, !"air.arg_type_align_size", i32 {al}, !"air.arg_type_name", !"{sty[1]}", !"air.arg_name", !"{nm}"}}')
    fty = f"{girb.tstr(fn.ret)} ({', '.join(girb.tstr(a[0]) for a in argdesc)})*"
    msl.entry(ctx, "air." + kind, self.node.name, fty, outs, ins)


def _f32_vector_built_from_undef(self):
    for b in self.fn.blocks:
        for i in b.insts:
            if i.op == "insertelement" and i.ty[2] == girb.FLOAT and i.ops[0].is_const and i.ops[0].data[0] in ("undef", "poison"): return True
    return False


FnGen.f32_vector_built_from_undef = _f32_vector_built_from_undef


def _infer_flags(self):
    """Function attributes the way LLVM's inference leaves them for the Apple dialect."""
    fl = {"mustprogress", "nofree", "nounwind", "willreturn"}
    calls = [i for b in self.fn.blocks for i in b.insts if i.op == "call"]
    if not calls: fl |= {"nosync", "norecurse"}
    else:
        if all("nosync" in (c.attrs.get("flags") or "") for c in calls): fl.add("nosync")
    if any(("convergent" in (c.attrs.get("flags") or "")) for c in calls): fl.add("convergent")
    loads = any(i.op == "load" for b in self.fn.blocks for i in b.insts); stores = any(i.op == "store" for b in self.fn.blocks for i in b.insts)
    reads_mem = loads or any("readonly" in (c.attrs.get("flags") or "") for c in calls)
    if stores: pass
    elif reads_mem: fl.add("readonly")
    else: fl.add("readnone")
    if reads_mem and not stores: fl.add("argmemonly")
    return " ".join(sorted(fl))


def _legal_width(self, ret, argdesc):
    w = 0
    def vw(t):
        if t[0] == "vec": return t[1] * {"half": 16, "float": 32, "int": 32}.get(t[2][0], 32)
        return 0
    w = max([vw(a[0]) for a in argdesc] + [vw(self.fn.ret)])
    for b in self.fn.blocks:
        for i in b.insts:
            if i.op == "call":
                for o in i.ops: w = max(w, vw(o.ty))
    return w


FnGen.lower = _lower_entry
FnGen.pack_ret = _pack_ret
FnGen.finish = _finish
FnGen.infer_flags = _infer_flags
FnGen.legal_width = _legal_width


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# driver
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def prepare(path, include_dirs=(), defines=None, platform="macosx", src=None):
    text = mslpp.preprocess(path, include_dirs, defines, platform)
    return mslast.parse(text)


def lower_module(source_ast, platform, src, strict=True):
    g = Gen(source_ast, platform, src, strict)
    ctx = g.ctx
    entries = []
    for name, fs in g.funcs.items():
        for f in fs:
            if any(q in ("kernel", "vertex", "fragment", "mesh", "object") for q in f.quals): entries.append(f)
    if not entries: refuse("no kernel, vertex or fragment function")
    for f in entries:
        FnGen(g, f).lower(g)
        ctx.items += ctx.pending; ctx.pending = []
    if g.samplers:
        for i, st in enumerate(g.samplers):
            name = "__air_sampler_state" + (f".{i}" if i else "")
            ctx.globals.append(f"@{name} = internal addrspace(2) constant [2 x i64] [i64 {st[0]}, i64 {st[1]}], align 8")
        ctx.sampler_md = [ctx.md.node(f'!{{!"air.sampler_state", [2 x i64] addrspace(2)* @{"__air_sampler_state" + (f".{i}" if i else "")}}}') for i in range(len(g.samplers))]
    return msl.assemble(ctx), g


def to_text(path, platform="macosx", include_dirs=(), defines=None, strict=True):
    ast = prepare(path, include_dirs, defines, platform)
    return lower_module(ast, platform, os.path.basename(path), strict)[0]


def decl_order(decls, slots):
    return sorted(decls.items(), key=lambda kv: slots.get(kv[0], 0))


def source_key(path, include_dirs=(), defines=None, platform="macosx"):
    import hashlib
    p = platform.rstrip("27")
    return p + ":" + hashlib.sha256(mslpp.preprocess(path, include_dirs, defines, p).encode()).hexdigest()


def compile_native(path, platform="macosx", include_dirs=(), defines=None, strict=True, used=None):
    """(air, metallib) with no Apple tool: general lowering -> llir -> bcw -> metal.pack_multi (strict: only verified rules)."""
    import bcw, llir, hashlib
    ast = prepare(path, include_dirs, defines, platform)
    text, g = lower_module(ast, platform, os.path.basename(path), strict)
    if used is not None: used.update(g.rules_used)
    if strict:   # the gate: only a source whose output was compared byte-for-byte with Xcode 26.0 and 27.0 (scripts/appletools/gate540.py) is compiled
        key = source_key(path, include_dirs, defines, platform)
        try: ok = key in json.load(open(VERIFIED_FILES))
        except OSError: ok = False
        if not ok: refuse("the output for this source has not been compared byte-for-byte with Xcode 26.0 and 27.0")
    producer = metal.PLATFORM[platform]["xver"].decode(); funcs = []
    for name, ftype in bcw.entries(llir.parse(text)):
        top, w = bcw.compile_entry(llir.parse(text), name, producer)
        funcs.append({"name": name, "type": ftype, "bitcode": bcw.fix_and_write(top, w), "consts": g.ctx.fc_users.get(name)})
    return metal.wrap(bcw.air_bitcode(text, producer)), metal.pack_multi(funcs, platform)


if __name__ == "__main__":
    a = sys.argv[1:]
    incs, defs = [], {}
    while "-I" in a: i = a.index("-I"); incs.append(a[i + 1]); del a[i:i + 2]
    try:
        if a[:1] == ["text"]: sys.stdout.write(to_text(a[1], a[2] if len(a) > 2 else "macosx", incs, defs, strict=False))
        else: sys.exit(__doc__)
    except (Unsupported, mslast.ParseError) as e:
        print(f"gen: {e}", file=sys.stderr); sys.exit(2)
