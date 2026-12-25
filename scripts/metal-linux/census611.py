#!/usr/bin/env python3
"""4.INIX-611: translate every function of a directory of metallibs with air2spv.py and count what translates and why the rest is refused.

  python3 -I scripts/metal-linux/census611.py LIBDIR OUTDIR [--jobs N] [--json FILE] [--only PROJECT,...]

Set INIX_AIR_CONDITIONAL_DEPTH=1 to count shaders for runtimes with the conditional depth guard.
LIBDIR holds <project>__<path>@<sdk>.metallib files (the names the 4.INIX-540 oracle uses). Each library runs in its own translator process with a 900 s timeout;
OUTDIR/<library>/ receives its SPIR-V and library.txt. Prints counts per project and the refusal reasons (numbers and value names folded) with the projects they hit.
"""
import argparse, collections, concurrent.futures as cf, json, os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))


def one(lib, out):
    dst = os.path.join(out, os.path.basename(lib)[:-len(".metallib")])
    try:
        p = subprocess.run([sys.executable, "-I", os.path.join(HERE, "air2spv.py"), lib, dst], capture_output=True, text=True, timeout=900)
        rc, tail = p.returncode, (p.stderr.strip().splitlines() or [""])[-1]
    except subprocess.TimeoutExpired:
        rc, tail = 124, "translator timed out after 900 s"
    fns = []
    lt = os.path.join(dst, "library.txt")
    if rc == 0 and os.path.exists(lt):
        lines = open(lt).read().splitlines()
        for i, l in enumerate(lines):
            if not l.startswith("function "): continue
            w = l.split()
            reason = lines[i + 1][len("  reason "):] if w[2] == "unsupported" and i + 1 < len(lines) and lines[i + 1].startswith("  reason ") else ""
            fns.append({"name": w[1], "stage": w[2], "reason": reason})
    return {"library": os.path.basename(lib), "rc": rc, "error": "" if rc == 0 else tail[:300], "functions": fns}


def fold(reason):
    r = re.sub(r"%[\w.\"$-]+", "%x", reason)
    r = re.sub(r"\d+", "N", r)
    return r[:120]


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("libdir"); ap.add_argument("out"); ap.add_argument("--jobs", type=int, default=8); ap.add_argument("--json"); ap.add_argument("--only", default="")
    a = ap.parse_args(argv)
    only = {x for x in a.only.split(",") if x}
    libs = sorted(os.path.join(a.libdir, f) for f in os.listdir(a.libdir) if f.endswith(".metallib") and (not only or f.split("__")[0] in only))
    os.makedirs(a.out, exist_ok=True)
    with cf.ThreadPoolExecutor(a.jobs) as ex: res = list(ex.map(lambda l: one(l, a.out), libs))
    proj = collections.defaultdict(collections.Counter); reasons = collections.Counter(); where = collections.defaultdict(collections.Counter)
    for r in res:
        p = r["library"].split("__")[0]
        if r["rc"] != 0:
            proj[p]["library failed"] += 1; k = "library: " + fold(r["error"]); reasons[k] += 1; where[k][p] += 1
        for f in r["functions"]:
            if f["stage"] == "unsupported":
                proj[p]["refused"] += 1; k = fold(f["reason"]); reasons[k] += 1; where[k][p] += 1
            else: proj[p]["translated"] += 1; proj[p][f["stage"]] += 1
    tot = collections.Counter()
    for p in sorted(proj):
        c = proj[p]; tot.update(c)
        print(f"{p}: translated {c['translated']} (kernel {c['kernel']}, vertex {c['vertex']}, fragment {c['fragment']}), refused {c['refused']}, failed libraries {c['library failed']}")
    print(f"total: translated {tot['translated']}, refused {tot['refused']}, failed libraries {tot['library failed']}, libraries {len(res)}")
    for k, n in reasons.most_common(60): print(f"{n:5d}  {k}  {dict(where[k])}")
    if a.json:
        with open(a.json, "w") as fh: json.dump(res, fh, indent=0, sort_keys=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
