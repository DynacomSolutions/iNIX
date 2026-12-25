#!/usr/bin/env python3
"""Which LLVM 22 construct stops the Metal compiler service: opaque pointers or the attribute encoding? (4.INIX-414)

  python3 -I scripts/appletools/bisect_414.py OUTDIR [--check]

4.INIX-246 showed that the bitcode writer matters and that Apple's bitcode with its pointer types made opaque fails differently (CompilerError 2) from the LLVM 22 library
(XPC_ERROR_CONNECTION_INTERRUPTED). Here every variant is Apple's library (the Xcode 26 oracle) or the old LLVM 22 library, with a bitstream edit that changes ONE group of records:
  apple               control, unchanged (accepted)
  apple-opaque        Apple's bitcode, pointer type records (POINTER) turned into OPAQUE_POINTER; nothing else
  apple-attr22        Apple's bitcode, attribute group block (PARAMATTR_GROUP) written the LLVM 22 way: `argmemonly` -> memory(argmem: readwrite), `nocapture` -> captures(none); typed pointers kept
  apple-opaque-attr22 both edits together (what LLVM 22 changes, on Apple's module otherwise)
  apple-mem22         Apple's bitcode with only `argmemonly` -> memory(argmem: readwrite) (4.INIX-439)
  apple-cap22         Apple's bitcode with only `nocapture` -> captures(none) (4.INIX-439)
  linux               the old LLVM 22 library (rejected with the XPC error)
  linux-attr-apple    the LLVM 22 library with Apple's attribute groups (`argmemonly`, `nocapture`); opaque pointers kept
The attribute edit is derived by a rule (ATTR_22), and --check asserts that the rule turns Apple's groups into exactly the groups LLVM 22 wrote for the same kernel (and back), so the
edit is the writer difference and not a guess. The pointer edit is checked by the host LLVM 22 disassembler: apple and apple-opaque print identical text (LLVM 22 reads a typed pointer
record as the opaque pointer of the same address space, since the load, store and getelementptr records carry their types explicitly).
"""
import os, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import bitcode as B, metal, bisect_246 as b246

GROUP, POINTER, OPAQUE = 10, 8, 25
# Apple (kind, value or None) -> LLVM 22 attribute record tail. Enum attributes are [0, kind]; integer attributes [1, kind, value].
NOCAPTURE, ARGMEMONLY, CAPTURES, MEMORY = 11, 45, 102, 86
MEMORY_ARGMEM_RW = 72057594037927939  # as the host LLVM 22 writes memory(argmem: readwrite) (read from the committed linux library, asserted by --check)


def attrs(vals):
    """Split a PARAMATTR_GROUP record [code, group, param, attr...] into attribute tuples; string attributes (kind 3 and 4) stay whole."""
    i, out = 3, []
    while i < len(vals):
        k = vals[i]
        if k == 0: out.append(tuple(vals[i:i + 2])); i += 2
        elif k == 1: out.append(tuple(vals[i:i + 3])); i += 3
        elif k in (3, 4):
            j = i + 1
            while vals[j]: j += 1
            if k == 4:
                j += 1
                while vals[j]: j += 1
            out.append(tuple(vals[i:j + 1])); i = j + 1
        else: raise ValueError(f"attribute encoding {k}")
    return out


def enc22(a, memory=True, captures=True):  # Apple's spelling -> LLVM 22's; MEMORY/CAPTURES False keeps that attribute in Apple's spelling (4.INIX-439)
    return (1, CAPTURES, 0) if captures and a == (0, NOCAPTURE) else (1, MEMORY, MEMORY_ARGMEM_RW) if memory and a == (0, ARGMEMONLY) else a


mem22, cap22 = (lambda a: enc22(a, captures=False)), (lambda a: enc22(a, memory=False))


def enc_apple(a):  # LLVM 22's spelling -> Apple's
    return (0, NOCAPTURE) if a == (1, CAPTURES, 0) else (0, ARGMEMONLY) if a == (1, MEMORY, MEMORY_ARGMEM_RW) else a


def rewrite(vals, f):
    """Apply F to every attribute, then order them as LLVM does: enum, integer, then string attributes; the order inside a class is kept (the writers sort by attribute name, not by id)."""
    a = [f(x) for x in attrs(vals)]
    # Apple's two attributes (`argmemonly`, `nocapture`) sort before the other enum attributes of these groups (by name); LLVM 22's integer ones come after them
    a.sort(key=lambda x: -1 if x[0] == 0 and x[1] in (NOCAPTURE, ARGMEMONLY) else min(x[0], 2))  # stable
    return vals[:3] + [v for x in a for v in x]


def group_block(top): return B._find(B._find(top, B.MODULE)[0].items, GROUP)[0]


def edit(raw, ref=None, pointers=None, attr=None):
    """pointers: 'opaque' to turn POINTER records into OPAQUE_POINTER. attr: 'llvm22' or 'apple' to rewrite the attribute groups with the rule."""
    top = B.parse(raw)
    if pointers == "opaque":
        t = B._find(B._find(top, B.MODULE)[0].items, B.TYPE)[0]
        t.items = [B.Rec(B.UNABBREV, [OPAQUE, i.vals[2]]) if isinstance(i, B.Rec) and i.vals[0] == POINTER else i for i in t.items]
    if attr:
        for r in group_block(top).items:
            if isinstance(r, B.Rec): r.vals = rewrite(r.vals, {"llvm22": enc22, "apple": enc_apple, "memory22": mem22, "captures22": cap22}[attr])
    return B.fix_offsets(top, raw)


def variants():
    a, l = open(b246.APPLE, "rb").read(), open(b246.LINUX, "rb").read()
    pa, pl = metal.parse(a), metal.parse(l)
    ab, lb = pa["bitcode"], pl["bitcode"]
    out = {"apple": ab, "apple-opaque": edit(ab, pointers="opaque"), "apple-attr22": edit(ab, attr="llvm22"), "apple-opaque-attr22": edit(edit(ab, pointers="opaque"), attr="llvm22"),
           "apple-mem22": edit(ab, attr="memory22"), "apple-cap22": edit(ab, attr="captures22"),
           "linux": lb, "linux-attr-apple": edit(lb, attr="apple")}
    return {n: metal.pack(metal.wrap(bc), pa["name"], "macosx") for n, bc in out.items()}, {"apple": ab, "linux": lb}


def groups(raw): return [r.vals for r in group_block(B.parse(raw)).items if isinstance(r, B.Rec)]


def dis(raw):
    p = subprocess.run(["llvm-dis", "-o", "-", "-"], input=metal.wrap(raw), capture_output=True)
    if p.returncode: raise RuntimeError(p.stderr.decode())
    return p.stdout.decode()


def check(libs, src, dis_check=True):
    ab, lb = src["apple"], src["linux"]
    bc = {n: metal.parse(v)["bitcode"] for n, v in libs.items()}
    assert [rewrite(v, enc22) for v in groups(ab)] == groups(lb), "the rule does not turn Apple's attribute groups into LLVM 22's"
    assert [rewrite(v, enc_apple) for v in groups(lb)] == groups(ab), "the rule does not turn LLVM 22's attribute groups into Apple's"
    assert groups(bc["apple-attr22"]) == groups(lb) and groups(bc["linux-attr-apple"]) == groups(ab)
    assert groups(bc["apple-opaque"]) == groups(ab), "the pointer edit touched attributes"
    # 4.INIX-439: each single-attribute variant differs from Apple's groups only in that attribute, and the two together are apple-attr22
    gm, gc = groups(bc["apple-mem22"]), groups(bc["apple-cap22"])
    assert gm != groups(ab) and gc != groups(ab) and gm != gc
    g22 = groups(bc["apple-attr22"])
    assert [rewrite(v, cap22) for v in gm] == g22 == [rewrite(v, mem22) for v in gc], "the two single-attribute edits do not add up to apple-attr22"
    assert not any((1, CAPTURES, 0) in attrs(v) for v in gm), "apple-mem22 changed captures"
    assert not any((1, MEMORY, MEMORY_ARGMEM_RW) in attrs(v) for v in gc), "apple-cap22 changed memory"
    assert any((1, MEMORY, MEMORY_ARGMEM_RW) in attrs(v) for v in gm) and any((1, CAPTURES, 0) in attrs(v) for v in gc)
    ty = lambda raw: [i.vals for i in B._find(B._find(B.parse(raw), B.MODULE)[0].items, B.TYPE)[0].items if isinstance(i, B.Rec)]
    assert ty(bc["apple-attr22"]) == ty(ab), "the attribute edit touched types"
    assert any(v[0] == OPAQUE for v in ty(bc["apple-opaque"])) and not any(v[0] == POINTER for v in ty(bc["apple-opaque"]))
    for n, raw in bc.items(): assert B.write(B.parse(raw))[0] == raw, n  # every variant is a valid, re-writable bitstream
    if dis_check:  # host LLVM 22 reads the typed and the opaque pointer records, and the old and new attribute spellings, as the same module
        a = dis(ab)
        assert dis(bc["apple-opaque"]) == a, "apple-opaque differs semantically from apple"
        assert dis(bc["apple-mem22"]) == a == dis(bc["apple-cap22"])
        assert dis(bc["apple-attr22"]) == a == dis(bc["apple-opaque-attr22"]), "an edit changed the module's meaning"  # LLVM 22 upgrades the old spellings, so all three print alike
    print("bisect_414 checks ok: attribute rule maps Apple<->LLVM 22 groups exactly; pointer edit leaves attributes alone; attribute edit leaves types alone; variants re-write")


if __name__ == "__main__":
    libs, src = variants()
    if "--check" in sys.argv: check(libs, src, subprocess.run(["which", "llvm-dis"], capture_output=True).returncode == 0)
    else:
        os.makedirs(sys.argv[1], exist_ok=True)
        for n, lib in libs.items():
            with open(os.path.join(sys.argv[1], n + ".metallib"), "wb") as f: f.write(lib)
            print(n, len(lib))
