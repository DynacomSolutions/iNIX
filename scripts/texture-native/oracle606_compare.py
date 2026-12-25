#!/usr/bin/env python3
"""4.INIX-606: compare the output of one `texture-271` oracle run (oracle606.sh: fixtures and five labs through the pool's installed TextureConverter and the 27.1 binary) with itself and with the committed Xcode 27.0 oracle.

  oracle606_compare.py OUTDIR [--json FILE]      OUTDIR holds installed/ and tc271/. Exit 1 when a 27.1 output differs from the committed 27.0 output or from the installed tool of the same run,
                                                 except a case whose output the installed 27.0 tool does not reproduce either (listed as `varies`).
  oracle606_compare.py --check FILE              offline: every sha256 in FILE (written by --json) still equals the committed 27.0 oracle file of that case.

A case is NAME.ktx2 plus the exit code of results.txt. Standard library only."""
import hashlib, json, os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.join(HERE, "..", "..")
COMMITTED = {"fixtures": f"{ROOT}/docs/research/artifacts/inix-528/oracle-xcode27/tex"}
COMMITTED.update({k: f"{ROOT}/docs/research/artifacts/inix-545/oracle-xcode27/lab-{k}" for k in ("gamma", "mips", "enc", "hdr", "curves")})


def sha(p): return hashlib.sha256(open(p, "rb").read()).hexdigest()


def rcs(d):
    return dict(l.split(" rc=") for l in open(f"{d}/results.txt").read().split("\n") if " rc=" in l and not l.startswith("dec/"))  # dec/: the decompressed copies


def outputs(d): return sorted(n[:-5] for n in os.listdir(d) if n.endswith(".ktx2"))


def compare(out):
    res = {}; bad = []
    for lst, ora in COMMITTED.items():
        a, b = f"{out}/installed/{lst}", f"{out}/tc271/{lst}"
        ra, rb = rcs(a), rcs(b); names = outputs(b); row = {"cases": len(rb), "written": len(names), "rc_equal": sum(ra.get(k) == v for k, v in rb.items()), "equal_installed": 0, "equal_committed": 0, "different": [], "varies": [], "sha256": {}}
        for n in names:
            s = sha(f"{b}/{n}.ktx2"); row["sha256"][n] = s
            same_i = os.path.exists(f"{a}/{n}.ktx2") and s == sha(f"{a}/{n}.ktx2"); same_c = os.path.exists(f"{ora}/{n}.ktx2") and s == sha(f"{ora}/{n}.ktx2")
            row["equal_installed"] += same_i; row["equal_committed"] += same_c
            if not (same_i and same_c):
                inst_c = os.path.exists(f"{a}/{n}.ktx2") and os.path.exists(f"{ora}/{n}.ktx2") and sha(f"{a}/{n}.ktx2") == sha(f"{ora}/{n}.ktx2")
                # the installed 27.0 tool itself does not reproduce the committed 27.0 file: Apple's output varies from run to run (lab-a-BC1-Fastest reads uninitialised stack, 4.INIX-582)
                (row["varies"] if not inst_c else row["different"]).append({"case": n, "equal_installed": same_i, "equal_committed": same_c})
        row["only_committed"] = sorted(set(outputs(ora)) - set(names))
        if row["different"] or row["only_committed"] or row["rc_equal"] != row["cases"]: bad.append(lst)
        res[lst] = row; print(lst, {k: v for k, v in row.items() if k not in ("sha256",)})
    return res, bad


def main(a):
    if a[:1] == ["--check"]:
        d = json.load(open(a[1])); bad = 0; n = 0
        for lst, row in d["lists"].items():
            for name, s in row["sha256"].items():
                n += 1; p = f"{COMMITTED[lst]}/{name}.ktx2"
                if name in {v["case"] for v in row["varies"]}: continue
                if not os.path.exists(p) or sha(p) != s: bad += 1; print("FAIL", lst, name)
        print(f"{n} 27.1 outputs checked against the committed 27.0 oracle, {bad} differ"); return 1 if bad else 0
    res, bad = compare(a[0])
    if "--json" in a: json.dump({"lists": res}, open(a[a.index("--json") + 1], "w"), indent=0, sort_keys=True)
    print("different:", bad or "none"); return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
