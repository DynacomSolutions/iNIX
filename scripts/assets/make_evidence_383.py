#!/usr/bin/env python3
"""Evidence for 4.INIX-383: how actool cuts the members of one atlas class into sheets (docs/research/artifacts/inix-383-atlas-cut.json, docs/research/inix-383-atlas-cut.md).
  python3 -I scripts/assets/make_evidence_383.py OUT.json [--cars GROUP=DIR]... [--log RUN_ID=FILE]...
--cars GROUP=DIR  actool cars of the probe group GROUP (scripts/assets/atlas_probe.py), one DIR/<group>-<probe>.car each (the 4.INIX-233 runs)
--log RUN_ID=FILE the log of a workflow run (scope atlas383), whose summary.json blocks carry the sheets of every probe
Per probe: the members sorted as the packer sorts them (largest area first, equal areas by the CoreUI name hash of the imageset, as in the rendition key) as [w, h, count] runs, the scale, and the members per sheet in actool's
dimension1 order. Probes with a bitmap over the area limit, or with more than one opacity class, are left out; the over and over2 groups go to "oversize" as the members and the sheets per class (4.INIX-405).
Single bitmap area probes (amax, amax2, amax3) go to "area": whether a lone bitmap beside a 20x20 mate was packed."""
import glob, json, os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import atlas_probe, car, watchcar

def members(group, name):
    for n, ms, *_ in atlas_probe.probes(group):
        if n == name: return ms
    raise KeyError((group, name))

def runs(sizes):
    out = []
    for w, h in sizes:
        if out and out[-1][:2] == [w, h]: out[-1][2] += 1
        else: out.append([w, h, 1])
    return out

def record(group, name, atl, probes, area, over):
    ms = members(group, name); scale = ms[0][3] if len(ms[0]) > 3 else 2
    if group in ("over", "over2"):  # 4.INIX-405: bitmaps over the area limit; per sheet its class (opaque.gray) and member count, in class order
        over.append({"probe": f"{group}-{name}", "scale": scale, "members": [list(m[:3]) for m in ms], "sheets": sorted([nm.split("-")[1][2:], len(rects)] for (W, H, nm), rects in atl.values())}); return
    if group.startswith("amax"):
        a = ms[0][0] * ms[0][1]; area.append({"scale": scale, "area": a, "packed": any(len(v[1]) == 2 for v in atl.values())}); return
    groups = {}
    for k, ((W, H, nm), rects) in atl.items(): groups.setdefault((k[:4], nm.split("-")[1][2:]), []).append((k[4], len(rects)))
    if len(groups) != 1 or any(len(m) > 3 and m[2] != "rgb" for m in ms) or any(m[0] * m[1] >= watchcar.ATLAS_AREA * scale for m in ms): return
    order = sorted(range(len(ms)), key=lambda i: (-ms[i][0] * ms[i][1], watchcar.name_hash(f"p{i + 1:03d}")))
    probes.append({"probe": f"{group}-{name}", "scale": scale, "members": runs([(ms[i][0], ms[i][1]) for i in order]), "sheets": [c for _, c in sorted(next(iter(groups.values())))]})

def main(argv):
    out, probes, area, over, srcs = argv[0], [], [], [], []
    for a in argv[1:]:
        if a.startswith("--"): kind = a; continue
        key, val = a.split("=", 1)
        if kind == "--cars":
            for f in sorted(glob.glob(os.path.join(val, key + "-*.car"))):
                name = os.path.basename(f)[len(key) + 1:-4]
                try: record(key, name, car.atlases(open(f, "rb").read()), probes, area, over)
                except KeyError: pass
            srcs.append(f"cars {key}")
        else:
            cur, buf = None, []
            for l in open(val, errors="replace"):
                l = l.rstrip("\n"); i = l.find("Z "); t = l[i + 2:] if i >= 0 else l
                m = re.match(r"=====BEGIN (\S+?)/summary\.json=====", t)
                if m: cur, buf = m.group(1), []; continue
                if t.startswith("=====END") and cur:
                    group, name = cur.split("-", 1); atl = {tuple(k): ((sz[0], sz[1], sz[2]), [tuple(r) for r in rs]) for k, sz, rs in json.loads("".join(buf))}
                    try: record(group, name, atl, probes, area, over)
                    except KeyError: pass
                    cur = None; continue
                if cur: buf.append(t.strip())
            srcs.append(f"run {key}")
    json.dump({"about": "4.INIX-383 actool atlas cut probes; see docs/research/inix-383-atlas-cut.md", "area_per_scale": watchcar.ATLAS_AREA, "sources": srcs, "probes": probes, "area": area, "oversize": over}, open(out, "w"), separators=(",", ":"))
    print(len(probes), "probes,", len(area), "area probes,", len(over), "oversize probes")

if __name__ == "__main__": main(sys.argv[1:])
