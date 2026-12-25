#!/usr/bin/env python3
"""INIX-692: compare the RealityKit load dump of a dxrun run with the Mac oracle of .github/workflows/reality-oracle.yml.

  python3 -I scripts/reality/reality692.py compare OURS.txt ORACLE.txt  # ORACLE: docs/research/evidence/inix-249-oracle.txt (its load section)
  python3 -I scripts/reality/reality692.py selftest                     # offline checks on the committed captures in docs/research/artifacts/inix-692

The load dump is what the workflow's loader prints (artifacts/inix-680/loader-main.swift): per file a "=== load PATH" line, then one line per
entity, indented two spaces a level: "NAME [TYPE] model=BOOL extents=SIMD3<Float>(X, Y, Z)", or "LOAD ERROR: ...". In a file that holds a
whole step log (the oracle text, a dxrun stderr capture) only the lines from the first "=== load" on count, and the noise lines of either side
are dropped: "IOServiceMatchingfailed ...", "softmtl: ...", "oslog ...", "dxrun: ...".

compare classes, per load:
  EQ    the entity lines are equal (the loaded path is compared by its file name only).
  DIFF  anything else: a missing or extra load, a load error on one side, any entity line that differs (name, type, model flag, extents).
Prints one line per load and a summary; exit 0 when nothing is DIFF."""
import os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
ART = os.path.join(REPO, "docs", "research", "artifacts", "inix-692")
ORACLE = os.path.join(REPO, "docs", "research", "evidence", "inix-249-oracle.txt")
NOISE = re.compile(r"^(IOServiceMatchingfailed|softmtl: |oslog |dxrun: |=====|exit \d+$|qemu: |timeout: )")
ENTITY = re.compile(r"^( *)(.*) \[(\w+)\] model=(true|false) extents=SIMD3<Float>\(([-0-9.e]+), ([-0-9.e]+), ([-0-9.e]+)\)$")


def loads(text):
    """[(file name, [entity or error lines])] from the first '=== load' line on."""
    out, cur = [], None
    for line in text.splitlines():
        line = line.rstrip("\n")
        if line.startswith("=== load "):
            cur = (os.path.basename(line[len("=== load "):].strip()), []); out.append(cur); continue
        if cur is None or not line.strip() or NOISE.match(line): continue
        if line.startswith("=====END"): break
        cur[1].append(line)
    return out


def compare(ours, oracle):
    a, b = loads(ours), loads(oracle)
    rows = []
    for i in range(max(len(a), len(b))):
        x = a[i] if i < len(a) else None; y = b[i] if i < len(b) else None
        if not x or not y: rows.append(("DIFF", (x or y)[0], "load missing on the %s side" % ("dxrun" if not x else "oracle"))); continue
        if x[0] != y[0]: rows.append(("DIFF", x[0], "loaded file %s, oracle %s" % (x[0], y[0]))); continue
        bad = [e for e in x[1] + y[1] if not ENTITY.match(e)]
        if x[1] == y[1] and not bad: rows.append(("EQ", x[0], "%d entities" % len(x[1])))
        elif bad: rows.append(("DIFF", x[0], "not an entity line: %r" % bad[0]))
        else:
            k = next(j for j in range(max(len(x[1]), len(y[1]))) if j >= len(x[1]) or j >= len(y[1]) or x[1][j] != y[1][j])
            rows.append(("DIFF", x[0], "line %d: %r vs oracle %r" % (k + 1, x[1][k] if k < len(x[1]) else None, y[1][k] if k < len(y[1]) else None)))
    if not rows: rows.append(("DIFF", "-", "no load on either side"))
    return rows


def report(rows):
    for c, f, why in rows: print("%-4s %s: %s" % (c, f, why))
    n = {c: sum(1 for r in rows if r[0] == c) for c in ("EQ", "DIFF")}
    print("SUMMARY EQ=%d DIFF=%d" % (n["EQ"], n["DIFF"]))
    return 1 if n["DIFF"] else 0


def selftest():
    oracle = open(ORACLE).read()
    ok = True
    def check(name, cond):
        nonlocal ok
        print(("PASS " if cond else "FAIL ") + name); ok = ok and cond
    o = loads(oracle)
    check("oracle has the usdz and reality loads, 3 entities each", [(f, len(e)) for f, e in o] == [("Scene.usdz", 3), ("Scene.reality", 3)])
    check("oracle against itself is EQ", all(r[0] == "EQ" for r in compare(oracle, oracle)))
    cap = os.path.join(ART, "dxrun-load.txt")
    check("dxrun capture is committed", os.path.exists(cap))
    if os.path.exists(cap):
        check("dxrun capture against the oracle is EQ for both loads", [r[0] for r in compare(open(cap).read(), oracle)] == ["EQ", "EQ"])
    nodev = os.path.join(ART, "dxrun-load-nodevice.txt")
    if os.path.exists(nodev):
        check("the capture without a Metal device (CoreRE trap, no dump) is DIFF", any(r[0] == "DIFF" for r in compare(open(nodev).read(), oracle)))
    for what, mut in (("extents", lambda t: t.replace("(0.16, 0.16, 0.16)", "(0.16, 0.17, 0.16)", 1)),
                      ("model flag", lambda t: t.replace("Ball [ModelEntity] model=true", "Ball [ModelEntity] model=false", 1)),
                      ("entity type", lambda t: t.replace("Ball [ModelEntity]", "Ball [Entity]", 1)),
                      ("missing entity", lambda t: t.replace("    Ball [ModelEntity] model=true extents=SIMD3<Float>(0.16, 0.16, 0.16)\n", "", 1)),
                      ("load error", lambda t: t.replace("=== load out/Scene.reality\n", "=== load out/Scene.reality\nLOAD ERROR: x\n", 1)),
                      ("missing load", lambda t: t[:t.index("=== load out/Scene.reality")])):
        m = mut(oracle)
        check("mutated %s is DIFF" % what, m != oracle and any(r[0] == "DIFF" for r in compare(m, oracle)))
    check("noise lines are ignored", all(r[0] == "EQ" for r in compare(oracle.replace("=== load out/Scene.usdz\n", "=== load /w/Scene.usdz\nsoftmtl: device x\noslog i 0: y |\n"), oracle)))
    print("selftest:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def main(a):
    if a[:1] == ["compare"] and len(a) == 3: return report(compare(open(a[1]).read(), open(a[2]).read()))
    if a == ["selftest"]: return selftest()
    print(__doc__); return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
