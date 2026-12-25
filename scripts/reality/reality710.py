#!/usr/bin/env python3
"""INIX-710: Metal compute and draw, and a RealityKit render, run under dxrun through softmtl's GPU bridge, compared with the Mac.

  python3 -I scripts/reality/reality710.py extract MACLOG OUTDIR      # split a capture710.sh job log: metalrun598.txt, render710.txt, the base64 binaries
  python3 -I scripts/reality/reality710.py compare OURS ORACLE [--tol N] [--frac F]
                                                                     # render710 output: per case EQ, DIFF or REFUSED
  python3 -I scripts/reality/reality710.py selftest                   # offline checks on the committed captures in docs/research/artifacts/inix-710

render710 (scripts/reality/render710.swift) prints per case "R710 CASE NAME frames=N stable=S fnv=H nonbg=K", then 64 rows
"R710 HEX NAME Y <256 bytes as hex, BGRA>", or "R710 ERROR NAME TEXT". Lines before "R710" on a line (a job log's timestamp) are skipped.

compare classes, per case of the oracle:
  EQ       every channel of every pixel is within TOL (default 2) of the Mac's, except at most FRAC (default 0.0) of the pixels.
  DIFF     the case ran on our side and its pixels are outside that.
  REFUSED  our side has no pixels for it (an R710 ERROR line, or no CASE line).
Prints one line per case with the largest channel difference, the pixels over TOL and the mean absolute difference; exit 0 when every case is EQ."""
import base64, hashlib, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
ART = os.path.join(REPO, "docs", "research", "artifacts", "inix-710")
W = H = 64
LINE = re.compile(r"R710 (DEVICE|FAMILIES|CASE|HEX|ERROR|END)\b ?(.*)$")


def parse(text):
    """{name: {"meta": str, "rows": {y: bytes}, "error": str|None}}, device"""
    out, dev = {}, None
    for raw in text.splitlines():
        m = LINE.search(raw)
        if not m: continue
        kind, rest = m.group(1), m.group(2).strip()
        if kind == "DEVICE": dev = rest
        elif kind == "CASE":
            name, _, meta = rest.partition(" ")
            out.setdefault(name, {"meta": meta, "rows": {}, "error": None})["meta"] = meta
        elif kind == "HEX":
            p = rest.split()
            if len(p) == 3:
                try: out.setdefault(p[0], {"meta": "", "rows": {}, "error": None})["rows"][int(p[1])] = bytes.fromhex(p[2])
                except ValueError: pass
        elif kind == "ERROR":
            name, _, why = rest.partition(" ")
            out.setdefault(name, {"meta": "", "rows": {}, "error": None})["error"] = why
    return out, dev


def pixels(c):
    if c["error"] or len(c["rows"]) != H or any(len(c["rows"].get(y, b"")) != W * 4 for y in range(H)): return None
    return b"".join(c["rows"][y] for y in range(H))


def compare(ours, oracle, tol=2, frac=0.0):
    a, _ = parse(ours); b, _ = parse(oracle)
    rows = []
    for name in sorted(b, key=lambda n: (n != "box", n)):
        ref = pixels(b[name])
        if ref is None: rows.append(("REFUSED", name, "the oracle has no pixels: %s" % (b[name]["error"] or "incomplete"))); continue
        c = a.get(name)
        got = pixels(c) if c else None
        if got is None:
            rows.append(("REFUSED", name, "no pixels on our side: %s" % ((c or {}).get("error") or "no CASE line"))); continue
        worst, over, total = 0, 0, 0
        for i in range(0, len(ref), 4):
            d = max(abs(ref[i + k] - got[i + k]) for k in range(4))
            total += sum(abs(ref[i + k] - got[i + k]) for k in range(4))
            worst = max(worst, d); over += d > tol
        n = W * H
        cls = "EQ" if over <= frac * n else "DIFF"
        rows.append((cls, name, "max channel diff %d, %d of %d pixels over %d, mean abs diff %.3f (ours: %s; Mac: %s)" % (
            worst, over, n, tol, total / (n * 4.0), c["meta"], b[name]["meta"])))
    for name in sorted(set(a) - set(b)): rows.append(("REFUSED", name, "not in the oracle"))
    if not rows: rows.append(("REFUSED", "-", "no case on either side"))
    return rows


def report(rows):
    for c, n, why in rows: print("%-7s %s: %s" % (c, n, why))
    k = {c: sum(1 for r in rows if r[0] == c) for c in ("EQ", "DIFF", "REFUSED")}
    print("SUMMARY EQ=%d DIFF=%d REFUSED=%d" % (k["EQ"], k["DIFF"], k["REFUSED"]))
    return 0 if k["EQ"] == len(rows) else 1


def section(text, begin, end):
    out, on = [], False
    for raw in text.splitlines():
        if begin in raw and re.search(r"=== 71[05] BEGIN", raw): on = True; continue   # 715: the capture of 10.INIX-715 (render710 only, no metalrun598)
        if on and end in raw and re.search(r"=== 71[05] END", raw): break
        if on: out.append(raw)
    return out


def strip_ts(line):
    """`gh run view --log` lines start with the job and step names (tab-separated), then an ISO timestamp and a space."""
    return re.sub(r"^(?:[^\t]*\t){0,2}\d{4}-\d\d-\d\dT[0-9:.]+Z ", "", line)


def extract(log, outdir):
    text = open(log, errors="replace").read()
    os.makedirs(outdir, exist_ok=True)
    for name in ("metalrun598", "render710"):
        lines = [strip_ts(l) for l in section(text, "BEGIN " + name, "END " + name)]
        if lines:
            open(os.path.join(outdir, name + ".txt"), "w").write("\n".join(lines) + "\n")
            print("%s.txt: %d lines" % (name, len(lines)))
        b64 = "".join(strip_ts(l).strip() for l in section(text, "BEGIN b64 " + name, "END b64 " + name))
        if b64:
            data = base64.b64decode(b64)
            p = os.path.join(outdir, name); open(p, "wb").write(data); os.chmod(p, 0o755)
            print("%s: %d bytes sha256 %s" % (name, len(data), hashlib.sha256(data).hexdigest()))
    return 0


def selftest():
    ok = True
    def check(name, cond):
        nonlocal ok
        print(("PASS " if cond else "FAIL ") + name); ok = ok and cond
    # a synthetic oracle: background with a square
    def img(name, f):
        lines = ["R710 CASE %s frames=2 stable=1 fnv=0 nonbg=0" % name]
        for y in range(H): lines.append("R710 HEX %s %d %s" % (name, y, "".join("%02x%02x%02x%02x" % f(x, y) for x in range(W))))
        return "\n".join(lines) + "\n"
    base = lambda x, y: (200, 50, 20, 255) if 20 <= x < 40 and 20 <= y < 40 else (77, 51, 26, 255)
    o = "R710 DEVICE mac\n" + img("box", base) + "R710 END\n"
    check("synthetic oracle against itself is EQ", [r[0] for r in compare(o, o)] == ["EQ"])
    near = img("box", lambda x, y: tuple(min(255, v + (2 if (x, y) == (25, 25) else 0)) for v in base(x, y)))
    check("a pixel off by 2 is EQ at tol 2", [r[0] for r in compare(near, o)] == ["EQ"])
    far = img("box", lambda x, y: tuple(min(255, v + (9 if (x, y) == (25, 25) else 0)) for v in base(x, y)))
    check("a pixel off by 9 is DIFF at tol 2", [r[0] for r in compare(far, o)] == ["DIFF"])
    check("a pixel off by 9 is EQ with frac 1/4096", [r[0] for r in compare(far, o, frac=1.0 / 4096)] == ["EQ"])
    check("an R710 ERROR on our side is REFUSED", [r[0] for r in compare("R710 ERROR box no device\n", o)] == ["REFUSED"])
    check("no case on our side is REFUSED", [r[0] for r in compare("R710 END\n", o)] == ["REFUSED"])
    short = "\n".join(l for l in near.splitlines() if not l.startswith("R710 HEX box 63 ")) + "\n"
    check("a missing row is REFUSED", [r[0] for r in compare(short, o)] == ["REFUSED"])
    ts = "\n".join("2026-11-06T09:00:00.0000000Z " + l for l in o.splitlines())
    check("job-log timestamps are skipped", [r[0] for r in compare(ts, o)] == ["EQ"])
    # committed captures
    for mac in sorted(f for f in os.listdir(ART) if f.startswith("mac-render710")) if os.path.isdir(ART) else []:
        m = open(os.path.join(ART, mac)).read()
        check("%s against itself is EQ for every case it has" % mac, all(r[0] == "EQ" or "oracle has no pixels" in r[2] for r in compare(m, m)))
        exp = os.path.join(ART, "dxrun-render710.expect")
        cap = os.path.join(ART, "dxrun-render710.txt")
        if os.path.exists(cap) and os.path.exists(exp) and mac == "mac-render710-xcode27.txt":
            want = open(exp).read().split()
            check("dxrun capture against %s classes as recorded (%s)" % (mac, " ".join(want)), [r[0] for r in compare(open(cap).read(), m)] == want)
    a26, a27 = os.path.join(ART, "mac-render710-xcode26.txt"), os.path.join(ART, "mac-render710-xcode27.txt")
    if os.path.exists(a26) and os.path.exists(a27):
        check("the Xcode 26 and Xcode 27 Mac renders are EQ (the oracle is stable)", [r[0] for r in compare(open(a26).read(), open(a27).read(), tol=0)] == ["EQ", "EQ"])
    print("selftest:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def main(a):
    if a[:1] == ["extract"] and len(a) == 3: return extract(a[1], a[2])
    if a[:1] == ["compare"] and len(a) >= 3:
        tol, frac = 2, 0.0
        rest = a[3:]
        while rest:
            if rest[0] == "--tol" and len(rest) > 1: tol = int(rest[1]); rest = rest[2:]
            elif rest[0] == "--frac" and len(rest) > 1: frac = float(rest[1]); rest = rest[2:]
            else: print(__doc__); return 2
        return report(compare(open(a[1]).read(), open(a[2]).read(), tol, frac))
    if a == ["selftest"]: return selftest()
    print(__doc__); return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
