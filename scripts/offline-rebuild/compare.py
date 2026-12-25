#!/usr/bin/env python3
"""Byte-compare the products of two runs of cells.sh and explain every difference.

  compare.py RUN_A RUN_B [--out compare.json]
  compare.py --self-test

Per file: identical | path-only (identical once RUN_A is replaced by RUN_B in A; needs equal-length run paths) | differs.
For differing Mach-O and ELF files the differing byte ranges are mapped to load commands, sections and tables.
"""
import argparse, hashlib, json, os, struct, sys

LC = {0x19: "LC_SEGMENT_64", 0x1b: "LC_UUID", 0x2: "LC_SYMTAB", 0x32: "LC_BUILD_VERSION", 0x1d: "LC_CODE_SIGNATURE", 0x80000034: "LC_DYLD_CHAINED_FIXUPS",
      0x80000033: "LC_DYLD_EXPORTS_TRIE", 0x26: "LC_FUNCTION_STARTS", 0x29: "LC_DATA_IN_CODE", 0x80000022: "LC_DYLD_INFO_ONLY", 0xb: "LC_DYSYMTAB"}


def macho_regions(d):
    """[(start, end, label)] for a 64-bit little-endian Mach-O; header and load commands are one region per command."""
    if d[:4] == b"\xce\xfa\xed\xfe": return macho32_regions(d)
    if d[:4] != b"\xcf\xfa\xed\xfe": return None
    ncmds, sizeofcmds = struct.unpack_from("<II", d, 16); regs = [(0, 32, "mach_header")]; off = 32
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<II", d, off); name = LC.get(cmd, f"LC_0x{cmd:x}"); regs.append((off, off + size, name))
        if cmd == 0x19:
            seg = d[off + 8:off + 24].rstrip(b"\0").decode(); nsects = struct.unpack_from("<I", d, off + 64)[0]
            for i in range(nsects):
                so = off + 72 + i * 80; sect = d[so:so + 16].rstrip(b"\0").decode(); sz, fo = struct.unpack_from("<QI", d, so + 40)
                if fo and sz and d[so + 64:so + 65] != b"\x01": regs.append((fo, fo + sz, f"{seg},{sect}"))
            fo, fs = struct.unpack_from("<QQ", d, off + 40)
            if seg == "__LINKEDIT": regs.append((fo, fo + fs, "__LINKEDIT"))
        elif cmd == 0x2:
            symoff, nsyms, stroff, strsize = struct.unpack_from("<IIII", d, off + 8); regs += [(symoff, symoff + nsyms * 16, "symbol table (nlist)"), (stroff, stroff + strsize, "string table")]
        elif cmd == 0x1d:
            do, ds = struct.unpack_from("<II", d, off + 8); regs.append((do, do + ds, "code signature"))
        elif cmd in (0x80000034, 0x80000033, 0x26, 0x29):
            do, ds = struct.unpack_from("<II", d, off + 8); regs.append((do, do + ds, LC[cmd] + " data"))
        off += size
    return regs


def macho32_regions(d):
    """Same as macho_regions for 32-bit little-endian Mach-O (arm64_32 on watchOS)."""
    ncmds, = struct.unpack_from("<I", d, 16); regs = [(0, 28, "mach_header")]; off = 28
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<II", d, off); name = {0x1: "LC_SEGMENT"}.get(cmd) or LC.get(cmd, f"LC_0x{cmd:x}"); regs.append((off, off + size, name))
        if cmd == 0x1:
            seg = d[off + 8:off + 24].rstrip(b"\0").decode(); fo, fs, _, _, nsects = struct.unpack_from("<IIIII", d, off + 32)
            for i in range(nsects):
                so = off + 56 + i * 68; sect = d[so:so + 16].rstrip(b"\0").decode(); sz, sfo = struct.unpack_from("<II", d, so + 36)
                if sfo and sz and d[so + 64:so + 65] != b"\x01": regs.append((sfo, sfo + sz, f"{seg},{sect}"))
            if seg == "__LINKEDIT": regs.append((fo, fo + fs, "__LINKEDIT"))
        elif cmd == 0x2:
            symoff, nsyms, stroff, strsize = struct.unpack_from("<IIII", d, off + 8); regs += [(symoff, symoff + nsyms * 12, "symbol table (nlist)"), (stroff, stroff + strsize, "string table")]
        elif cmd == 0x1d:
            do, ds = struct.unpack_from("<II", d, off + 8); regs.append((do, do + ds, "code signature"))
        off += size
    return regs


def elf_regions(d):
    if d[:4] != b"\x7fELF" or d[4] != 2: return None
    shoff, = struct.unpack_from("<Q", d, 0x28); shentsize, shnum, shstrndx = struct.unpack_from("<HHH", d, 0x3a)
    sh = [struct.unpack_from("<IIQQQQIIQQ", d, shoff + i * shentsize) for i in range(shnum)]
    stro = sh[shstrndx][4]; regs = []
    for s in sh:
        name = d[stro + s[0]:d.index(b"\0", stro + s[0])].decode()
        if s[1] != 8 and s[5]: regs.append((s[4], s[4] + s[5], name))
    regs.append((shoff, shoff + shentsize * shnum, "section headers"))
    return regs


def diff_ranges(a, b):
    n = min(len(a), len(b)); out = []; i = 0
    while i < n:
        if a[i] != b[i]:
            j = i
            while j < n and (a[j] != b[j] or (j + 1 < n and a[j + 1] != b[j + 1])): j += 1
            out.append((i, j)); i = j
        else: i += 1
    return out


def explain(a, b):
    regs = macho_regions(a) or elf_regions(a) or []
    hits = {}
    for s, e in diff_ranges(a, b):
        labels = [l for (rs, re_, l) in regs if rs < e and s < re_] or ["(unmapped)"]
        # prefer the narrowest region
        narrow = min(((re_ - rs, l) for (rs, re_, l) in regs if rs < e and s < re_), default=(0, "(unmapped)"))[1]
        hits[narrow] = hits.get(narrow, 0) + (e - s)
    return {"length_a": len(a), "length_b": len(b), "differing_bytes_by_region": hits}


def walk(root):
    out = {}
    for r, _, fs in os.walk(root):
        for f in fs: out[os.path.relpath(os.path.join(r, f), root)] = os.path.join(r, f)
    return out


def compare(ra, rb):
    A, B = walk(f"{ra}/products"), walk(f"{rb}/products"); res = []
    pa, pb = ra.encode(), rb.encode(); same_len = len(pa) == len(pb)
    for k in sorted(set(A) | set(B)):
        if k not in A or k not in B: res.append({"file": k, "result": "missing", "in": "A" if k in A else "B"}); continue
        a, b = open(A[k], "rb").read(), open(B[k], "rb").read()
        if a == b: res.append({"file": k, "result": "identical", "sha256": hashlib.sha256(a).hexdigest()}); continue
        e = {"file": k, "result": "differs", "path_only": same_len and a.replace(pa, pb) == b}
        if e["path_only"]: e["result"] = "path-only"
        e.update(explain(a.replace(pa, pb) if same_len else a, b)); res.append(e)
    return res


def summarise(res):
    c = {}
    for r in res: c[r["result"]] = c.get(r["result"], 0) + 1
    return c


def self_test():
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        for n in ("rA", "rB"):
            os.makedirs(f"{t}/{n}/products/c")
            open(f"{t}/{n}/products/c/x", "w").write("same")
            open(f"{t}/{n}/products/c/p", "w").write(f"path {t}/{n}")
            open(f"{t}/{n}/products/c/d", "w").write("d" + n)
        r = {e["file"]: e["result"] for e in compare(f"{t}/rA", f"{t}/rB")}
    assert r == {"c/x": "identical", "c/p": "path-only", "c/d": "differs"}, r
    assert diff_ranges(b"abcdef", b"abXdeY") == [(2, 3), (5, 6)]
    print("compare self-test ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("a", nargs="?"); ap.add_argument("b", nargs="?"); ap.add_argument("--out"); ap.add_argument("--self-test", action="store_true")
    x = ap.parse_args()
    if x.self_test: self_test(); sys.exit(0)
    res = compare(os.path.abspath(x.a), os.path.abspath(x.b))
    if x.out: json.dump(res, open(x.out, "w"), indent=1)
    print(summarise(res))
    for r in res:
        if r["result"] not in ("identical",): print(r["file"], r["result"], r.get("differing_bytes_by_region", ""))
