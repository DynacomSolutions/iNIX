"""txsum.py TXDIR: translator verdicts over the corpus from each library.txt."""
import os, re, sys, collections
d = sys.argv[1]; ok = bad = 0; why = collections.Counter(); ex = {}
for lib in os.listdir(d):
    p = os.path.join(d, lib, "library.txt")
    if not os.path.exists(p): continue
    name = None
    for l in open(p, errors="replace"):
        if l.startswith("function "):
            f = l.split(); name = f[1]
            if f[2] == "unsupported": bad += 1
            else: ok += 1
        elif l.startswith("  reason "):
            r = re.sub(r"[0-9]+", "N", l[9:].strip())[:100]; why[r] += 1; ex.setdefault(r, (lib, name))
print("translated", ok, "refused", bad)
for r, n in why.most_common(int(sys.argv[2]) if len(sys.argv) > 2 else 30): print(f"{n}\t{r}\t{ex[r][0][:40]} {ex[r][1][:30]}")
