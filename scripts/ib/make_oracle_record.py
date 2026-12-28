#!/usr/bin/env python3
"""mo-hmukin: make scripts/ib/oracle_record.json.gz, what the self-tests know about ibtool's output: digests, no Apple file.

  python3 -I scripts/ib/make_oracle_record.py TREE [--check]

TREE holds the outputs of real ibtool runs, as docs/research/artifacts/<row>/oracle (Xcode 26.0) and oracle-xcode27 (Xcode 27.0), each with <platform>/compiled/...
The fixtures are ours (examples/ib-fixtures); the outputs are not in this repository. The record has, per Xcode:
- documents: each compiled document's files and their digests (ibcompare.digests: SHA-256 with the UUIDs that ibtool draws at random at every run numbered).
- choices: for a macOS storyboard, what ibtool does not repeat from run to run (the order of a nib's connections, 4.INIX-642, and the cold first table view of a
  process, 4.INIX-519), so that the compiler can be asked for the recorded run.
- graphs: a diagnostic digest for the historical SizeClasses mismatch. The comparison requires the file digest.
- watch: the WatchKit documents, compiled and linked, and the key order of a run whose keys share a hash bucket (4.INIX-624).
--check makes the record again and compares it with the committed one."""
import glob, gzip, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import ibcompare as ic, watchsb

# the rows whose runs hold a platform folder, per Xcode, first one wins: the Xcode 26.0 runs came before the Xcode 27.0 runner, so their row differs
ROWS = {"26": ("019", "119", "475", "519", "551", "570", "608-ibxib", "618", "623", "625", "626", "462", "476"),
        "27": ("519", "551", "570", "608-ibxib", "618", "623", "625", "626")}
FOLDER = {"26": "oracle", "27": "oracle-xcode27"}


def documents(tree, lane):
    """{document: {file: bytes}} of one Xcode's runs. A document is a .nib or a .storyboardc under its platform folder; a .nib has the one file ''."""
    out = {}
    for row in ROWS[lane]:
        base = os.path.join(tree, "docs/research/artifacts", f"inix-{row}", FOLDER[lane])
        for p in sorted(glob.glob(f"{base}/*/compiled/**/*", recursive=True)):
            plat, _, rest = os.path.relpath(p, base).replace(os.sep, "/").split("/", 2)
            if not os.path.isfile(p) or not (p.endswith(".nib") or rest.endswith("Info.plist")) or plat.startswith(("watch", "ios608-")): continue
            sb, slash, fn = rest.partition(".storyboardc/")
            doc = f"{plat}/{sb}.storyboardc" if slash else f"{plat}/{rest}"
            row_of = out.setdefault(doc, (row, {}))
            if row_of[0] == row: row_of[1][fn if slash else ""] = ic.rd(p)
    return {d: files for d, (_, files) in sorted(out.items())}


def watch(tree, lane):
    """The WatchKit runs: a document (watch618/NAME, watch624/NAME), a repeated run of one (repeat/NAME-HOW-N) and a link probe (link/NAME-N, 4.INIX-624)."""
    base = {r: os.path.join(tree, "docs/research/artifacts", f"inix-{r}", FOLDER[lane], f"watch{r}") for r in ("618", "624")}
    plists = lambda d: {os.path.basename(p): ic.rd(p) for p in sorted(glob.glob(os.path.join(d, "*.plist")))}
    runs = {}
    for r, sub in (("618", ""), ("624", "docs")):
        for f in sorted(glob.glob(f"{ic.FX}/watch{r}/*.storyboard")):
            n = os.path.basename(f)[:-len(".storyboard")]
            runs[f"watch{r}/{n}"] = (f, plists(os.path.join(base[r], sub, "compiled", n, "Interface.storyboardc")), plists(os.path.join(base[r], sub, "linked", n)))
    for d in sorted(glob.glob(f"{base['624']}/repeat/compiled/*")):
        n = os.path.basename(d)
        runs[f"repeat/{n}"] = (f"{ic.FX}/watch618/{n.rsplit('-', 2)[0]}.storyboard", plists(f"{d}/Interface.storyboardc"), plists(f"{base['624']}/repeat/linked/{n}"))
    out = {}
    for name, (f, compiled, linked) in runs.items():
        e = out[name] = {"compiled": ic.digests(compiled), "linked": ic.digests(linked)}
        if compiled:
            try: ours = watchsb.compile_storyboard(ic.rt(f), "WatchExt")
            except ValueError: ours = {}
            if ours.get("Interface.plist") != compiled["Interface.plist"]: e["order"] = watchsb.controller_order(compiled["Interface.plist"])
    for d in sorted(glob.glob(f"{base['624']}/link/*")): out[f"link/{os.path.basename(d)}"] = {"linked": ic.digests(plists(d))}
    return out


def make(tree):
    rec = {"about": "Digests of the files that ibtool wrote for examples/ib-fixtures, made by scripts/ib/make_oracle_record.py. No Apple file is in here.", "lanes": {}}
    for lane in ROWS:
        docs = documents(tree, lane)
        rec["lanes"][lane] = {"documents": {d: ic.digests(f) for d, f in docs.items()},
                              "choices": {d: ic.run_choices(ic.rt(ic.source(d)), f.__getitem__) for d, f in docs.items() if d.startswith("macos") and d.endswith(".storyboardc")},
                              "graphs": {f"{d}/{n}": ic.graph_digest(b) for d, f in docs.items() for n, b in f.items()
                                         if f"{d}/{n}" == "ios/SizeClasses.storyboardc/WCL-ab-view-WCL-vw.nib"},
                              "watch": watch(tree, lane)}
    return rec


def main(a):
    if not a or a[1:] not in ([], ["--check"]): sys.exit(__doc__)
    rec = make(a[0])
    for lane, r in rec["lanes"].items():
        print(f"Xcode {lane}: {len(r['documents'])} documents, {sum(map(len, r['documents'].values()))} files, {len(r['watch'])} WatchKit runs")
    data = json.dumps(rec, separators=(",", ":"), sort_keys=True).encode()
    if a[1:] == ["--check"]:
        with gzip.open(ic.RECORD, "rb") as fh: same = fh.read() == data
        print("the committed record is " + ("the same" if same else "DIFFERENT")); return 0 if same else 1
    with open(ic.RECORD, "wb") as fh, gzip.GzipFile("", "wb", 9, fh, 0) as z: z.write(data)
    print(ic.RECORD, os.path.getsize(ic.RECORD), "bytes")
    return 0


if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
