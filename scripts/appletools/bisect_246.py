#!/usr/bin/env python3
"""Build the one-difference metallib variants of 4.INIX-246 from two committed libraries: Apple's (inix-021 oracle) and the Linux-built one (vm-runtime fixture).

  python3 -I scripts/appletools/bisect_246.py OUTDIR

Every variant is packed with the Linux packer (metal.pack), so the MTLB container is the same code for all of them. Names:
  linux            the host-LLVM library as it was committed for 4.INIX-126 (rejected)
  apple            Apple's library as it is (accepted)
  linux-ident      Linux bitcode with Apple's (empty) identification string
  linux-kinds      Linux bitcode with Apple's METADATA_KIND and OPERAND_BUNDLE_TAGS blocks (the tables LLVM 22 writes are longer)
  linux-ident-kinds both edits
  apple-opaque     Apple's bitcode with only the pointer type records changed to opaque pointers (everything else is Apple's writer)
"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import bitcode as B, metal

ROOT = os.path.join(HERE, "..", "..")
APPLE = os.path.join(ROOT, "docs/research/artifacts/inix-021/oracle/shader-macosx.metallib")
LINUX = os.path.join(ROOT, "examples/vm-runtime-fixtures/bisect/linux.metallib")  # the host-LLVM library of 4.INIX-126, kept as it was
KIND, BUNDLE, POINTER, OPAQUE = 22, 21, 8, 25


def blocks(top, bid): return [i for i in B._find(top, B.MODULE)[0].items if isinstance(i, B.Block) and i.bid == bid]


def variants():
    a, l = open(APPLE, "rb").read(), open(LINUX, "rb").read()
    pa, pl = metal.parse(a), metal.parse(l)
    ab, lb = pa["bitcode"], pl["bitcode"]
    out = {"linux": lb, "apple": ab}

    def edit(raw, ident=False, kinds=False, opaque=False):
        top = B.parse(raw)
        if ident:
            r = [i for i in B._find(top, B.IDENT)[0].items if isinstance(i, B.Rec) and i.vals[0] == 1][0]
            r.vals = [1]
        if kinds:
            at = B.parse(ab)
            mod = B._find(top, B.MODULE)[0]
            for bid in (KIND, BUNDLE):
                new = blocks(at, bid)[0]
                mod.items[mod.items.index(blocks(top, bid)[0])] = new
        if opaque:
            t = B._find(B._find(top, B.MODULE)[0].items, B.TYPE)[0]
            t.items = [B.Rec(B.UNABBREV, [OPAQUE, i.vals[2]]) if isinstance(i, B.Rec) and i.vals[0] == POINTER else i for i in t.items]
        return B.fix_offsets(top, raw)
    out["linux-ident"] = edit(lb, ident=True)
    out["linux-kinds"] = edit(lb, kinds=True)
    out["linux-ident-kinds"] = edit(lb, ident=True, kinds=True)
    out["apple-opaque"] = edit(ab, opaque=True)
    return {n: metal.pack(metal.wrap(bc), pa["name"], "macosx") for n, bc in out.items()}


if __name__ == "__main__":
    os.makedirs(sys.argv[1], exist_ok=True)
    for n, lib in variants().items():
        with open(os.path.join(sys.argv[1], n + ".metallib"), "wb") as f: f.write(lib)
        print(n, len(lib))
