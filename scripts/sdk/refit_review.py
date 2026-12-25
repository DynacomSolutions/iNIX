#!/usr/bin/env python3
"""9.INIX-643: review every changed function of a refit.py diff report, function by function, and say what changed.

  python3 -I scripts/sdk/refit_review.py REPORT.json OLD_DIR NEW_DIR --out REVIEW.json [--diffs DIR]

OLD_DIR and NEW_DIR hold the binaries as `refit.py extract` writes them (<release>/<safe path>). For each changed function the normalised listings of
the old and the new build (refit.analyse, the listing `refit.py asm` prints) are compared line by line and the function is put in one class:
  buildroot   only Apple's build-machine paths differ: the /AppleInternal/Library/BuildRoots/<id>/.../TemporaryDirectory.<id>/ prefix of a #file or
              #filePath string that assertions, logging and fatalError messages carry, or a __DATE__ __TIME__ stamp such as ld's "BUILD 21:17:51 Aug 25 2026"
              (printed by `ld -v` only). The code, the branches, the calls and every other constant are equal.
  code        anything else; the differing lines are written to --diffs DIR/<binary>/<n>.diff for a person to read.
A `code` function is a real change: it needs a reviewed note before gate.py accept --reviewed. Exit 0 always; the JSON is the result.
"""
import difflib, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import refit  # noqa: E402

# refit.py cuts a C string at 200 bytes; a build-root prefix alone is about 120 bytes, so a moved source file name could fall past the cut.
# The review reads each string in full (up to 4 KiB), so the source path after the prefix is compared to its end.
_cstr = refit.MachO.cstr
refit.MachO.cstr = lambda self, a, cap=4096: _cstr(self, a, cap)

BUILDROOT = re.compile(r"/AppleInternal/Library/BuildRoots/[^/\"]+/Library/Caches/com\.apple\.xbs/(?:TemporaryDirectory\.[^/\"]+/)?")


STAMP = re.compile(r"\b\d\d:\d\d:\d\d [A-Z][a-z]{2} [ \d]\d \d{4}\b|\b[A-Z][a-z]{2} [ \d]\d \d{4} \d\d:\d\d:\d\d\b")


def norm(line): return STAMP.sub("<stamp>", BUILDROOT.sub("<buildroot>/", line))


def review(report, old_dir, new_dir, diffs=None):
    rep = json.load(open(report)); out = {"tool": rep["tool"], "old": rep["old"], "new": rep["new"], "binaries": {}}
    for path, b in rep["binaries"].items():
        ch = b.get("changed") or []
        if not ch: continue
        f = refit.safe(b.get("path") or path); fo, fn = os.path.join(old_dir, f), os.path.join(new_dir, f)
        assert refit.sha(fo) == b["old_sha256"] and refit.sha(fn) == b["new_sha256"], f"{f}: not the binaries the report compared"
        _, _, lo = refit.analyse(fo, set(ch)); _, _, ln = refit.analyse(fn, set(ch))
        res = {"buildroot": [], "code": [], "unread": []}
        for k, name in enumerate(ch):
            a, c = lo.get(name), ln.get(name)
            if a is None or c is None: res["unread"].append(name); continue
            if [norm(x) for x in a] == [norm(x) for x in c]: res["buildroot"].append(name); continue
            res["code"].append(name)
            if diffs:
                d = os.path.join(diffs, os.path.basename(fo)); os.makedirs(d, exist_ok=True)
                open(os.path.join(d, f"{k}.diff"), "w").write(f"# {name}\n" + "\n".join(difflib.unified_diff([norm(x) for x in a], [norm(x) for x in c], "old", "new", lineterm="")) + "\n")
        out["binaries"][path] = {"changed": len(ch), **{k: len(v) for k, v in res.items()}, "code_functions": res["code"], "unread_functions": res["unread"]}
    out["summary"] = {k: sum(v[k] for v in out["binaries"].values()) for k in ("changed", "buildroot", "code", "unread")}
    return out


def self_test():
    a = 'add x8, -> str:"/AppleInternal/Library/BuildRoots/4~CXnq/Library/Caches/com.apple.xbs/TemporaryDirectory.rXGmt8/Sources/X/Asset.swift"'
    b = 'add x8, -> str:"/AppleInternal/Library/BuildRoots/4~CZO3/Library/Caches/com.apple.xbs/TemporaryDirectory.pEV2f7/Sources/X/Asset.swift"'
    assert norm(a) == norm(b)
    assert norm(a) != norm(b.replace("Asset.swift", "Other.swift"))  # the source file name is kept: a moved assertion is a change
    assert norm('str:"BUILD 21:17:51 Aug 25 2026\\n"') == norm('str:"BUILD 12:05:32 Aug 17 2026\\n"') != norm('str:"BUILD 12:05:32 Aug 17 2026 x\\n"')
    assert norm("bl -> fn:_foo") != norm("bl -> fn:_bar") and norm('str:"x"') == 'str:"x"'
    print("refit_review self-test ok")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--self-test"]: self_test(); sys.exit(0)
    if len(a) < 5 or "--out" not in a: sys.exit(__doc__)
    kw = dict(zip(a[3::2], a[4::2]))
    r = review(a[0], a[1], a[2], kw.get("--diffs"))
    json.dump(r, open(kw["--out"], "w"), indent=1); print(json.dumps(r["summary"]))
