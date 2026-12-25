"""An SSA builder for the general front end (4.INIX-540): values are created already in the form LLVM's -O2 leaves them.

`Fn` holds basic blocks of `Inst`; `Fn.emit` returns a `Val`. Creation applies the folds instcombine and GVN would have applied (constant folding, identity and neutral elements under fast
math, operand order by complexity, splat and shuffle canonical forms, CSE of pure instructions and of loads from read-only memory). `Fn.text()` prints Apple's typed-pointer dialect.

Types are llir tuples: ("float",) ("half",) ("int", w) ("vec", n, elt) ("ptr", pointee, addrspace) ("named", name) ("array", n, elt) ("struct", elts, packed) ("void",).
"""
import os, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import llir, metal
from llir import Const

Unsupported = metal.Unsupported
FLOAT, HALF, VOID = llir.FLOAT, llir.HALF, llir.VOID
I1, I8, I16, I32, I64 = (llir.T_int(w) for w in (1, 8, 16, 32, 64))


def vec(n, t): return llir.T_vec(n, t)
def ptr(t, a=0): return llir.T_ptr(t, a)


def tstr(t):
    k = t[0]
    if k == "void": return "void"
    if k == "float": return "float"
    if k == "half": return "half"
    if k == "int": return f"i{t[1]}"
    if k == "vec": return f"<{t[1]} x {tstr(t[2])}>"
    if k == "array": return f"[{t[1]} x {tstr(t[2])}]"
    if k == "ptr": return f"{tstr(t[1])} addrspace({t[2]})*" if t[2] else f"{tstr(t[1])}*"
    if k == "named": return f"%{t[1]}" if t[1].startswith("struct") and "." not in t[1][:6] or True else t[1]
    if k == "struct": return "{ " + ", ".join(tstr(e) for e in t[1]) + " }"
    if k == "fn": return f"{tstr(t[1])} ({', '.join(tstr(p) for p in t[2])})"
    raise Unsupported(f"type {t}")


def half_bits(v): return struct.unpack("<H", struct.pack("<e", v))[0]


def fconst(t, v):
    """A floating-point constant as LLVM prints it."""
    if t == HALF: return f"0xH{half_bits(v):04X}"
    if t == FLOAT:
        d = struct.unpack("<d", struct.pack("<d", v))[0]
        if struct.unpack("<f", struct.pack("<f", v))[0] != v: raise Unsupported(f"float constant {v} not representable")
        return "%.6e" % v if float("%.6e" % v) == v else "0x%016X" % struct.unpack("<Q", struct.pack("<d", v))[0]
    raise Unsupported(f"floating constant of type {t}")


class Val:
    __slots__ = ("ty", "kind", "data", "inst", "name", "uses")
    def __init__(self, ty, kind, data=None, inst=None): self.ty, self.kind, self.data, self.inst, self.name, self.uses = ty, kind, data, inst, None, 0
    def __repr__(self): return f"Val({self.kind},{tstr(self.ty)},{self.data})"

    @property
    def is_const(self): return self.kind == "const"


class Inst:
    __slots__ = ("op", "ty", "ops", "attrs", "val", "bb")
    def __init__(self, op, ty, ops, attrs=None): self.op, self.ty, self.ops, self.attrs, self.val, self.bb = op, ty, list(ops), attrs or {}, None, None


def const_int(t, v): return Val(t, "const", ("int", v))
def const_fp(t, v): return Val(t, "const", ("fp", v))
def const_undef(t, poison=False): return Val(t, "const", ("poison" if poison else "undef",))
def const_zero(t): return Val(t, "const", ("zero",))
def const_vec(t, elems): return Val(t, "const", ("vec", tuple(elems)))


def cval(v):
    """A python scalar for a scalar constant, else None."""
    if not v.is_const: return None
    k = v.data[0]
    if k in ("int", "fp"): return v.data[1]
    if k == "zero" and v.ty[0] in ("int",): return 0
    if k == "zero" and v.ty in (FLOAT, HALF): return 0.0
    return None


def splat_of(v):
    """The scalar if V is a splat constant vector."""
    if not v.is_const or v.ty[0] != "vec": return None
    k = v.data[0]
    elt = v.ty[2]
    if k == "zero": return const_zero(elt)
    if k == "vec":
        e = v.data[1]
        if all(x.data == e[0].data for x in e): return e[0]
    return None


class Block:
    def __init__(self, idx): self.idx, self.insts, self.preds = idx, [], []
    def term(self): return self.insts[-1] if self.insts and self.insts[-1].op in ("br", "condbr", "ret") else None


class Fn:
    def __init__(self, name, ret, params, ptys):
        self.name, self.ret, self.params, self.blocks = name, ret, params, [Block(0)]
        self.cur = self.blocks[0]
        self.cse = {}            # key -> Val
        self.args = []

    def new_block(self):
        b = Block(len(self.blocks)); self.blocks.append(b); return b

    # ---- raw emission ----
    def raw(self, op, ty, ops, attrs=None, key=None):
        if key is not None and key in self.cse: return self.cse[key]
        ins = Inst(op, ty, ops, attrs); ins.bb = self.cur
        v = Val(ty, "inst", inst=ins) if ty != VOID else None
        ins.val = v
        if getattr(self, "ins_at", None) is not None: self.cur.insts.insert(self.ins_at, ins); self.ins_at += 1
        else: self.cur.insts.append(ins)
        for o in ops:
            if isinstance(o, Val): o.uses += 1
        if key is not None and v is not None: self.cse[key] = v
        return v

    def mark(self): return len(self.cur.insts)

    def vid(self, v):
        return id(v)

    def ck(self, v):
        """A hashable identity for CSE: constants by value, instructions by object."""
        if v.is_const: return ("c", tstr(v.ty), repr(v.data))
        return ("v", id(v))

    # ---- complexity (InstCombiner::getComplexity) ----
    def complexity(self, v):
        if v.kind == "inst":
            return 3 if v.inst.op in ("zext", "sext", "trunc", "fptrunc", "fpext", "bitcast", "sitofp", "uitofp", "fptosi", "fptoui") else 4
        if v.kind == "arg": return 3
        if v.kind == "const": return 0
        return 2

    @staticmethod
    def is_splat(v):
        return v.kind == "inst" and v.inst.op == "shufflevector" and all(m == 0 for m in v.inst.attrs["mask"]) and v.inst.ops[0].kind == "inst" and v.inst.ops[0].inst.op == "insertelement"

    # ---- arithmetic ----
    FLOAT_OPS = ("fadd", "fsub", "fmul", "fdiv", "frem")

    def binop(self, op, a, b, fast=True, nsw=False):
        t = a.ty
        fl = ("fast" if fast and op in self.FLOAT_OPS else None)
        comm = op in ("fadd", "fmul", "add", "mul", "and", "or", "xor")
        # constant folding of scalars and splats
        ca, cb = cval(a), cval(b)
        if ca is not None and cb is not None:
            r = self.fold(op, t, ca, cb)
            if r is not None: return const_int(t, r) if t[0] == "int" else const_fp(t, r)
        sa, sb = splat_of(a), splat_of(b)
        if sa is not None and sb is not None:
            x, y = cval(sa), cval(sb)
            if x is not None and y is not None:
                r = self.fold(op, t[2], x, y)
                if r is not None:
                    e = const_int(t[2], r) if t[2][0] == "int" else const_fp(t[2], r)
                    return const_vec(t, [e] * t[1])
        # neutral elements (fast-math: x*1, x+0 (with nsz), x/1)
        one = lambda v: (cval(v) == 1.0) or (splat_of(v) is not None and cval(splat_of(v)) == 1.0)
        zero = lambda v: (cval(v) == 0 and v.is_const and v.data[0] != "fp") or (v.is_const and cval(v) == 0.0) or (splat_of(v) is not None and cval(splat_of(v)) == 0)
        if op == "fmul" and one(b): return a
        if op == "fmul" and one(a): return b
        if op == "fdiv" and one(b): return a
        if op in ("fadd", "fsub") and zero(b) and fl: return a
        if op == "fadd" and zero(a) and fl: return b
        if comm and self.complexity(a) < self.complexity(b): a, b = b, a
        elif comm and a.ty[0] == "vec" and self.is_splat(b) and not self.is_splat(a): a, b = b, a      # InstCombine leaves the splat of a scalar first
        key = (op, tstr(t), self.ck(a), self.ck(b), fl, nsw)
        attrs = {"fast": fl, "nsw": nsw}
        return self.raw(op, t, [a, b], attrs, key)

    @staticmethod
    def fold(op, t, x, y):
        try:
            if op == "fadd": r = x + y
            elif op == "fsub": r = x - y
            elif op == "fmul": r = x * y
            elif op == "fdiv": r = x / y
            elif op == "add": r = x + y
            elif op == "sub": r = x - y
            elif op == "mul": r = x * y
            else: return None
        except ZeroDivisionError: return None
        if t == HALF:
            import struct as s
            try: r = s.unpack("<e", s.pack("<e", r))[0]
            except OverflowError: return None
        elif t == FLOAT:
            import struct as s
            try: r = s.unpack("<f", s.pack("<f", r))[0]
            except OverflowError: return None
        return r

    def cast(self, op, v, ty):
        c = cval(v)
        if c is not None and v.is_const and v.data[0] in ("fp", "int"):
            if op in ("fptrunc", "fpext") and ty in (FLOAT, HALF):
                r = self.fold("fadd", ty, c, 0.0)
                if r is not None and (ty != HALF or r == c or True): return const_fp(ty, r)
            if op == "sitofp": return const_fp(ty, float(c))
        if v.ty == ty: return v
        return self.raw(op, ty, [v], {}, (op, tstr(ty), self.ck(v)))

    # ---- vectors ----
    def mkconst(self, t, els):
        if all(e.is_const and e.data[0] in ("int", "fp", "zero") and cval(e) == 0 and str(cval(e))[0] != "-" for e in els): return const_zero(t)
        return const_vec(t, els)

    def splat(self, v, n):
        """The canonical splat: insertelement poison, v, 0 ; shufflevector zeroinitializer."""
        if v.is_const and v.data[0] in ("int", "fp"): return self.mkconst(vec(n, v.ty), [v] * n)
        t = vec(n, v.ty)
        if v.kind == "inst" and v.inst.op == "extractelement" and cval(v.inst.ops[1]) is not None and v.inst.ops[0].ty[0] == "vec":   # InstCombine: a splat of one lane is a shuffle of the source
            src = v.inst.ops[0]; c = cval(v.inst.ops[1])
            return self.raw("shufflevector", t, [src, const_undef(src.ty)], {"mask": [c] * n}, ("sv", self.ck(src), "undef", tuple([c] * n)))
        ins = self.raw("insertelement", t, [const_undef(t, True), v, const_int(I64, 0)], {}, ("ie", tstr(t), self.ck(v), "poison"))
        return self.raw("shufflevector", t, [ins, const_undef(t, True)], {"mask": [0] * n}, ("sv", self.ck(ins), "zero", n))

    def shuffle(self, a, b, mask, ty=None, widen=False):
        """shufflevector a, b, mask with the identity and constant folds."""
        n = a.ty[1]
        if b is None: b = const_undef(a.ty, True)
        if mask == list(range(n)) and len(mask) == n and (b.is_const): return a
        rt = vec(len(mask), a.ty[2])
        if widen: b = const_undef(a.ty, True)
        if a.is_const and a.data[0] == "vec" and b.is_const:
            elems = []
            for m in mask:
                if m is None: elems.append(const_undef(a.ty[2], True))
                else: elems.append(a.data[1][m] if m < n else b.data[1][m - n] if b.data[0] == "vec" else const_undef(a.ty[2], True))
            return const_vec(rt, elems)
        # shuffle of shuffle with a poison second operand composes
        if a.kind == "inst" and a.inst.op == "shufflevector" and b.is_const and a.inst.ops[1].is_const:
            inner = a.inst.attrs["mask"]
            if all(m is None or (m < len(inner) and inner[m] is not None and inner[m] < a.inst.ops[0].ty[1]) for m in mask):
                return self.shuffle(a.inst.ops[0], None, [None if m is None else inner[m] for m in mask])
        return self.raw("shufflevector", rt, [a, b], {"mask": list(mask)}, ("sv", self.ck(a), self.ck(b), tuple(mask)))

    def extract(self, v, i):
        if v.is_const and v.data[0] == "vec": return v.data[1][i]
        if v.kind == "inst" and v.inst.op == "insertelement" and cval(v.inst.ops[2]) is not None:
            if cval(v.inst.ops[2]) == i: return v.inst.ops[1]
        if v.kind == "inst" and v.inst.op == "shufflevector":
            m = v.inst.attrs["mask"][i]; src, other = v.inst.ops
            if m is not None:
                n = src.ty[1]
                return self.extract(src if m < n else other, m % n) if (m < n or not other.is_const) else self.raw("extractelement", v.ty[2], [v, const_int(I64, i)], {}, ("ee", self.ck(v), i))
        return self.raw("extractelement", v.ty[2], [v, const_int(I64, i)], {}, ("ee", self.ck(v), i))

    def insert(self, vec_, v, i):
        # constant vector with a constant element: fold to a constant vector
        if vec_.is_const and v.is_const and v.data[0] in ("int", "fp") and vec_.data[0] in ("undef", "poison", "zero", "vec"):
            elt = vec_.ty[2]; n = vec_.ty[1]
            els = list(vec_.data[1]) if vec_.data[0] == "vec" else [const_zero(elt) if vec_.data[0] == "zero" else const_undef(elt, vec_.data[0] == "poison")] * n
            els[i] = v
            return self.mkconst(vec_.ty, els)
        # insertelement (shuffle X, poison, <0..n-1 with an undef lane i>), v, i  ==>  insertelement X, v, i
        if vec_.kind == "inst" and vec_.inst.op == "shufflevector" and vec_.inst.ops[1].is_const and vec_.inst.ops[0].ty == vec_.ty:
            mk = vec_.inst.attrs["mask"]
            if all(m == j for j, m in enumerate(mk) if j != i) and mk[i] is None: vec_ = vec_.inst.ops[0]
        # insertelement vec, (extractelement src, k), i  ==>  shufflevector vec, src, (identity with lane i from src[k])   (InstCombine collectShuffleElements)
        if (not vec_.is_const and v.kind == "inst" and v.inst.op == "extractelement" and v.inst.ops[0].ty == vec_.ty and cval(v.inst.ops[1]) is not None):
            src = v.inst.ops[0]; n = vec_.ty[1]; mask = list(range(n)); mask[i] = n + cval(v.inst.ops[1])
            return self.raw("shufflevector", vec_.ty, [vec_, src], {"mask": mask}, ("sv", self.ck(vec_), self.ck(src), tuple(mask)))
        return self.raw("insertelement", vec_.ty, [vec_, v, const_int(I64, i)], {}, ("ie", tstr(vec_.ty), self.ck(vec_), self.ck(v), i))

    # ---- memory ----
    def gep(self, base, src_ty, idx, inbounds=True):
        res = self.gep_result(base.ty, src_ty, idx)
        return self.raw("getelementptr", res, [base] + idx, {"src": src_ty, "inbounds": inbounds}, ("gep", self.ck(base), tuple(self.ck(i) for i in idx)))

    def gep_result(self, pty, src_ty, idx):
        t = src_ty
        for i in idx[1:]:
            if t[0] == "named": t = self.structs[t[1]]
            t = t[1][cval(i)] if t[0] == "struct" else t[2]
        return ptr(t, pty[2])

    structs = {}

    def load(self, p, align, md=None, readonly_memory=False):
        t = p.ty[1]
        key = ("load", self.ck(p), tstr(t)) if readonly_memory else None
        return self.raw("load", t, [p], {"align": align, "md": md or []}, key)

    def store(self, v, p, align, md=None):
        return self.raw("store", VOID, [v, p], {"align": align, "md": md or []})

    # ---- calls ----
    def call(self, name, ret, args, attr_flags, callee_attrs, fast=False, md=None, key=None, pure=True):
        return self.raw("call", ret, list(args), {"callee": name, "flags": attr_flags, "fast": fast, "md": md or [], "calleeattrs": callee_attrs}, key if pure else None)

    def select(self, c, a, b):
        if a is b: return a
        return self.raw("select", a.ty, [c, a, b], {}, ("sel", self.ck(c), self.ck(a), self.ck(b)))

    def cmp(self, pred, a, b, fast=True, fp=True):
        t = I1 if a.ty[0] != "vec" else vec(a.ty[1], I1)
        return self.raw("fcmp" if fp else "icmp", t, [a, b], {"pred": pred, "fast": fast and fp}, ("cmp", pred, self.ck(a), self.ck(b)))

    def do_ret(self, v=None):
        return self.raw("ret", VOID, [v] if v is not None else [])


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# printing (Apple's typed-pointer dialect, as metal-opt -S writes it)
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def cstr(v, with_type=True):
    """A constant operand."""
    t = v.ty; k = v.data[0]
    if k == "int":
        s = ("true" if v.data[1] else "false") if t == I1 else str(v.data[1])
    elif k == "fp": s = fconst(t, v.data[1])
    elif k == "zero":
        s = "zeroinitializer" if t[0] in ("vec", "array", "named") else ("0" if t[0] == "int" else "null" if t[0] == "ptr" else fconst(t, 0.0))
    elif k == "undef": s = "undef"
    elif k == "poison": s = "poison"
    elif k == "vec": s = "<" + ", ".join(cstr(e) for e in v.data[1]) + ">"
    elif k == "global": s = f"@{v.data[1]}"
    elif k == "bitcast": s = f"bitcast ({tstr(v.data[3])} @{v.data[1]} to {tstr(t)})"
    else: raise Unsupported(f"constant {v.data}")
    return f"{tstr(t)} {s}" if with_type else s


def oname(v, with_type=True):
    if v.is_const: return cstr(v, with_type)
    return f"{tstr(v.ty)} %{v.name}" if with_type else f"%{v.name}"


def fn_text(fn, md_text, flags_text, attr_marker="#FA", callattr=lambda inst: ""):
    """The function body text. `md_text(inst)` returns the ", !x !y" suffix for an instruction; names are assigned here."""
    n = len(fn.args)
    for i, a in enumerate(fn.args): a.name = str(i)
    out = []
    # number values: args, then per block: label (if not the entry... the entry block takes a number too), then instructions
    cnt = n
    for b in fn.blocks:
        b.label = cnt; cnt += 1
        for ins in b.insts:
            if ins.val is not None: ins.val.name = str(cnt); cnt += 1
    for bi, b in enumerate(fn.blocks):
        if bi:
            preds = ", ".join(f"%{p.label}" for p in b.preds)
            out.append(""); out.append(f"{b.label}:{' ' * (48 - len(str(b.label)))}; preds = {preds}")
        for ins in b.insts: out.append("  " + inst_text(ins, md_text, callattr))
    return out


def inst_text(ins, md_text, callattr):
    op = ins.op; r = f"%{ins.val.name} = " if ins.val is not None else ""
    O = ins.ops
    fast = " fast" if ins.attrs.get("fast") else ""
    md = md_text(ins)
    if op in ("fadd", "fsub", "fmul", "fdiv", "frem", "add", "sub", "mul", "sdiv", "udiv", "and", "or", "xor", "shl", "lshr", "ashr"):
        nsw = " nsw" if ins.attrs.get("nsw") else ""
        return f"{r}{op}{fast}{nsw} {tstr(ins.ty)} {oname(O[0], False)}, {oname(O[1], False)}"
    if op in ("fcmp", "icmp"): return f"{r}{op}{fast} {ins.attrs['pred']} {tstr(O[0].ty)} {oname(O[0], False)}, {oname(O[1], False)}"
    if op == "select": return f"{r}select{fast} {oname(O[0])}, {oname(O[1])}, {oname(O[2])}"
    if op in ("fptrunc", "fpext", "zext", "sext", "trunc", "bitcast", "sitofp", "uitofp", "fptosi", "fptoui"): return f"{r}{op} {oname(O[0])} to {tstr(ins.ty)}"
    if op == "getelementptr": return f"{r}getelementptr {'inbounds ' if ins.attrs.get('inbounds') else ''}{tstr(ins.attrs['src'])}, " + ", ".join(oname(o) for o in O)
    if op == "load": return f"{r}load {tstr(ins.ty)}, {oname(O[0])}, align {ins.attrs['align']}{md}"
    if op == "store": return f"store {oname(O[0])}, {oname(O[1])}, align {ins.attrs['align']}{md}"
    if op == "extractelement": return f"{r}extractelement {oname(O[0])}, {oname(O[1])}"
    if op == "insertelement": return f"{r}insertelement {oname(O[0])}, {oname(O[1])}, {oname(O[2])}"
    if op == "shufflevector":
        m = ins.attrs["mask"]
        mt = vec(len(m), I32)
        ms = "<" + ", ".join("i32 undef" if x is None else f"i32 {x}" for x in m) + ">" if any(x is not None for x in m) or True else "undef"
        if all(x == 0 for x in m): ms = "zeroinitializer"
        return f"{r}shufflevector {oname(O[0])}, {oname(O[1])}, {tstr(mt)} {ms}"
    if op == "extractvalue": return f"{r}extractvalue {oname(O[0])}, {ins.attrs['idx']}"
    if op == "insertvalue": return f"{r}insertvalue {oname(O[0])}, {oname(O[1])}, {ins.attrs['idx']}"
    if op == "phi": return f"{r}phi {tstr(ins.ty)} " + ", ".join(f"[ {oname(v, False)}, %{b.label} ]" for v, b in ins.attrs["incoming"])
    if op == "call":
        fastc = " fast" if ins.attrs.get("fast") else ""
        args = ", ".join(oname(a) if not ins.attrs.get("argtext") else ins.attrs["argtext"][i] + " " + oname(a, False) for i, a in enumerate(O))
        return f"{r}tail call{fastc} {tstr(ins.ty) if ins.ty != VOID else 'void'} @{ins.attrs['callee']}({args}) {callattr(ins)}{md}"
    if op == "br": return f"br label %{ins.attrs['target'].label}"
    if op == "condbr": return f"br {oname(O[0])}, label %{ins.attrs['then'].label}, label %{ins.attrs['else'].label}"
    if op == "ret": return "ret void" if not O else f"ret {oname(O[0])}"
    raise Unsupported(f"printing {op}")


def dce(fn):
    """Remove instructions without uses and without effects, to a fixpoint (GVN/ADCE)."""
    pure = ("fadd", "fsub", "fmul", "fdiv", "frem", "add", "sub", "mul", "sdiv", "udiv", "and", "or", "xor", "shl", "lshr", "ashr", "fcmp", "icmp", "select", "fptrunc", "fpext", "zext", "sext",
            "trunc", "bitcast", "sitofp", "uitofp", "fptosi", "fptoui", "getelementptr", "load", "extractelement", "insertelement", "shufflevector", "extractvalue", "insertvalue", "phi", "fneg")
    changed = True
    while changed:
        changed = False
        uses = {}
        for b in fn.blocks:
            for ins in b.insts:
                for o in ins.ops:
                    if isinstance(o, Val) and o.kind == "inst": uses[id(o)] = uses.get(id(o), 0) + 1
                for v, _b in ins.attrs.get("incoming", []): 
                    if isinstance(v, Val) and v.kind == "inst": uses[id(v)] = uses.get(id(v), 0) + 1
        for b in fn.blocks:
            keep = []
            for ins in b.insts:
                dead = ins.val is not None and uses.get(id(ins.val), 0) == 0 and (ins.op in pure or (ins.op == "call" and ins.attrs.get("pure")))
                if dead: changed = True
                else: keep.append(ins)
            b.insts = keep
    for a in fn.args: a.uses = 0
    for b in fn.blocks:
        for ins in b.insts:
            for o in ins.ops:
                if isinstance(o, Val) and o.kind == "arg": o.uses += 1


def recount(fn):
    for b in fn.blocks:
        for ins in b.insts:
            if ins.val is not None: ins.val.uses = 0
    for a in fn.args: a.uses = 0
    for b in fn.blocks:
        for ins in b.insts:
            for o in ins.ops:
                if isinstance(o, Val) and o.kind in ("inst", "arg"): o.uses += 1
            for v, _b in ins.attrs.get("incoming", []):
                if isinstance(v, Val) and v.kind in ("inst", "arg"): v.uses += 1


def replace_all(fn, old, new):
    for b in fn.blocks:
        for ins in b.insts:
            ins.ops = [new if o is old else o for o in ins.ops]
            if "incoming" in ins.attrs: ins.attrs["incoming"] = [(new if v is old else v, bb) for v, bb in ins.attrs["incoming"]]


def combine(fn):
    """The instcombine rules that depend on final use counts."""
    changed = True
    while changed:
        changed = False
        recount(fn)
        for b in fn.blocks:
            for k, ins in enumerate(b.insts):
                if ins.op == "shufflevector" and ins.ops[1].is_const and ins.ops[0].kind == "inst" and ins.ops[0].inst.op == "shufflevector" and ins.ops[0].uses == 1 and ins.ops[0].inst.ops[1].is_const:
                    inner = ins.ops[0].inst.attrs["mask"]; outer = ins.attrs["mask"]
                    if all(m is None or (m < len(inner) and inner[m] is not None) for m in outer):
                        ins.attrs["mask"] = [None if m is None else inner[m] for m in outer]; ins.ops[0] = ins.ops[0].inst.ops[0]; changed = True; break
                if ins.op == "shufflevector" and not ins.ops[1].is_const and ins.ops[0].kind == "inst" and ins.ops[0].inst.op == "shufflevector" and ins.ops[0].uses == 1 and ins.ops[0].inst.ops[1].is_const:
                    inner = ins.ops[0].inst.attrs["mask"]; outer = ins.attrs["mask"]; X = ins.ops[0].inst.ops[0]; n0 = len(inner)
                    if X.ty == ins.ops[1].ty and len(X.ty) > 1 and X.ty[1] == n0 and all(m is None or m >= n0 or inner[m] is not None for m in outer):
                        ins.attrs["mask"] = [None if m is None else (inner[m] if m < n0 else m) for m in outer]; ins.ops[0] = X; changed = True; break
                if ins.op == "fadd" and len(ins.ops) == 2 and ins.attrs.get("fast"):
                    x, y = ins.ops
                    if (x.kind == "inst" and y.kind == "inst" and x.inst.op == "fmul" and y.inst.op == "fmul" and x.uses == 1 and y.uses == 1):
                        # A*B + A*C  ==>  (B + C) * A   (fast-math factorisation; the new sum puts a splat first)
                        xa, xb = x.inst.ops; ya, yb = y.inst.ops
                        common = None
                        for ca in (xa, xb):
                            for cb in (ya, yb):
                                if ca is cb: common = ca
                        if common is not None:
                            B = xb if xa is common else xa; C = yb if ya is common else ya
                            if B.ty == C.ty == common.ty:
                                cx = Inst("fadd", ins.ty, [C, B] if Fn.is_splat(C) and not Fn.is_splat(B) else [B, C], {"fast": "fast"}); cx.bb = b; cx.val = Val(ins.ty, "inst", inst=cx)
                                cm = Inst("fmul", ins.ty, [cx.val, common], {"fast": "fast"}); cm.bb = b; cm.val = Val(ins.ty, "inst", inst=cm)
                                pos = b.insts.index(ins); b.insts[pos:pos + 1] = [cx, cm]; replace_all(fn, ins.val, cm.val); changed = True; break
                if ins.op in Fn.FLOAT_OPS + ("add", "sub", "mul") and ins.ty[0] == "vec" and len(ins.ops) == 2:
                    x, y = ins.ops
                    if (x.kind == "inst" and y.kind == "inst" and x.inst.op == "shufflevector" and y.inst.op == "shufflevector" and x.uses == 1 and y.uses == 1
                            and x.inst.attrs["mask"] == y.inst.attrs["mask"] and x.inst.ops[0].ty == y.inst.ops[0].ty and x.inst.ops[1].is_const and y.inst.ops[1].is_const
                            and x.inst.ops[0].ty[1] >= len(x.inst.attrs["mask"])):
                        # binop (shuffle X, M), (shuffle Y, M)  ==>  shuffle (binop X, Y), M
                        nb = Inst(ins.op, x.inst.ops[0].ty, [x.inst.ops[0], y.inst.ops[0]], dict(ins.attrs)); nb.bb = b; nb.val = Val(nb.ty, "inst", inst=nb)
                        ns = Inst("shufflevector", ins.ty, [nb.val, x.inst.ops[1]], {"mask": list(x.inst.attrs["mask"])}); ns.bb = b; ns.val = Val(ns.ty, "inst", inst=ns)
                        pos = b.insts.index(ins)
                        b.insts[pos:pos + 1] = [nb, ns]
                        replace_all(fn, ins.val, ns.val)
                        changed = True
                        break
            if changed: break
        if changed: dce(fn)

