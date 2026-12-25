"""sizes649.py TXDIR_PLAIN TXDIR_BOUNDS: SPIR-V size of each translated function with and without INIX_AIR_BOUNDS, and how many clamps (UMin) the bounded one carries."""
import os, struct, subprocess, sys
def spvs(d):
    r = {}
    for root, _, fs in os.walk(d):
        for f in fs:
            if f.endswith(".spv"): r[os.path.relpath(os.path.join(root, f), d)] = os.path.join(root, f)
    return r
def words(p): return os.path.getsize(p) // 4
def umin(p): return subprocess.run(["spirv-dis", p], capture_output=True, text=True).stdout.count(" UMin ")
a, b = spvs(sys.argv[1]), spvs(sys.argv[2])
both = sorted(set(a) & set(b))
wa = sum(words(a[k]) for k in both); wb = sum(words(b[k]) for k in both)
ratios = sorted(words(b[k]) / words(a[k]) for k in both)
clamps = [umin(b[k]) for k in both]
print(f"functions: plain {len(a)}, bounds {len(b)}, both {len(both)}")
print(f"SPIR-V words: plain {wa}, bounds {wb}, growth {100 * (wb / wa - 1):.1f}%")
print(f"per function growth: median {100 * (ratios[len(ratios) // 2] - 1):.1f}%, p90 {100 * (ratios[len(ratios) * 9 // 10] - 1):.1f}%, max {100 * (ratios[-1] - 1):.1f}%")
print(f"clamps: total {sum(clamps)}, functions with none {sum(1 for c in clamps if c == 0)}, max in one function {max(clamps)}")
