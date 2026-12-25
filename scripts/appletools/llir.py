"""Parser for the LLVM IR text msl.py and metal.py write (Apple's typed-pointer dialect), into a small module model (4.INIX-534). Standard library only.

It accepts exactly the forms those writers produce and raises ParseError on anything else; it is not a general LLVM IR reader. The model is what bcw.py needs to write bitcode:

  Module: triple, datalayout, source_filename, types (named structs by name), globals, functions, attr_groups (text of `attributes #N`), md (numbered metadata), named (name -> [ids])
  Type:   interned tuples, see T_* helpers: ("void",) ("int", w) ("float",) ("half",) ("ptr", pointee, addrspace) ("vec", n, elt) ("array", n, elt) ("struct", elts, packed)
          ("named", name) ("fn", ret, (params), vararg) ("meta",) ("label",)
  Value:  ("arg", i, ty) ("inst", n, ty) ("global", name, ty) ("const", Const) ("md", node-id)
"""
import os, re, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import metal


class ParseError(metal.Unsupported):
    pass


VOID, FLOAT, HALF, META, LABEL = ("void",), ("float",), ("half",), ("meta",), ("label",)
def T_int(w): return ("int", w)
def T_ptr(t, a=0): return ("ptr", t, a)
def T_vec(n, t): return ("vec", n, t)
def T_array(n, t): return ("array", n, t)
def T_fn(r, ps, va=False): return ("fn", r, tuple(ps), va)


class Const:
    """kind: int (value), fp (python float, ty), null, undef, poison, zero (zeroinitializer), vec (elems), array (elems), struct (elems), global (name), expr (unsupported)."""
    __slots__ = ("kind", "ty", "val")
    def __init__(self, kind, ty, val=None): self.kind, self.ty, self.val = kind, ty, val
    def key(self): return (self.kind, self.ty, tuple(c.key() for c in self.val) if self.kind in ("vec", "array", "struct") else self.val)
    def __repr__(self): return f"Const({self.kind},{self.ty},{self.val})"


class Global:
    def __init__(self, name): self.name = name


class Func(Global):
    pass


class Module:
    def __init__(self):
        self.triple = self.datalayout = self.source_filename = ""
        self.named_types = {}          # name -> ("struct", elts, packed) | None for opaque
        self.globals, self.funcs = [], []
        self.attr_groups = {}          # number -> text
        self.md = {}                   # id -> (distinct, [operand]) ; operand: ("md", id) | ("str", text) | ("val", ty, Const|global)
        self.named = []                # [(name, [ids])]
        self.order = []                # module-level order of ("global"|"func", obj) as written


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# tokens
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
TOK = re.compile(r'''\s*(?:(?P<str>c?"(?:[^"\\]|\\.)*")|(?P<local>%(?:"[^"]*"|[\w.$-]+))|(?P<glob>@(?:"[^"]*"|[\w.$-]+))|(?P<md>!(?:"(?:[^"\\]|\\.)*"|[\w.-]*))|(?P<attr>\#\d+)|(?P<num>-?\d+\.\d+e[-+]\d+|-?0xH[0-9A-Fa-f]+|-?0x[0-9A-Fa-f]+|-?\d+)|(?P<word>[A-Za-z_][\w.]*)|(?P<p>\.\.\.|[(){}\[\]<>,=*:]))''')


def lex(s):
    out, pos = [], 0
    s = s.rstrip()
    while pos < len(s):
        m = TOK.match(s, pos)
        if not m or m.end() == pos: raise ParseError(f"cannot tokenise at {s[pos:pos + 30]!r}")
        pos = m.end(); out.append((m.lastgroup, m.group(m.lastgroup)))
    return out


class TS:
    def __init__(self, toks): self.t, self.i = toks, 0
    def peek(self, k=0): return self.t[self.i + k] if self.i + k < len(self.t) else ("eof", "")
    def val(self, k=0): return self.peek(k)[1]
    def kind(self, k=0): return self.peek(k)[0]
    def next(self): t = self.peek(); self.i += 1; return t
    def eat(self, v):
        if self.val() != v: raise ParseError(f"expected {v!r}, found {self.val()!r} at token {self.i} of {self.t}")
        self.i += 1
    def accept(self, v):
        if self.val() == v: self.i += 1; return True
        return False
    def eof(self): return self.i >= len(self.t)


def unquote(s): return bytes(s[1:-1], "latin1").decode("unicode_escape") if "\\" in s else s[1:-1]
def sname(tok): return tok[1:].strip('"')


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# types and values
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
class P:
    def __init__(self, mod): self.m = mod

    def type_(self, ts):
        k, v = ts.next()
        if k == "word":
            if v == "void": t = VOID
            elif v == "float": t = FLOAT
            elif v == "half": t = HALF
            elif v == "metadata": t = META
            elif v == "label": t = LABEL
            elif re.fullmatch(r"i\d+", v): t = T_int(int(v[1:]))
            else: raise ParseError(f"unknown type {v}")
        elif k == "local": t = ("named", sname(v))
        elif v == "<":
            if ts.val() == "{": ts.eat("{"); elts = self.type_list(ts, "}"); ts.eat(">"); t = ("struct", tuple(elts), True)
            else:
                n = int(ts.next()[1]); ts.eat("x"); e = self.type_(ts); ts.eat(">"); t = T_vec(n, e)
        elif v == "[": n = int(ts.next()[1]); ts.eat("x"); e = self.type_(ts); ts.eat("]"); t = T_array(n, e)
        elif v == "{": elts = self.type_list(ts, "}"); t = ("struct", tuple(elts), False)
        else: raise ParseError(f"cannot read a type at {k} {v}")
        while True:
            if ts.val() == "addrspace" and ts.val(1) == "(":
                ts.i += 2; a = int(ts.next()[1]); ts.eat(")"); ts.eat("*"); t = T_ptr(t, a)
            elif ts.val() == "*": ts.eat("*"); t = T_ptr(t, 0)
            elif ts.val() == "(" and ts.kind() == "p":   # function type: ret (params)
                ts.eat("("); ps, va = [], False
                while ts.val() != ")":
                    if ts.val() == "...": ts.next(); va = True
                    else:
                        ps.append(self.type_(ts))
                        while ts.kind() == "word" and ts.val() in PARAM_ATTRS or (ts.kind() == "str"): ts.next()   # parameter attributes in a bare declaration
                    ts.accept(",")
                ts.eat(")"); t = T_fn(t, ps, va)
            else: break
        return t

    def type_list(self, ts, close):
        out = []
        while ts.val() != close:
            out.append(self.type_(ts)); ts.accept(",")
        ts.eat(close); return out

    def number(self, s, ty):
        if ty in (FLOAT, HALF):
            neg = s.startswith("-"); s2 = s.lstrip("-")
            if s2.startswith("0xH"): v = struct.unpack("<e", struct.pack("<H", int(s2[3:], 16)))[0]
            elif s2.lower().startswith("0x"): v = struct.unpack("<d", struct.pack("<Q", int(s2[2:], 16)))[0]   # LLVM prints a float constant that is not exact in decimal as its double
            else: v = float(s2)
            return -v if neg else v
        return int(s)

    def const(self, ts, ty):
        """The constant after a type; ty is known."""
        k, v = ts.peek()
        if k == "word" and v in ("true", "false"): ts.next(); return Const("int", ty, 1 if v == "true" else 0)
        if k == "word" and v in ("undef", "poison", "zeroinitializer", "null"):
            ts.next(); return Const({"undef": "undef", "poison": "poison", "zeroinitializer": "zero", "null": "null"}[v], ty)
        if k == "word" and v == "bitcast" and ts.val(1) == "(":
            ts.next(); ts.eat("("); sty = self.type_(ts); g = sname(ts.next()[1]); ts.eat("to"); dty = self.type_(ts); ts.eat(")")
            return Const("bitcast", dty, (sty, g))
        if k == "num":
            ts.next()
            if ty[0] == "int": return Const("int", ty, int(v))
            return Const("fp", ty, self.number(v, ty))
        if k == "glob": ts.next(); return Const("global", ty, sname(v))
        if v == "<" and ty[0] == "vec":
            ts.eat("<"); el = []
            while ts.val() != ">":
                et = self.type_(ts); el.append(self.const(ts, et)); ts.accept(",")
            ts.eat(">"); return Const("vec", ty, el)
        if v == "[" and ty[0] == "array":
            ts.eat("["); el = []
            while ts.val() != "]":
                et = self.type_(ts); el.append(self.const(ts, et)); ts.accept(",")
            ts.eat("]"); return Const("array", ty, el)
        if v == "{" and ty[0] in ("struct", "named"):
            ts.eat("{"); el = []
            while ts.val() != "}":
                et = self.type_(ts); el.append(self.const(ts, et)); ts.accept(",")
            ts.eat("}"); return Const("struct", ty, el)
        raise ParseError(f"cannot read a constant of type {ty} at {k} {v}")

    def operand_md(self, ts):
        """One metadata operand."""
        k, v = ts.peek()
        if k == "md" and v.startswith('!"'): ts.next(); return ("str", unquote(v[1:]))
        if k == "md" and v == "!{": raise ParseError("inline node")
        if k == "md": ts.next(); return ("md", int(v[1:]))
        ty = self.type_(ts)
        return ("val", ty, self.const(ts, ty))


# parameter attribute words that may follow a type inside parameter lists
PARAM_ATTRS = {"nocapture", "noundef", "readonly", "writeonly", "readnone", "nonnull", "noalias", "align", "dereferenceable", "immarg", "nest"}


def parse(text):
    m = Module(); p = P(m)
    lines = text.splitlines(); i = 0
    while i < len(lines):
        ln = lines[i]; i += 1
        s = ln.strip()
        if not s or s.startswith(";"): continue
        if s.startswith("source_filename"): m.source_filename = unquote(s.split("=", 1)[1].strip()); continue
        if s.startswith("target datalayout"): m.datalayout = unquote(s.split("=", 1)[1].strip()); continue
        if s.startswith("target triple"): m.triple = unquote(s.split("=", 1)[1].strip()); continue
        if s.startswith("attributes #"):
            mm = re.fullmatch(r"attributes #(\d+) = \{ (.*) \}", s)
            if not mm: raise ParseError(f"attribute line {s}")
            m.attr_groups[int(mm[1])] = mm[2]; continue
        if s.startswith("%") and " = type " in s:
            name, rest = s.split(" = type ", 1); name = sname(name)
            if rest.strip() == "opaque": m.named_types[name] = None
            else: m.named_types[name] = p.type_(TS(lex(rest)))
            continue
        if s.startswith("@"): glob(m, p, s); continue
        if s.startswith("define ") or s.startswith("declare "):
            body = []
            if s.startswith("define "):
                while not lines[i].startswith("}"): body.append(lines[i]); i += 1
                i += 1
            func(m, p, s, body); continue
        if s.startswith("!"): mdline(m, p, s); continue
        raise ParseError(f"cannot read line {s[:100]!r}")
    return m


LINK = {"internal", "private", "linkonce_odr", "linkonce", "weak", "weak_odr", "appending", "external", "common", "available_externally"}


def glob(m, p, s):
    ts = TS(lex(s)); name = sname(ts.next()[1]); ts.eat("=")
    g = Global(name); g.linkage, g.visibility, g.unnamed, g.addrspace, g.ext_init, g.section, g.align = "external", "default", None, 0, False, None, 0
    while True:
        v = ts.val()
        if v in LINK: g.linkage = ts.next()[1]
        elif v in ("hidden", "protected"): g.visibility = ts.next()[1]
        elif v in ("unnamed_addr", "local_unnamed_addr"): g.unnamed = ts.next()[1]
        elif v == "addrspace": ts.i += 1; ts.eat("("); g.addrspace = int(ts.next()[1]); ts.eat(")")
        elif v == "externally_initialized": ts.next(); g.ext_init = True
        elif v in ("global", "constant"): g.is_const = ts.next()[1] == "constant"; break
        else: raise ParseError(f"global {name}: unexpected {v}")
    g.vty = p.type_(ts)
    g.init = None if ts.val() in (",", "eof") or ts.eof() else p.const(ts, g.vty)
    while ts.accept(","):
        w = ts.next()[1]
        if w == "section": g.section = unquote(ts.next()[1])
        elif w == "align": g.align = int(ts.next()[1])
        else: raise ParseError(f"global {name}: {w}")
    m.globals.append(g); m.order.append(("global", g))


def func(m, p, s, body):
    ts = TS(lex(s)); decl = ts.next()[1] == "declare"
    f = Func(None); f.decl, f.linkage, f.visibility, f.unnamed, f.section, f.align, f.cc = decl, "external", "default", None, None, 0, 0
    f.cattrs = []   # call-site attribute numbers by instruction are on the instructions
    while ts.val() in LINK or ts.val() in ("hidden", "protected", "fastcc"):
        w = ts.next()[1]
        if w in LINK: f.linkage = w
        elif w in ("hidden", "protected"): f.visibility = w
    f.ret = p.type_(ts)
    f.name = sname(ts.next()[1]); ts.eat("(")
    f.params, f.pattrs = [], []   # param types, per-parameter attribute text
    names = []
    while ts.val() != ")":
        if ts.val() == "...": ts.next(); continue
        t = p.type_(ts); at = []
        while ts.kind() in ("word", "str"):
            w = ts.next()[1]
            if w == "align": at.append(f"align {ts.next()[1]}")
            elif w == "dereferenceable": ts.eat("("); at.append(f"dereferenceable({ts.next()[1]})"); ts.eat(")")
            else: at.append(w)
        nm = None
        if ts.kind() == "local": nm = ts.next()[1]
        f.params.append(t); f.pattrs.append(at); names.append(nm); ts.accept(",")
    ts.eat(")")
    while ts.val() in ("local_unnamed_addr", "unnamed_addr"): f.unnamed = ts.next()[1]
    f.attr_id = None
    if ts.kind() == "attr": f.attr_id = int(ts.next()[1][1:])
    if ts.val() == "section": ts.next(); f.section = unquote(ts.next()[1])
    f.fty = T_fn(f.ret, f.params)
    f.insts = []; f.blocks = []
    if not decl: func_body(m, p, f, body, names)
    m.funcs.append(f); m.order.append(("func", f))


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# function bodies
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
class Inst:
    def __init__(self, op, ty=None, **kw):
        self.op, self.ty, self.num, self.ops, self.md, self.attr = op, ty, None, [], [], None
        self.__dict__.update(kw)
    def __repr__(self): return f"Inst({self.op},{self.ty},{self.ops})"


def func_body(m, p, f, body, argnames):
    # pass 1: split into blocks, assign numbers
    local_ty = {}
    for i, t in enumerate(f.params):
        local_ty[argnames[i] or f"%{i}"] = ("arg", i, t)
    blocks, cur, bbnames = [], None, {}
    nxt = len(f.params) + 1   # the entry block takes the next unnamed number
    cur = {"label": None, "insts": [], "num": len(f.params)}
    blocks.append(cur)
    for ln in body:
        s = ln.strip()
        if not s: continue
        mm = re.match(r"(\d+):", s)
        if mm:
            cur = {"label": mm[1], "insts": [], "num": nxt}; nxt += 1
            if int(mm[1]) != cur["num"] - 0 and False: pass
            blocks.append(cur); continue
        cur["insts"].append(s)
    # block labels in the text are the unnamed value numbers of the blocks
    bnum = {b["num"]: k for k, b in enumerate(blocks)}
    # values numbered in order; blocks consume a number each in their position: recompute numbering in text order
    num = len(f.params); vals = dict(local_ty); seq = []
    num = len(f.params)
    for b in blocks:
        b["num"] = num; num += 1
        for s in b["insts"]:
            mm = re.match(r"%(\d+) = ", s)
            if mm:
                if int(mm[1]) != num: raise ParseError(f"value numbering: {s[:40]} expected %{num}")
                num += 1
    f.blocks = []
    num = len(f.params)
    bbk = {b["num"]: k for k, b in enumerate(blocks)}
    for k, b in enumerate(blocks):
        num += 1
        out = []
        for s in b["insts"]:
            ins = parse_inst(m, p, f, s, vals, bbk, num)
            if ins.num is not None: vals[f"%{ins.num}"] = ("inst", ins.num, ins.ty); num += 1
            out.append(ins)
        f.blocks.append(out)
    f.nvalues = num


def val(m, p, f, ts, ty, vals, bbk=None):
    """A value operand of type TY: ('local', key, ty) | ('const', Const) | ('mdv', ...)."""
    k, v = ts.peek()
    if k == "local":
        ts.next()
        return ("local", v, vals[v][2] if v in vals else ty)   # a forward reference (a phi operand) takes the type written next to it
    if k == "glob": ts.next(); return ("global", sname(v), ty)
    return ("const", p.const(ts, ty))


def parse_inst(m, p, f, s, vals, bbk, num):
    ts = TS(lex(s)); res = None
    if ts.kind() == "local" and ts.val(1) == "=": res = int(ts.next()[1][1:]); ts.eat("=")
    tail = False
    if ts.val() == "tail": ts.next(); tail = True
    op = ts.next()[1]
    fm = []
    while ts.val() in ("fast", "nnan", "ninf", "nsz", "arcp", "contract", "afn", "reassoc", "nsw", "nuw", "exact", "inbounds"):
        fm.append(ts.next()[1])
    ins = Inst(op)
    ins.flags = fm; ins.tail = tail
    ins.num = res
    def v_(ty): return val(m, p, f, ts, ty, vals, bbk)
    def mdattach():
        while ts.accept(","):
            if ts.val() == "align": ts.next(); ins.align = int(ts.next()[1]); continue
            if ts.kind() == "md" and ts.val().startswith("!") and ts.val(1) != "":
                kind = ts.next()[1][1:]; ref = ts.next()[1]
                ins.md.append((kind, int(ref[1:])))
            else: raise ParseError(f"trailing {ts.peek()} in {s}")
    ins.align = None
    if op in ("fadd", "fsub", "fmul", "fdiv", "add", "sub", "mul", "sdiv", "udiv", "and", "or", "xor", "shl", "lshr", "ashr", "frem", "urem", "srem"):
        ty = p.type_(ts); a = v_(ty); ts.eat(","); b = v_(ty); ins.ty = ty; ins.ops = [a, b]
    elif op in ("zext", "sext", "trunc", "bitcast", "fpext", "fptrunc", "sitofp", "uitofp", "fptosi", "fptoui", "ptrtoint", "inttoptr"):
        sty = p.type_(ts); a = v_(sty); ts.eat("to"); dty = p.type_(ts); ins.ty = dty; ins.ops = [a]; ins.srcty = sty
    elif op == "icmp" or op == "fcmp":
        ins.pred = ts.next()[1]; ty = p.type_(ts); a = v_(ty); ts.eat(","); b = v_(ty); ins.ops = [a, b]; ins.opty = ty
        ins.ty = T_vec(ty[1], T_int(1)) if ty[0] == "vec" else T_int(1)
    elif op == "select":
        cty = p.type_(ts); c = v_(cty); ts.eat(","); ty = p.type_(ts); a = v_(ty); ts.eat(","); ty2 = p.type_(ts); b = v_(ty2); ins.ty = ty; ins.ops = [c, a, b]
    elif op == "getelementptr":
        ins.inbounds = "inbounds" in fm
        ins.srcel = p.type_(ts); ts.eat(",")
        ops = []
        while True:
            ty = p.type_(ts); ops.append(v_(ty)); ops[-1] = ops[-1] + (ty,)
            if ts.val() != ",": break
            ts.next()
            if ts.kind() == "md" or ts.val() == "align": ts.i -= 1; break
        ins.ops = ops
        # result type: pointer to the indexed element type in the same address space
        ptr_ty = ops[0][2]; t = ins.srcel
        for idx in ops[2:]:
            if t[0] == "named": t = m.named_types[t[1]]
            if t[0] in ("array", "vec"): t = t[2]
            elif t[0] == "struct":
                c = idx[1]
                if c[0] != "const" if False else False: raise ParseError("gep struct index")
                t = t[1][idx[1].val if idx[0] == "const" else 0]
            else: raise ParseError(f"gep into {t}")
        ins.ty = T_ptr(t, ptr_ty[2])
    elif op == "load":
        ty = p.type_(ts); ts.eat(","); pty = p.type_(ts); a = v_(pty); ins.ty = ty; ins.ops = [a + (pty,)]
    elif op == "store":
        vty = p.type_(ts); a = v_(vty); ts.eat(","); pty = p.type_(ts); b = v_(pty); ins.ops = [a + (vty,), b + (pty,)]; ins.ty = None
    elif op == "alloca":
        ins.allocty = p.type_(ts); ts.eat(","); ins.align = None
        if ts.val() == "align": ts.next(); ins.align = int(ts.next()[1])
        ins.ty = T_ptr(ins.allocty, 0)
    elif op == "ret":
        if ts.val() == "void": ts.next(); ins.ops = []
        else: ty = p.type_(ts); ins.ops = [v_(ty) + (ty,)]
        ins.ty = None
    elif op == "br":
        if ts.val() == "label": ts.next(); ins.ops = [("bb", int(ts.next()[1][1:]))]
        else:
            ts.next(); c = v_(T_int(1)); ts.eat(","); ts.eat("label"); t1 = int(ts.next()[1][1:]); ts.eat(","); ts.eat("label"); t2 = int(ts.next()[1][1:])
            ins.ops = [c, ("bb", t1), ("bb", t2)]
        ins.ty = None
    elif op == "phi":
        ty = p.type_(ts); ins.ty = ty; inc = []
        while True:
            ts.eat("["); a = v_(ty) if True else None; ts.eat(","); b = int(ts.next()[1][1:]); ts.eat("]"); inc.append((a, b))
            if not ts.accept(","): break
        ins.ops = inc
    elif op == "shufflevector":
        t1 = p.type_(ts); a = v_(t1); ts.eat(","); t2 = p.type_(ts); b = v_(t2); ts.eat(","); mty = p.type_(ts); mk = v_(mty)
        ins.ops = [a, b, mk]; ins.opty = t1; ins.mask = mk[1]; ins.ty = T_vec(mty[1], t1[2])
    elif op == "insertelement":
        t1 = p.type_(ts); a = v_(t1); ts.eat(","); t2 = p.type_(ts); b = v_(t2); ts.eat(","); t3 = p.type_(ts); c = v_(t3); ins.ops = [a, b, c]; ins.ty = t1; ins.opty = t1
        ins.idxty = t3
    elif op == "extractelement":
        t1 = p.type_(ts); a = v_(t1); ts.eat(","); t2 = p.type_(ts); b = v_(t2); ins.ops = [a, b]; ins.ty = t1[2]; ins.opty = t1
    elif op == "extractvalue":
        t1 = p.type_(ts); a = v_(t1); idx = []
        while ts.accept(","): idx.append(int(ts.next()[1]))
        t = t1
        for x in idx:
            if t[0] == "named": t = m.named_types[t[1]]
            t = t[1][x] if t[0] == "struct" else t[2]
        ins.ops = [a]; ins.idx = idx; ins.ty = t; ins.opty = t1
        return ins
    elif op == "insertvalue":
        t1 = p.type_(ts); a = v_(t1); ts.eat(","); t2 = p.type_(ts); b = v_(t2); idx = []
        while ts.accept(","): idx.append(int(ts.next()[1]))
        ins.ops = [a, b]; ins.idx = idx; ins.ty = t1; ins.opty = t1; ins.opty2 = t2
        return ins
    elif op == "call":
        rty = p.type_(ts)
        fty = None
        callee = ts.next()
        if callee[0] != "glob": raise ParseError("indirect call")
        ts.eat("("); args = []; pat = []
        while ts.val() != ")":
            aty = p.type_(ts); at = []
            while ts.kind() == "word" and ts.val() in PARAM_ATTRS:
                w = ts.next()[1]
                if w == "align": at.append(f"align {ts.next()[1]}")
                else: at.append(w)
            pat.append(at); args.append(v_(aty) + (aty,)); ts.accept(",")
        ts.eat(")")
        ins.callee = sname(callee[1]); ins.ops = args; ins.ty = None if rty == VOID else rty; ins.rty = rty
        if ts.kind() == "attr": ins.attr = int(ts.next()[1][1:])
        if ins.ty is None: ins.num = None
        ins.param_attrs = pat
    else: raise ParseError(f"instruction {op}: {s[:80]}")
    if op not in ("call",) or True:
        mdattach()
    return ins


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# metadata
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def mdline(m, p, s):
    mm = re.match(r"!(\d+) = (distinct )?!\{(.*)\}$", s)
    if mm:
        ts = TS(lex(mm[3])); ops = []
        while not ts.eof():
            ops.append(p.operand_md(ts)); ts.accept(",")
        m.md[int(mm[1])] = (bool(mm[2]), ops); return
    mm = re.match(r"!([A-Za-z_][\w.]*) = !\{(.*)\}$", s)
    if mm:
        ids = [int(x.strip()[1:]) for x in mm[2].split(",") if x.strip()]
        m.named.append((mm[1], ids)); return
    raise ParseError(f"metadata line {s[:100]!r}")
