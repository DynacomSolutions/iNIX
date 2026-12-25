#!/usr/bin/env python3
"""AIR 2.9 for the Linux Metal route (4.INIX-530).

Apple's Metal Developer Tools for Windows 6.2 (AIR-LLD 32023.850) refuse a module whose `air.version` is 2.9 ("expecting 2.8"), and no Windows release for Xcode 27 exists. Xcode 27's linker
writes `air.version` {2, 9, 0} for iOS 27. So the module is linked as 2.8 and this edit makes the linked bitcode what Xcode 27's writer produces for the same module:
  * a new i32 constant (9) in the module constants, in front of the i32 0 constant (where the writer's value enumeration puts it: the node `air.version` {2, 9, 0} reaches 9 just before 0);
  * a new metadata VALUE for it in front of the VALUE of i32 0;
  * every value id at or above the new constant and every metadata id at or above the new VALUE moves up by one (metadata VALUE records, node operands, named nodes, attachments);
  * the metadata index (METADATA_INDEX_OFFSET and METADATA_INDEX, bit distances) is recomputed, and the module offsets (VSTOFFSET, function offsets) by bitcode.fix_offsets.
Function bodies are not edited, so a kernel whose instructions name module constants (relative operand ids) is refused: `bump()` raises Unsupported and the caller reports it.
python3 -I scripts/appletools/airv29.py --self-test
"""
import os, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import bitcode as B

CONSTANTS, MD, MDATT = 11, 15, 16
SETTYPE, NULL, INTEGER = 1, 2, 4
M_VALUE, M_NODE, M_DISTINCT, M_NAMED, M_ATT, M_STRINGS, M_INDEX_OFFSET, M_INDEX = 2, 3, 5, 10, 11, 35, 38, 39
GLOBALS = (7, 8, 14, 9)  # MODULE_CODE_GLOBALVAR, FUNCTION, ALIAS, ALIAS_OLD


class Unsupported(Exception):
    pass


def zig(v): return v << 1 if v >= 0 else (-v << 1) | 1


def _recs(blk): return [i for i in blk.items if isinstance(i, B.Rec)]


def bump(bitcode, old=8, new=9):
    """Raw bitcode linked with air.version 2.OLD -> the bitcode of the same module with 2.NEW. Raises Unsupported when the shape is not the one validated against Xcode 27 (wide kernels)."""
    top = B.parse(bitcode)
    mod = B._find(top, B.MODULE)[0]
    cons = [b for b in B._find(mod.items, CONSTANTS)]
    if len(cons) != 1: raise Unsupported("expected one module constants block")
    cb = cons[0]
    # value ids: global values first, then the constants in order
    nglob = sum(1 for r in _recs(mod) if r.vals[0] in GLOBALS)
    ty, idx, at = None, 0, None
    for k, r in enumerate(cb.items):
        if not isinstance(r, B.Rec): continue
        if r.vals[0] == SETTYPE: ty = r.vals[1]; continue
        if r.vals[0] == NULL and at is None and ty is not None and (ty_is_i32(mod, ty)): at = (k, nglob + idx, ty)
        if r.vals[0] == INTEGER and r.vals[1] == zig(new) and ty_is_i32(mod, ty): raise Unsupported(f"the module already has an i32 {new}")
        idx += 1
    if at is None: raise Unsupported("no i32 0 constant to insert in front of")
    k, nid, ity = at
    integer_abbrev = next(r.abbrev for r in cb.items if isinstance(r, B.Rec) and r.vals[0] == INTEGER)
    n_old_consts = idx

    def shift_aggregates(blk):
        for r in _recs(blk):
            if r.vals[0] == 7: r.vals[1:] = [x + 1 if x >= nid else x for x in r.vals[1:]]        # CST_CODE_AGGREGATE: absolute element ids
            elif r.vals[0] in (10, 11, 12, 13, 14, 15, 16, 17, 19, 20, 21, 24, 25): raise Unsupported(f"constant expression record {r.vals[0]}")
    shift_aggregates(cb)
    changed = set()
    for r in _recs(mod):   # global variables: the initialiser is an absolute value id plus one
        if r.vals[0] == 7:
            if r.vals[5] and r.vals[5] - 1 >= nid: r.vals[5] += 1
            if r.vals[6] == 19 and r.vals[9] == 1 and r.vals[11] == 2:   # linkonce_odr hidden local_unnamed_addr: Xcode 27's AIR 2.9 linker makes these (the function-constant initialisers) internal unnamed_addr
                r.vals[6], r.vals[9], r.vals[11] = 3, 0, 1; changed.add((r.vals[1], r.vals[2]))
    cb.items.insert(k, B.Rec(integer_abbrev, [INTEGER, zig(new)]))
    # metadata: global ids = strings, then one per VALUE / NODE / DISTINCT_NODE record
    mdb = B._find(mod.items, MD)
    if len(mdb) != 1: raise Unsupported("expected one module metadata block")
    mdb = mdb[0]
    nstr, first = 0, None
    for r in _recs(mdb):
        if r.vals[0] == M_STRINGS: nstr = r.vals[1]
    ident, p, zero_at = nstr, None, None
    for k2, r in enumerate(mdb.items):
        if not isinstance(r, B.Rec): continue
        if r.vals[0] in (M_VALUE, M_NODE, M_DISTINCT):
            if r.vals[0] == M_VALUE and r.vals[1] == ity and r.vals[2] == nid and p is None: p, zero_at = ident, k2  # the VALUE of the i32 0 constant (id nid before the shift)
            ident += 1
    if p is None: raise Unsupported("no metadata VALUE for the i32 0 constant")
    nglobal_md = ident

    def sv(v): return v + 1 if v >= nid else v         # value id
    def sm(v): return v + 1 if v >= p else v           # metadata id
    def sref(v): return v + 1 if v > p else v          # operand of a node: id + 1, 0 is null; ids >= p are refs > p
    def fix_md(blk, is_global):
        for r in _recs(blk):
            c = r.vals[0]
            if c == M_VALUE: r.vals[2] = sv(r.vals[2])
            elif c in (M_NODE, M_DISTINCT): r.vals[1:] = [sref(v) for v in r.vals[1:]]
            elif c == M_NAMED: r.vals[1:] = [sm(v) for v in r.vals[1:]]
            elif c in (M_ATT,) : pass
    fix_md(mdb, True)
    mdb.items.insert(zero_at, B.Rec(next(r.abbrev for r in mdb.items if isinstance(r, B.Rec) and r.vals[0] == M_VALUE), [M_VALUE, ity, nid]))
    bodies = [r for r in _recs(mod) if r.vals[0] == 8 and r.vals[5] == 0]  # MODULE_CODE_FUNCTION with isproto == 0 (strtab offset and size come first)
    fbs = B._find(mod.items, B.FUNCTION_BLOCK)
    if len(bodies) != len(fbs): raise Unsupported("function records and bodies differ in number")
    types = type_table(mod)
    for fb in fbs:
        for it in fb.items:
            if isinstance(it, B.Block) and it.bid == CONSTANTS: shift_aggregates(it)
    for fb, frec in zip(fbs, bodies):
        fix_function(fb, frec, types, nglob + n_old_consts, nid)
    for fb in B._find(mod.items, B.FUNCTION_BLOCK):
        for it in fb.items:
            if isinstance(it, B.Block) and it.bid == MD: fix_md(it, False)
            elif isinstance(it, B.Block) and it.bid == MDATT:
                for r in _recs(it):
                    if r.vals[0] == M_ATT and len(r.vals) % 2 == 0:  # [code, inst, (kind, md)...]
                        r.vals[3::2] = [sm(v) for v in r.vals[3::2]]
                    elif r.vals[0] == M_ATT: r.vals[2::2] = [sm(v) for v in r.vals[2::2]]
    # aggregate abbreviations carry Log2_32_Ceil(number of values in scope): recompute with the new constant counted
    def refit(blk, n_values):
        w = max(1, n_values.bit_length())   # Log2_32_Ceil(LastVal + 1) with LastVal the number of values
        for it in blk.items:
            if isinstance(it, B.Define) and it.ops[:2] == [(0, 7), (3, 0)] and len(it.ops) == 3 and it.ops[2][0] == 1: it.ops[2] = (1, w)
    refit(cb, nglob + n_old_consts + 1)
    for fb, frec in zip(fbs, bodies):
        nargs = len(types[frec.vals[3]]) - 3
        for it in fb.items:
            if isinstance(it, B.Block) and it.bid == CONSTANTS:
                refit(it, nglob + n_old_consts + 1 + nargs + sum(1 for r in _recs(it) if r.vals[0] != SETTYPE))
    # the node `air.version` {2, 8, 0} now names the new VALUE for its minor
    by_id, ident = {}, nstr
    for r in _recs(mdb):
        if r.vals[0] in (M_VALUE, M_NODE, M_DISTINCT): by_id[ident] = r; ident += 1
    name = None
    for r in _recs(mdb):
        if r.vals[0] == 4: name = bytes(r.vals[1:]).decode()
        elif r.vals[0] == M_NAMED and name == "air.version":
            node = by_id[r.vals[1]]
            if len(node.vals) != 4: raise Unsupported("air.version is not a three-component node")
            node.vals[2] = p + 1
    fix_index(top, mdb)
    patch_symtab(top, changed)
    return B.fix_offsets(top, bitcode)


def type_table(mod):
    tb = B._find(mod.items, B.TYPE)[0]
    return [r.vals for r in _recs(tb) if r.vals[0] not in (1, 19)]  # NUMENTRY and STRUCT_NAME do not define a type


VOID, LABEL = 2, 5   # TYPE_CODE_VOID, TYPE_CODE_LABEL
DEFINES = {2, 3, 43, 29, 6, 7, 8, 28, 16, 19, 20, 26, 27}   # instruction records that define a value (a CALL does when its function type returns non-void)


def fix_function(fb, frec, types, nvals, nid):
    """Relative operand ids (InstNum - id) of the function body. Inserting a module constant at id NID shifts every id from NID up, function-local values included; so a reference to a
    value below NID (a global, a function, an earlier module constant) grows by one and every other reference keeps its distance. Operand layouts follow LLVM 14's BitcodeWriter."""
    fty = types[frec.vals[3]]
    if fty[0] != 21: raise Unsupported("function record without a function type")
    inst = nvals + len(fty) - 3
    for it in fb.items:
        if isinstance(it, B.Block) and it.bid == CONSTANTS: inst += sum(1 for r in _recs(it) if r.vals[0] != SETTYPE)
    for r in _recs(fb):
        v, c, k = r.vals, r.vals[0], 1

        def fwd(x): return x == 0 or x > inst

        def val(k):
            if not fwd(v[k]) and inst - v[k] < nid: v[k] += 1
            return k + 1

        def vt(k):
            f = fwd(v[k]); val(k); return k + (2 if f else 1)
        if c == 1: continue                                    # DECLAREBLOCKS
        elif c == 2: k = val(vt(k))                              # BINOP [valty, val, opcode, (flags)]
        elif c == 3: k = vt(k)                                   # CAST [valty, destty, opcode]
        elif c == 43:                                            # GEP [inbounds, type, valty...]
            k = 3
            while k < len(v): k = vt(k)
        elif c == 29: k = vt(val(vt(k)))                         # VSELECT [valty, val, valty]
        elif c == 6: k = vt(vt(k))                               # EXTRACTELT
        elif c == 7: k = vt(val(vt(k)))                          # INSERTELT [valty, val, valty]
        elif c == 8: k = vt(val(vt(k)))                          # SHUFFLEVEC [valty, val, valty]
        elif c == 28: k = val(vt(k))                             # CMP2 [valty, val, predicate]
        elif c == 10:                                            # RET [] or [valty]
            if len(v) > 1: vt(k)
        elif c == 11:                                            # BR [bb] or [bb, bb, cond]
            if len(v) > 2: val(3)
        elif c == 16:                                            # PHI [type, (signed relative, bb)..., (flags)]
            for q in range(2, len(v) - 1, 2):
                sv = (v[q] >> 1) if not v[q] & 1 else -(v[q] >> 1)
                if inst - sv < nid and inst - sv >= 0: sv += 1; v[q] = (sv << 1) if sv >= 0 else ((-sv) << 1) | 1
        elif c == 19:                                            # ALLOCA [instty, opty, size constant (absolute id), align]
            if v[3] >= nid: v[3] += 1
        elif c == 20: vt(k)                                      # LOAD [valty, ty, align, vol]
        elif c == 44: vt(vt(k))                                  # STORE [valty, valty, align, vol]
        elif c == 26: vt(k)                                      # EXTRACTVAL [valty, idx...]
        elif c == 27: vt(vt(k))                                  # INSERTVAL [valty, valty, idx...]
        elif c == 34:                                            # CALL [attrs, cc, (fmf), fnty, valty callee, args...]
            cc = v[2]; k = 3
            if cc & (1 << 17): k += 1
            if not cc & (1 << 15): raise Unsupported("call without an explicit function type")
            ct = types[v[k]]; k += 1
            if ct[0] != 21: raise Unsupported("call through a non-function type")
            k = vt(k)
            for pt in ct[3:]:
                if types[pt][0] == LABEL: k += 1
                else: k = val(k)
            if ct[1]:
                while k < len(v): k = vt(k)
            if types[ct[2]][0] != VOID: inst += 1
            continue
        else: raise Unsupported(f"instruction record {c} is not handled")
        if c in DEFINES: inst += 1


SYMTAB = 25   # SYMTAB_BLOCK, one SYMTAB_BLOB record: the irsymtab


def patch_symtab(top, changed):
    """The irsymtab holds a flags word per symbol (visibility, weak, may-omit, global, ...). Globals whose linkage was changed above get the flags of an internal symbol: 0x1000, plus the
    has-uncommon bit when they had it (their section name)."""
    if not changed: return
    for blk in top:
        if blk.bid != SYMTAB: continue
        for r in _recs(blk):
            blob = bytearray(r.blob); soff, scount = struct.unpack_from("<II", blob, 4 * 7)
            for k in range(scount):
                at = soff + 24 * k; irname = struct.unpack_from("<II", blob, at + 8); fl, = struct.unpack_from("<I", blob, at + 20)
                if irname in changed: struct.pack_into("<I", blob, at + 20, 0x1000 | (fl & 0x4))
            r.blob = bytes(blob)


def ty_is_i32(mod, tid):
    tb = B._find(mod.items, B.TYPE)[0]
    n = -1
    for r in _recs(tb):
        if r.vals[0] in (1,): continue            # NUMENTRY
        if r.vals[0] == 19: continue              # STRUCT_NAME
        n += 1
        if n == tid: return r.vals[0] == 7 and r.vals[1] == 32
    return False


def fix_index(top, mdb):
    """METADATA_INDEX_OFFSET and METADATA_INDEX (LLVM's writer): the INDEX record lists, for every record between them, the bit distance from the previous one (the first from the end of INDEX_OFFSET)."""
    items = mdb.items
    io = next((i for i, r in enumerate(items) if isinstance(r, B.Rec) and r.vals[0] == M_INDEX_OFFSET), None)
    ix = next((i for i, r in enumerate(items) if isinstance(r, B.Rec) and r.vals[0] == M_INDEX), None)
    if io is None or ix is None: return
    # sizes: write twice so positions are those of the final layout (the index values do not change the position of the records before them)
    pos = {}
    B.write(top, pos)
    after = pos[id(items[io + 1])] if io + 1 < len(items) else None
    starts = [pos[id(r)] for r in items[io + 1:ix]]
    deltas, prev = [], after
    for s in starts: deltas.append(s - prev); prev = s
    items[ix].vals[1:] = deltas
    off = pos[id(items[ix])] - after
    items[io].vals[1:] = [off & 0xFFFFFFFF, off >> 32]


def self_test():
    root = os.path.join(HERE, "..", "..")
    import metal
    o26 = os.path.join(root, "docs/research/artifacts/inix-127/oracle/wide/metal")
    o27 = os.path.join(root, "docs/research/artifacts/inix-519/oracle-xcode27/appletools/wide/metal")
    ok = bad = 0
    for f in sorted(os.listdir(o27)):
        if not f.endswith("-iphoneos.metallib"): continue
        a = metal.parse(open(os.path.join(o26, f), "rb").read())["bitcode"]
        # the Xcode 26 library differs from 27 in more than the air version (triple, language 4.1, SDK flag, ident, float4 tbaa): this self-test only checks that the edit parses and re-writes
        try:
            out = bump(a); B.parse(out); ok += 1
        except Unsupported: bad += 1
    print(f"airv29 self-test: {ok} bumped and re-parsed, {bad} refused")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test()
    else: sys.exit(__doc__)
