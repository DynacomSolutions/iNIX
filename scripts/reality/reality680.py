#!/usr/bin/env python3
"""INIX-680: inspect a .reality from realitytool under dxrun and compare it with the Mac oracle of .github/workflows/reality-oracle.yml.

  python3 -I scripts/reality/reality680.py inspect FILE.reality        # print the oracle's inspection text (sizes, sha256, local headers, JSON)
  python3 -I scripts/reality/reality680.py compare OURS.txt ORACLE.txt # compare two inspection texts (ORACLE: docs/research/evidence/inix-249-oracle.txt)
  python3 -I scripts/reality/reality680.py selftest                    # offline checks on the committed captures in docs/research/artifacts/inix-680

The inspection text is the format of reality-oracle.yml's "Inspect .reality" step and of inix-249-oracle.txt: a "reality:" line, one line
per zip local file header (name, method, compressed and uncompressed size, extra length, offset) and the stored header.json and
assetMap.json. A .reality holds compressed entries (method 0x63 / 0x8063) that Python's zipfile cannot read, so only the raw headers are used.

compare classes, per field:
  EQ          equal.
  EQ-RUN      assetMap.json, and so the archive's sha256, differ only in the per-run asset GUIDs (two compiles of the same input on one host differ there, see
              docs/research/inix-680-realitytool-dxrun.md section 3).
  EQ-VERSION  the two sides were made by different RealityKit builds (header.json frameworkVersion differs) and the field is one that the
              build writes: frameworkVersion and originPlatform, the compressed and uncompressed size of the compiled scene and material,
              the .align/ padding, the sizes of the stored JSON entries (their content is compared field by field), the archive's size and
              sha256, the offsets, and the assetMap keys that the newer build adds to an entry
              (GUID, externalSource, typeName). With equal frameworkVersion these are compared exactly.
  DIFF        anything else: entry names or order, compression methods, the compiled mesh sizes, any other header.json field, any other
              assetMap.json content.
Prints one line per field and a summary; exit 0 when nothing is DIFF."""
import hashlib, json, os, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
ART = os.path.join(REPO, "docs", "research", "artifacts", "inix-680")
ORACLE = os.path.join(REPO, "docs", "research", "evidence", "inix-249-oracle.txt")
BUILD_SIZED = ("assets/Scene_0.compiledscene", "assets/Material_0.compiledmaterial", ".align/",  # sizes written by the RealityKit build;
               "header.json", "assetMap.json")  # the stored JSON entries' sizes follow from their content, which is compared below
NEW_KEYS = ("GUID", "externalSource", "typeName")


def entries(d):
    """The zip local file headers of a .reality: (name, method, csize, usize, extra, offset, data)."""
    out, i = [], 0
    while True:
        i = d.find(b"PK\x03\x04", i)
        if i < 0: return out
        _, _, meth, _, _, _, cs, us, nl, xl = struct.unpack_from("<HHHHHIIIHH", d, i + 4)
        name = d[i + 30:i + 30 + nl].decode("latin1"); start = i + 30 + nl + xl
        out.append((name, meth, cs, us, xl, i, d[start:start + cs])); i = start + cs


def inspect(path):
    d = open(path, "rb").read(); es = entries(d)
    lines = ["reality: %d bytes sha256 %s" % (len(d), hashlib.sha256(d).hexdigest()), "--- local file headers (name, method, compressed, uncompressed)"]
    for n, m, cs, us, xl, at, _ in es: lines.append("%s method=0x%x csize=%d usize=%d extra=%d at=%d" % (n, m, cs, us, xl, at))
    lines.append("--- stored entries header.json and assetMap.json")
    for want in ("header.json", "assetMap.json"):
        for n, m, _, _, _, _, data in es:
            if n == want and m == 0: lines += ["== " + n, data.decode("utf-8", "replace")]
    return "\n".join(lines) + "\n"


def parse(text):
    """An inspection text (ours or the oracle's, which carries extra sections) as {size, sha, entries[], header, assetMap}."""
    r = {"entries": [], "size": None, "sha": None, "header.json": None, "assetMap.json": None}
    ls = text.splitlines(); want = None
    for ln in ls:
        if ln.startswith("reality: "):
            w = ln.split(); r["size"], r["sha"] = int(w[1]), w[-1]
        elif want: r[want] = json.loads(ln); want = None
        elif ln.startswith("== ") and ln[3:] in ("header.json", "assetMap.json"): want = ln[3:]
        elif " method=0x" in ln and " csize=" in ln:
            name, rest = ln.split(" method=", 1); f = dict(kv.split("=") for kv in ("method=" + rest).split())
            r["entries"].append((name, int(f["method"], 16), int(f["csize"]), int(f["usize"]), int(f["extra"]), int(f["at"])))
        if ln.startswith("=====BEGIN load"): break
    return r


def strip_guids(v):
    if isinstance(v, dict): return {k: strip_guids(x) for k, x in v.items() if k != "GUID"}
    if isinstance(v, list): return [strip_guids(x) for x in v]
    return v


def strip_new(v):
    if isinstance(v, dict): return {k: strip_new(x) for k, x in v.items() if k not in NEW_KEYS}
    if isinstance(v, list): return [strip_new(x) for x in v]
    return v


def compare(ours, oracle):
    a, b = parse(ours), parse(oracle); rows = []
    ha, hb = a["header.json"] or {}, b["header.json"] or {}
    other_build = ha.get("versionInfo", {}).get("frameworkVersion") != hb.get("versionInfo", {}).get("frameworkVersion")
    soft = "EQ-VERSION" if other_build else "DIFF"
    def row(field, x, y, cls_if_diff="DIFF"): rows.append(("EQ" if x == y else cls_if_diff, field, x, y))
    run_only = a["assetMap.json"] != b["assetMap.json"] and strip_guids(a["assetMap.json"]) == strip_guids(b["assetMap.json"])
    row("archive size", a["size"], b["size"], soft); row("archive sha256", a["sha"], b["sha"], "EQ-RUN" if run_only and not other_build else soft)
    row("entry names in order", [e[0] for e in a["entries"]], [e[0] for e in b["entries"]])
    ea, eb = {e[0]: e for e in a["entries"]}, {e[0]: e for e in b["entries"]}
    for n in [e[0] for e in b["entries"]]:
        if n not in ea: continue
        x, y = ea[n], eb[n]
        row(n + " method", x[1], y[1])
        row(n + " sizes", x[2:4], y[2:4], soft if n in BUILD_SIZED else "DIFF")
        row(n + " extra and offset", x[4:6], y[4:6], soft)
    for k in sorted(set(ha) | set(hb)):
        if k == "versionInfo":
            va, vb = ha.get(k, {}), hb.get(k, {})
            for kk in sorted(set(va) | set(vb)): row("header.json versionInfo." + kk, va.get(kk), vb.get(kk), soft if kk in ("frameworkVersion", "originPlatform") else "DIFF")
        else: row("header.json " + k, ha.get(k), hb.get(k))
    ma, mb = a["assetMap.json"], b["assetMap.json"]
    if ma == mb: rows.append(("EQ", "assetMap.json", "", ""))
    elif strip_guids(ma) == strip_guids(mb): rows.append(("EQ-RUN", "assetMap.json", "differs only in GUIDs", ""))
    elif other_build and strip_new(ma) == strip_new(mb): rows.append(("EQ-VERSION", "assetMap.json", "differs only in %s" % "/".join(NEW_KEYS), ""))
    else: rows.append(("DIFF", "assetMap.json", json.dumps(ma, sort_keys=True), json.dumps(mb, sort_keys=True)))
    return rows


def report(rows):
    for cls, f, x, y in rows:
        print("%-10s %s" % (cls, f) + ("" if cls == "EQ" else "  %s" % x if isinstance(x, str) and y == "" else "  ours=%s oracle=%s" % (x, y)))
    n = {}
    for r in rows: n[r[0]] = n.get(r[0], 0) + 1
    print("summary:", " ".join("%s=%d" % kv for kv in sorted(n.items())))
    return 1 if n.get("DIFF") else 0


def selftest():
    ok = True
    def check(cond, what):
        nonlocal ok; print(("ok  " if cond else "FAIL"), what); ok &= bool(cond)
    oracle = open(ORACLE, encoding="utf-8").read()
    for plat in ("xros", "macosx", "iphoneos"):
        cap = open(os.path.join(ART, "dxrun-%s.txt" % plat), encoding="utf-8").read()
        rel = os.path.join(ART, "dxrun-%s.reality" % plat)
        if os.path.exists(rel): check(inspect(rel) == cap, "inspect(%s) reproduces dxrun-%s.txt" % (os.path.basename(rel), plat))
        rows = compare(cap, oracle); check(not [r for r in rows if r[0] == "DIFF"], "dxrun-%s.txt vs the Xcode 26 Mac oracle has no DIFF" % plat)
    check(all(r[0] == "EQ" for r in compare(oracle, oracle)), "the oracle compares EQ with itself")
    cap = open(os.path.join(ART, "dxrun-xros.txt"), encoding="utf-8").read()
    rows = compare(cap, open(os.path.join(ART, "dxrun-xros-run2.txt"), encoding="utf-8").read())
    check({r[0] for r in rows} <= {"EQ", "EQ-RUN"} and ("EQ-RUN", "assetMap.json") in [(r[0], r[1]) for r in rows], "two dxrun xros compiles differ only in assetMap GUIDs")
    bad = cap.replace("assets/Mesh_0.compiledmesh method=0x63 csize=92020", "assets/Mesh_0.compiledmesh method=0x63 csize=92021")
    check([r for r in compare(bad, oracle) if r[0] == "DIFF" and r[1].startswith("assets/Mesh_0")], "a changed mesh size is DIFF")
    bad = cap.replace('"minVersion":15', '"minVersion":16')
    check([r for r in compare(bad, oracle) if r[0] == "DIFF" and r[1] == "header.json minVersion"], "a changed header.json minVersion is DIFF")
    bad = cap.replace('"cdm:primpath":"/Root/Ball"', '"cdm:primpath":"/Root/Box"', 1)
    check([r for r in compare(bad, oracle) if r[0] == "DIFF" and r[1] == "assetMap.json"], "a changed assetMap prim path is DIFF")
    same_build = cap.replace("assets/Scene_0.compiledscene method=0x8063 csize=372", "assets/Scene_0.compiledscene method=0x8063 csize=373")
    check([r for r in compare(same_build, cap) if r[0] == "DIFF" and r[1] == "assets/Scene_0.compiledscene sizes"], "with the same frameworkVersion a scene size change is DIFF")
    print("selftest", "passed" if ok else "FAILED"); return 0 if ok else 1


def main(a):
    if len(a) == 2 and a[0] == "inspect": sys.stdout.write(inspect(a[1])); return 0
    if len(a) == 3 and a[0] == "compare": return report(compare(open(a[1], encoding="utf-8").read(), open(a[2], encoding="utf-8").read()))
    if a == ["selftest"]: return selftest()
    sys.exit(__doc__)


if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
