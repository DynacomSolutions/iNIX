"""MSL lexer and parser for the general front end (4.INIX-540). Standard library only.

Input: preprocessed source (mslpp.py). Output: a tree of small node objects (`Node(kind, **fields)`), covering the C++ subset real Metal shaders use:

  top level   using namespace / using alias / typedef / struct (members, member functions, constructors refused) / enum (refused) / global `constant`/`constexpr` variables / functions with
              attributes (kernel, vertex, fragment, [[stitchable]], inline, static) / templates (ParseError)
  types       scalar and vector names, matrices, texture and sampler types with template arguments, user types, `const`, address-space qualifiers, pointers, references, arrays
  statements  declarations (several declarators, array and constructor initialisers), expressions, if/else, for, while, do, return, break, continue, switch (refused), blocks
  expressions the full C operator set with precedence, ternary, casts (C and functional), constructor calls, member access and swizzles, subscripts, calls (also through `a.b()` and
              `ns::f()`), literals with suffixes, brace initialisers, sizeof

A construct outside this is a ParseError (a subclass of metal.Unsupported). The parser does no name resolution: `T x;`-versus-`a * b;` is decided with the set of type names seen so far.
"""
import os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import metal


class ParseError(metal.Unsupported):
    pass


class Node:
    def __init__(self, kind_, **kw): self.kind = kind_; self.__dict__.update(kw)

    def copy(self, **ch):
        d = {k: v for k, v in self.__dict__.items() if k != "kind"}; d.update(ch)
        if "quals" in d: d["quals"] = list(d["quals"])
        return Node(self.kind, **d)
    def __repr__(self): return "Node(" + self.kind + ", " + ", ".join(f"{k}={v!r}" for k, v in self.__dict__.items() if k != "kind") + ")"


TOK = re.compile(r'''(?P<ws>\s+)|(?P<num>0[xX][0-9a-fA-F]+[uUlL]*|(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?[fFhHuUlL]*)|(?P<id>[A-Za-z_]\w*)|(?P<str>"(?:[^"\\]|\\.)*")|(?P<chr>'(?:[^'\\]|\\.)')|(?P<op>\[\[|\]\]|<<=|>>=|\.\.\.|->|::|<<|>>|<=|>=|==|!=|&&|\|\||\+\+|--|[-+*/%&|^]=|[-+*/%&|^~!<>=?:;,.(){}\[\]#])''')
KEYWORDS = {"if", "else", "for", "while", "do", "return", "break", "continue", "switch", "case", "default", "struct", "class", "union", "enum", "typedef", "using", "namespace", "template",
            "typename", "const", "constexpr", "static", "inline", "sizeof", "auto", "true", "false", "nullptr", "operator", "volatile", "extern", "goto"}
SCALARS = {"bool", "char", "uchar", "short", "ushort", "int", "uint", "long", "ulong", "half", "float", "void", "size_t", "ptrdiff_t", "bfloat", "unsigned", "signed", "double"}
VEC = re.compile(r"(bool|char|uchar|short|ushort|int|uint|long|ulong|half|float|bfloat)([234])$")
MAT = re.compile(r"(half|float)([234])x([234])$")
TYPE_TEMPLATES = {"texture1d", "texture1d_array", "texture2d", "texture2d_array", "texture3d", "texturecube", "texturecube_array", "texture2d_ms", "depth2d", "depth2d_array", "depthcube",
                  "texture_buffer", "atomic", "array", "vec", "packed_vec", "simdgroup_matrix", "mesh", "uniform", "device", "constant", "threadgroup", "thread", "ray"}
QUALS = {"const", "constexpr", "static", "inline", "device", "constant", "threadgroup", "thread", "threadgroup_imageblock", "ray_data", "object_data", "volatile", "extern", "register"}
FUNC_QUALS = {"kernel", "vertex", "fragment", "mesh", "object", "visible", "intersection"}


def lex(src):
    out, pos, line = [], 0, 1
    while pos < len(src):
        m = TOK.match(src, pos)
        if not m: raise ParseError(f"cannot read the source at line {line}: {src[pos:pos + 25]!r}")
        k = m.lastgroup; t = m.group(k)
        if k == "ws": line += t.count("\n")
        else: out.append((k, t, line))
        pos = m.end()
    return out


class Parser:
    def __init__(self, src):
        self.t, self.i = lex(src), 0
        self.types = set(); self.aliases = {}

    # ---- token helpers ----
    def peek(self, k=0): return self.t[self.i + k] if self.i + k < len(self.t) else ("eof", "", 0)
    def val(self, k=0): return self.peek(k)[1]
    def kind(self, k=0): return self.peek(k)[0]
    def line(self): return self.peek()[2]
    def next(self): t = self.peek(); self.i += 1; return t

    def err(self, msg): raise ParseError(f"line {self.line()}: {msg} (at {self.val()!r})")

    def eat(self, v):
        if self.val() != v: self.err(f"expected {v!r}")
        self.i += 1

    def accept(self, v):
        if self.val() == v and self.kind() in ("op", "id"): self.i += 1; return True
        return False

    def ident(self):
        if self.kind() != "id": self.err("expected an identifier")
        return self.next()[1]

    # ---- attributes ----
    def attrs(self):
        out = []
        while self.val() == "[[":
            self.i += 1
            while True:
                name = self.ident()
                while self.accept("::"): name += "::" + self.ident()
                args = []
                if self.accept("("):
                    depth = 0
                    cur = []
                    while not (self.val() == ")" and depth == 0):
                        v = self.next()[1]
                        if v == "(": depth += 1
                        if v == ")": depth -= 1
                        if v == "," and depth == 0: args.append("".join(cur)); cur = []
                        else: cur.append(v)
                    if cur: args.append("".join(cur))
                    self.eat(")")
                out.append((name, args))
                if not self.accept(","): break
            self.eat("]]")
        return out

    # ---- types ----
    def is_type_start(self, k=0):
        t, v = self.kind(k), self.val(k)
        if t != "id": return False
        if v in QUALS or v in SCALARS or v == "auto" or v == "typename": return True
        if v in self.types or VEC.match(v) or MAT.match(v): return True
        if v in TYPE_TEMPLATES and self.val(k + 1) == "<": return True
        if v in ("sampler", "metal", "simd", "metal_stdlib") : return True
        if v in ("struct", "enum", "union", "class"): return True
        return False

    def type_(self):
        quals = []
        while self.kind() == "id" and self.val() in QUALS: quals.append(self.next()[1])
        if self.val() in ("struct", "class", "union", "enum"): self.i += 1
        lead = self.accept("::")
        name = self.ident()
        if name == "unsigned" or name == "signed":
            if self.val() in ("char", "short", "int", "long"): name = ("u" if name == "unsigned" else "") + self.ident()
            else: name = "uint" if name == "unsigned" else "int"
        while self.val() == "::":
            self.i += 1; part = self.ident()
            if name in ("metal", "simd", "fast", "precise", "coherent") or True: name = part if name in ("metal", "simd", "std") else name + "::" + part
        targs = None
        if self.val() == "<" and (name in TYPE_TEMPLATES or name in self.types):
            self.i += 1; targs = []
            while self.val() != ">":
                targs.append(self.type_arg())
                if not self.accept(","): break
            self.eat(">")
        while self.kind() == "id" and self.val() in QUALS: quals.append(self.next()[1])
        if name in self.aliases and targs is None:
            t = self.aliases[name]
            return Node("type", name=t.name, targs=t.targs, quals=quals + list(t.quals), ptr=t.ptr, ref=t.ref, alias=name)
        return Node("type", name=name, targs=targs, quals=quals, ptr=0, ref=0)

    def type_arg(self):
        if self.kind() == "num": return Node("const", value=self.next()[1])
        if self.is_type_start() or self.kind() == "id" and self.val() in self.types: return self.type_()
        if self.kind() == "op" and self.val() in ("-",): self.i += 1; return Node("const", value="-" + self.next()[1])
        # topology::triangle etc.
        n = self.ident()
        while self.accept("::"): n += "::" + self.ident()
        return Node("const", value=n)

    def declarator_suffix(self, ty):
        while self.val() in ("*", "&"):
            if self.next()[1] == "*": ty = ty.copy(ptr=ty.ptr + 1)
            else: ty = ty.copy(ref=ty.ref + 1)
            while self.kind() == "id" and self.val() in QUALS: ty.quals.append(self.next()[1])
        return ty

    # ---- expressions ----
    PREC = [["||"], ["&&"], ["|"], ["^"], ["&"], ["==", "!="], ["<", ">", "<=", ">="], ["<<", ">>"], ["+", "-"], ["*", "/", "%"]]
    ASSIGN = {"=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>="}

    def expr(self):
        e = self.assign()
        while self.val() == "," and self.kind() == "op" and self.comma_ok:
            self.i += 1; e = Node("comma", left=e, right=self.assign())
        return e

    comma_ok = True

    def assign(self):
        lhs = self.ternary()
        if self.kind() == "op" and self.val() in self.ASSIGN:
            op = self.next()[1]; return Node("assign", op=op, lhs=lhs, rhs=self.assign(), line=self.line())
        return lhs

    def ternary(self):
        c = self.binary(0)
        if self.val() == "?" and self.kind() == "op":
            self.i += 1; saved = self.comma_ok; self.comma_ok = True
            a = self.expr(); self.comma_ok = saved; self.eat(":"); b = self.assign()
            return Node("select", cond=c, a=a, b=b)
        return c

    def binary(self, lvl):
        if lvl == len(self.PREC): return self.unary()
        e = self.binary(lvl + 1)
        while self.kind() == "op" and self.val() in self.PREC[lvl]:
            if self.val() == ">" and self.angle > 0: break
            op = self.next()[1]; e = Node("bin", op=op, left=e, right=self.binary(lvl + 1), line=self.line())
        return e

    angle = 0

    def unary(self):
        t, v = self.kind(), self.val()
        if t == "op" and v in ("-", "+", "!", "~"):
            self.i += 1; return Node("un", op=v, e=self.unary())
        if t == "op" and v in ("++", "--"):
            self.i += 1; return Node("preinc", op=v, e=self.unary())
        if t == "op" and v in ("*", "&"):
            self.i += 1; return Node("deref" if v == "*" else "addr", e=self.unary())
        if t == "id" and v == "sizeof":
            self.i += 1; self.eat("(")
            ty = self.type_() if self.is_type_start() else None
            if ty is None: self.err("sizeof of an expression")
            ty = self.declarator_suffix(ty); self.eat(")"); return Node("sizeof", ty=ty)
        if t == "op" and v == "(" and self.cast_ahead():
            self.i += 1; ty = self.declarator_suffix(self.type_()); self.eat(")")
            return Node("cast", ty=ty, e=self.unary(), line=self.line())
        return self.postfix(self.primary())

    def cast_ahead(self):
        """`( type )` followed by something that begins an operand: decided by parsing the type speculatively."""
        if not self.is_type_start(1): return False
        save = self.i
        try:
            self.i += 1; self.declarator_suffix(self.type_())
            ok = self.val() == ")"
            nxt = self.t[self.i + 1] if self.i + 1 < len(self.t) else ("eof", "", 0)
            return ok and (nxt[0] in ("id", "num") or nxt[1] in ("(", "-", "!", "~", "+", "*", "&"))
        except ParseError: return False
        finally: self.i = save

    def postfix(self, e):
        while True:
            v = self.val()
            if self.kind() != "op": return e
            if v == "(":
                self.i += 1; args = []
                saved = self.comma_ok; self.comma_ok = False
                while self.val() != ")":
                    args.append(self.assign())
                    if not self.accept(","): break
                self.comma_ok = saved; self.eat(")"); e = Node("call", fn=e, args=args, line=self.line())
            elif v == "[": self.i += 1; saved = self.comma_ok; self.comma_ok = True; ix = self.expr(); self.comma_ok = saved; self.eat("]"); e = Node("index", base=e, index=ix, line=self.line())
            elif v in (".", "->"):
                self.i += 1; e = Node("member", base=e, name=self.ident(), arrow=(v == "->"), line=self.line())
            elif v in ("++", "--"): self.i += 1; e = Node("postinc", op=v, e=e)
            else: return e

    def primary(self):
        k, v, ln = self.peek()
        if k == "num": self.i += 1; return Node("num", text=v, line=ln)
        if k == "str": self.i += 1; return Node("str", text=v)
        if k == "chr": self.i += 1; return Node("num", text=str(ord(v[1])), line=ln)
        if v == "(" and k == "op":
            self.i += 1; saved = self.comma_ok; self.comma_ok = True; e = self.expr(); self.comma_ok = saved; self.eat(")"); return Node("paren", e=e)
        if v == "{" and k == "op":
            self.i += 1; items = []
            while self.val() != "}":
                items.append(self.assign())
                if not self.accept(","): break
            self.eat("}"); return Node("brace", items=items)
        if k == "id" and v in ("true", "false"): self.i += 1; return Node("bool", value=(v == "true"))
        if k == "id":
            if self.is_type_start() and (v in SCALARS or VEC.match(v) or MAT.match(v) or v in TYPE_TEMPLATES or v in self.types or v == "sampler" or v == "metal"):
                # a constructor/type name used as an expression: T(...), T<...>(...), T{...}
                if self.val(1) in ("(", "{", "<", "::") or True:
                    ty = self.type_()
                    return Node("typename", ty=ty, line=ln)
            self.i += 1; name = v
            while self.val() == "::" and self.kind() == "op":
                self.i += 1; part = self.ident(); name = part if name in ("metal", "simd", "std") else name + "::" + part
            if name in KEYWORDS and name not in ("this",): self.err(f"keyword {name} in an expression")
            return Node("id", name=name, line=ln)
        self.err("unexpected token in an expression")

    # ---- statements ----
    def block(self):
        self.eat("{"); out = []
        while self.val() != "}":
            if self.kind() == "eof": self.err("unterminated block")
            out.append(self.stmt())
        self.eat("}"); return Node("block", body=out)

    def stmt(self):
        k, v, ln = self.peek()
        if k == "op" and v == "{": return self.block()
        if k == "op" and v == ";": self.i += 1; return Node("empty")
        if k == "id":
            if v == "return":
                self.i += 1; e = None if self.val() == ";" else self.expr(); self.eat(";"); return Node("return", e=e, line=ln)
            if v == "if":
                self.i += 1; self.eat("("); c = self.expr(); self.eat(")"); a = self.stmt(); b = None
                if self.val() == "else" and self.kind() == "id": self.i += 1; b = self.stmt()
                return Node("if", cond=c, then=a, els=b, line=ln)
            if v == "for":
                self.i += 1; self.eat("(")
                init = None if self.val() == ";" else self.simple_stmt(); self.eat(";")
                cond = None if self.val() == ";" else self.expr(); self.eat(";")
                step = None if self.val() == ")" else self.expr(); self.eat(")")
                return Node("for", init=init, cond=cond, step=step, body=self.stmt(), line=ln)
            if v == "while":
                self.i += 1; self.eat("("); c = self.expr(); self.eat(")"); return Node("while", cond=c, body=self.stmt(), line=ln)
            if v == "do":
                self.i += 1; b = self.stmt(); self.eat("while"); self.eat("("); c = self.expr(); self.eat(")"); self.eat(";"); return Node("dowhile", cond=c, body=b, line=ln)
            if v == "break": self.i += 1; self.eat(";"); return Node("break")
            if v == "continue": self.i += 1; self.eat(";"); return Node("continue")
            if v in ("switch", "goto", "case", "default"): self.err(f"{v} is not supported")
            if v == "discard_fragment": pass
        s = self.simple_stmt(); self.eat(";"); return s

    def simple_stmt(self):
        if self.is_decl_start(): return self.declaration()
        return Node("expr", e=self.expr())

    def is_decl_start(self):
        if self.kind() != "id": return False
        v = self.val()
        if v in QUALS or v == "auto": return True
        if v in SCALARS or VEC.match(v) or MAT.match(v): return self.val(1) not in ("(", "::", ".") or self.val(1) == "::" and False
        if v in TYPE_TEMPLATES and self.val(1) == "<": return True
        if v == "sampler": return self.kind(1) == "id"
        if v in self.types or v in self.aliases:
            return self.kind(1) == "id" or self.val(1) in ("*", "&") and self.kind(2) == "id" or self.val(1) == "<"
        if v in ("metal", "simd") and self.val(1) == "::": return True
        return False

    def declaration(self):
        ln = self.line()
        base = self.type_()
        decls = []
        while True:
            ty = self.declarator_suffix(base.copy())
            name = self.ident(); arr = None
            dims = []
            while self.accept("["):
                dims.append(None if self.val() == "]" else self.assign()); self.eat("]")
            init = None; ctor = None
            if self.accept("="): init = self.assign()
            elif self.val() == "(" and self.kind() == "op":
                self.i += 1; args = []; saved = self.comma_ok; self.comma_ok = False
                while self.val() != ")":
                    args.append(self.assign())
                    if not self.accept(","): break
                self.comma_ok = saved; self.eat(")"); ctor = args
            elif self.val() == "{" and self.kind() == "op": init = self.primary()
            decls.append(Node("var", ty=ty, name=name, dims=dims, init=init, ctor=ctor, line=ln))
            if not self.accept(","): break
        return Node("decl", vars=decls, line=ln)

    # ---- top level ----
    def module(self):
        items = []
        while self.kind() != "eof":
            it = self.top()
            if it is not None: items.append(it)
        return Node("module", items=items)

    def top(self):
        k, v, ln = self.peek()
        if v == ";" and k == "op": self.i += 1; return None
        if v == "using":
            self.i += 1
            if self.val() == "namespace":
                self.i += 1
                while self.kind() == "id" or self.val() == "::": self.i += 1
                self.eat(";"); return None
            name = self.ident(); self.eat("="); ty = self.declarator_suffix(self.type_()); self.eat(";")
            self.types.add(name); self.aliases[name] = ty if not ty.name == "mesh" else ty
            return Node("alias", name=name, ty=ty)
        if v == "namespace":
            self.i += 1; name = self.ident() if self.kind() == "id" else None; self.eat("{")
            items = []
            while self.val() != "}":
                it = self.top()
                if it is not None: items.append(it)
            self.eat("}"); return Node("namespace", name=name, items=items)
        if v == "template": self.err("templates are not supported")
        if v == "typedef":
            self.i += 1
            if self.val() in ("struct", "union") and (self.val(1) == "{" or self.kind(1) == "id" and self.val(2) == "{"):
                st = self.struct_def(); name = self.ident(); self.eat(";")
                if st.name is None or st.name != name: st.name = name
                self.types.add(name); return st
            ty = self.declarator_suffix(self.type_()); name = self.ident(); self.eat(";")
            self.types.add(name); self.aliases[name] = ty; return Node("alias", name=name, ty=ty)
        if v in ("struct", "union") and (self.val(1) == "{" or self.kind(1) == "id" and self.val(2) in ("{", ":")):
            st = self.struct_def(); self.eat(";"); return st
        if v in ("enum",) or v == "class": self.err("enum/class is not supported")
        attrs = self.attrs()
        quals = []
        while self.kind() == "id" and (self.val() in FUNC_QUALS or self.val() in ("inline", "static", "constexpr", "extern")):
            quals.append(self.next()[1])
        attrs += self.attrs()
        # global variable or function
        ty = self.type_()
        if "constexpr" in quals: ty.quals.append("constexpr")
        ty = self.declarator_suffix(ty)
        name = self.ident()
        while self.accept("::"): name += "::" + self.ident()
        if self.val() == "(":
            self.i += 1; params = []
            while self.val() != ")":
                if self.val() == "void" and self.val(1) == ")": self.i += 1; break
                pattrs0 = self.attrs()
                pty = self.declarator_suffix(self.type_())
                pname = self.ident() if self.kind() == "id" else None
                dims = []
                while self.accept("["): dims.append(None if self.val() == "]" else self.assign()); self.eat("]")
                pattrs = pattrs0 + self.attrs()
                default = self.assign() if self.accept("=") else None
                params.append(Node("param", ty=pty, name=pname, attrs=pattrs, dims=dims, default=default))
                if not self.accept(","): break
            self.eat(")")
            fattrs = attrs + self.attrs()
            if self.val() == ";": self.i += 1; return Node("funcdecl", ret=ty, name=name, params=params, quals=quals, attrs=fattrs, line=ln)
            body = self.block()
            return Node("func", ret=ty, name=name, params=params, quals=quals, attrs=fattrs, body=body, line=ln)
        # global variable(s)
        vars_ = []
        while True:
            dims = []
            while self.accept("["): dims.append(None if self.val() == "]" else self.assign()); self.eat("]")
            vattrs = self.attrs(); init = None
            if self.accept("="): init = self.assign()
            elif self.val() == "(":
                self.i += 1; args = []
                while self.val() != ")":
                    args.append(self.assign())
                    if not self.accept(","): break
                self.eat(")"); init = Node("ctor", ty=ty, args=args)
            elif self.val() == "{": init = self.primary()
            vars_.append(Node("gvar", ty=ty, name=name, dims=dims, init=init, attrs=attrs + vattrs, quals=quals, line=ln))
            if not self.accept(","): break
            ty = self.declarator_suffix(ty.copy(ptr=0, ref=0)); name = self.ident()
        self.eat(";")
        return Node("globals", vars=vars_)

    def struct_def(self):
        self.i += 1   # struct / union
        name = self.ident() if self.kind() == "id" else None
        if self.val() == ":": self.err("struct inheritance is not supported")
        if name: self.types.add(name)
        self.eat("{"); fields = []
        while self.val() != "}":
            if self.val() in ("template", "static", "friend", "operator", "typedef", "using", "enum", "struct"): self.err(f"struct member '{self.val()}' is not supported")
            attrs0 = self.attrs()
            ty = self.type_()
            if self.val() == "(" or (self.kind() == "id" and self.val(1) == "("): self.err("struct member functions and constructors are not supported")
            while True:
                t2 = self.declarator_suffix(ty.copy()); fname = self.ident(); dims = []
                while self.accept("["): dims.append(None if self.val() == "]" else self.assign()); self.eat("]")
                if self.val() == "(": self.err("struct member functions are not supported")
                fattrs = attrs0 + self.attrs(); default = self.assign() if self.accept("=") else None
                fields.append(Node("field", ty=t2, name=fname, dims=dims, attrs=fattrs, default=default))
                if not self.accept(","): break
            self.eat(";")
        self.eat("}")
        return Node("struct", name=name, fields=fields)


def parse(src):
    return Parser(src).module()
