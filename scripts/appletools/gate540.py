#!/usr/bin/env python3
"""4.INIX-540: compile every corpus file with the general front end (no Apple tool) and compare the metallib with the Mac oracle outputs.

  python3 -I scripts/appletools/gate540.py ORACLE_RESULTS.txt [--write-rules] [--json OUT]

ORACLE_RESULTS.txt holds the `RESULT <project>/<path> <platform> ... sha256=<hex>` lines of scripts/metal-wine/oracle540.sh for one Xcode version (give the option twice
for 26.0 and 27.0: ORACLE26 ORACLE27 pairs are checked together by running once per file). Compiles non-strict, and a file counts as equal when its sha256 matches on macosx and iphoneos.
With --write-rules the rules used by byte-equal files are written to docs/research/artifacts/inix-540/verified-rules.json.
"""
import hashlib, json, os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import metal, mslast, gen, corpus540


def load(path):
    d = {}
    for l in open(path):
        m = re.match(r"RESULT (\S+) (\S+) .*sha256=([0-9a-f]{64})", l)
        if m: d[(m.group(1), m.group(2))] = m.group(3)
    return d


def main():
    a = sys.argv[1:]; js = None; wr = "--write-rules" in a
    if wr: a.remove("--write-rules")
    if "--json" in a: i = a.index("--json"); js = a[i + 1]; del a[i:i + 2]
    # FILE or FILE:27 (27 = the Xcode 27 platform tables)
    oracles = [(load(p.split(':')[0]), p.partition(':')[2]) for p in a]; rows = []; good_files = set(); good_rules = set(); all_rules = set()
    only = os.environ.get("INIX540_ONLY")
    for proj, rel, path in corpus540.files():
        if only and only not in rel: continue
        key = f"{proj}/{rel}"; used = set(); st, why = "equal", ""
        try:
            for plat in ("macosx", "iphoneos"):
                for k, (o, sfx) in enumerate(oracles):
                    _, lib = gen.compile_native(path, plat + sfx, [os.path.dirname(path)] + corpus540.include_dirs(proj), strict=False, used=used)
                    h = hashlib.sha256(lib).hexdigest()
                    want = o.get((key, plat))
                    if want is None: st, why = "no-oracle", f"{plat} xcode#{k}"; break
                    if want != h: st, why = "different", f"{plat} xcode#{k}"; break
                if st != "equal": break
        except (metal.Unsupported, mslast.ParseError) as e: st, why = "refused", str(e)
        except Exception as e: st, why = "crash", f"{type(e).__name__}: {e}"
        all_rules |= used
        if st == "equal":
            good_rules |= used
            for plat in ("macosx", "iphoneos"): good_files.add(gen.source_key(path, [os.path.dirname(path)] + corpus540.include_dirs(proj), None, plat))
        rows.append(dict(project=proj, path=rel, status=st, reason=why, rules=sorted(used)))
        print(st, key, why[:100], flush=True)
    n = {s: sum(r["status"] == s for r in rows) for s in sorted({r["status"] for r in rows})}
    print(n, f"coverage={100.0 * n.get('equal', 0) / len(rows):.1f}%")
    if wr:
        bad = sorted(set(all_rules) - good_rules)
        json.dump(sorted(good_rules), open(gen.VERIFIED, "w"), indent=1); json.dump(sorted(good_files), open(gen.VERIFIED_FILES, "w"), indent=1); print("verified rules", sorted(good_rules), "unverified", bad)
    if js: json.dump(rows, open(js, "w"), indent=1)


main()
