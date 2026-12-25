"""A C preprocessor for Metal sources (4.INIX-540). Standard library only.

Handles #include "file" (searched next to the including file and in the given include directories), #include <metal_*> and other system headers (dropped: the language library is built in),
#define / #undef (object-like and function-like macros, # and ## operators, __VA_ARGS__), #if / #ifdef / #ifndef / #elif / #else / #endif with defined(), integer arithmetic, comparison and
logical operators, #pragma (dropped), #error (an error), line continuations, and comments. Nothing else: a directive it does not know is a PPError (a subclass of metal.Unsupported).
Predefined: __METAL_VERSION__ (given), __METAL__, __APPLE__, TARGET_OS_* (0 or 1 by platform), __HAVE_* are left undefined.
"""
import os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import metal


class PPError(metal.Unsupported):
    pass


IDENT = re.compile(r"[A-Za-z_]\w*")
TOKEN = re.compile(r'\s+|//[^\n]*|/\*.*?\*/|"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'|\d[\w.]*(?:[eEpP][+-]\d+)?|[A-Za-z_]\w*|\.\.\.|##|<<=|>>=|<<|>>|<=|>=|==|!=|&&|\|\||->|::|[-+*/%&|^~!<>=?:;,.(){}\[\]#]', re.S)


def strip_comments(text):
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c == '"' or c == "'":
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == "\\" else 1
            out.append(text[i:j + 1]); i = j + 1
        elif text.startswith("//", i):
            j = text.find("\n", i); j = n if j < 0 else j; i = j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2); j = n if j < 0 else j + 2
            out.append(" " + "\n" * text.count("\n", i, j)); i = j
        else: out.append(c); i += 1
    return "".join(out)


def lines_of(text):
    """Logical lines (continuations joined), with the number of physical lines each spans so that line counts are kept."""
    text = strip_comments(text.replace("\r\n", "\n"))
    out, cur, span = [], "", 0
    for ln in text.split("\n"):
        if ln.endswith("\\"): cur += ln[:-1]; span += 1; continue
        out.append((cur + ln, span + 1)); cur, span = "", 0
    return out


def tokenize(s):
    return [m.group(0) for m in TOKEN.finditer(s)]


class Macro:
    def __init__(self, name, params, body, variadic=False): self.name, self.params, self.body, self.variadic = name, params, body, variadic


class PP:
    def __init__(self, include_dirs=(), defines=None, files=None):
        self.dirs = list(include_dirs); self.macros = {}; self.out = []; self.once = set(); self.files = files or {}
        for k, v in (defines or {}).items(): self.macros[k] = Macro(k, None, tokenize(str(v)))

    # ---- macro expansion ----
    def expand(self, toks, hide=frozenset()):
        out, i = [], 0
        while i < len(toks):
            t = toks[i]
            if t.isspace() or not IDENT.fullmatch(t) or t in hide or t not in self.macros:
                out.append(t); i += 1; continue
            m = self.macros[t]
            if m.params is None:
                out += self.expand(m.body, hide | {t}); i += 1; continue
            j = i + 1
            while j < len(toks) and toks[j].isspace(): j += 1
            if j >= len(toks) or toks[j] != "(":
                out.append(t); i += 1; continue
            args, cur, depth = [], [], 0
            j += 1
            while j < len(toks):
                x = toks[j]
                if x == "(": depth += 1
                if x == ")":
                    if depth == 0: break
                    depth -= 1
                if x == "," and depth == 0: args.append(cur); cur = []
                else: cur.append(x)
                j += 1
            else: raise PPError(f"unterminated call of macro {t}")
            args.append(cur)
            if m.params == [] and args == [[]]: args = []
            out += self.expand(self.substitute(m, args, hide), hide | {t}); i = j + 1
        return out

    def substitute(self, m, args, hide):
        names = list(m.params)
        if m.variadic: names.append("__VA_ARGS__")
        if len(args) < len(m.params) or (len(args) > len(m.params) and not m.variadic): raise PPError(f"macro {m.name}: wrong number of arguments")
        vals = {n: args[k] for k, n in enumerate(m.params)}
        if m.variadic:
            rest = args[len(m.params):]; va = []
            for k, a in enumerate(rest): va += ([","] if k else []) + a
            vals["__VA_ARGS__"] = va
        body, out, i = [t for t in m.body], [], 0
        body = [t for t in body]
        while i < len(body):
            t = body[i]
            if t == "#" and i + 1 < len(body):
                j = i + 1
                while body[j].isspace(): j += 1
                if body[j] in vals:
                    out.append('"' + "".join(vals[body[j]]).strip().replace('"', '\\"') + '"'); i = j + 1; continue
            if t == "##":
                while out and out[-1].isspace(): out.pop()
                j = i + 1
                while j < len(body) and body[j].isspace(): j += 1
                r = body[j]; r = "".join(vals[r]).strip() if r in vals else r
                prev = out.pop() if out else ""
                out.append(prev + r); i = j + 1; continue
            if t in vals:
                # an argument next to ## is not expanded
                nxt = i + 1
                while nxt < len(body) and body[nxt].isspace(): nxt += 1
                if nxt < len(body) and body[nxt] == "##": out += vals[t]
                else: out += self.expand(vals[t], hide)
            else: out.append(t)
            i += 1
        return out

    # ---- #if ----
    def eval_cond(self, text):
        toks = tokenize(text)
        # defined X / defined(X)
        res, i = [], 0
        toks = [t for t in toks if not t.isspace()]
        while i < len(toks):
            if toks[i] == "defined":
                if toks[i + 1] == "(": name = toks[i + 2]; i += 4
                else: name = toks[i + 1]; i += 2
                res.append("1" if name in self.macros else "0")
            else: res.append(toks[i]); i += 1
        res = [t for t in self.expand(res) if not t.isspace()]
        res = ["0" if IDENT.fullmatch(t) and t not in ("true", "false") else ("1" if t == "true" else "0" if t == "false" else t) for t in res]
        expr = " ".join(res)
        expr = re.sub(r"(\d+)[uUlL]+", r"\1", expr)
        expr = expr.replace("&&", " and ").replace("||", " or ").replace("!=", "!=").replace("/", "//")
        expr = re.sub(r"!(?!=)", " not ", expr)
        if re.search(r"[^0-9a-fA-Fx\s()+\-*%<>=!&|^~andortn/]", expr): raise PPError(f"unsupported #if expression {text.strip()!r}")
        try: return bool(eval(expr, {"__builtins__": {}}, {}))
        except Exception as e: raise PPError(f"cannot evaluate #if {text.strip()!r}: {e}")

    # ---- driver ----
    def find(self, name, cur):
        for d in [os.path.dirname(cur)] + self.dirs:
            p = os.path.join(d, name)
            if os.path.exists(p): return p
        return None

    def run(self, path, text=None):
        text = open(path, encoding="utf-8", errors="replace").read() if text is None else text
        stack = []   # [taking, taken_any, parent_active]
        active = True
        for line, span in lines_of(text):
            s = line.strip()
            if s.startswith("#"):
                d = s[1:].strip(); m = re.match(r"(\w+)\s*(.*)", d, re.S)
                if not m:
                    continue
                kw, rest = m.group(1), m.group(2)
                if kw in ("if", "ifdef", "ifndef"):
                    if not active: stack.append([False, True, False]); continue
                    c = self.eval_cond(rest) if kw == "if" else ((rest.strip() in self.macros) if kw == "ifdef" else (rest.strip() not in self.macros))
                    stack.append([c, c, True]); active = c; continue
                if kw == "elif":
                    st = stack[-1]
                    if not st[2]: continue
                    if st[1]: st[0] = False
                    else: st[0] = self.eval_cond(rest); st[1] = st[0]
                    active = st[0]; continue
                if kw == "else":
                    st = stack[-1]
                    if not st[2]: continue
                    st[0] = not st[1]; st[1] = True; active = st[0]; continue
                if kw == "endif":
                    st = stack.pop(); active = all(x[0] or not x[2] for x in stack) if stack else True
                    active = all(x[0] for x in stack if x[2]) if stack else True
                    continue
                if not active: continue
                if kw == "define":
                    mm = re.match(r"(\w+)(\((.*?)\))?(?:\s+(.*))?$", rest, re.S)
                    if not mm: raise PPError(f"bad #define {rest!r}")
                    name, params, body = mm.group(1), mm.group(3), mm.group(4) or ""
                    if mm.group(2) is not None and rest[len(name)] != "(": params = None
                    if params is None: self.macros[name] = Macro(name, None, tokenize(body.strip()))
                    else:
                        ps = [p.strip() for p in params.split(",") if p.strip()]; va = bool(ps) and ps[-1] == "..."
                        if va: ps = ps[:-1]
                        self.macros[name] = Macro(name, ps, tokenize(body.strip()), va)
                    continue
                if kw == "undef": self.macros.pop(rest.strip(), None); continue
                if kw in ("include", "import"):
                    mm = re.match(r'"([^"]+)"|<([^>]+)>', rest.strip())
                    if not mm: raise PPError(f"bad #include {rest!r}")
                    if mm.group(2):   # a system header
                        continue
                    f = self.find(mm.group(1), path)
                    if f is None: raise PPError(f"#include \"{mm.group(1)}\" not found")
                    key = os.path.realpath(f)
                    if key in self.once: continue
                    sub = PP.__new__(PP); sub.__dict__ = self.__dict__
                    sub.run(f); continue
                if kw == "pragma":
                    if rest.strip().startswith("once"): self.once.add(os.path.realpath(path))
                    continue
                if kw == "error": raise PPError(f"#error {rest}")
                if kw in ("line", "warning"): continue
                raise PPError(f"unsupported directive #{kw}")
            if active:
                self.out.append("".join(self.expand(tokenize(line))))
            else: self.out.append("")
            self.out += [""] * (span - 1)
        return "\n".join(self.out)


TARGETS = {"macosx": dict(TARGET_OS_OSX=1, TARGET_OS_MAC=1, TARGET_OS_IPHONE=0, TARGET_OS_IOS=0, TARGET_OS_TV=0, TARGET_OS_SIMULATOR=0, TARGET_OS_VISION=0, TARGET_OS_WATCH=0),
           "iphoneos": dict(TARGET_OS_OSX=0, TARGET_OS_MAC=1, TARGET_OS_IPHONE=1, TARGET_OS_IOS=1, TARGET_OS_TV=0, TARGET_OS_SIMULATOR=0, TARGET_OS_VISION=0, TARGET_OS_WATCH=0)}


def preprocess(path, include_dirs=(), defines=None, platform="macosx"):
    base = {"__METAL__": 1, "__APPLE__": 1, "__METAL_VERSION__": 400, **TARGETS.get(platform.rstrip("27"), TARGETS["macosx"])}
    base.update(defines or {})
    pp = PP(include_dirs, base)
    return pp.run(path)
