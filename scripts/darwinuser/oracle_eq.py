#!/usr/bin/env python3
"""4.INIX-596: compare what an Apple tool wrote under dxrun with the committed Mac oracle, byte for byte, allowing only what the oracle
itself does not fix.

  python3 -I scripts/darwinuser/oracle_eq.py ib OURS ORACLE     # ibtool output (a .nib or a .storyboardc); ibtool writes random UUIDs on
                                                               # every run, so ours are mapped onto the oracle's in order of first appearance.
                                                               # EQ-ORDER: not byte-equal, but the same object graph with the nib's
                                                               # connections in another order, which also varies between runs on the Mac
  python3 -I scripts/darwinuser/oracle_eq.py air OURS ORACLE    # a Metal .air; the oracle files have the source directory overwritten
                                                               # with x's of the same length, so ours gets the same treatment
  python3 -I scripts/darwinuser/oracle_eq.py car OURS ORACLE    # an Assets.car: names the BOM blocks that differ; EQ-IR when the only
                                                               # difference is CoreImage's "IR-120(sw)" (no Metal device) for "(hw)"
  python3 -I scripts/darwinuser/oracle_eq.py order NIB...      # each nib's NSIBObjectData connections in archive order, as source>destination
                                                               # class tags (4.INIX-642: the Mac does not repeat it; see
                                                               # docs/research/inix-596-darwin-userland.md, "Connection order")
Prints EQ, EQ-ORDER or EQ-IR (exit 0) or what differs (exit 1)."""
import hashlib, os, re, struct, sys
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "ib"))
import nibarchive

UUID = re.compile(rb"[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}")
RUNNER_ENV = os.environ.get("INIX_MAC_RUNNER_ROOT")
RUNNER_SRC_RE = re.compile(rb"/Users/[^/\s\x00]+/(?:[^/\s\x00]+/)*?iNIX/iNIX/examples/appletools-wide-fixtures/metal/")


def tree(p):
    if os.path.isfile(p): return {"": open(p, "rb").read()}
    out = {}
    for d, _, fs in os.walk(p):
        for f in fs: q = os.path.join(d, f); out[os.path.relpath(q, p)] = open(q, "rb").read()
    return out


def ib(a, b):
    a, b = tree(a), tree(b)
    if not a or not b: return "FILES missing"
    if sorted(a) != sorted(b): return "FILES " + " ".join(sorted(set(a) ^ set(b)))
    ua, ub = [], []
    for k in sorted(a):
        ua += [m for m in UUID.findall(a[k]) if m not in ua]
        ub += [m for m in UUID.findall(b[k]) if m not in ub]
    if len(ua) != len(ub): return "UUIDS %d %d" % (len(ua), len(ub))
    mp = dict(zip(ua, ub))
    bad = [k for k in sorted(a) if UUID.sub(lambda m: mp[m.group(0)], a[k]) != b[k]]
    if not bad: return "EQ"
    if all(same_graph(a[k], b[k]) for k in bad): return "EQ-ORDER"
    return "DIFF " + " ".join(bad)


def signatures(data, rounds=10):
    """One hash per object of a nib, from its class, its values and what it refers to, ten references deep. UUIDs are masked, and the
    order of NSIBObjectData's NSConnections and of the parallel object tables does not count. Each UUID also gets the hashes of the
    objects that hold it, so that a UUID shared by two objects on one side must be shared on the other."""
    objs = nibarchive.parse(data)["objects"]
    unordered = set()
    for o in objs:
        if o["class"] == "NSIBObjectData":
            unordered |= {v for k, t, v in o["values"] if t == "object" and k in ("NSConnections", "NSObjectsKeys", "NSObjectsValues", "NSOidsKeys", "NSOidsValues")}
    sha = lambda x: hashlib.sha256(repr(x).encode()).hexdigest()[:24]
    uuids = [UUID.findall(v) if t == "data" else [] for o in objs for k, t, v in o["values"]]
    plain = lambda t, v: UUID.sub(b"U", v).hex() if t == "data" else v
    h = [sha((o["class"], [(k, t, None if t == "object" else plain(t, v)) for k, t, v in o["values"]])) for o in objs]
    for _ in range(rounds):
        n = []
        for i, o in enumerate(objs):
            vals = [(k, t, h[v] if t == "object" else plain(t, v)) for k, t, v in o["values"]]
            if i in unordered: vals.sort(key=repr)
            n.append(sha((o["class"], vals)))
        h = n
    held = {}
    it = iter(uuids)
    for i, o in enumerate(objs):
        for _ in o["values"]:
            for u in next(it): held.setdefault(u, []).append(h[i])
    return Counter(h), Counter(tuple(sorted(v)) for v in held.values())


def same_graph(ra, rb):
    if ra[:10] != nibarchive.MAGIC or rb[:10] != nibarchive.MAGIC: return False
    return signatures(ra) == signatures(rb)


TAGS = {"NSClassSwapper": "VC", "NSWindowController": "WC", "NSWindowTemplate": "WIN", "NSCustomObject": "OWN", "NSNibExternalObjectPlaceholder": "SB"}


def order(path):
    """The connections of a nib's NSIBObjectData in archive order: one source>destination pair of class tags per connection."""
    objs = nibarchive.parse(open(path, "rb").read())["objects"]
    tag = lambda v: TAGS.get(objs[v[1]]["class"], objs[v[1]]["class"]) if v and v[0] == "object" else "-"
    out = []
    for o in objs:
        if o["class"] != "NSIBObjectData": continue
        conns = objs[{k: v for k, t, v in o["values"]}["NSConnections"]]
        for k, t, i in conns["values"]:
            if t == "object" and k == "UINibEncoderEmptyKey":
                cv = {k: (t, v) for k, t, v in objs[i]["values"]}
                out.append(tag(cv.get("NSSource")) + ">" + tag(cv.get("NSDestination")))
    return " ".join(out)


def air(a, b):
    a, b = open(a, "rb").read(), open(b, "rb").read()
    if RUNNER_ENV:
        runner_src = (RUNNER_ENV + "/examples/appletools-wide-fixtures/metal/").encode()
        a = a.replace(runner_src, b"/" + b"x" * (len(runner_src) - 1))
    else:
        a = RUNNER_SRC_RE.sub(lambda m: b"/" + b"x" * (len(m.group(0)) - 1), a)
    return "EQ" if a == b else "DIFF"


def bom(p):
    b = open(p, "rb").read(); assert b[:8] == b"BOMStore"
    _, _, io, _, vo, _ = struct.unpack_from(">IIIIII", b, 8)
    n = struct.unpack_from(">I", b, io)[0]; blocks = [struct.unpack_from(">II", b, io + 4 + 8 * i) for i in range(n)]
    nv = struct.unpack_from(">I", b, vo)[0]; o = vo + 4; names = {}
    for _ in range(nv):
        ix, ln = struct.unpack_from(">IB", b, o); names[ix] = b[o + 5:o + 5 + ln].decode(); o += 5 + ln
    return b, blocks, names


def car(a, b):
    ra, rb = open(a, "rb").read(), open(b, "rb").read()
    if ra == rb: return "EQ"
    if len(ra) == len(rb) and ra.replace(b"(sw)]", b"(hw)]") == rb: return "EQ-IR"
    try: (da, ba, na), (db, bb, _) = bom(a), bom(b)
    except (AssertionError, struct.error): return "BAD"  # not a whole BOM store (a run that stopped while writing it)
    if len(ba) != len(bb): return "BLOCKS %d %d" % (len(ba), len(bb))
    bad = [na.get(i, str(i)) for i, (x, y) in enumerate(zip(ba, bb)) if da[x[0]:x[0] + x[1]] != db[y[0]:y[0] + y[1]]]
    return "DIFF " + " ".join(bad) if bad else "EQ"


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "order":
        for p in sys.argv[2:]:
            for n in ([os.path.join(p, f) for f in sorted(os.listdir(p)) if f.endswith(".nib")] if os.path.isdir(p) else [p]):
                print(n, order(n))
        sys.exit(0)
    if len(sys.argv) != 4 or sys.argv[1] not in ("ib", "air", "car"): sys.exit(__doc__)
    r = {"ib": ib, "air": air, "car": car}[sys.argv[1]](sys.argv[2], sys.argv[3])
    print(r); sys.exit(0 if r.startswith("EQ") else 1)
