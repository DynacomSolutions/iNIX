"""A small MSL parser for the Linux Metal front end (4.INIX-532). Standard library only.

Parses the subset the lowering in msl.py can place: structs, `constant T name [[function_constant(N)]];`, `using Name = mesh<...>;`, kernel, vertex, fragment and [[mesh]] functions with
attributed parameters, and bodies of declarations, assignments, `if`, `for`, calls and `return`. Anything else is a ParseError, which msl.py reports as unsupported: the front end never
guesses.

AST: tuples (kind, ...). Expressions: ("num", text), ("id", name), ("bin", op, l, r), ("un", op, e), ("call", callee, [args]), ("idx", base, index), ("mem", base, name),
("brace", [items]), ("ns", "a::b"). Statements: ("decl", type, name, array_len or None, init or None), ("assign", op, lhs, rhs), ("expr", e), ("if", cond, [then], [else]),
("for", init, cond, step, [body]), ("return", e or None).
"""
import re


class ParseError(Exception):
    pass


TOK = re.compile(r"""\s+|//[^\n]*|/\*.*?\*/|(?P<num>(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?[fFuUhH]?)|(?P<id>[A-Za-z_]\w*)|(?P<op>\[\[|\]\]|::|<<=|>>=|<<|>>|[-+*/&|^]=|==|!=|<=|>=|&&|\|\||[-+*/%&|^~!<>=?:;,.(){}\[\]#])""", re.S)


def lex(src):
    out, pos = [], 0
    while pos < len(src):
        m = TOK.match(src, pos)
        if not m: raise ParseError(f"cannot read the source at offset {pos}: {src[pos:pos + 20]!r}")
        pos = m.end()
        if m.lastgroup: out.append((m.lastgroup, m.group(m.lastgroup)))
    return out


QUAL = {"device", "constant", "threadgroup", "thread", "const", "static", "inline", "object_data"}
BIN = [["||"], ["&&"], ["|"], ["^"], ["&"], ["==", "!="], ["<", ">", "<=", ">="], ["<<", ">>"], ["+", "-"], ["*", "/", "%"]]
ASSIGN = {"=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>="}
TYPEWORDS = {"float", "half", "int", "uint", "short", "ushort", "char", "uchar", "bool", "void", "long", "ulong", "float2", "float3", "float4", "half2", "half3", "half4", "int2", "int3", "int4",
             "uint2", "uint3", "uint4", "sampler", "size_t", "uint3", "mesh_grid_properties"}


class P:
    def __init__(self, src):
        # preprocessor lines (#include, #define) are dropped; only `#include <metal_stdlib>` is expected
        lines = []
        for l in src.splitlines():
            if l.strip().startswith("#"):
                if not re.match(r"\s*#\s*include\s*<metal_stdlib>\s*$", l): raise ParseError(f"preprocessor line {l.strip()!r} is not supported")
                continue
            lines.append(l)
        self.t, self.i = lex("\n".join(lines)), 0
        self.structs, self.usings = {}, {}

    def peek(self, k=0): return self.t[self.i + k] if self.i + k < len(self.t) else ("eof", "")
    def val(self, k=0): return self.peek(k)[1]

    def eat(self, v=None, kind=None):
        t = self.peek()
        if (v is not None and t[1] != v) or (kind is not None and t[0] != kind): raise ParseError(f"expected {v or kind!r}, found {t[1]!r} (token {self.i})")
        self.i += 1; return t[1]

    def accept(self, v):
        if self.val() == v: self.i += 1; return True
        return False

    # ---- attributes and types ----
    def attrs(self):
        out = []
        while self.val() == "[[":
            self.eat("[[")
            while True:
                name = self.eat(kind="id")
                if self.accept("::"): name += "::" + self.eat(kind="id")
                args = []
                if self.accept("("):
                    while self.val() != ")" and self.peek()[0] != "eof":
                        args.append(self.eat()); self.accept(",")
                    self.eat(")")
                out.append((name, args))
                if not self.accept(","): break
            self.eat("]]")
        return out

    def type_(self):
        """qualifiers, a base name with an optional template argument list; returns {"quals", "base", "targs"}."""
        quals = []
        while self.val() in QUAL: quals.append(self.eat())
        base = self.eat(kind="id")
        while self.val() == "::": self.eat(); base += "::" + self.eat(kind="id")
        targs = None
        if self.val() == "<":
            self.eat("<"); targs, cur, depth = [], "", 0
            while True:
                if self.peek()[0] == "eof":
                    raise ParseError("unterminated template argument list")
                v = self.eat()
                if v == "<": depth += 1
                if v == ">" and depth == 0: break
                if v == ">": depth -= 1
                if v == "," and depth == 0: targs.append(cur.strip()); cur = ""; continue
                cur += v + (" " if v in ("," ) else "")
            targs.append(cur.strip())
        while self.val() in QUAL: quals.append(self.eat())
        return {"quals": quals, "base": base, "targs": targs}

    def is_type_start(self):
        v = self.val()
        if v in QUAL: return True
        if self.peek()[0] != "id": return False
        return v in TYPEWORDS or v in self.structs or v in self.usings or v in ("texture2d", "mesh", "metal") or (self.peek(1)[0] == "id" and self.val(1) not in ("return",)) \
            or (self.val(1) in ("*", "&") and self.peek(2)[0] == "id")

    # ---- expressions ----
    def expr(self, prec=0):
        if prec == len(BIN): return self.unary()
        l = self.expr(prec + 1)
        while self.peek()[0] == "op" and self.val() in BIN[prec]:
            op = self.eat()
            l = ("bin", op, l, self.expr(prec + 1))
        return l

    def top_expr(self):
        c = self.expr()
        if self.accept("?"):
            a = self.top_expr(); self.eat(":"); b = self.top_expr(); return ("sel", c, a, b)
        return c

    def unary(self):
        if self.val() in ("-", "!", "~", "+"):
            op = self.eat(); return ("un", op, self.unary())
        e = self.primary()
        while True:
            if self.val() == "[": self.eat(); i = self.top_expr(); self.eat("]"); e = ("idx", e, i)
            elif self.val() == ".": self.eat(); e = ("mem", e, self.eat(kind="id"))
            elif self.val() == "(":
                self.eat("("); args = []
                while self.val() != ")":
                    args.append(self.top_expr()); self.accept(",")
                self.eat(")"); e = ("call", e, args)
            else: return e

    def primary(self):
        t = self.peek()
        if t[0] == "num": self.i += 1; return ("num", t[1])
        if t[1] == "(":
            self.eat("("); e = self.top_expr(); self.eat(")"); return e
        if t[1] == "{":
            self.eat("{"); items = []
            while self.val() != "}":
                items.append(self.top_expr()); self.accept(",")
            self.eat("}"); return ("brace", items)
        if t[0] == "id":
            self.i += 1; name = t[1]
            while self.val() == "::": self.eat(); name += "::" + self.eat(kind="id")
            if self.val() == "<" and name in ("texture2d",): raise ParseError("templated expression")
            return ("id", name)
        raise ParseError(f"unexpected {t[1]!r} in an expression (token {self.i})")

    # ---- statements ----
    def block(self):
        self.eat("{"); out = []
        while self.val() != "}": out.append(self.stmt())
        self.eat("}"); return out

    def body(self):
        return self.block() if self.val() == "{" else [self.stmt()]

    def stmt(self):
        v = self.val()
        if v == "return":
            self.eat()
            e = None if self.val() == ";" else self.top_expr()
            self.eat(";"); return ("return", e)
        if v == "if":
            self.eat(); self.eat("("); c = self.top_expr(); self.eat(")"); a = self.body(); b = []
            if self.val() == "else": self.eat(); b = self.body()
            return ("if", c, a, b)
        if v == "for":
            self.eat(); self.eat("(")
            init = self.simple(); self.eat(";"); cond = self.top_expr(); self.eat(";"); step = self.simple(); self.eat(")")
            return ("for", init, cond, step, self.body())
        s = self.simple(); self.eat(";"); return s

    def simple(self):
        if self.is_decl():
            ty = self.type_()
            while self.val() in ("*", "&"): ty["quals"].append(self.eat())
            name = self.eat(kind="id"); n = None
            if self.accept("["): n = self.top_expr(); self.eat("]")
            init = None
            if self.accept("="): init = self.top_expr()
            return ("decl", ty, name, n, init)
        e = self.top_expr()
        if self.val() in ASSIGN:
            op = self.eat(); return ("assign", op, e, self.top_expr())
        return ("expr", e)

    def is_decl(self):
        v = self.val()
        if v in QUAL: return True
        if self.peek()[0] != "id": return False
        if v in TYPEWORDS or v in self.structs or v in self.usings: return self.peek(1)[0] == "id" or self.val(1) in ("*", "&")
        return False

    # ---- top level ----
    def module(self):
        funcs, consts = [], []
        while self.peek()[0] != "eof":
            v = self.val()
            if v == "using":
                self.eat()
                if self.val() == "namespace":
                    self.eat(); self.eat(kind="id"); self.eat(";"); continue
                name = self.eat(kind="id"); self.eat("="); ty = self.type_(); self.eat(";"); self.usings[name] = ty; continue
            if v == "struct":
                self.eat(); name = self.eat(kind="id"); self.eat("{"); fields = []
                while self.val() != "}":
                    ty = self.type_()
                    while self.val() in ("*", "&"): ty["quals"].append(self.eat())
                    fname = self.eat(kind="id"); fields.append({"type": ty, "name": fname, "attrs": self.attrs()}); self.eat(";")
                self.eat("}"); self.eat(";"); self.structs[name] = fields; continue
            if v == "constant" and self.val(1) in TYPEWORDS and self.peek(2)[0] == "id":
                ty = self.type_(); name = self.eat(kind="id"); at = self.attrs(); self.eat(";"); consts.append({"type": ty, "name": name, "attrs": at}); continue
            pre = self.attrs()
            kind = None
            if self.val() in ("kernel", "vertex", "fragment"): kind = self.eat()
            if any(a[0] == "mesh" for a in pre): kind = "mesh"
            if any(a[0] == "object" for a in pre): kind = "object"
            if kind is None: raise ParseError(f"function without kernel, vertex, fragment or [[mesh]]: token {self.i} {self.val()!r}")
            ret = self.type_(); name = self.eat(kind="id"); self.eat("("); params = []
            while self.val() != ")":
                ty = self.type_()
                while self.val() in ("*", "&"): ty["quals"].append(self.eat())
                pname = self.eat(kind="id"); params.append({"type": ty, "name": pname, "attrs": self.attrs()}); self.accept(",")
            self.eat(")")
            funcs.append({"kind": kind, "ret": ret, "name": name, "params": params, "body": self.block()})
        return {"funcs": funcs, "consts": consts, "structs": self.structs, "usings": self.usings}


def parse(src):
    return P(src).module()
