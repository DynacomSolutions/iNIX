"""Types and name resolution for the general MSL front end (4.INIX-540).

Types are tuples:  ("bool",) ("char",) ("uchar",) ("short",) ("ushort",) ("int",) ("uint",) ("half",) ("float",) ("void",)
                   ("vec", n, scalar)   ("struct", name)   ("ptr", space, pointee)   ("ref", space, pointee)   ("array", n, elt)   ("tex", kind, scalar, access)   ("sampler",)
Struct layouts are in Sema.structs[name] = [(member, type, attrs)].

Sema.resolve(type_node) turns a parsed type into one of these (alias chains followed) or raises Unsupported.
"""
import os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import metal, mslast
from mslast import VEC, MAT

Unsupported = metal.Unsupported

SCALAR_NAMES = {"bool", "char", "uchar", "short", "ushort", "int", "uint", "half", "float", "void"}
INT_SCALARS = {"bool", "char", "uchar", "short", "ushort", "int", "uint"}
UNSIGNED = {"uchar", "ushort", "uint", "bool"}
BITS = {"bool": 1, "char": 8, "uchar": 8, "short": 16, "ushort": 16, "int": 32, "uint": 32, "half": 16, "float": 32}
SIZE = {"bool": 1, "char": 1, "uchar": 1, "short": 2, "ushort": 2, "int": 4, "uint": 4, "half": 2, "float": 4}


def S(name): return (name,)
BOOL, INT, UINT, HALF, FLOAT, VOID = S("bool"), S("int"), S("uint"), S("half"), S("float"), S("void")


def vec(n, sc): return ("vec", n, sc)
def is_scalar(t): return len(t) == 1 and t[0] in SCALAR_NAMES and t[0] != "void"
def is_vec(t): return t[0] == "vec"
def is_float(t): return t[0] in ("half", "float") or (t[0] == "vec" and t[2][0] in ("half", "float"))
def is_int(t): return t[0] in INT_SCALARS or (t[0] == "vec" and t[2][0] in INT_SCALARS)
def scalar_of(t): return t[2] if t[0] == "vec" else t
def lanes(t): return t[1] if t[0] == "vec" else 1
def with_scalar(t, sc): return vec(t[1], sc) if t[0] == "vec" else sc


def type_name(t):
    """The MSL spelling (for metadata strings)."""
    if t[0] == "vec": return f"{t[2][0]}{t[1]}"
    if t[0] in SCALAR_NAMES: return t[0]
    if t[0] == "struct": return t[1]
    if t[0] == "tex": return f"texture2d<{t[2][0]}, {t[3]}>"
    if t[0] == "sampler": return "sampler"
    return str(t)


def size_align(t, sema=None):
    if t[0] in SIZE: return SIZE[t[0]], SIZE[t[0]]
    if t[0] == "vec":
        e = SIZE[t[2][0]]; n = 4 if t[1] == 3 else t[1]; return e * n, e * n
    if t[0] == "ptr": return 8, 8
    if t[0] == "array":
        s, a = size_align(t[2], sema); return s * t[1], a
    if t[0] == "struct":
        off, al = 0, 1
        for _, mt, _a in sema.structs[t[1]]:
            s, a = size_align(mt, sema); off = (off + a - 1) // a * a + s; al = max(al, a)
        return (off + al - 1) // al * al, al
    raise Unsupported(f"size of {t}")


class Sema:
    def __init__(self):
        self.structs = {}      # name -> [(member, type, attrs)]
        self.aliases = {}      # name -> type
        self.globals = {}      # name -> dict(type, value (python constant or None), node)
        self.funcs = {}        # name -> [Node]
        self.usings = {}

    def resolve(self, ty):
        n = ty.name
        if n in self.aliases and ty.targs is None:
            base = self.aliases[n]
        elif n in SCALAR_NAMES: base = S(n)
        elif n == "unsigned": base = UINT
        elif n == "size_t": base = UINT
        elif n in ("long", "ulong"): raise Unsupported("64-bit integers")
        elif n == "bfloat": raise Unsupported("bfloat")
        elif n == "double": raise Unsupported("double")
        elif VEC.match(n):
            m = VEC.match(n)
            if m.group(1) in ("long", "ulong", "bfloat"): raise Unsupported(f"{m.group(1)} vectors")
            base = vec(int(m.group(2)), S(m.group(1)))
        elif MAT.match(n): raise Unsupported("matrices")
        elif n == "sampler": base = ("sampler",)
        elif n == "texture2d":
            ta = ty.targs or []
            sc = self.resolve(ta[0]) if ta and ta[0].kind == "type" else FLOAT
            acc = ta[1].value if len(ta) > 1 and ta[1].kind == "const" else "access::sample"
            if sc[0] not in ("float", "half", "int", "uint", "short", "ushort"): raise Unsupported(f"texture2d<{sc}>")
            base = ("tex", "2d", sc, acc.replace("access::", ""))
        elif n.startswith(("texture", "depth")): raise Unsupported(f"{n}")
        elif n in self.structs: base = ("struct", n)
        elif n in self.usings: base = self.usings[n]
        else: raise Unsupported(f"unknown type {n}")
        for _ in range(ty.ptr): base = ("ptr", self.space(ty), base)
        if ty.ref: base = ("ref", self.space(ty), base)
        return base

    def space(self, ty):
        for q in ty.quals:
            if q in ("device", "constant", "threadgroup", "thread"): return q
        return "thread"


def spaces(ty):
    return [q for q in ty.quals if q in ("device", "constant", "threadgroup", "thread", "object_data")]
