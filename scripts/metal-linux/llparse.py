"""Reader for the LLVM IR text that llvm-dis (LLVM 17 or newer, opaque pointers) prints for one AIR function module (4.INIX-598). Standard library only.

It reads what an AIR module holds: named types, globals, function definitions and declarations, and metadata. Anything else raises ParseError.

Types are interned tuples:
  ("void",) ("int", w) ("half",) ("bfloat",) ("float",) ("double",) ("ptr", addrspace) ("vec", n, elt) ("array", n, elt) ("struct", (elts), packed) ("label",) ("meta",)
Named struct types are resolved to their body when the module is read (AIR has no recursive types).
Operands are ("local", name) ("global", name) ("const", ty, kind, val) where kind is int, fp, bool, null, undef, poison, zero, vec, array, struct, splat.
"""
import re, struct

class ParseError(Exception):
    pass


VOID, HALF, FLOAT, DOUBLE, LABEL, META = ("void",), ("half",), ("float",), ("double",), ("label",), ("meta",)

TOKEN = re.compile(r'''\s*(?:
    (?P<str>c?"(?:[^"\\]|\\.)*")|
    (?P<local>%(?:"(?:[^"\\]|\\.)*"|[-a-zA-Z$._0-9]+))|
    (?P<global>@(?:"(?:[^"\\]|\\.)*"|[-a-zA-Z$._0-9]+))|
    (?P<meta>!(?:[a-zA-Z$._0-9-]+|\{))|
    (?P<hash>\#[0-9]+)|
    (?P<fpspec>[-+](?:inf|qnan|snan|nan)(?:\(0x[0-9A-Fa-f]+\))?)|
    (?P<num>-?0x[0-9A-Fa-fKLMHR][0-9A-Fa-f]*|-?[0-9]+(?:\.[0-9]*)?(?:[eE][-+]?[0-9]+)?)|
    (?P<word>[a-zA-Z_][a-zA-Z0-9_.]*:?)|
    (?P<punct>\.\.\.|[{}\[\]()<>,=*:|])
)''', re.X)


def lex(s):
    out, i = [], 0
    s = s.rstrip()
    while i < len(s):
        if s[i].isspace():
            i += 1; continue
        if s[i] == ";": break
        m = TOKEN.match(s, i)
        if not m or m.end() == i: raise ParseError(f"cannot lex at {s[i:i + 40]!r}")
        kind = m.lastgroup; out.append((kind, m.group(kind))); i = m.end()
    return out


class TS:
    def __init__(self, toks): self.t, self.i = toks, 0
    def peek(self, k=0): return self.t[self.i + k] if self.i + k < len(self.t) else (None, None)
    def next(self):
        if self.i >= len(self.t): raise ParseError("unexpected end of line")
        self.i += 1; return self.t[self.i - 1]
    def eat(self, v):
        if self.peek()[1] == v: self.i += 1; return True
        return False
    def want(self, v):
        if not self.eat(v): raise ParseError(f"expected {v!r}, got {self.peek()[1]!r}")
    def done(self): return self.i >= len(self.t)


def unname(tok): return tok[1:].strip('"')


def double_bits_to_float(v):
    return struct.unpack("<d", struct.pack("<Q", v & 0xFFFFFFFFFFFFFFFF))[0]


FP_BITS = {"half": 16, "bfloat": 16, "float": 32, "double": 64}


def fp_literal(ty, v):
    """A float literal in any of llvm-dis's spellings: decimal; LLVM 17-22's hex (0x + double bits, 0xH half, 0xR bfloat); LLVM 23's f0x + the bits of the type itself;
    LLVM 23's +inf, -inf, +qnan, -qnan, +snan(0x..), +nan(0x..). NaN payloads are not kept (no AIR function seen needs one)."""
    k = ty[0]
    if v.startswith("f0x"):
        bits = int(v[3:], 16); w = FP_BITS[k]
        if bits >> w: raise ParseError(f"fp literal {v} wider than {k}")
        if k == "half": return struct.unpack("<e", struct.pack("<H", bits))[0]
        if k == "bfloat": return struct.unpack("<f", struct.pack("<I", bits << 16))[0]
        if k == "float": return struct.unpack("<f", struct.pack("<I", bits))[0]
        return double_bits_to_float(bits)
    if v[1:].startswith("inf"): return float(v[0] + "inf")
    if v[0] in "+-" and v[1:].split("(")[0] in ("qnan", "snan", "nan"): return float("nan")
    if v.startswith(("0x", "-0x")):
        neg = v.startswith("-"); h = v.lstrip("-")[2:]
        if h[0] in "KLMHR":
            if h[0] not in "HR": raise ParseError(f"unsupported fp literal {v}")
            bits = int(h[1:], 16)
            f = struct.unpack("<e", struct.pack("<H", bits))[0] if h[0] == "H" else struct.unpack("<f", struct.pack("<I", bits << 16))[0]
        else: f = double_bits_to_float(int(h, 16))
        return -f if neg else f
    return float(v)


class Module:
    def __init__(self):
        self.named = {}       # struct name -> type
        self.globals = {}     # name -> dict(ty, addrspace, init, attrs text, section, const)
        self.funcs = {}       # name -> Func
        self.decls = {}       # name -> (ret, [param types])
        self.md = {}          # id -> list of md items
        self.named_md = {}    # name -> [ids]
        self.triple = ""


class Func:
    def __init__(self, name, ret, params, linkage="external"):
        self.name, self.ret, self.params = name, ret, params  # params: [(ty, name)]
        self.linkage = linkage
        self.blocks = []      # [(label, [Inst])]


class Inst:
    __slots__ = ("res", "op", "ty", "args", "extra")
    def __init__(self, res, op, ty, args, extra=None): self.res, self.op, self.ty, self.args, self.extra = res, op, ty, args, extra or {}
    def __repr__(self): return f"Inst({self.res}={self.op} {self.ty} {self.args} {self.extra})"


RET_ATTRS = {"noundef", "zeroext", "signext", "inreg", "noalias", "nonnull", "fastcc", "spir_func"}
PARAM_ATTRS = {"noundef", "readonly", "writeonly", "readnone", "nocapture", "noalias", "nonnull", "zeroext", "signext", "inreg", "returned", "immarg", "nofree", "nest"}


class Parser:
    def __init__(self, mod): self.m = mod

    def ty(self, ts):
        k, v = ts.next()
        if v == "void": t = VOID
        elif v == "half": t = HALF
        elif v == "bfloat": t = ("bfloat",)
        elif v == "float": t = FLOAT
        elif v == "double": t = DOUBLE
        elif v == "label": t = LABEL
        elif v == "metadata": t = META
        elif v == "ptr":
            a = 0
            if ts.eat("addrspace"): ts.want("("); a = int(ts.next()[1]); ts.want(")")
            t = ("ptr", a)
        elif k == "word" and re.fullmatch(r"i[0-9]+", v): t = ("int", int(v[1:]))
        elif v == "<":
            if ts.peek()[1] == "{":
                ts.next(); t = self.struct_body(ts, True); ts.want(">")
            else:
                n = int(ts.next()[1]); ts.want("x"); e = self.ty(ts); ts.want(">"); t = ("vec", n, e)
        elif v == "[":
            n = int(ts.next()[1]); ts.want("x"); e = self.ty(ts); ts.want("]"); t = ("array", n, e)
        elif v == "{": t = self.struct_body(ts, False)
        elif k == "local":
            nm = unname(v)
            if nm not in self.m.named: raise ParseError(f"unknown type %{nm}")
            t = self.m.named[nm]
        else: raise ParseError(f"unknown type token {v!r}")
        while ts.peek()[1] == "(":  # function type (only seen in declarations of indirect calls)
            raise ParseError("function types are not supported")
        return t

    def struct_body(self, ts, packed):
        elts = []
        if ts.eat("}"): return ("struct", (), packed)
        while True:
            elts.append(self.ty(ts))
            if ts.eat("}"): break
            ts.want(",")
        return ("struct", tuple(elts), packed)

    def const(self, ts, ty):
        k, v = ts.peek()
        if v == "splat":
            ts.next(); ts.want("("); et = self.ty(ts); c = self.const(ts, et); ts.want(")"); return ("const", ty, "splat", c)
        ts.next()
        if v in ("true", "false"): return ("const", ty, "bool", v == "true")
        if v == "null": return ("const", ty, "null", None)
        if v == "undef": return ("const", ty, "undef", None)
        if v == "poison": return ("const", ty, "poison", None)
        if v == "zeroinitializer": return ("const", ty, "zero", None)
        if k == "global": return ("global", unname(v))
        if k == "num" and ty[0] == "int": return ("const", ty, "int", int(v, 0) if v.lstrip("-").startswith("0x") else int(v))
        if (k in ("num", "fpspec") or (k == "word" and re.fullmatch(r"f0x[0-9A-Fa-f]+", v))) and ty[0] in FP_BITS: return ("const", ty, "fp", fp_literal(ty, v))
        if k == "num":
            raise ParseError(f"number for type {ty}")
        if v == "<" and ts.peek()[1] == "{":   # 10.INIX-717: a packed struct constant <{ ... }>
            ts.next(); elems = []
            if not ts.eat("}"):
                while True:
                    et = self.ty(ts); elems.append(self.const(ts, et))
                    if ts.eat("}"): break
                    ts.want(",")
            ts.want(">")
            return ("const", ty, "struct", elems)
        if v == "<":
            elems = []
            while True:
                et = self.ty(ts); elems.append(self.const(ts, et))
                if ts.eat(">"): break
                ts.want(",")
            return ("const", ty, "vec", elems)
        if v == "[":
            elems = []
            if ts.eat("]"): return ("const", ty, "array", elems)
            while True:
                et = self.ty(ts); elems.append(self.const(ts, et))
                if ts.eat("]"): break
                ts.want(",")
            return ("const", ty, "array", elems)
        if v in ("{", "<{"):
            elems = []
            if ts.eat("}"): return ("const", ty, "struct", elems)
            while True:
                et = self.ty(ts); elems.append(self.const(ts, et))
                if ts.eat("}"): break
                ts.want(",")
            if v == "<{": ts.want(">")
            return ("const", ty, "struct", elems)
        if k == "str" and v.startswith("c"): return ("const", ty, "bytes", v)
        if v == "getelementptr" and ty[0] == "ptr":
            while ts.peek()[1] in ("inbounds", "nuw", "nusw"): ts.next()
            ts.want("(")
            src = self.ty(ts); ts.want(",")
            pt = self.ty(ts)
            if pt != ty: raise ParseError("constant getelementptr requires a matching pointer type")
            base = self.const(ts, pt)
            indices = []
            while ts.eat(","):
                it = self.ty(ts)
                index = self.const(ts, it)
                if it[0] != "int" or index[:3] != ("const", it, "int"):
                    raise ParseError("constant getelementptr requires constant integer indices")
                indices.append((it, index))
            ts.want(")")
            return ("gep", base, src, tuple(indices))
        if v in ("addrspacecast", "bitcast") and ts.peek()[1] == "(":   # a constant pointer cast (LLVM keeps them in @llvm.compiler.used): the pointer itself
            ts.want("("); st = self.ty(ts); inner = self.const(ts, st); ts.want("to"); self.ty(ts); ts.want(")")
            if st[0] != "ptr" or ty[0] != "ptr": raise ParseError(f"constant {v} of {st} to {ty}")
            return inner
        raise ParseError(f"unsupported constant {v!r}")

    def operand(self, ts, ty):
        k, v = ts.peek()
        if k == "local": ts.next(); return ("local", unname(v))
        if k == "meta":
            ts.next(); return ("md", v)
        return self.const(ts, ty)

    def skip_param_attrs(self, ts):
        """Skips the attributes of one parameter; returns whether one was `sret` (10.INIX-721: the call returns through that pointer)."""
        sret = False
        while True:
            k, v = ts.peek()
            if v in PARAM_ATTRS: ts.next(); continue
            if v in ("align", "dereferenceable", "dereferenceable_or_null"):
                ts.next()
                if ts.eat("("): ts.next(); ts.want(")")
                else: ts.next()
                continue
            if v == "captures": ts.next(); ts.want("("); [ts.next() for _ in iter(lambda: ts.peek()[1] == ")", True)]; ts.want(")"); continue
            if k == "str": ts.next(); (ts.eat("=") and ts.next()); continue
            if v in ("byval", "sret", "elementtype", "inalloca", "preallocated", "byref"):
                sret = sret or v == "sret"
                ts.next(); ts.want("("); self.ty(ts); ts.want(")"); continue
            if v in ("range",):
                ts.next(); ts.want("("); self.ty(ts); ts.next(); ts.want(","); ts.next(); ts.want(")"); continue
            return sret


def parse(text):
    m = Module(); p = Parser(m)
    lines = text.splitlines()
    # named types first (they can be used before their definition line)
    pending = {}
    for ln in lines:
        mm = re.match(r'^(%[-a-zA-Z$._0-9"]+|%"[^"]*") = type (.*)$', ln)
        if mm: pending[unname(mm.group(1))] = mm.group(2)
    def resolve(nm, depth=0):
        if nm in m.named: return
        if depth > 50: raise ParseError("recursive type")
        body = pending[nm]
        if body.strip() == "opaque": m.named[nm] = ("struct", (), False); return
        for dep in re.findall(r'%("[^"]*"|[-a-zA-Z$._0-9]+)', body): resolve(dep.strip('"'), depth + 1)
        m.named[nm] = p.ty(TS(lex(body)))
    for nm in pending: resolve(nm)
    i = 0
    while i < len(lines):
        ln = lines[i]; i += 1
        s = ln.strip()
        if not s or s.startswith(";"): continue
        if s.startswith("target triple"): m.triple = s.split('"')[1]; continue
        if s.startswith(("target datalayout", "source_filename", "attributes #")): continue
        if re.match(r'^%(?:"[^"]*"|[-a-zA-Z$._0-9]+) = type', s): continue
        if s.startswith("@"): glob(m, p, s); continue
        if s.startswith("declare"): decl(m, p, s); continue
        if s.startswith("define"):
            body = []
            while i < len(lines) and lines[i].strip() != "}": body.append(lines[i]); i += 1
            i += 1
            func(m, p, s, body); continue
        if s.startswith("!"): mdline(m, s); continue
        raise ParseError(f"unknown top-level line {s[:60]!r}")
    return m


LINKAGE = {"internal", "private", "external", "linkonce_odr", "weak_odr", "common", "appending",
           "linkonce", "weak", "extern_weak", "available_externally"}
SYMBOL_ATTRS = LINKAGE | {"dso_local", "hidden", "protected", "local_unnamed_addr", "unnamed_addr",
                          "externally_initialized", "thread_local", "default"}


def glob(m, p, s):
    ts = TS(lex(s)); k, v = ts.next(); name = unname(v); ts.want("=")
    a, const_ = 0, False
    while True:
        k, v = ts.peek()
        if v in SYMBOL_ATTRS: ts.next(); continue
        if v == "addrspace": ts.next(); ts.want("("); a = int(ts.next()[1]); ts.want(")"); continue
        break
    k, v = ts.next()
    if v not in ("global", "constant"): raise ParseError(f"global {name}: {v}")
    const_ = v == "constant"
    ty = p.ty(ts)
    init = None
    if not ts.done() and ts.peek()[1] != ",": init = p.const(ts, ty)
    section = None
    while ts.eat(","):
        k, v = ts.next()
        if v == "section": section = ts.next()[1].strip('"')
        elif v == "align": ts.next()
    m.globals[name] = {"ty": ty, "as": a, "init": init, "const": const_, "section": section, "text": s}


def skip_ret_attrs(ts):
    """Return attributes before a function's or call's result type: `define internal fastcc align 16 dereferenceable(64) ptr addrspace(2) @f`, `call nonnull ptr @g`."""
    while True:
        v = ts.peek()[1]
        if v in RET_ATTRS: ts.next(); continue
        if v == "align" and ts.peek(1)[0] == "num": ts.next(); ts.next(); continue
        if v in ("dereferenceable", "dereferenceable_or_null", "nofpclass", "range", "align") and ts.peek(1)[1] == "(":
            ts.next(); ts.want("("); depth = 1
            while depth: depth += {"(": 1, ")": -1}.get(ts.next()[1], 0)
            continue
        return


def fn_header(p, ts):
    linkage = "external"
    if ts.peek()[1] in LINKAGE:
        linkage = ts.next()[1]
    while ts.peek()[1] in SYMBOL_ATTRS: ts.next()
    skip_ret_attrs(ts)
    ret = p.ty(ts)
    k, v = ts.next(); name = unname(v); ts.want("(")
    params = []
    if not ts.eat(")"):
        while True:
            if ts.eat("..."): ts.want(")"); break
            t = p.ty(ts); p.skip_param_attrs(ts)
            pn = None
            if ts.peek()[0] == "local": pn = unname(ts.next()[1])
            params.append((t, pn))
            if ts.eat(")"): break
            ts.want(",")
    return name, ret, params, linkage


def decl(m, p, s):
    ts = TS(lex(s)); ts.want("declare")
    name, ret, params, _ = fn_header(p, ts)
    m.decls[name] = (ret, [t for t, _ in params])


def func(m, p, s, body):
    ts = TS(lex(s)); ts.want("define")
    name, ret, params, linkage = fn_header(p, ts)
    f = Func(name, ret, params, linkage)
    while not ts.done():
        k, v = ts.next()
        if v == "section": f.section = ts.next()[1].strip('"')
    f.section = getattr(f, "section", None)
    # implicit numbering: unnamed args take %0.., the entry block takes the next number
    nxt = 0
    for idx, (t, pn) in enumerate(params):
        if pn is None: params[idx] = (t, str(nxt)); nxt += 1
        elif pn.isdigit(): nxt = int(pn) + 1
    cur, insts = str(nxt), []
    joined, acc = [], None
    for ln in body:   # a switch spans lines up to its closing bracket
        if acc is not None:
            acc += " " + ln.strip()
            if "]" in ln: joined.append(acc); acc = None
            continue
        if re.match(r"\s*switch\b", ln) and "]" not in ln: acc = ln.strip(); continue
        joined.append(ln)
    for ln in joined:
        st = ln.strip()
        if not st or st.startswith(";"): continue
        mm = re.match(r'^([-a-zA-Z$._0-9]+|"[^"]*"):', st)
        if mm and not st.startswith("%"):
            if insts or f.blocks or cur != str(nxt): f.blocks.append((cur, insts))
            cur, insts = mm.group(1).strip('"'), []
            continue
        insts.append(parse_inst(p, st))
    f.blocks.append((cur, insts))
    if f.blocks and not f.blocks[0][1] and len(f.blocks) > 1: f.blocks.pop(0)
    lower_switches(f)
    m.funcs[name] = f


def lower_switches(f):
    """switch -> a chain of `icmp eq` and conditional branches, one new block per case after the first, so the translator only sees two-way branches.
    Phis in the targets get one incoming entry per chain block that branches to them."""
    out = []
    for name, insts in f.blocks:
        t = insts[-1] if insts else None
        if t is None or t.op != "switch": out.append((name, insts)); continue
        cond, cty = t.args[0], t.extra["src"]; default, cases = t.extra["default"], t.extra["cases"]
        if not cases: out.append((name, insts[:-1] + [Inst(None, "br", None, [], {"targets": [default]})])); continue
        chain, preds = [], {}
        for k, (val, target) in enumerate(cases):
            bname = name if k == 0 else f"{name}_sw{k}"
            nxt = default if k == len(cases) - 1 else f"{name}_sw{k + 1}"
            c = f"{name}_swc{k}"
            body = insts[:-1] if k == 0 else []
            body = body + [Inst(c, "icmp", ("int", 1), [cond, ("const", cty, "int", val)], {"pred": "eq", "src": cty, "flags": []}),
                           Inst(None, "condbr", None, [("local", c)], {"targets": [target, nxt]})]
            chain.append((bname, body))
            preds.setdefault(target, []).append(bname)
            if k == len(cases) - 1: preds.setdefault(default, []).append(bname)
        out += chain
        for tname, srcs in preds.items():
            for bn, bi in f.blocks:
                if bn != tname: continue
                for i in bi:
                    if i.op != "phi": continue
                    vals, blks = [], []
                    for v, b in zip(i.args, i.extra["blocks"]):
                        if b == name: vals += [v] * len(srcs); blks += srcs
                        else: vals.append(v); blks.append(b)
                    i.args, i.extra["blocks"] = vals, blks
    f.blocks = out


BINOPS = {"add", "sub", "mul", "udiv", "sdiv", "urem", "srem", "shl", "lshr", "ashr", "and", "or", "xor", "fadd", "fsub", "fmul", "fdiv", "frem"}
CASTS = {"zext", "sext", "trunc", "fptrunc", "fpext", "uitofp", "sitofp", "fptoui", "fptosi", "bitcast", "ptrtoint", "inttoptr", "addrspacecast"}
FLAGS = {"nuw", "nsw", "exact", "fast", "nnan", "ninf", "nsz", "arcp", "contract", "afn", "reassoc", "disjoint", "nneg", "samesign"}


def parse_inst(p, s):
    s = re.split(r",\s*!(?:tbaa|alias\.scope|noalias|range|llvm\.loop|nonnull|invariant\.load|noundef|annotation|srcloc|prof|amdgpu|dbg)\b", s)[0]
    ts = TS(lex(s)); res = None
    if ts.peek()[0] == "local" and ts.peek(1)[1] == "=": res = unname(ts.next()[1]); ts.next()
    k, op = ts.next()
    fl = []
    while ts.peek()[1] in FLAGS: fl.append(ts.next()[1])
    if op in BINOPS:
        t = p.ty(ts); a = p.operand(ts, t); ts.want(","); b = p.operand(ts, t)
        return Inst(res, op, t, [a, b], {"flags": fl})
    if op == "fneg":
        t = p.ty(ts); return Inst(res, op, t, [p.operand(ts, t)], {"flags": fl})
    if op in CASTS:
        st = p.ty(ts); a = p.operand(ts, st); ts.want("to"); dt = p.ty(ts)
        return Inst(res, op, dt, [a], {"src": st})
    if op in ("icmp", "fcmp"):
        pred = ts.next()[1]; t = p.ty(ts); a = p.operand(ts, t); ts.want(","); b = p.operand(ts, t)
        rt = ("vec", t[1], ("int", 1)) if t[0] == "vec" else ("int", 1)
        return Inst(res, op, rt, [a, b], {"pred": pred, "src": t, "flags": fl})
    if op == "select":
        ct = p.ty(ts); c = p.operand(ts, ct); ts.want(","); t = p.ty(ts); a = p.operand(ts, t); ts.want(","); t2 = p.ty(ts); b = p.operand(ts, t2)
        return Inst(res, op, t, [c, a, b], {"flags": fl})
    if op == "load":
        ts.eat("volatile"); t = p.ty(ts); ts.want(","); pt = p.ty(ts); ptr = p.operand(ts, pt); al = 0
        while ts.eat(","):
            if ts.eat("align"): al = int(ts.next()[1])
            else: ts.next()
        return Inst(res, op, t, [ptr], {"ptrty": pt, "align": al})
    if op == "store":
        ts.eat("volatile"); t = p.ty(ts); v = p.operand(ts, t); ts.want(","); pt = p.ty(ts)
        # Constant pointer casts are stripped when the operand is parsed.
        ptr_cast = ts.peek()[1] in ("addrspacecast", "bitcast")
        ptr = p.operand(ts, pt); al = 0
        while ts.eat(","):
            if ts.eat("align"): al = int(ts.next()[1])
            else: ts.next()
        return Inst(None, op, t, [v, ptr], {"ptrty": pt, "align": al, "ptr_cast": ptr_cast})
    if op == "getelementptr":
        inb = ts.eat("inbounds"); ts.eat("nuw"); ts.eat("nusw"); src = p.ty(ts); ts.want(","); pt = p.ty(ts); base = p.operand(ts, pt); idx = []
        while ts.eat(","):
            if ts.peek()[1] == "align": break
            ts.eat("inrange")
            it = p.ty(ts); idx.append((it, p.operand(ts, it)))
        return Inst(res, op, pt, [base] + [v for _, v in idx], {"src": src, "idxty": [t for t, _ in idx]})
    if op == "alloca":
        t = p.ty(ts); al = 0; n = None
        while ts.eat(","):
            if ts.eat("align"): al = int(ts.next()[1])
            elif ts.eat("addrspace"): ts.want("("); ts.next(); ts.want(")")
            else: ct = p.ty(ts); n = p.operand(ts, ct)
        return Inst(res, op, ("ptr", 0), [], {"alloc": t, "align": al, "count": n})
    if op == "phi":
        t = p.ty(ts); inc = []
        while True:
            ts.want("["); v = p.operand(ts, t); ts.want(","); b = unname(ts.next()[1]); ts.want("]"); inc.append((v, b))
            if not ts.eat(","): break
        return Inst(res, op, t, [v for v, _ in inc], {"blocks": [b for _, b in inc]})
    if op == "extractvalue":
        t = p.ty(ts); a = p.operand(ts, t); idx = []
        while ts.eat(","): idx.append(int(ts.next()[1]))
        return Inst(res, op, None, [a], {"agg": t, "idx": idx})
    if op == "insertvalue":
        t = p.ty(ts); a = p.operand(ts, t); ts.want(","); et = p.ty(ts); e = p.operand(ts, et); idx = []
        while ts.eat(","): idx.append(int(ts.next()[1]))
        return Inst(res, op, t, [a, e], {"idx": idx, "elt": et})
    if op == "extractelement":
        vt = p.ty(ts); a = p.operand(ts, vt); ts.want(","); it = p.ty(ts); i = p.operand(ts, it)
        return Inst(res, op, vt[2], [a, i], {"vec": vt, "idxty": it})
    if op == "insertelement":
        vt = p.ty(ts); a = p.operand(ts, vt); ts.want(","); et = p.ty(ts); e = p.operand(ts, et); ts.want(","); it = p.ty(ts); i = p.operand(ts, it)
        return Inst(res, op, vt, [a, e, i], {"idxty": it})
    if op == "shufflevector":
        at = p.ty(ts); a = p.operand(ts, at); ts.want(","); bt = p.ty(ts); b = p.operand(ts, bt); ts.want(","); mt = p.ty(ts); mask = p.const(ts, mt)
        if mask[2] == "zero": lanes = [0] * mt[1]
        elif mask[2] == "splat": lanes = [mask[3][3] if mask[3][2] == "int" else -1] * mt[1]
        elif mask[2] in ("undef", "poison"): lanes = [-1] * mt[1]
        else: lanes = [c[3] if c[2] == "int" else -1 for c in mask[3]]
        return Inst(res, op, ("vec", mt[1], at[2]), [a, b], {"mask": lanes, "src": at})
    if op == "freeze":
        t = p.ty(ts); return Inst(res, "freeze", t, [p.operand(ts, t)])
    if op in ("call", "tail", "musttail", "notail"):
        if op != "call": ts.want("call")
        while ts.peek()[1] in FLAGS: ts.next()
        skip_ret_attrs(ts)
        rt = p.ty(ts); k, v = ts.next()
        if k not in ("global", "local"): raise ParseError(f"indirect call {v}")
        callee = unname(v); ts.want("("); args = []; sret = []
        if not ts.eat(")"):
            while True:
                at = p.ty(ts); sret.append(p.skip_param_attrs(ts)); args.append((at, p.operand(ts, at)))
                if ts.eat(")"): break
                ts.want(",")
        if k == "local":   # 10.INIX-715: a call through a function pointer (the pointer first)
            return Inst(res, "icall", rt, [("local", callee)] + [a for _, a in args], {"argty": [t for t, _ in args], "flags": fl})
        return Inst(res, "call", rt, [a for _, a in args], {"callee": callee, "argty": [t for t, _ in args], "flags": fl, "sret": [k for k, x in enumerate(sret) if x]})
    if op == "switch":
        t = p.ty(ts); c = p.operand(ts, t); ts.want(","); ts.want("label"); d = unname(ts.next()[1]); ts.want("[")
        cases = []
        while not ts.eat("]"):
            ct = p.ty(ts); v = p.operand(ts, ct); ts.want(","); ts.want("label"); cases.append((v[3], unname(ts.next()[1])))
        return Inst(None, "switch", None, [c], {"src": t, "default": d, "cases": cases})
    if op == "br":
        if ts.eat("label"): return Inst(None, "br", None, [], {"targets": [unname(ts.next()[1])]})
        ct = p.ty(ts); c = p.operand(ts, ct); ts.want(","); ts.want("label"); a = unname(ts.next()[1]); ts.want(","); ts.want("label"); b = unname(ts.next()[1])
        return Inst(None, "condbr", None, [c], {"targets": [a, b]})
    if op == "ret":
        if ts.eat("void"): return Inst(None, "ret", VOID, [])
        t = p.ty(ts); return Inst(None, "ret", t, [p.operand(ts, t)])
    if op == "unreachable": return Inst(None, "unreachable", None, [])
    if op == "switch":
        t = p.ty(ts); c = p.operand(ts, t); ts.want(","); ts.want("label"); d = unname(ts.next()[1]); ts.want("["); cases = []
        while not ts.eat("]"):
            ct = p.ty(ts); cv = p.const(ts, ct); ts.want(","); ts.want("label"); cases.append((cv[3], unname(ts.next()[1])))
        return Inst(None, "switch", t, [c], {"default": d, "cases": cases, "targets": [d] + [b for _, b in cases]})
    raise ParseError(f"unsupported instruction {op!r}")


def md_items(ts):
    """Parse a metadata tuple body after `!{`. Numeric items use ("int", value)."""
    items = []
    if ts.eat("}"): return items
    while True:
        k, v = ts.peek()
        if k == "meta" and v == "!{": ts.next(); items.append(("tuple", md_items(ts)))
        elif k == "meta": ts.next(); items.append(("ref", v[1:]))
        elif k == "str": ts.next(); items.append(("str", v[1:-1]))   # !"..." lexes as meta-less str after the !
        elif v == "null": ts.next(); items.append(("null",))
        else:
            t = Parser(Module()).ty(ts) if v != "ptr" else (ts.next(), ("ptr", 0))[1]
            if v == "ptr" and ts.eat("addrspace"): ts.want("("); ts.next(); ts.want(")")
            k2, v2 = ts.next()
            if k2 == "global": items.append(("global", unname(v2)))
            elif k2 == "num" and t == ("int", 1) and v2 in ("0", "1"): items.append(("int", v2 == "1"))
            elif k2 == "num" and t[0] in FP_BITS: items.append(("int", fp_literal(t, v2)))
            elif k2 == "num": items.append(("int", int(v2, 0) if "x" in v2 else (int(v2) if re.fullmatch(r"-?[0-9]+", v2) else float(v2))))
            elif v2 in ("true", "false"): items.append(("int", v2 == "true"))
            elif v2 == "[": # [2 x i32] [i32 26, i32 0]
                depth = 1
                while depth: kk, vv = ts.next(); depth += (vv == "[") - (vv == "]")
                items.append(("other",))
            else: items.append(("other",))
        if ts.eat("}"): return items
        ts.want(",")


def mdline(m, s):
    s2 = re.sub(r'!"((?:[^"\\]|\\.)*)"', lambda mm: '"' + mm.group(1) + '"', s)  # !"x" -> "x"
    ts = TS(lex(s2)); k, v = ts.next()
    ts.want("=")
    if ts.eat("distinct"): pass
    k2, v2 = ts.next()
    if v2 != "!{":
        return  # DI nodes and other specialised metadata are not used
    items = md_items(ts)
    name = v[1:]
    if name.isdigit(): m.md[int(name)] = items
    else: m.named_md[name] = [int(x[1]) for x in items if x[0] == "ref"]


def md(m, ref):
    """Resolve a ("ref", id) item to its list of items."""
    return m.md[int(ref[1])] if ref[0] == "ref" else ref[1]
