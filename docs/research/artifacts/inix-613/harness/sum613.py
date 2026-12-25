"""sum613.py STAGES.json RESDIR OUT.tsv: the INIX-612 summary (sum540.py) for iNIX alone, plus run=watchdog, denied and hung. Per side, per project and stage (from the MTLB function type), functions compiled and run; vertex functions count as run when a fragment ran with them."""
import json, os, re, sys, collections
stages = json.load(open(sys.argv[1])); res = sys.argv[2]
TYPE = {0: "vertex", 1: "fragment", 2: "kernel", 4: "visible"}
proj = lambda k: k.split("__")[0]
rows, reasons = {}, {"inix": collections.Counter()}
status = {}
for side in ("inix",):
    for k, fs in stages.items():
        p = os.path.join(res, side, k + ".txt")
        got, ran_v = {}, set()
        txt = open(p, errors="replace").read() if os.path.exists(p) else ""
        for line in txt.splitlines():
            m = re.match(r"FN (.+?) (\S+) (\S+) compile=(\S+) run=(\S+) \| (.*?) \| (.*)$", line)
            if not m: continue
            got[m.group(2)] = (m.group(4), m.group(5), m.group(6), m.group(7))
        lost = False
        for name in list(got):
            c, r, why, det = got[name]
            if r == "fail" and ("DeviceLost" in det or "queue submit or wait failed" in det):
                got[name] = (c, "lost" if ("status Error" in det if side == "m2v" else not lost) else "after-loss", why, det); lost = True
        status[(side, k)] = "ok" if got or "LIB " in txt else ("missing" if not txt else "no FN lines")
        for line in txt.splitlines():
            if line.startswith("LIB "): got["__lib__"] = ("refused", "fail", line, "")
        for name, t in fs:
            c, r, why, det = got.get(name, got.get("__lib__", ("missing", "missing", "no result (timeout or crash)", "")))
            rows[(side, k, name)] = [TYPE.get(t, str(t)), c, r, why, det]
            if c != "ok": reasons[side][re.sub(r"[0-9]+", "N", (why or "?").split(" | ")[0])[:90]] += 1
# vertex functions: run when some fragment line names them ("with <lib>:<name>")
for side in ("inix",):
    used = set()
    for (s, k, n), v in rows.items():
        if s == side and v[0] == "fragment" and v[2] == "ok":
            m = re.search(r"with (.+\.metallib):(\S+?)(?: contained)?$", v[4]);
            if m: used.add((m.group(1), m.group(2)))
    for (s, k, n), v in rows.items():
        if s == side and v[0] == "vertex": v[2] = "ok" if (k, n) in used else "fail"
runs = collections.Counter((s, v[0], v[2]) for (s, k, n), v in rows.items())
tab = collections.defaultdict(lambda: [0, 0, 0])
for (s, k, n), v in rows.items():
    for key in ((s, proj(k), v[0]), (s, "ALL", v[0]), (s, "ALL", "all")):
        tab[key][0] += 1; tab[key][1] += v[1] == "ok" or v[2] == "ok"; tab[key][2] += v[2] == "ok"
with open(sys.argv[3], "w") as fh:
    fh.write("side\tproject\tstage\tfunctions\tcompiled\tran\n")
    for key in sorted(tab): fh.write("\t".join(map(str, key + tuple(tab[key]))) + "\n")
for key in sorted(tab): print(*key, *tab[key], sep="\t")
for key in sorted(runs): print("run", *key, runs[key], sep="\t")
for side in reasons:
    print(f"top refusals {side}:"); [print(f"  {n}\t{r}") for r, n in reasons[side].most_common(15)]
print("libraries without results:", {s: [k for (sd, k), st in status.items() if sd == s and st != "ok"] for s in ("inix",)})
# per-function detail
with open(sys.argv[3].replace(".tsv", "-functions.tsv"), "w") as fh:
    fh.write("side\tlibrary\tfunction\tstage\tcompile\trun\treason\trun_detail\n")
    for (s, k, n), v in sorted(rows.items()): fh.write("\t".join([s, k, n] + [x.replace("\t", " ")[:300] for x in v]) + "\n")
