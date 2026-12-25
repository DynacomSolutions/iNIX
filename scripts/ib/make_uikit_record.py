#!/usr/bin/env python3
"""mo-hmukin: make scripts/ib/uikit_record.json.gz, what selftest_uikit.py knows about Xcode 27.0's ibtool: for every run over a document of
examples/ib-fixtures/uikit27 its arguments and a digest of each file, or that ibtool refused the document. No Apple file is stored, only digests.

Input: folders with one folder per run, as the oracle runs leave them: RESULTS/CASE/rc.txt (the exit code first) and the output, Doc.storyboardc or Doc.nib.
LIST names the runs, one line each: CASE, source, output name, then ibtool's arguments, separated by tabs. A CASE is a file name, with Base.lproj/ in front
for a document of that folder and with @TARGET or @PLATFORM-TARGET behind it for a run that is not the usual one (iOS or tvOS 17.0).

A set of objects is written in the order of a hash that changes from run to run (4.INIX-476), so such a nib also gets a digest of its object graph. A date
picker for the systems before iOS 14 holds the time of the run: it counts as 0. A daemon of ibtool may give an iOS or visionOS document tvOS's values of two
system colours: such a run is marked `tv_colours`, unless there is a better one. ibtool shares the shadow of a few rich texts in one run and not in the next,
and the class of a text view's paragraph style can change as well: a CASE may come again from another RESULTS, and `also` then holds the digests that differ.
Usage: python3 -I make_uikit_record.py LIST=RESULTS [LIST=RESULTS ...] [--out FILE]"""
import gzip, hashlib, json, os, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import ibcompare as ic
import nibarchive as nib

OUT = os.path.join(HERE, "uikit_record.json.gz")


def undated(path):
    """A file without the time of the run in it (seconds since 2001, within the hour before the file was written)."""
    data, made = ic.rd(path), os.path.getmtime(path) - 978307200
    if data[:10] == nib.MAGIC and b"NSDate" in data:
        for v in {v for o in nib.parse(data)["objects"] if o["class"] == "NSDate" for _, t, v in o["values"] if t == "double" and made - 3600 < v < made + 60}: data = data.replace(struct.pack("<d", v), bytes(8))
    return data


def files(path):
    """{name: bytes} of one output: a file, a storyboard folder, or a folder with nibs that are folders themselves."""
    if not os.path.isdir(path): return {"": undated(path)}
    return {os.path.relpath(os.path.join(d, n), path): undated(os.path.join(d, n)) for d, _, names in os.walk(path) for n in names}


def unordered(data):
    """Does a nib hold a set of two or more objects?"""
    return data[:10] == nib.MAGIC and any(o["class"] == "NSSet" and sum(t == "object" for _, t, _ in o["values"]) > 1 for o in nib.parse(data)["objects"])


def tv_colours(data):
    """Does a nib hold `tintColor` or `secondarySystemFillColor` with tvOS's value, a white?"""
    if data[:10] != nib.MAGIC or b"tintColor" not in data and b"secondarySystemFillColor" not in data: return False
    g = nib.parse(data)["objects"]; val = lambda o: {k: v for k, _, v in o["values"]}
    for v in (val(o) for o in g if o["class"] == "UIColor"):
        if "UISystemColorName" in v and "UIWhite" in v and bytes(val(g[v["UISystemColorName"]])["NS.bytes"]).rstrip(b"\0") in (b"tintColor", b"secondarySystemFillColor"): return True
    return False


def entry(folder, out, args, tv):
    arg = lambda k: args[args.index(k) + 1] if k in args else None
    r = {k: v for k, v in (("target", arg("--minimum-deployment-target")), ("platform", arg("--platform"))) if v}
    if open(os.path.join(folder, "rc.txt")).read().split()[0] != "0": return {**r, "refused": True}
    got = files(os.path.join(folder, out)); r["files"] = {n: hashlib.sha256(b).hexdigest()[:32] for n, b in sorted(got.items())}
    graphs = {n: ic.graph_digest(b) for n, b in sorted(got.items()) if unordered(b)}
    return {**r, **({"graphs": graphs} if graphs else {}), **({"tv_colours": True} if not tv and any(map(tv_colours, got.values())) else {})}


def main(argv):
    out = argv[argv.index("--out") + 1] if "--out" in argv else OUT; rec = {"xcode": "27.0", "module": "IBFixtures", "runs": {}}
    for pair in [a for a in argv if "=" in a]:
        lst, results = pair.split("=", 1)
        for ln in open(lst, encoding="utf-8"):
            if not ln.strip(): continue
            case, source, name, *args = ln.rstrip("\n").split("\t"); folder = os.path.join(results, case)
            if not os.path.exists(os.path.join(folder, "rc.txt")): raise SystemExit(f"{case}: no result in {results}")
            new = entry(folder, name, args, "AppleTV" in ic.rt(source)[:700]); old = rec["runs"].setdefault(case, new)
            if new.get("tv_colours") != old.get("tv_colours"):  # a run with the system's own colours is the better one
                if old.get("tv_colours"): rec["runs"][case] = new
                continue
            if sorted(new.get("files", ())) != sorted(old.get("files", ())): raise SystemExit(f"{case}: two runs with different files")
            for n, d in new.get("files", {}).items():
                if d != old["files"][n] and d not in old.get("also", {}).get(n, ()): old.setdefault("also", {}).setdefault(n, []).append(d)
    data = json.dumps(rec, indent=0, sort_keys=True).encode()
    with open(out, "wb") as f, gzip.GzipFile("", "wb", 9, f, 0) as z: z.write(data)
    runs = rec["runs"].values()
    print(f"{len(runs)} runs, {sum('refused' in r for r in runs)} refused by ibtool, {sum(len(r.get('files', ())) for r in runs)} files, {sum(len(r.get('also', ())) for r in runs)} written in two ways -> {out}, {os.path.getsize(out) // 1024} KB")


if __name__ == "__main__":
    if len(sys.argv) < 2: raise SystemExit(__doc__)
    main(sys.argv[1:])
