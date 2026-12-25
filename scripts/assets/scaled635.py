#!/usr/bin/env python3
"""4.INIX-635: the scaled icon entries of the corpus app icons against the Xcode 26.0 and 27.0 oracle, counted by the assets byte gate (bytes549.py) or alone.
Usage: scaled635.py [--xcode 26|27]
Each entry is equal (byte-equal to actool's), refused (with the reason) or DIFFERS:
  * the two loose PNGs of a single-size iOS icon (AppIcon60x60@2x.png and AppIcon76x76@2x~ipad.png, iconscale.py): every 4.INIX-608 fixture run that holds them (the digests of
    docs/research/artifacts/inix-608-actool-oracle.json: NetNewsWire i01 and i08, NukeDemo i05 and i07, i02 to i04 and i09) and the c569 n_* runs (examples/asset-oracle{,-xcode27}/c569);
  * the Mac Catalyst AppIcon.icns entries scaled from a larger source (examples/asset-oracle-catalyst, icnscat.py): IconServices scales those before drawing and that is not
    reproduced, so each is refused with icnscat's reason (four entries per icns).
Exit 1 when an entry differs."""
import glob, hashlib, json, os, sys, tempfile, shutil
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path[:0] = [HERE, os.path.join(ROOT, "scripts", "catalyst-lab")]
EVID = os.path.join(ROOT, "docs", "research", "artifacts", "inix-608-actool-oracle.json")
FIX = os.path.join(ROOT, "examples", "asset-fixtures-608")
C569 = {"26": os.path.join(ROOT, "examples", "asset-oracle", "c569"), "27": os.path.join(ROOT, "examples", "asset-oracle-xcode27", "c569")}
CATALYST = os.path.join(ROOT, "examples", "asset-oracle-catalyst")
sha = lambda d: hashlib.sha256(d).hexdigest()


def _icon(folder):
    """The 1024 px light image of a single-size iOS icon set."""
    imgs = json.load(open(os.path.join(folder, "Contents.json")))["images"]
    return os.path.join(folder, next(e["filename"] for e in imgs if e.get("size") == "1024x1024" and not e.get("appearances")))


def ios_loose(x):
    import iconscale
    res, memo = {}, {}
    def made(path):
        data = open(path, "rb").read(); k = sha(data)
        if k not in memo:
            try: memo[k] = {f: sha(d) for f, d in iconscale.loose_files("AppIcon", data, os.path.relpath(path, ROOT)).items()}, ""
            except iconscale.ScaleError as e: memo[k] = None, str(e)
        return memo[k]
    def put(run, want, src):
        mine, why = made(src)
        for f, h in sorted(want.items()):
            res[f"{run}/{f}"] = {"result": "refused", "why": why[:200]} if mine is None else {"result": "equal" if mine.get(f) == h else "DIFFERS"}
    for t, e in sorted(json.load(open(EVID))["xcode"][x].items()):
        if e.get("loose"): put("608/" + t, e["loose"], _icon(os.path.join(FIX, t.split("-iphone")[0] + ".xcassets", "AppIcon.appiconset")))
    import make_oracle_569 as M
    work = tempfile.mkdtemp(prefix="scaled635-")
    try:
        for n, (group, build, catname, runs) in sorted(M.cases().items()):
            ref = os.path.join(C569[x], n, "C", "thinned")
            want = {os.path.basename(p): sha(open(p, "rb").read()) for p in glob.glob(os.path.join(ref, "AppIcon*.png"))}
            if not want: continue
            d = os.path.join(work, n, catname); os.makedirs(d); build(d)
            put("c569/" + n, want, _icon(os.path.join(d, "AppIcon.appiconset")))
    finally: shutil.rmtree(work, True)
    return res


def catalyst_icns(x):
    import icnscat, probes
    uniform = ("c01", "c03", "c04", "c07", "c08", "c09", "i-white", "i-black", "i-blue", "i-red", "i-grey", "i-half", "i-ipad-differs", "s", "t", "g", "v")  # as selftest_catalyst.py: one colour, no scaling
    P, res, work = probes.probes(), {}, tempfile.mkdtemp(prefix="scaled635c-")
    try:
        for f in sorted(glob.glob(os.path.join(CATALYST, f"xcode{x}", "*-AppIcon.icns"))):
            b = os.path.basename(f); n = b[:-len("-26.0-AppIcon.icns")] if b.endswith("-26.0-AppIcon.icns") else b[:-len("-AppIcon.icns")]
            if n not in P or n.startswith(uniform): continue
            d = os.path.join(work, b + ".xcassets"); P[n](d)
            try: icnscat.compile_catalogues([d], "AppIcon"); why = None
            except icnscat.IcnsError as e: why = e.msg
            for kind in icnscat.entries(open(f, "rb").read()):
                res[f"catalyst/{b[:-5]}/{kind}"] = {"result": "refused", "why": why[:200]} if why else {"result": "DIFFERS", "why": "written although not reproduced"}
    finally: shutil.rmtree(work, True)
    return res


def gate(x):
    return {**ios_loose(x), **catalyst_icns(x)}


def summary(res):
    n = lambda r: sum(v["result"] == r for v in res.values())
    return f"scaled icon entries: {len(res)}, equal {n('equal')}, refused {n('refused')}, DIFFERS {n('DIFFERS')}"


if __name__ == "__main__":
    a = sys.argv[1:]; x = a[a.index("--xcode") + 1] if "--xcode" in a else "26"
    res = gate(x)
    for k, v in res.items(): print(k, v["result"], v.get("why", ""))
    print(f"mode {x}: " + summary(res))
    sys.exit(1 if any(v["result"] == "DIFFERS" for v in res.values()) else 0)
