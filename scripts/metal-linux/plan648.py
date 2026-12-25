#!/usr/bin/env python3
"""4.INIX-648: real input shapes for the llama.cpp and mlx kernels that 4.INIX-613 could only run as containment checks.

  python3 -I scripts/metal-linux/plan648.py OUT_PLAN

4.INIX-613 ran every corpus kernel on one 64 KiB window per buffer and only checked that nothing escaped it ("contained"): 1160 kernels of mlx (binary, binary_two, copy) and
llama.cpp (flash attention vec, cumsum, pad). This plan gives each of them the arguments its host gives it, so the output means something and can be compared with Apple's Metal:
  mlx      the general (strided, ndim > 3) binary and copy kernels: a 4- or 5-dimensional array, one input transposed, one broadcast, int64 strides, the grid of mlx's
           dispatch_threads and the threadgroup of its get_block_dims; values each op is defined on (no zero divisor, shifts within the width, casts in range).
  llama.cpp kernel_flash_attn_ext_vec with the ggml_metal_kargs_flash_attn_ext_vec struct, its function constants, a decode-like shape (Q+1 queries, 2 heads over 1 KV head,
           128 KV rows, a mask, sinks on the float libraries), 2 simdgroups and 2 workgroups; kernel_cumsum_blk_f32 and kernel_pad_f32 with their structs.
The kernels are the 4.INIX-613 "contained" rows of docs/research/artifacts/inix-613/corpus540-functions.tsv.gz, by name; the plan format is metalcorpus611.swift's.
"""
import gzip, math, os, re, struct, sys

R = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../.."))
TSV = os.path.join(R, "docs/research/artifacts/inix-613/corpus540-functions.tsv.gz")
FA_SRC = os.path.join(R, "examples/metal-real-corpus/llama.cpp/ggml/src/ggml-metal/kernels")

# mlx type name -> (bytes, random kind, class)
TYPES = {"bool_": (1, "b8", "b"), "uint8": (1, "u8", "u"), "uint16": (2, "u16", "u"), "uint32": (4, "u32", "u"), "uint64": (8, "u64", "u"),
         "int8": (1, "i8", "s"), "int16": (2, "i16", "s"), "int32": (4, "i32", "s"), "int64": (8, "i64", "s"),
         "float16": (2, "f16", "f"), "float32": (4, "f32", "f"), "bfloat16": (2, "bf16", "f"), "complex64": (8, "f32", "c")}
TNAMES = sorted(TYPES, key=len, reverse=True)
OPS = sorted("Add ArcTan2 BitwiseAnd BitwiseOr BitwiseXor Divide DivMod Equal FloorDivide Greater GreaterEqual LeftShift Less LessEqual LogAddExp LogicalAnd LogicalOr "
             "Maximum Minimum Multiply NaNEqual NotEqual Power Remainder RightShift Subtract".split(), key=len, reverse=True)
BOOL_OUT = {"Equal", "Greater", "GreaterEqual", "Less", "LessEqual", "NotEqual", "NaNEqual"}


def ranges(op, cls):
    """(a range, b range) an op is defined on for a type class; floats are [lo, hi), integers inclusive."""
    if cls == "b": return (0, 1), (0, 1)
    if op in ("Divide", "FloorDivide", "Remainder", "DivMod"):
        return {"u": ((0, 200), (1, 9)), "s": ((-100, 100), (1, 9))}.get(cls, ((-4, 4), (0.5, 4)))
    if op == "Multiply": return {"u": ((0, 11), (0, 11)), "s": ((-11, 11), (-11, 11))}.get(cls, ((-4, 4), (-4, 4)))
    if op == "Power": return {"u": ((0, 3), (0, 4)), "s": ((-3, 3), (0, 4)), "c": ((-2, 2), (-1, 1))}.get(cls, ((0.25, 2), (-2, 2)))
    if op in ("LeftShift", "RightShift"): return (0, 15), (0, 3)
    return {"u": ((0, 100), (0, 100)), "s": ((-60, 60), (-60, 60))}.get(cls, ((-4, 4), (-4, 4)))


def rnd(tname, lo_hi):
    kind = TYPES[tname][1]
    return f"r{kind}_{lo_hi[0]}_{lo_hi[1]}"


def contig(shape):
    st, s = [], 1
    for d in reversed(shape): st.insert(0, s); s *= d
    return st


def permuted(shape, perm):
    """Strides of an array stored contiguously in the dimension order perm (perm[0] outermost)."""
    st = contig([shape[p] for p in perm]); out = [0] * len(shape)
    for i, p in enumerate(perm): out[p] = st[i]
    return out


def broadcast(shape, dims):
    """Strides of an array broadcast along dims: stored contiguously over the other dimensions, stride 0 along dims."""
    keep = [i for i in range(len(shape)) if i not in dims]
    st = contig([shape[i] for i in keep]); out = [0] * len(shape)
    for i, k in enumerate(keep): out[k] = st[i]
    return out, math.prod(shape[i] for i in keep)


def block_dims(d0, d1, d2, pow2=10):
    """mlx's get_block_dims (mlx/backend/metal/utils.cpp)."""
    p, s = [0, 0, 0], 0
    while True:
        pre = s
        if d0 >= 1 << (p[0] + 1): p[0] += 1; s += 1
        if s == pow2: break
        if d1 >= 1 << (p[1] + 1): p[1] += 1; s += 1
        if s == pow2: break
        if d2 >= 1 << (p[2] + 1): p[2] += 1; s += 1
        if s == pre or s == pow2: break
    return 1 << p[0], 1 << p[1], 1 << p[2]


def hexs(fmt, *vals): return "x" + struct.pack("<" + fmt, *vals).hex()


def lit(slot, data_seg, nbytes):
    return f"  buf k {slot} {nbytes} 0 {nbytes} 0:{nbytes}:{data_seg}"


def ints(slot, vals, fmt):
    n = struct.calcsize("<" + fmt * len(vals)); return lit(slot, hexs(fmt * len(vals), *vals), n)


def mlx_shape(n):
    """gn2 (int indices) gets a 4-D array, gn4large (int64) a 5-D one; the last dimension is odd, so the N-wide loop ends part way."""
    if n == 2: return [2, 3, 4, 13], [0, 1, 3, 2], {0, 2}, [1, 0, 2, 3]
    return [2, 2, 3, 3, 11], [4, 3, 2, 1, 0], {1, 3}, [0, 2, 1, 3, 4]


def head(lib, fn, grid, tg, threads=True):
    return f"case {lib[:-len('.metallib')]}:{fn} kernel {lib} {fn} grid {grid[0]} {grid[1]} {grid[2]} tg {tg[0]} {tg[1]} {tg[2]}" + (" threads" if threads else "")


def mlx_grid(shape, n):
    d0, d1 = (shape[-1] + n - 1) // n, shape[-2]; rest = math.prod(shape) // (shape[-1] * d1)
    return (d0, d1, rest), block_dims(d0, d1, rest)


def mlx_binary(lib, fn):
    m = re.match(r"gn(2|4large)_(.*)$", fn); n = 2 if m.group(1) == "2" else 4
    rest = m.group(2); op = next(o for o in OPS if rest.startswith(o)); t = rest[len(op):]
    if t not in TYPES: return None, f"type {t}"
    u = "bool_" if op in BOOL_OUT else t
    shape, perm, bdims, _ = mlx_shape(n); nd = len(shape); size = math.prod(shape)
    sa = permuted(shape, perm); sb, nb = broadcast(shape, bdims)
    ra, rb = ranges(op, TYPES[t][2]); ta, tu = TYPES[t][0], TYPES[u][0]
    grid, tg = mlx_grid(shape, n)
    two = op == "DivMod"
    out = [head(lib, fn, grid, tg),
           f"  buf k 0 {size * ta} 0 {size * ta} 0:{size * ta}:{rnd(t, ra)}",
           f"  buf k 1 {nb * ta} 0 {nb * ta} 0:{nb * ta}:{rnd(t, rb)}",
           f"  buf k 2 {size * tu} 1 {size * tu} 0:0:u8"]
    s = 3
    if two: out.append(f"  buf k 3 {size * tu} 1 {size * tu} 0:0:u8"); s = 4
    out += [ints(s, shape, "i"), ints(s + 1, sa, "q"), ints(s + 2, sb, "q"), ints(s + 3, [nd], "i"), "end"]
    return out, None


def mlx_copy(lib, fn):
    m = re.match(r"(g|gg)n(2|4large)_(dynamic_)?copy(.*)$", fn); n = 2 if m.group(2) == "2" else 4
    gg, dyn, rest = m.group(1) == "gg", bool(m.group(3)), m.group(4)
    ti = next((x for x in TNAMES if rest.startswith(x)), None)
    to = rest[len(ti):] if ti else None
    if ti is None or to not in TYPES: return None, f"types {rest}"
    shape, perm, _, dperm = mlx_shape(n); nd = len(shape); size = math.prod(shape)
    si, so = TYPES[ti][0], TYPES[to][0]
    off_s, off_d = (5, 3) if dyn else (0, 0)
    vr = (0, 1) if ti == "bool_" else (0, 100)     # every cast of these is defined, and unsigned ones see no negative values
    grid, tg = mlx_grid(shape, n)
    nsrc, ndst = (size + off_s) * si, (size + off_d) * so
    out = [head(lib, fn, grid, tg),
           f"  buf k 0 {nsrc} 0 {nsrc} 0:{nsrc}:{rnd(ti, vr)}",
           f"  buf k 1 {ndst} 1 {ndst} 0:0:u8",
           ints(2, shape, "i"), ints(3, permuted(shape, perm), "q")]
    if gg: out.append(ints(4, permuted(shape, dperm), "q"))
    out.append(ints(5, [nd], "i"))
    if dyn: out += [ints(6, [off_s], "q"), ints(7, [off_d], "q")]
    out.append("end")
    return out, None


def fa_templates():
    """host name -> (k device type, DK, DV, NE, Q) from the fa_vec_*.metal instantiations."""
    out = {}
    pat = re.compile(r'host_name\("(\w+)"\)\]\]\s*kernel flash_attn_ext_vec_t kernel_flash_attn_ext_vec<\s*FA_TYPES\w*,\s*(\w+),\s*\d+,\s*\w+,\s*(\w+),\s*\d+,\s*\w+,'
                     r'\s*(\d+),\s*(\d+),\s*(\d+)(?:,\s*(\d+))?\s*>')
    for f in sorted(os.listdir(FA_SRC)):
        if f.startswith("fa_vec_") and f.endswith(".metal"):
            for m in pat.finditer(open(os.path.join(FA_SRC, f)).read()):
                out[m.group(1)] = (m.group(2), int(m.group(4)), int(m.group(5)), int(m.group(6)), int(m.group(7) or 1))
    return out


# device type -> (bytes per block, elements per block, fill segments of one block)
KV = {"half4": (8, 4, "0:8:rf16_-1_1"), "float4": (16, 4, "0:16:rf32_-1_1"),
      "block_q4_0": (18, 32, "0:2:rf16_0_0.05,2:16:ru8_0_255"),
      "block_q4_1": (20, 32, "0:2:rf16_0_0.05,2:2:rf16_-0.5_0.5,4:16:ru8_0_255"),
      "block_q5_0": (22, 32, "0:2:rf16_0_0.05,2:20:ru8_0_255"),
      "block_q5_1": (24, 32, "0:2:rf16_0_0.05,2:2:rf16_-0.5_0.5,4:20:ru8_0_255"),
      "block_q8_0": (34, 32, "0:2:rf16_0_0.02,2:32:ri8_-127_127")}
# ggml_metal_kargs_flash_attn_ext_vec (ggml-metal-impl.h) in C layout
FA_ARGS = [("ne01", "i"), ("ne02", "i"), ("ne03", "i"), ("nb01", "Q"), ("nb02", "Q"), ("nb03", "Q"), ("ne11", "i"), ("ne_12_2", "i"), ("ne_12_3", "i"), ("ns10", "i"),
           ("nb11", "Q"), ("nb12", "Q"), ("nb13", "Q"), ("ns20", "i"), ("nb21", "Q"), ("nb22", "Q"), ("nb23", "Q"), ("ne31", "i"), ("ne32", "i"), ("ne33", "i"),
           ("nb31", "Q"), ("nb32", "Q"), ("nb33", "Q"), ("ne1", "i"), ("ne2", "i"), ("ne3", "i"), ("scale", "f"), ("max_bias", "f"), ("m0", "f"), ("m1", "f"),
           ("n_head_log2", "i"), ("logit_softcap", "f"), ("n_kv_max_padded", "i")]


def cstruct(fields, vals):
    """Pack a C struct: each member at its natural alignment, the size rounded to the largest alignment."""
    b, top = b"", 1
    for name, f in fields:
        a = struct.calcsize(f); top = max(top, a)
        b += b"\0" * (-len(b) % a) + struct.pack("<" + f, vals[name])
    return b + b"\0" * (-len(b) % top)


def fa_vec(lib, fn, tmpl):
    if fn not in tmpl: return None, "no instantiation in the source"
    kt, DK, DV, NE, Q = tmpl[fn]
    bb, be, seg = KV[kt]
    C, NSG, NWG = 32, 2, 2
    ne01, ne02, ne03, kvh, ne11 = Q + 1, 2, 1, 1, C * NSG * NWG     # Q+1 queries: the second threadgroup is part padding
    rowk, rowv = DK // be * bb, DV // be * bb
    a = dict(ne01=ne01, ne02=ne02, ne03=ne03, nb01=DK * 4, ne11=ne11, ne_12_2=kvh, ne_12_3=1, ns10=DK // be if be > 4 else DK, nb11=rowk,
             ns20=DV // be if be > 4 else DV, nb21=rowv, ne31=ne01, ne32=1, ne33=1, nb31=ne11 * 2, ne1=ne02, ne2=ne01, ne3=ne03,
             scale=1 / math.sqrt(DK), max_bias=0.0, m0=0.0, m1=0.0, n_head_log2=2, logit_softcap=0.0, n_kv_max_padded=0)
    a.update(nb02=a["nb01"] * ne01, nb12=rowk * ne11, nb22=rowv * ne11, nb32=a["nb31"] * ne01)
    a.update(nb03=a["nb02"] * ne02, nb13=a["nb12"] * kvh, nb23=a["nb22"] * kvh, nb33=a["nb32"])
    if kt in ("half4", "float4"): a["ns10"], a["ns20"] = DK, DV     # ns10 = nb11/nb10: elements per row for f16/f32, blocks per row for the quantised types
    args = cstruct(FA_ARGS, a)
    pad2 = lambda x, n: (x + n - 1) & ~(n - 1)
    smem = 2 * (Q * NSG * pad2(DK, 128) + NSG * 4 * Q * C + 2 * NSG * Q * pad2(DV, 128))
    smem = pad2(smem, 16)
    nrows = ne01 * ne02 * ne03
    nq, nk, nv = a["nb03"] * ne03, a["nb13"], a["nb23"]
    nm, ndst = a["nb33"], nrows * DV * NWG * 4 + nrows * 2 * NWG * 4
    sinks = kt in ("half4", "float4")
    out = [head(lib, fn, ((ne01 + Q - 1) // Q * 32, ne02 * NSG, ne03 * NWG), (32, NSG, 1), threads=False),
           f"  buf k 0 {len(args)} 0 {len(args)} 0:{len(args)}:x{args.hex()}",
           f"  buf k 1 {nq} 0 {nq} 0:{nq}:rf32_-1_1",
           f"  buf k 2 {nk} 0 {bb} {seg}",
           f"  buf k 3 {nv} 0 {bb} {seg}",
           f"  buf k 4 {nm} 0 {nm} 0:{nm}:rf16_-2_0",
           f"  buf k 5 {ne02 * 4} 0 {ne02 * 4} 0:{ne02 * 4}:rf32_-1_1",
           "  buf k 6 16 0 16 0:0:u8", f"  buf k 7 {ndst} 1 {ndst} 0:0:u8", "  buf k 8 16 0 16 0:0:u8",
           f"  tgm 0 {smem}"]
    for i, v in enumerate((1, int(sinks), 0, 0, 0, 0)): out.append(f"  fc {400 + i} bool {v}")
    out += [f"  fc 420 int {a['ns10']}", f"  fc 421 int {a['ns20']}", f"  fc 422 int {NSG}", f"  fc 423 int {NWG}", "end"]
    return out, None


CUMSUM = [(n, "q") for n in "ne00 ne01 ne02 ne03".split()] + [(n, "Q") for n in "nb00 nb01 nb02 nb03".split()] + \
         [(n, "q") for n in "net0 net1 net2 net3".split()] + [(n, "Q") for n in "nbt0 nbt1 nbt2 nbt3".split()] + [("outb", "?")]
PAD = [(n, "q") for n in "ne00 ne01 ne02 ne03".split()] + [(n, "Q") for n in "nb00 nb01 nb02 nb03".split()] + \
      [(n, "q") for n in "ne0 ne1 ne2 ne3".split()] + [(n, "Q") for n in "nb0 nb1 nb2 nb3".split()] + [(n, "i") for n in "lp0 lp1 lp2 lp3".split()]


def cumsum_blk(lib, fn):
    ne, nth = (300, 3, 2, 1), 128      # 3 blocks of 128 per row, the last part empty
    nblk = (ne[0] + nth - 1) // nth
    nb = (4, 4 * ne[0], 4 * ne[0] * ne[1], 4 * ne[0] * ne[1] * ne[2])
    nt = (nblk, ne[1], ne[2], ne[3]); nbt = (4, 4 * nblk, 4 * nblk * ne[1], 4 * nblk * ne[1] * ne[2])
    v = dict(zip("ne00 ne01 ne02 ne03".split(), ne)); v.update(zip("nb00 nb01 nb02 nb03".split(), nb))
    v.update(zip("net0 net1 net2 net3".split(), nt)); v.update(zip("nbt0 nbt1 nbt2 nbt3".split(), nbt)); v["outb"] = True
    args = cstruct(CUMSUM, v); n = math.prod(ne) * 4; ntmp = math.prod(nt) * 4
    return [head(lib, fn, (nblk * ne[1] * nth, ne[2], ne[3]), (nth, 1, 1), threads=False),
            f"  buf k 0 {len(args)} 0 {len(args)} 0:{len(args)}:x{args.hex()}",
            f"  buf k 1 {n} 0 {n} 0:{n}:rf32_-1_1", f"  buf k 2 {ntmp} 1 {ntmp} 0:0:u8", f"  buf k 3 {n} 1 {n} 0:0:u8",
            "  tgm 0 128", "end"], None


def pad_f32(lib, fn):
    ne0s, lp, rp = (37, 5, 3, 2), (3, 1, 0, 1), (4, 2, 1, 0)
    ne = tuple(a + b + c for a, b, c in zip(ne0s, lp, rp))
    nb0 = (4, 4 * ne0s[0], 4 * ne0s[0] * ne0s[1], 4 * ne0s[0] * ne0s[1] * ne0s[2])
    nb = (4, 4 * ne[0], 4 * ne[0] * ne[1], 4 * ne[0] * ne[1] * ne[2])
    v = dict(zip("ne00 ne01 ne02 ne03".split(), ne0s)); v.update(zip("nb00 nb01 nb02 nb03".split(), nb0))
    v.update(zip("ne0 ne1 ne2 ne3".split(), ne)); v.update(zip("nb0 nb1 nb2 nb3".split(), nb)); v.update(zip("lp0 lp1 lp2 lp3".split(), lp))
    args = cstruct(PAD, v); n0, n = math.prod(ne0s) * 4, math.prod(ne) * 4
    nth = min(1024, ne[0])
    return [head(lib, fn, (ne[1] * ((ne[0] + 1023) // 1024) * nth, ne[2], ne[3]), (nth, 1, 1), threads=False),
            f"  buf k 0 {len(args)} 0 {len(args)} 0:{len(args)}:x{args.hex()}",
            f"  buf k 1 {n0} 0 {n0} 0:{n0}:rf32_-1_1", f"  buf k 2 {n} 1 {n} 0:0:u8",
            "  fc 2100 bool 0", "end"], None


def main(argv):
    rows = []
    with gzip.open(TSV, "rt") as fh:
        for line in fh:
            w = line.rstrip("\n").split("\t")
            if len(w) >= 8 and w[7] == "contained": rows.append((w[1], w[2]))
    tmpl = fa_templates()
    out = ["# 4.INIX-648: real shapes for the 4.INIX-613 contained kernels (scripts/metal-linux/plan648.py)"]
    made, skipped = 0, []
    for lib, fn in sorted(rows):
        base = lib.split("__")[-1]
        if base.startswith("binary"): lines, why = mlx_binary(lib, fn)
        elif base.startswith("copy"): lines, why = mlx_copy(lib, fn)
        elif base.startswith("fa_vec"): lines, why = fa_vec(lib, fn, tmpl)
        elif fn == "kernel_cumsum_blk_f32": lines, why = cumsum_blk(lib, fn)
        elif fn == "kernel_pad_f32": lines, why = pad_f32(lib, fn)
        else: lines, why = None, "no host model"
        if lines: out += lines; made += 1
        else: skipped.append((lib, fn, why)); out.append(f"skip {lib[:-len('.metallib')]}:{fn} {why}")
    open(argv[1], "w").write("\n".join(out) + "\n")
    print(f"plan648: {made} cases, {len(skipped)} skipped, of {len(rows)} contained kernels")
    for s in skipped: print("  skip", *s)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
