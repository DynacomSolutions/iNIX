#!/usr/bin/env python3
"""4.INIX-569: run the Linux actool stand-in over the actool569 probe catalogues and compare every file with actool's (examples/asset-oracle{,-xcode27}/c569).

compare_569.py [--xcode 26|27] [--ref DIR] [--out FILE.json] [--part K/N] [CASE...]
--part K/N (13.INIX-905): the cases that a run without CASE takes, shared over N parts by their cost (COST below, the seconds a case takes: longest first, each to the part
with the least cost so far, ties to the lowest part), and only the cases of part K (the y_thin_nomkt run comes with y_thin). CI runs N cells, K in 1..N, so that no cell
runs long. Together they run every case once, and each ends as below. --list-parts N prints the parts and fails when one is empty or a case is missing or twice.
Each case and run (make_oracle_569.py: S GenerateAssetSymbols, C CompileAssetCatalogVariant thinned, Y the symbol files with extensions YES) ends as one of
  equal    the stand-in exits 0 and writes the same files, byte for byte (the runner's work path replaced by ours); the macOS cars, left out of the
           oracle tarball, are compared by their SHA-256 (cars.sha256);
  refused  the stand-in exits non-zero with an error and writes no output file;
  078      the compile run of an iOS catalogue with an image set: the INIX-078 viraptor path, whose cars match actool's keys and layout only (none since INIX-569);
  skipped  the run needs viraptor/actool (INIX_VIRAPTOR_ACTOOL) and the host has none;
  WRONG    anything else. The exit status is 1 when a run is WRONG.
"""
import gzip, hashlib, json, os, re, shutil, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import make_oracle_569 as M

ROOT = os.path.normpath(os.path.join(HERE, "../.."))
REF = {"26": os.path.join(ROOT, "examples/asset-oracle/c569"), "27": os.path.join(ROOT, "examples/asset-oracle-xcode27/c569")}
ACTOOL = os.path.join(ROOT, "scripts/swiftbuild/standins/actool.py")
RUNNER_ENV = os.environ.get("INIX_MAC_RUNNER_ROOT")
RUNNER_RE = re.compile(rb"/Users/[^/\s\x00]+/(?:[^/\s\x00]+/)*?iNIX/iNIX/work")
def norm_runner(b, work_b):
    if RUNNER_ENV:
        return b.replace((RUNNER_ENV + "/work").encode(), work_b)
    return RUNNER_RE.sub(lambda _: work_b, b)
SKIP = ("exit.txt", "stdout.txt")  # stdout carries simulator runtime noise lines on some runs; compared on its own below when it is clean, without the notes of the stand-in (stderr)
VIRAPTOR_078: set = set()  # none since INIX-569: an iOS image set beside the launch image now compiles to actool's car
# y_thin holds MarketingPic (idiom ios-marketing), for which actool prints an "unassigned child" warning the stand-in does not reproduce, so y_thin is refused.
# The marketing set has no symbol on any platform, so y_thin_nomkt runs the same catalogue without it and compares the three files (not stdout) with y_thin's.
NOMKT = ("y_thin_nomkt", "y_thin", "MarketingPic.imageset")
# 13.INIX-905: the cost of each case in seconds, for the --part split: the mean CPU time of its actool runs over Xcode 26 and 27 on Linux (23 Nov 2026), with the viraptor
# actool present. m_only1024 is its wall time with the two scaling threads of icnsmac.compile_catalogues. A case not listed costs DEFAULT_COST. CI takes about 4.5 times as long.
COST = {"m_only1024": 69.5, "n_rgba": 12.1, "n_device": 8.8, "n_nuke": 8.3, "n_ios16": 7.8, "n_scales": 5.3, "m_no128": 4.7, "m_gama14": 2.9, "m_no16": 2.8, "m_deep14": 2.7, "m_noise": 2.7, "m_wrong": 2.7, "m_deep": 2.6, "m_noise14": 2.6, "m_gama": 2.5, "m_srgb": 2.2, "m_srgb14": 2.2, "m_opaque": 2.1, "m_rgb": 2.0, "m_greya": 1.8, "m_greya14": 1.7, "m_grey": 1.4, "m_grey14": 1.4, "m_logo": 1.4, "m_named": 1.4, "m_pal14": 1.4, "m_pal": 1.3, "y_thin": 1.2, "y_images": 1.0, "y_no_pics": 1.0, "y_colours": 0.9, "y_no_nomkt": 0.9, "y_no_thin": 0.9, "y_no_tones": 0.9}
DEFAULT_COST = 0.1


def parts(names, n):
    """names (in the order of make_oracle_569.py) shared over n parts by COST. Deterministic: it depends on the names, COST and n only. Returns n lists in the input order."""
    out, load = [[] for _ in range(n)], [0.0] * n
    for c in sorted(names, key=lambda c: (-COST.get(c, DEFAULT_COST), names.index(c))):
        k = min(range(n), key=lambda j: (load[j], j))
        out[k].append(c); load[k] += COST.get(c, DEFAULT_COST)
    return [[c for c in names if c in part] for part in out]


def files(d):
    """Relative file names under d; a reference file stored gzipped (name.gz, the large symbol files) is listed by its own name."""
    return sorted(os.path.relpath(os.path.join(r, f[:-3] if f.endswith(".gz") else f), d) for r, _, fs in os.walk(d) for f in fs) if os.path.isdir(d) else []


def ref_bytes(p):
    return gzip.decompress(open(p + ".gz", "rb").read()) if not os.path.exists(p) and os.path.exists(p + ".gz") else open(p, "rb").read()


def car_sums(ref):
    p = os.path.join(ref, "cars.sha256"); out = {}
    if os.path.exists(p):
        for line in open(p):
            h, f = line.split(None, 1); out[f.strip()] = h
    return out


def run(xcode, ref, names, part=None):
    work = tempfile.mkdtemp(prefix="c569-")
    default = [g for g, pre in (("launch", "l_"), ("macicon", "m_"), ("nuke", "n_"), ("symyes", "y_")) if any(n.startswith(pre) for n in os.listdir(ref))]
    if part:
        names = parts([n for n, (g, *_) in M.cases().items() if g in default], part[1])[part[0] - 1]
        if not names: sys.exit(f"--part {part[0]}/{part[1]}: no case in this part")  # else the empty list would run every case
        if NOMKT[1] in names: names.append(NOMKT[0])
    groups = names or default
    M.main(work, groups)
    if os.path.isdir(os.path.join(work, NOMKT[1])) and (not names or NOMKT[1] in names or "symyes" in names):
        script = open(os.path.join(work, "run.sh")).read().splitlines()
        src = os.path.join(work, NOMKT[0]); shutil.copytree(os.path.join(work, NOMKT[1]), src); shutil.rmtree(os.path.join(src, "in/Assets.xcassets", NOMKT[2]))
        extra = [l.replace(f"/{NOMKT[1]}/", f"/{NOMKT[0]}/") for l in script if f"/{NOMKT[1]}/" in l]
        open(os.path.join(work, "run.sh"), "w").write("\n".join(script + extra) + "\n")
    script = open(os.path.join(work, "run.sh")).read().replace("xcrun actool", f'"{sys.executable}" -I "{ACTOOL}"').replace('W="$(cd "$(dirname "$0")" && pwd)"', f'W="{work}"')
    open(os.path.join(work, "run.sh"), "w").write(script)
    subprocess.run(["sh", os.path.join(work, "run.sh")], env=dict(os.environ, INIX_ACTOOL_XCODE=xcode), check=True)
    sums, res = car_sums(ref), {}
    cases = dict(M.cases()); cases[NOMKT[0]] = cases[NOMKT[1]]
    for n, (group, _, _, runs) in cases.items():
        if names and n not in names and group not in names: continue
        for r, _, _ in runs:
            mine, theirs = os.path.join(work, "out", n, r), os.path.join(ref, NOMKT[1] if n == NOMKT[0] else n, r)
            if not os.path.isdir(mine): continue
            if not os.path.isdir(theirs): continue  # not in this oracle
            rc = int(open(os.path.join(mine, "exit.txt")).read())
            out = [f for f in files(mine) if f not in SKIP]
            want = [f for f in files(theirs) if f not in SKIP] + [f[len(f"{n}/{r}/"):] for f in sums if f.startswith(f"{n}/{r}/")]
            if rc:
                err = open(os.path.join(mine, "stdout.txt")).read().strip().splitlines()
                if any("INIX_VIRAPTOR_ACTOOL" in l for l in err): res[(n, r)] = ("skipped", "no viraptor/actool on this host"); continue
                res[(n, r)] = ("refused" if not out and any(": error: " in l for l in err) else "WRONG", err[-1] if err else ""); continue
            if (n, r) in VIRAPTOR_078: res[(n, r)] = ("078", ""); continue
            if sorted(out) != sorted(want): res[(n, r)] = ("WRONG", f"files {sorted(set(out) ^ set(want))}"); continue
            bad = []
            for f in want:
                a = open(os.path.join(mine, f), "rb").read()
                key = f"{n}/{r}/{f}"
                if key in sums: ok = hashlib.sha256(a).hexdigest() == sums[key]
                else: ok = a == norm_runner(ref_bytes(os.path.join(theirs, f)), work.encode()).replace(f"/{NOMKT[1]}/".encode(), f"/{n}/".encode())
                if not ok: bad.append(f)
            so_m, so_t = b"".join(l for l in open(os.path.join(mine, "stdout.txt"), "rb") if b": note: " not in l), norm_runner(open(os.path.join(theirs, "stdout.txt"), "rb").read(), work.encode())
            if b"objc[" not in so_t and so_m != so_t and n != NOMKT[0]: bad.append("stdout.txt")
            ok = not bad and int(open(os.path.join(theirs, "exit.txt")).read()) == 0
            res[(n, r)] = ("equal" if ok else "WRONG", f"differs {bad}" if bad else "")
    shutil.rmtree(work, ignore_errors=True)
    return res


def list_parts(n):
    """Print the n parts with their cost. 1 when a part is empty or a case is missing or in two parts."""
    default = [g for g, pre in (("launch", "l_"), ("macicon", "m_"), ("nuke", "n_"), ("symyes", "y_")) if any(c.startswith(pre) for c in M.cases())]
    every = [c for c, (g, *_) in M.cases().items() if g in default]
    ps = parts(every, n)
    for k, p in enumerate(ps, 1): print(f"part {k}/{n}: {sum(COST.get(c, DEFAULT_COST) for c in p):6.1f} s  {len(p):2} cases  {' '.join(p)}")
    flat = [c for p in ps for c in p]
    return 0 if all(ps) and sorted(flat) == sorted(every) else 1


def main(argv):
    xcode, ref, out, names, part = "26", None, None, [], None
    while argv:
        a = argv.pop(0)
        if a == "--list-parts": return list_parts(int(argv.pop(0)))
        elif a == "--part":
            m = re.fullmatch(r"([1-9]\d*)/([1-9]\d*)", argv.pop(0) if argv else "")
            if not m or int(m[1]) > int(m[2]) or names: sys.exit("--part K/N with 1 <= K <= N, and no CASE")
            part = (int(m[1]), int(m[2]))
        elif a == "--xcode": xcode = argv.pop(0)
        elif a == "--ref": ref = argv.pop(0)
        elif a == "--out": out = argv.pop(0)
        else: names.append(a)
    if part and names: sys.exit("--part K/N cannot be combined with CASE")
    res = run(xcode, ref or REF[xcode], names, part)
    for (n, r), (st, why) in sorted(res.items()):
        print(f"{n:15} {r:10} {st:8} {why[:200]}")
    counts = {k: sum(1 for v in res.values() if v[0] == k) for k in ("equal", "refused", "078", "skipped", "WRONG")}
    print(f"compare_569 xcode {xcode}:", ", ".join(f"{v} {k}" for k, v in counts.items()))
    if out:
        runs = {f"{n}--{r}": {"result": st, **({"why": re.sub(r"/tmp/c569-[^/]+/", "", why)[:240]} if why else {})} for (n, r), (st, why) in sorted(res.items())}
        with open(out, "w") as f: json.dump({"xcode": xcode, "counts": counts, "runs": runs}, f, indent=1, sort_keys=True); f.write("\n")
    return 1 if counts["WRONG"] or (part and not res) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
