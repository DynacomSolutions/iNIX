#!/usr/bin/env python3
"""4.INIX-648: how far apart the Mac and Linux outputs of the real-shape plan are, for the cases scripts/metal-linux/gate611.py calls near or different.

  python3 -I scripts/metal-linux/diff648.py MAC.log[.gz] LINUX.log PLAN

Each output is read with the element type the kernel writes (fa_vec, cumsum and pad: float; mlx: the type in the function name, complex64 as float pairs, bool and the
integer types as integers). Per case: elements that differ, the largest difference in ULPs of the element type, the largest absolute and relative difference, and NaN
counts on each side. A case is
  rounding   every element within the type's tolerance, no NaN on one side only: the order or precision of float arithmetic differs. Tolerances (absolute, relative):
             float 1e-5, 1e-3; half 2^-9, 1e-2 (one half ULP at 4, the plan's largest float operand: fmod and DivMod cancel down to the operands' last bit);
             bfloat 2^-6, 1e-2
  wrong      anything else
Exits 0 always.
"""
import math, re, struct, sys
sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import gate611

def etype(cid):
    fn = cid.split(":")[-1]
    if "kernels__mlx" in cid or cid.startswith("mlx"):
        for k, t in (("bfloat16", "bf16"), ("float16", "f16"), ("float32", "f32"), ("complex64", "f32"), ("bool", "u8"), ("uint64", "u64"), ("int64", "i64"),
                     ("uint32", "u32"), ("int32", "i32"), ("uint16", "u16"), ("int16", "i16"), ("uint8", "u8"), ("int8", "i8")):
            if fn.endswith(k) or k in fn.split("_")[-1]: return t
    return "f32"

def vals(b, t):
    if t == "f32": return [x for (x,) in struct.iter_unpack("<f", b[:len(b) // 4 * 4])], [x for (x,) in struct.iter_unpack("<i", b[:len(b) // 4 * 4])]
    if t == "f16":
        h = [x for (x,) in struct.iter_unpack("<e", b[:len(b) // 2 * 2])]; return h, [x for (x,) in struct.iter_unpack("<h", b[:len(b) // 2 * 2])]
    if t == "bf16":
        r = [x for (x,) in struct.iter_unpack("<h", b[:len(b) // 2 * 2])]
        return [struct.unpack("<f", struct.pack("<i", (x & 0xFFFF) << 16))[0] for x in r], r
    f = {"u8": "B", "i8": "b", "u16": "H", "i16": "h", "u32": "I", "i32": "i", "u64": "Q", "i64": "q"}[t]; n = struct.calcsize(f)
    v = [x for (x,) in struct.iter_unpack("<" + f, b[:len(b) // n * n])]; return v, v

def compare(a, b, t):
    va, ra = vals(a, t); vb, rb = vals(b, t)
    s = dict(n=len(va), diff=0, ulp=0, abs=0.0, rel=0.0, nan_mac=0, nan_linux=0, nan_one=0)
    for x, y, rx, ry in zip(va, vb, ra, rb):
        nx, ny = isinstance(x, float) and math.isnan(x), isinstance(y, float) and math.isnan(y)
        s["nan_mac"] += nx; s["nan_linux"] += ny
        if nx or ny:
            s["nan_one"] += nx != ny; s["diff"] += nx != ny; continue
        if rx == ry: continue
        s["diff"] += 1
        if t in ("f32", "f16", "bf16"):
            if (rx < 0) == (ry < 0): s["ulp"] = max(s["ulp"], abs(rx - ry))
            else: s["ulp"] = max(s["ulp"], 1 << 30)
        d = abs(x - y); s["abs"] = max(s["abs"], d)
        if x: s["rel"] = max(s["rel"], d / abs(x))
    ta, tr = {"f32": (1e-5, 1e-3), "f16": (2 ** -9, 1e-2), "bf16": (2 ** -6, 1e-2)}.get(t, (0, 0))
    float_ok = t in ("f32", "f16", "bf16") and all(abs(x - y) <= max(ta, tr * abs(x)) for x, y in zip(va, vb) if not (isinstance(x, float) and (math.isnan(x) or math.isnan(y))))
    s["kind"] = "rounding" if float_ok and not s["nan_one"] else "wrong"
    return s

def main(argv):
    mac, _, _ = gate611.read(argv[1]); lin, _, _ = gate611.read(argv[2])
    ids = [l.split()[1] for l in open(argv[3]) if l.startswith("case ")]
    tally = {}
    for cid in ids:
        m, l = mac.get(cid), lin.get(cid)
        if not m or not l or set(m) != set(l) or all(m[k] == l[k] for k in m): continue
        t = etype(cid); worst = None
        for k in sorted(m):
            if m[k] == l[k]: continue
            s = compare(m[k], l[k], t); s["out"] = k
            if worst is None or (s["kind"], s["rel"]) > (worst["kind"], worst["rel"]): worst = s
        tally[worst["kind"]] = tally.get(worst["kind"], 0) + 1
        print(f"{worst['kind']:9s} {cid} {worst['out']} {t} differ {worst['diff']}/{worst['n']} ulp {worst['ulp']} abs {worst['abs']:.3g} rel {worst['rel']:.3g} "
              f"nan mac {worst['nan_mac']} linux {worst['nan_linux']}")
    print("diff648: " + ", ".join(f"{k} {v}" for k, v in sorted(tally.items())))
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv))
