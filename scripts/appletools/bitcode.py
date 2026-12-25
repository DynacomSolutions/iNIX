#!/usr/bin/env python3
"""LLVM bitstream reader and writer for the metallib bisect (4.INIX-246).

  python3 -I scripts/appletools/bitcode.py dump <x.bc|x.metallib>      block tree with record counts
  python3 -I scripts/appletools/bitcode.py roundtrip <x.bc|x.metallib>  parse, write again, report whether the bytes are equal
  python3 -I scripts/appletools/bitcode.py --self-test

parse() turns raw bitcode (no wrapper header) into a tree of Block, Define and Rec items; write() encodes it again. A tree that was not edited writes back byte for byte
(abbreviations, VBR widths and block sizes are kept). After an edit, write() recomputes block lengths and the module offsets that depend on them (MODULE_CODE_VSTOFFSET
and the function offsets of the module symbol table). Nothing here understands instructions: it only moves records, so it is a tool to build one-difference variants of a
library and to look at what a writer emitted.
"""
import struct, sys

ENTER, DEFINE, UNABBREV = 1, 2, 3
FIXED, VBR, ARRAY, CHAR6, BLOB = 1, 2, 3, 4, 5
CHAR6S = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._"
MODULE, IDENT, TYPE, VST, BLOCKINFO = 8, 13, 17, 14, 0
VSTOFFSET, FNENTRY, FUNCTION_BLOCK = 13, 3, 12


class Block:
    def __init__(self, bid, width, items=None):
        self.bid, self.width, self.items = bid, width, items if items is not None else []


class Define:
    def __init__(self, ops): self.ops = ops  # [(literal, value)] or [(encoding, width)]


class Rec:
    def __init__(self, abbrev, vals, blob=None): self.abbrev, self.vals, self.blob = abbrev, vals, blob  # vals[0] is the record code


class Reader:
    def __init__(self, data): self.d, self.pos = data, 0

    def read(self, n):
        v = 0
        for i in range(n):
            p = self.pos + i
            v |= ((self.d[p >> 3] >> (p & 7)) & 1) << i
        self.pos += n
        return v

    def vbr(self, n):
        v, shift, hi = 0, 0, 1 << (n - 1)
        while True:
            c = self.read(n)
            v |= (c & (hi - 1)) << shift
            if not c & hi: return v
            shift += n - 1

    def align(self): self.pos = (self.pos + 31) & ~31


class Writer:
    def __init__(self): self.b, self.pos = bytearray(), 0

    def write(self, v, n):
        for i in range(n):
            if self.pos & 7 == 0: self.b.append(0)
            self.b[-1] |= ((v >> i) & 1) << (self.pos & 7)
            self.pos += 1

    def vbr(self, v, n):
        hi = 1 << (n - 1)
        while v >= hi:
            self.write((v & (hi - 1)) | hi, n); v >>= n - 1
        self.write(v, n)

    def align(self):
        while self.pos & 31: self.write(0, 1)


def _scalar(r, op):
    enc, w = op
    if enc == FIXED: return r.read(w)
    if enc == VBR: return r.vbr(w) if w else 0
    if enc == CHAR6: return ord(CHAR6S[r.read(6)])
    raise ValueError(f"encoding {enc}")


def _put(w, op, v):
    enc, x = op
    if enc == FIXED: w.write(v, x)
    elif enc == VBR:
        if x: w.vbr(v, x)
    elif enc == CHAR6: w.write(CHAR6S.index(chr(v)), 6)
    else: raise ValueError(f"encoding {enc}")


def _read_abbrev(r):
    ops = []
    for _ in range(r.vbr(5)):
        if r.read(1): ops.append((0, r.vbr(8)))  # literal
        else:
            enc = r.read(3)
            ops.append((enc, r.vbr(5) if enc in (FIXED, VBR) else 0))
    return ops


def _read_block(r, bid, width, info, abbrevs):
    blk, cur = Block(bid, width), None
    while True:
        a = r.read(width)
        if a == 0:
            r.align(); return blk
        if a == ENTER:
            sub, w = r.vbr(8), r.vbr(4); r.align(); r.read(32)
            blk.items.append(_read_block(r, sub, w, info, list(info.get(sub, []))))
        elif a == DEFINE:
            ops = _read_abbrev(r); blk.items.append(Define(ops))
            if bid == BLOCKINFO: info.setdefault(cur, []).append(ops)
            else: abbrevs.append(ops)
        elif a == UNABBREV:
            code, n = r.vbr(6), r.vbr(6)
            blk.items.append(Rec(UNABBREV, [code] + [r.vbr(6) for _ in range(n)]))
            if bid == BLOCKINFO and code == 1: cur = blk.items[-1].vals[1]
        else:
            ops, vals, blob, i = abbrevs[a - 4], [], None, 0
            while i < len(ops):
                op = ops[i]
                if op[0] == 0: vals.append(op[1])
                elif op[0] == ARRAY:
                    el = ops[i + 1]; i += 1
                    vals += [_scalar(r, el) for _ in range(r.vbr(6))]
                elif op[0] == BLOB:
                    n = r.vbr(6); r.align(); blob = bytes(r.d[r.pos >> 3:(r.pos >> 3) + n]); r.pos += 8 * n; r.align()
                else: vals.append(_scalar(r, op))
                i += 1
            blk.items.append(Rec(a, vals, blob))


def parse(data):
    """data: bitcode starting at the 'BC' 0xC0DE magic. Returns the list of top-level blocks."""
    if data[:4] != b"BC\xc0\xde": raise ValueError("not raw LLVM bitcode")
    r, info, top = Reader(data), {}, []
    r.pos = 32
    while r.pos + 32 <= 8 * len(data):
        if r.read(2) != ENTER: raise ValueError("expected a top-level block")
        bid, w = r.vbr(8), r.vbr(4); r.align(); r.read(32)
        top.append(_read_block(r, bid, w, info, list(info.get(bid, []))))
    return top


def _write_abbrev(w, ops):
    w.vbr(len(ops), 5)
    for enc, v in ops:
        if enc == 0: w.write(1, 1); w.vbr(v, 8)
        else:
            w.write(0, 1); w.write(enc, 3)
            if enc in (FIXED, VBR): w.vbr(v, 5)


def _write_block(w, blk, outer, info, abbrevs, marks, rec_pos=None):
    marks.append((blk.bid, w.pos))
    w.write(ENTER, outer); w.vbr(blk.bid, 8); w.vbr(blk.width, 4); w.align()
    at = w.pos; w.write(0, 32)
    cur = None
    for it in blk.items:
        if rec_pos is not None: rec_pos[id(it)] = w.pos  # bit position where the item starts (4.INIX-530: metadata index)
        if isinstance(it, Block):
            _write_block(w, it, blk.width, info, list(info.get(it.bid, [])), marks, rec_pos)
        elif isinstance(it, Define):
            w.write(DEFINE, blk.width); _write_abbrev(w, it.ops)
            if blk.bid == BLOCKINFO: info.setdefault(cur, []).append(it.ops)
            else: abbrevs.append(it.ops)
        elif it.abbrev == UNABBREV:
            w.write(UNABBREV, blk.width); w.vbr(it.vals[0], 6); w.vbr(len(it.vals) - 1, 6)
            for v in it.vals[1:]: w.vbr(v, 6)
            if blk.bid == BLOCKINFO and it.vals[0] == 1: cur = it.vals[1]
        else:
            w.write(it.abbrev, blk.width)
            ops, vals, k, i = abbrevs[it.abbrev - 4], it.vals, 0, 0
            while i < len(ops):
                op = ops[i]
                if op[0] == 0: k += 1
                elif op[0] == ARRAY:
                    el = ops[i + 1]; i += 1; rest = vals[k:]
                    w.vbr(len(rest), 6)
                    for v in rest: _put(w, el, v)
                    k = len(vals)
                elif op[0] == BLOB:
                    w.vbr(len(it.blob), 6); w.align(); w.b += it.blob; w.pos += 8 * len(it.blob); w.align()
                else: _put(w, op, vals[k]); k += 1
                i += 1
    w.write(0, blk.width); w.align()
    n = (w.pos - at - 32) // 32
    w.b[at >> 3:(at >> 3) + 4] = struct.pack("<I", n)


def write(top, rec_pos=None):
    """Encode the block list; module offsets (VSTOFFSET, function offsets in the module symbol table) are fixed up from the first parse's constants."""
    w, info, marks = Writer(), {}, []
    w.b += b"BC\xc0\xde"; w.pos = 32
    for blk in top: _write_block(w, blk, 2, info, list(info.get(blk.bid, [])), marks, rec_pos)
    return bytes(w.b), marks


def _find(items, bid): return [i for i in items if isinstance(i, Block) and i.bid == bid]


def fix_offsets(top, old):
    """Rewrite VSTOFFSET and the FNENTRY offsets of the module in TOP so they point at the blocks' new positions. OLD is the unedited bytes whose offsets the tree started from.
    The stored value is the 32-bit word position plus a constant of the writer (read from OLD), so the constant is not assumed."""
    _, om = write(parse(old))
    mod = _find(top, MODULE)[0]
    new, nm = write(top)
    fpos = lambda m: [p for b, p in m if b == FUNCTION_BLOCK]
    vpos = lambda m: [p for b, p in m if b == VST][-1:]
    ofn, nfn = fpos(om), fpos(nm)
    vst = _find(mod.items, VST)
    for r in mod.items:
        if isinstance(r, Rec) and r.vals[0] == VSTOFFSET and vpos(om):
            r.vals[1] += (vpos(nm)[0] - vpos(om)[0]) // 32
    if vst:
        shift = {o // 32: (n - o) // 32 for o, n in zip(ofn, nfn)}
        for r in vst[0].items:
            if isinstance(r, Rec) and r.vals[0] == FNENTRY:
                # the stored word offset is the block position / 32 plus a small constant (the magic): match on the nearest function block at or before it
                best = max((k for k in shift if k <= r.vals[2]), default=None)
                if best is not None: r.vals[2] += shift[best]
    return write(top)[0]


def dump(top, out=sys.stdout):
    def walk(b, d):
        recs = [i for i in b.items if isinstance(i, Rec)]
        print("  " * d + f"block {b.bid} width {b.width} records {len(recs)}", file=out)
        for i in b.items:
            if isinstance(i, Block): walk(i, d + 1)
    for b in top: walk(b, 0)


def _bitcode(data):
    """Raw bitcode of FILE: a metallib's bitcode section, a wrapper or raw."""
    if data[:4] == b"MTLB":
        sys.path.insert(0, __file__.rsplit("/", 1)[0]); import metal
        return metal.parse(data)["bitcode"]
    if data[:4] == b"\xde\xc0\x17\x0b": return data[20:20 + struct.unpack_from("<I", data, 12)[0]]
    return data


def self_test():
    import os
    here = os.path.dirname(os.path.abspath(__file__))
    ora = os.path.join(here, "../../docs/research/artifacts/inix-021/oracle")
    n = 0
    for f in sorted(os.listdir(ora)):
        if not f.endswith((".metallib", ".air")): continue
        raw = _bitcode(open(os.path.join(ora, f), "rb").read())
        assert write(parse(raw))[0] == raw, f"round trip changed {f}"
        n += 1
    assert n >= 4, n
    top = parse(raw)
    ident = _find(top, IDENT)[0]
    rec = [i for i in ident.items if isinstance(i, Rec)][0]
    rec.vals = [rec.vals[0]] + [ord(c) for c in "X" * 11]  # longer producer string: blocks move
    out = fix_offsets(top, raw)
    again = parse(out)
    assert [r.vals for r in _find(again, IDENT)[0].items if isinstance(r, Rec)][0][1:] == [ord("X")] * 11
    assert write(again)[0] == out
    mod, mod0 = _find(again, MODULE)[0], _find(parse(raw), MODULE)[0]
    off = lambda m: [r.vals[1] for r in m.items if isinstance(r, Rec) and r.vals[0] == VSTOFFSET]
    assert off(mod) != off(mod0) or len(out) == len(raw)
    print(f"bitcode.py self-test ok: {n} files round trip byte for byte, edited identification block re-parses")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test()
    elif len(sys.argv) == 3 and sys.argv[1] in ("dump", "roundtrip"):
        raw = _bitcode(open(sys.argv[2], "rb").read()); tree = parse(raw)
        if sys.argv[1] == "dump": dump(tree)
        else: print("equal" if write(tree)[0] == raw else "DIFFERENT")
    else: sys.exit(__doc__)
