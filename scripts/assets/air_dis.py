#!/usr/bin/env python3
"""4.INIX-509: a small disassembler for the Apple AIR (Metal) bitcode of a .metallib function, from `llvm-bcanalyzer -dump`. llvm-dis and llvmlite (LLVM 14 and 22) reject Apple's bitcode ("Malformed block"),
bcanalyzer reads the records, and this turns the function blocks into readable pseudo IR (typed pointers, relative operand ids).
  air_dis.py LIB.metallib [NAME]     # lists the functions, or prints the body of the function NAME (and the other functions it calls)
Only the instructions that the IconRendering shaders use are decoded (binop, cast, cmp, select, call, extract/insert, shufflevec, gep, load, store, phi, br, ret); the rest print as `?CODE ops`."""
import re, struct, subprocess, sys

def metallib_functions(d):
    """[(name, bitcode bytes)] of a Metal library: the function list at byte 88 (count, then per function a size word and tagged fields NAME, TYPE, HASH, OFFT, VERS, MDSZ, RFLT, ENDT)."""
    n = struct.unpack("<I", d[88:92])[0]; p = 92; ents = []
    for _ in range(n):
        q, e = p + 4, {}
        while True:
            tag = d[q:q + 4]
            if tag == b"ENDT": q += 4; break
            ln = struct.unpack("<H", d[q + 4:q + 6])[0]; e[tag] = d[q + 6:q + 6 + ln]; q += 6 + ln
        ents.append(e); p = q
    first = d.index(b"BC\xc0\xde"); base = first - struct.unpack("<3Q", ents[0][b"OFFT"])[2]  # the offsets are relative to the start of the bitcode area
    return [(e[b"NAME"].rstrip(b"\0").decode(), d[base + struct.unpack("<3Q", e[b"OFFT"])[2]:][:struct.unpack("<Q", e[b"MDSZ"])[0]]) for e in ents]

def records(text):
    """Nested blocks and records of a bcanalyzer dump: block = (name, [items]); record = (name, [ints], raw)."""
    stack = [("ROOT", [])]
    for ln in text.splitlines():
        s = ln.strip()
        if m := re.match(r"<(\w+) NumWords", s): stack.append((m.group(1), []))
        elif m := re.match(r"</(\w+)>", s): b = stack.pop(); stack[-1][1].append(b)
        elif m := re.match(r"<(\w+)((?: [\w]+=\S+?)*)/?>(.*)$", s):
            ops = [int(x) for x in re.findall(r"op\d+=(-?\d+)", m.group(2))]; stack[-1][1].append((m.group(1), ops, m.group(3)))
    return stack[0][1]

def parse(bc):
    t = subprocess.run(["llvm-bcanalyzer", "-dump", "/dev/stdin"], input=bc, capture_output=True).stdout.decode("latin1")
    global STRTAB
    m = re.search(r"blob data = '(.*)'\s*</STRTAB_BLOCK>", t, re.S); STRTAB = m.group(1) if m else ""
    return records(t)

STRTAB = ""

def typestr(types, i, depth=0):
    if i >= len(types): return f"ty{i}"
    k, o, nm = types[i]
    if k == "INTEGER": return f"i{o[0]}"
    if k in ("FLOAT", "HALF", "DOUBLE", "VOID", "LABEL", "METADATA"): return k.lower()
    if k == "POINTER": return typestr(types, o[0], depth + 1) + (f" addrspace({o[1]})*" if len(o) > 1 and o[1] else "*")
    if k == "VECTOR": return f"<{o[0]} x {typestr(types, o[1], depth + 1)}>"
    if k == "ARRAY": return f"[{o[0]} x {typestr(types, o[1], depth + 1)}]"
    if k == "STRUCT_NAMED": return nm or f"%struct{i}"
    if k == "STRUCT_ANON": return "{" + ", ".join(typestr(types, x, depth + 1) for x in o[1:]) + "}"
    if k == "OPAQUE": return nm or "opaque"
    if k == "FUNCTION": return f"{typestr(types, o[1], depth + 1)}({', '.join(typestr(types, x, depth + 1) for x in o[2:])})"
    return k

BIN = {0: "add", 1: "sub", 2: "mul", 3: "udiv", 4: "sdiv", 5: "urem", 6: "srem", 7: "shl", 8: "lshr", 9: "ashr", 10: "and", 11: "or", 12: "xor"}
FBIN = {0: "fadd", 1: "fsub", 2: "fmul", 4: "fdiv", 6: "frem"}
CAST = {0: "trunc", 1: "zext", 2: "sext", 3: "fptoui", 4: "fptosi", 5: "uitofp", 6: "sitofp", 7: "fptrunc", 8: "fpext", 9: "ptrtoint", 10: "inttoptr", 11: "bitcast", 12: "addrspacecast"}
FCMP = {0: "false", 1: "oeq", 2: "ogt", 3: "oge", 4: "olt", 5: "ole", 6: "one", 7: "ord", 8: "uno", 9: "ueq", 10: "ugt", 11: "uge", 12: "ult", 13: "ule", 14: "une", 15: "true"}
ICMP = {32: "eq", 33: "ne", 34: "ugt", 35: "uge", 36: "ult", 37: "ule", 38: "sgt", 39: "sge", 40: "slt", 41: "sle"}

def halff(b): return struct.unpack("<e", struct.pack("<H", b & 0xFFFF))[0]
def f32(b): return struct.unpack("<f", struct.pack("<I", b & 0xFFFFFFFF))[0]
def unvbr(v): return -(v >> 1) if v & 1 else v >> 1

def disassemble(items, want=None):
    mod = next(x for x in items if x[0] == "MODULE_BLOCK")[1]; types = []; names = {}
    for it in mod:
        if it[0] == "TYPE_BLOCK_ID":
            nm = None
            for r in it[1]:
                if r[0] in ("NUMENTRY",): continue
                if r[0] == "STRUCT_NAME": nm = "%" + "".join(chr(c) for c in r[1]); continue
                types.append((r[0], r[1], nm)); nm = None if r[0] in ("STRUCT_NAMED", "OPAQUE") else nm
    vals, fns = [], []  # global value table: (kind, name, type)
    for it in mod:
        nm = lambda r: STRTAB[r[0]:r[0] + r[1]] if STRTAB else ""
        if it[0] == "GLOBALVAR": vals.append(("global", "@" + (nm(it[1]) or f"g{len(vals)}"), it[1][2]))
        elif it[0] == "FUNCTION": vals.append(("func", "@" + (nm(it[1]) or f"f{len(vals)}") + f"#{len(vals)}", it[1][2])); fns.append(len(vals) - 1)
    # module constants
    def consts(block, vals, base_names=None):
        cur = 0
        for r in block[1]:
            if r[0] == "SETTYPE": cur = r[1][0]; continue
            v = r[1]
            if r[0] == "INTEGER": s = str(unvbr(v[0]))
            elif r[0] == "FLOAT": s = repr(halff(v[0])) + "h" if "half" in typestr(types, cur) else repr(f32(v[0]))
            elif r[0] == "NULL": s = "null"
            elif r[0] == "UNDEF" or r[0] == "UnknownCode26": s = "undef" if r[0] == "UNDEF" else "poison"
            elif r[0] == "DATA": s = "data(" + ",".join((repr(halff(x)) if "half" in typestr(types, cur) else repr(f32(x)) if "float" in typestr(types, cur) else str(x)) for x in v) + ")"
            elif r[0] == "CE_CAST": s = f"cast({CAST.get(v[0], v[0])} v{v[2]})"
            elif r[0] == "AGGREGATE": s = "agg(" + ",".join(f"v{x}" for x in v) + ")"
            else: s = f"?{r[0]}{v}"
            vals.append(("const", s, cur))
    for it in mod:
        if it[0] == "CONSTANTS_BLOCK_ID" or it[0] == "CONSTANTS_BLOCK": consts(it, vals)
    out = []; fb = [it for it in mod if it[0] == "FUNCTION_BLOCK"]; defs = [i for i in fns]
    # function blocks follow the order of defined (non-declaration) functions
    defined = [i for i, it in zip(range(len(vals)), [x for x in mod if x[0] == "FUNCTION"]) if False]
    fdef = [x for x in mod if x[0] == "FUNCTION" and x[1][2 + 0 + 1 - 1] is not None]
    isdecl = [x[1][4] for x in mod if x[0] == "FUNCTION"]  # op4 = isproto
    order = [fns[k] for k, d in enumerate(isdecl) if not d]
    for fi, blk in zip(order, fb):
        ftype = vals[fi][2]; params = types[ftype][1][2:] if types[ftype][0] == "FUNCTION" else []
        local = list(vals)
        fty = types[ftype]
        # function type for the pointer: the FUNCTION record op2 is the function type id
        ft = types[vals[fi][2]]
        if ft[0] == "POINTER": ft = types[ft[1][0]]
        params = ft[1][2:] if ft[0] == "FUNCTION" else []
        for k, p in enumerate(params): local.append(("arg", f"%a{k}", p))
        lines = [f"define {vals[fi][1]}({', '.join(typestr(types, p) + f' %a{k}' for k, p in enumerate(params))})"]
        for r in blk[1]:
            if r[0] in ("CONSTANTS_BLOCK", "CONSTANTS_BLOCK_ID"): consts(r, local)
        n = len(local)
        def V(rel, fwdty=False):
            i = n - rel
            return f"%{i}" if i >= len(local) or i < 0 else (local[i][1] if local[i][0] in ("const", "global", "func", "arg") else f"%{i}")
        pend = []
        for r in blk[1]:
            c, o = r[0], r[1]
            if not c.startswith("INST_"): continue
            res = None; txt = None
            if c == "INST_BINOP":
                a, b, opc = o[0], o[1], o[2]; ty = local[n - a][2] if n - a < len(local) else 0
                fl = "float" in typestr(types, ty) or "half" in typestr(types, ty); txt = f"{(FBIN if fl else BIN).get(opc, opc)} {V(a)}, {V(b)}"; res = ty
            elif c == "INST_CAST": txt = f"{CAST.get(o[2], o[2])} {V(o[0])} to {typestr(types, o[1])}"; res = o[1]
            elif c in ("INST_CMP2", "INST_CMP"):
                ty = local[n - o[0]][2] if n - o[0] < len(local) else 0; fl = "float" in typestr(types, ty) or "half" in typestr(types, ty)
                txt = f"{'fcmp' if fl else 'icmp'} {(FCMP if fl else ICMP).get(o[2], o[2])} {V(o[0])}, {V(o[1])}"; res = None
            elif c in ("INST_VSELECT", "INST_SELECT"): txt = f"select {V(o[2])}, {V(o[0])}, {V(o[1])}"; res = local[n - o[0]][2] if n - o[0] < len(local) else 0
            elif c == "INST_EXTRACTELT": txt = f"extractelement {V(o[0])}, {V(o[1])}"; res = None
            elif c == "INST_INSERTELT": txt = f"insertelement {V(o[0])}, {V(o[1])}, {V(o[2])}"; res = local[n - o[0]][2] if n - o[0] < len(local) else 0
            elif c == "INST_SHUFFLEVEC": txt = f"shufflevector {V(o[0])}, {V(o[1])}, mask {V(o[2])}"; res = None
            elif c == "INST_EXTRACTVAL": txt = f"extractvalue {V(o[0])}, {o[1:]}"; res = None
            elif c == "INST_INSERTVAL": txt = f"insertvalue {V(o[0])}, {V(o[1])}, {o[2:]}"; res = None
            elif c == "INST_LOAD": txt = f"load {V(o[0])} ; align {1 << (o[2] - 1) if o[2] else 0}"; res = o[1]
            elif c == "INST_STORE": txt = f"store {V(o[1])}, {V(o[0])}"; res = "void"
            elif c == "INST_GEP": txt = f"gep {', '.join(V(x) for x in o[2:])}"; res = None
            elif c == "INST_CALL":
                cc = o[1]; k = 2
                if cc & (1 << 17): k += 1  # fast-math flags
                fnty = o[k] if cc & (1 << 15) else None; k += 1 if cc & (1 << 15) else 0
                callee = o[k]; args = o[k + 1:]; ci = n - callee; nm = local[ci][1] if 0 <= ci < len(local) else f"%{ci}"
                nm2 = local[ci][2] if 0 <= ci < len(local) else 0
                ret = None
                if fnty is not None and types[fnty][0] == "FUNCTION": ret = types[fnty][1][1]
                txt = f"call {nm}({', '.join(V(a) for a in args)}) ; fmf={cc >> 17 & 0x7f:#x}"; res = ret if ret is not None and types[ret][0] != "VOID" else "void"
            elif c == "INST_RET": txt = "ret " + (V(o[0]) if o else "void"); res = "void"
            elif c == "INST_BR": txt = f"br {o}"; res = "void"
            elif c == "INST_PHI": txt = f"phi {o}"; res = o[0]
            else: txt = f"?{c} {o}"; res = None
            if res == "void" or c == "INST_RET": lines.append("  " + txt)
            else: lines.append(f"  %{n} = {txt}"); local.append(("inst", f"%{n}", res if isinstance(res, int) else 0)); n += 1
        out.append((vals[fi][1], lines))
    return types, vals, out

if __name__ == "__main__":
    d = open(sys.argv[1], "rb").read(); fs = metallib_functions(d)
    if len(sys.argv) < 3: print("\n".join(n for n, _ in fs)); sys.exit(0)
    for n, bc in fs:
        if n == sys.argv[2]:
            types, vals, out = disassemble(parse(bc))
            for nm, ls in out: print("\n".join(ls)); print()
