#!/usr/bin/env python3
"""4.INIX-611 gate: compare a Linux run of metalcorpus611 with the Mac capture (scripts/metal-linux/capture611.sh), output by output.

  python3 -I scripts/metal-linux/gate611.py MAC.log LINUX.log [--plan PLAN] [--json OUT]

Each planned case ends in one of:
  same        every output byte-equal
  near        render targets and textures (RGBA8) within 1 in every channel, buffers within 1 ULP in every 32-bit float word; listed, never hidden
  different   anything else, with the first difference
  linux-error the Mac produced outputs and Linux did not (a refusal or a runtime error; the reason is printed)
  mac-error   the Mac failed the case (GPU fault, time limit); not a Linux result either way
  no-output   both sides ran the case and it writes nothing the harness can see (an empty kernel)
  missing     a side has no record of the case (a chunk that died)
Prints one line per case, counts per project and a summary. Exits 0 always: the gate's purpose here is the count.
"""
import collections, gzip, json, re, struct, sys


def read(path):
    """The logs carry a case id with its spaces; the plan writes them as %20. Ids are taken back to the plan's spelling here, up to the `@macosx:function` that ends the path."""
    out, err, skip = collections.defaultdict(dict), {}, {}
    for line in (gzip.open if path.endswith(".gz") else open)(path, "rt", errors="replace"):     # 4.INIX-648 commits its 11 MB Mac log gzipped
        line = line.rstrip("\n")
        m = re.search(r"(HEX|ERROR|SKIP) (.+?@[a-z]+:\S+)(?: (.*))?$", line)
        if not m: continue
        kind, name, rest = m.groups()
        name, rest = name.replace(" ", "%20"), rest or ""
        if kind == "HEX":
            cid, _, outname = name.rpartition(".")
            try: out[cid][outname] = bytes.fromhex(rest.strip())
            except ValueError: pass
        elif kind == "ERROR": err[name] = rest
        else: skip[name] = rest
    return out, err, skip


def done(path):
    """Whether a run finished: the per-chunk SUMMARY lines count every case they were given, so a case with no output still shows as run when no chunk died."""
    t = open(path, errors="replace").read()
    return "SUMMARY" in t and not re.search(r"chunk \d+ exit [1-9]", t)


def near(a, b, outname, half=False):
    if len(a) != len(b): return False
    if half:     # an rgba16Float texture: 1 ULP per half
        for (x,), (y,) in zip(struct.iter_unpack("<h", a), struct.iter_unpack("<h", b)):
            if (x & 0x7FFF) > 0x7C00 and (y & 0x7FFF) > 0x7C00: continue     # both NaN
            if x != y and ((x < 0) != (y < 0) or abs(x - y) > 1): return False
        return True
    if outname.startswith(("target", "tex")): return all(abs(x - y) <= 1 for x, y in zip(a, b))
    if len(a) % 4: return False
    for (x,), (y,) in zip(struct.iter_unpack("<i", a), struct.iter_unpack("<i", b)):
        if x != y and ((x < 0) != (y < 0) or abs(x - y) > 1): return False
    return True


def first_diff(a, b):
    if len(a) != len(b): return f"size {len(a)} != {len(b)}"
    bad = [i for i in range(len(a)) if a[i] != b[i]]
    i = bad[0]
    return f"{len(bad)} bytes differ, first at {i}: {a[i:i + 4].hex()} (Mac) vs {b[i:i + 4].hex()} (Linux)"


def main(argv):
    mac_out, mac_err, _ = read(argv[1]); lin_out, lin_err, _ = read(argv[2])
    mac_ok, lin_ok = done(argv[1]), done(argv[2])
    plan = argv[argv.index("--plan") + 1] if "--plan" in argv else None
    ids, halves = [], set()
    if plan:
        for line in open(plan):
            w = line.split()
            if w and w[0] == "case": ids.append(w[1])
            if len(w) >= 6 and w[0] == "tex" and w[1] == "k" and w[5] == "115": halves.add((ids[-1], f"tex{w[2]}"))
    else: ids = sorted(set(mac_out) | set(mac_err) | set(lin_out) | set(lin_err))
    res = {}
    for cid in ids:
        m, l = mac_out.get(cid), lin_out.get(cid)
        if cid in mac_err or (m is None and l is not None): res[cid] = ("mac-error", mac_err.get(cid, "no Mac output"))
        elif m is None and cid in lin_err: res[cid] = ("missing", lin_err[cid])
        elif m is None: res[cid] = ("no-output" if mac_ok and lin_ok else "missing", "")
        elif l is None or cid in lin_err: res[cid] = ("linux-error", lin_err.get(cid, "no Linux output"))
        elif set(m) != set(l): res[cid] = ("different", f"outputs {sorted(m)} vs {sorted(l)}")
        elif all(m[k] == l[k] for k in m): res[cid] = ("same", "")
        elif all(m[k] == l[k] or near(m[k], l[k], k, (cid, k) in halves) for k in m): res[cid] = ("near", "; ".join(f"{k}: {first_diff(m[k], l[k])}" for k in sorted(m) if m[k] != l[k]))
        else: res[cid] = ("different", "; ".join(f"{k}: {first_diff(m[k], l[k])}" for k in sorted(m) if m[k] != l[k] and not near(m[k], l[k], k, (cid, k) in halves)))
    per = collections.defaultdict(collections.Counter)
    for cid, (st, why) in res.items():
        per[cid.split("__")[0].split("@")[0]][st] += 1
        print(f"{st.upper():12s} {cid} {why[:300]}")
    order = ("same", "near", "different", "linux-error", "mac-error", "no-output", "missing")
    tot = collections.Counter()
    for p in sorted(per):
        tot.update(per[p]); print(f"project {p}: " + ", ".join(f"{k} {per[p][k]}" for k in order))
    print(f"gate611: {len(res)} cases: " + ", ".join(f"{k} {tot[k]}" for k in order))
    if "--json" in argv:
        with open(argv[argv.index("--json") + 1], "w") as fh: json.dump({k: list(v) for k, v in res.items()}, fh, indent=0, sort_keys=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
