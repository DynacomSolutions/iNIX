#!/usr/bin/env python3
"""13.INIX-905: sysvol.py decodes each disk layer once for a batch of tree and get requests
(python3 -I selftest_sysvol905.py [SYSVOL.py]; offline, under 30 s, exits 1 on a failure).

It reuses the synthetic APFS builder of selftest_sysvol906.py. The metadata lives in layers 0 to 2. The file data of /big lies in layers 3 to 7, one
file after another round the five layers, so a walk in name order meets a new layer for every file. The fake disk keeps 2 layers, like LazyDisk with
a small SYSVOL_KEEP, and counts the loads of each layer.
  Test A  tree(): every data layer is decoded once (name order decodes one per file)
  Test B  batch() of two trees and two gets: every data layer is decoded once, and the files, sizes and modes are the expected ones
  Test C  files whose content is in the metadata (inline decmpfs) or in a resource fork stream come out right, and need their layer once
  Test D  a second run into the full root loads no data layer, and a run into a half empty root decodes each needed layer once
  Test E  a missing path: batch() reports it and the other items complete, tree() raises KeyError (closure() relies on it)
  Test F  many(): a get that writes into an earlier tree's folder ends the batch, so the get is the last writer; a tree after a get keeps the get's file
  Test G  many() and batch() give the files, links, modes and bytes that a line-at-a-time run gives, when lines overlap (a get and a tree, two trees, a
          trailing slash, a link in one tree and a file in the other) and for random line lists. A stand-in volume and a copy of the code before the
          change (ref_run) make the expected result. A KeyError while data is read stops that item (the files after it are not written).
The optional argument is another copy of sysvol.py (used to show that the tests fail on the code before the change)."""
import collections, contextlib, hashlib, importlib.util, io, os, random, shutil, struct, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("selftest_sysvol906", os.path.join(HERE, "selftest_sysvol906.py"))
T = importlib.util.module_from_spec(spec); spec.loader.exec_module(T)  # SRC of T is this script's optional argument too
P, BS, LB = struct.pack, T.BS, T.LB
DATA_LAYERS = (3, 4, 5, 6, 7)

def content(p): return ("data of %s\n" % p).encode() * 3

def files():
    """path -> bytes in the order that sets the data layer of each file (the j-th data stream goes to layer 3 + j % 5)."""
    f = {}
    for k in range(30): f["/big/a/f%02d" % k] = content("/big/a/f%02d" % k)
    for k in range(12): f["/big/b/g%02d" % k] = content("/big/b/g%02d" % k)
    f["/big/b/sub/deep"] = content("/big/b/sub/deep"); f["/big/b/skipme.skip"] = content("/big/b/skipme.skip")
    for k in range(3): f["/big/g/one%d" % k] = content("/big/g/one%d" % k)
    for k in range(4): f["/big/c/inl%d" % k] = b""; f["/big/c/rf%d" % k] = b""  # content is in the xattrs, set in build_image
    f["/big/c/empty"] = b""
    return f

def build_image():
    f = files(); xa, forks, want = {}, {}, dict(f)
    for k in range(4):
        d = content("/big/c/inl%d" % k); xa["/big/c/inl%d" % k] = [("com.apple.decmpfs", P("<4sIQ", b"fpmc", 1, len(d)) + d)]; want["/big/c/inl%d" % k] = d
        d = content("/big/c/rf%d" % k); xa["/big/c/rf%d" % k] = [("com.apple.decmpfs", P("<4sIQ", b"fpmc", 10, len(d)))]
        forks["/big/c/rf%d" % k] = P("<2I", 8, 8 + len(d)) + d; want["/big/c/rf%d" % k] = d
    meta = iter(range(3, 3 * LB)); n = [0]
    class Img(T.Img):
        def alloc(s): return next(meta)
    def alloc_data(img, key):
        j = n[0]; n[0] += 1; return (DATA_LAYERS[j % 5]) * LB + j // 5
    img = Img(); img.free = []
    out, ino, omap = T.build(f, img, alloc_data, xa, forks)
    return out, ino, want

class Disk(T.Disk):
    """T.Disk with the loads of each layer counted."""
    def reset(s): super().reset(); s.by = collections.Counter()
    def read(s, n):
        pos = s.pos; end = pos + n
        for i in range(pos // (LB * BS), (end - 1) // (LB * BS) + 1):
            if i not in s.cache: s.by[i] += 1
        return super().read(n)

def quiet(f, *a):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf): r = f(*a)
    return r, buf.getvalue()

def manifest(root):
    """path -> (size, mode, sha256) of every file below root, and the .part files."""
    m, part = {}, []
    for a, _, fs in os.walk(root):
        for x in fs:
            q = os.path.join(a, x); st = os.stat(q)
            if x.endswith(".part"): part.append(q)
            m[os.path.relpath(q, root)] = (st.st_size, st.st_mode & 0o777, hashlib.sha256(open(q, "rb").read()).hexdigest())
    return m, part

def tm(want, prefix, rel="", skip=()):
    """the manifest of the tree at prefix when it is copied to the folder rel (relative to the root of the test)"""
    return {(rel + "/" if rel else "") + p[len(prefix) + 1:]: (len(d), 0o644, hashlib.sha256(d).hexdigest())
            for p, d in want.items() if p.startswith(prefix + "/") and not any(p.endswith(x) for x in skip)}

def data_loads(d): return {l: d.by[l] for l in DATA_LAYERS}

def check_loads(d, what, bad):
    if any(n != 1 for n in data_loads(d).values()): bad.append("%s: data layer loads %s, each layer should load once" % (what, data_loads(d)))

def fresh(m, img):
    d = Disk(img); v = m.Vol(d, "Data"); d.reset(); return d, v

def same(a, b, what, bad):
    if a != b: bad.append("%s: %d wrong or missing files: %s" % (what, len(set(a.items()) ^ set(b.items())), sorted(set(a) ^ set(b))[:4] or "other bytes or modes"))

def test_a(m, img, want, tmp):
    bad = []; root = tempfile.mkdtemp(dir=tmp, prefix="a-"); d, v = fresh(m, img); n, _ = quiet(m.tree, v, "/big/a", root + "/a")
    got, part = manifest(root + "/a"); same(got, tm(want, "/big/a"), "tree /big/a", bad)
    if n != 30 or part: bad.append("tree returned %r with %d .part files" % (n, len(part)))
    check_loads(d, "tree /big/a", bad); return bad

def test_b(m, img, want, tmp):
    bad = []; root = tempfile.mkdtemp(dir=tmp, prefix="b-"); d, v = fresh(m, img)
    items = [("tree", "/big/a", root + "/a", ()), ("get", "/big/g/one1", root + "/out/one1"), ("tree", "/big/b", root + "/b", (".skip",)), ("get", "/big/g/one0", root + "/out/one0")]
    calls = collections.Counter(); ext0 = v.extents
    def spy(sid): calls[sid] += 1; return ext0(sid)
    v.extents = spy  # the extent list of a queued file travels in its queue entry: the read phase does not ask the extent memo again
    ns, out = quiet(m.batch, v, items); v.extents = ext0
    if calls and max(calls.values()) > 1: bad.append("batch asked for the extents of a stream %d times, not once" % max(calls.values()))
    if ns != [30, 1, 13, 1]: bad.append("batch returned %r, not [30, 1, 13, 1]" % (ns,))
    got, part = manifest(root); exp = {**tm(want, "/big/a", "a"), **tm(want, "/big/b", "b", (".skip",))}
    for k in ("one0", "one1"):
        dd = want["/big/g/" + k]; exp["out/" + k] = (len(dd), 0o644, hashlib.sha256(dd).hexdigest())
    same(got, exp, "batch", bad)
    if part: bad.append(".part files left: %r" % part)
    check_loads(d, "batch", bad)
    for line in ("tree /big/a 30 files", "tree /big/b 13 files"):
        if line not in out: bad.append("output line %r is missing" % line)
    return bad

def test_c(m, img, want, tmp):
    bad = []; root = tempfile.mkdtemp(dir=tmp, prefix="c-"); d, v = fresh(m, img); n, _ = quiet(m.tree, v, "/big/c", root)
    got, part = manifest(root); same(got, tm(want, "/big/c"), "tree /big/c", bad)
    if part: bad.append(".part files left")
    if n != 9: bad.append("tree /big/c returned %r, not 9" % n)
    if any(x > 1 for x in data_loads(d).values()): bad.append("tree /big/c: data layer loads %s" % data_loads(d))
    return bad

def test_d(m, img, want, tmp):
    bad = []; root = tempfile.mkdtemp(dir=tmp, prefix="d-"); d, v = fresh(m, img); quiet(m.tree, v, "/big/a", root)
    d, v = fresh(m, img); n, _ = quiet(m.tree, v, "/big/a", root)
    if n or sum(data_loads(d).values()): bad.append("the second run wrote %r files and loaded data layers %s" % (n, data_loads(d)))
    for k in range(0, 30, 2): os.remove(root + "/f%02d" % k)
    d, v = fresh(m, img); n, _ = quiet(m.tree, v, "/big/a", root)
    if n != 15: bad.append("the resume wrote %r files, not 15" % n)
    if any(x > 1 for x in data_loads(d).values()): bad.append("the resume loaded data layers %s" % data_loads(d))
    got, part = manifest(root); same(got, tm(want, "/big/a"), "resume", bad); return bad

def test_e(m, img, want, tmp):
    bad = []; root = tempfile.mkdtemp(dir=tmp, prefix="e-"); d, v = fresh(m, img)
    ns, out = quiet(m.batch, v, [("tree", "/big/nothing", root + "/x", ()), ("tree", "/big/g", root + "/g", ())])
    if ns != [0, 3] or "not found" not in out: bad.append("batch with a missing tree: %r, %r" % (ns, out[-80:]))
    try: m.tree(v, "/big/nothing", root + "/y"); bad.append("tree of a missing path did not raise KeyError")
    except KeyError: pass
    return bad

def test_f(m, img, want, tmp):
    bad = []; root = tempfile.mkdtemp(dir=tmp, prefix="f-"); d, v = fresh(m, img)
    lines = ["tree\t/big/b\t%s/t1\t.skip\n" % root, "get\t/big/g/one2\t%s/t1/g00\n" % root, "tree\t/big/a\t%s/t2\n" % root, "get\t/big/g/one0\t%s/o\n" % root, "tree\t/big/g\t%s/t3\n" % root,
             "get\t/big/g/one1\t%s/t3/one0\n" % root, "get\t/big/g/one1\t%s/o\n" % root]
    quiet(m.many, v, lines)
    for rel, src in (("t1/g00", "/big/g/one2"), ("t2/f00", "/big/a/f00"), ("t3/one0", "/big/g/one1"), ("o", "/big/g/one1")):
        if not os.path.isfile(root + "/" + rel) or open(root + "/" + rel, "rb").read() != want[src]: bad.append("%s should hold %s" % (rel, src))
    return bad

# ---- Test G: output identity with a line at a time, on a stand-in volume (links, hard links and failures need no APFS image)

class FakeVol:
    """The parts of Vol that batch() and many() use. Directories, files (a mode, bytes, a data key) and links are made with d, f and l. Random volumes use the
    generator of the review tool of PR 1026, so that its seeds give the same cases."""
    def __init__(s):
        s.kids = {2: {}}; s.typ = {2: 4}; s.data = {}; s.mode = {2: 0o40755}; s.link = {}; s.nxt = 16; s.bad = set(); s.key = {}; s.baddir = set()
    def new(s, t): i = s.nxt; s.nxt += 1; s.typ[i] = t; return i
    def d(s, par, name): i = s.new(4); s.kids[i] = {}; s.mode[i] = 0o40755; s.kids[par][name] = i; return i
    def f(s, par, name, data, key, mode=0o100644): i = s.new(8); s.mode[i] = mode; s.data[i] = data; s.key[i] = key; s.kids[par][name] = i; return i
    def l(s, par, name, tgt): i = s.new(10); s.mode[i] = 0o120755; s.link[i] = tgt; s.kids[par][name] = i; return i
    @classmethod
    def random(cls, seed):
        v = cls(); r = random.Random(seed); v.rng = r; v.fill(2, 0)
        return v
    def fill(s, d, depth):
        r = s.rng
        for k in range(r.randint(1, 5 if depth < 3 else 3)):
            name = r.choice("abcdefgh") + str(r.randint(0, 3))
            if name in s.kids[d]: continue
            x = r.random()
            if x < 0.3 and depth < 4: i = s.d(d, name); s.fill(i, depth + 1)
            elif x < 0.42: s.l(d, name, r.choice(["a0", "../a0", "b1/c2", "nowhere", "/abs/path", "."]))
            elif x < 0.47 and any(t == 8 for t in s.typ.values()): s.kids[d][name] = r.choice([j for j, t in s.typ.items() if t == 8])  # a hard link
            else:
                n = r.choice([0, 0, 1, 5, 100, 5000]); i = s.f(d, name, bytes(r.getrandbits(8) for _ in range(n)), None, r.choice([0o100644, 0o100755, 0o100600, 0o100711]))
                s.key[i] = None if (not n or r.random() < 0.2) else r.randint(0, 50)
    def lookup(s, path):
        i = 2
        for p in path.strip("/").split("/"):
            if p:
                if s.typ.get(i) != 4: raise KeyError(p)
                i = s.kids[i][p]
        return i
    def children(s, i): return dict(s.kids[i])
    def entries(s, i):
        if s.typ.get(i) != 4 or i in s.baddir: raise KeyError(i)
        return {n: (c, s.typ[c]) for n, c in s.kids[i].items()}
    def ino(s, i): return bytes(8) + struct.pack("<Q", i) + bytes(64) + struct.pack("<H", s.mode[i]) + bytes(30)
    def fs(s, i, t): assert t == 3; return [(b"k", s.ino(i))]
    def xattrs(s, i): return {"com.apple.fs.symlink": b"\0" * 4 + s.link[i].encode() + b"\0"} if i in s.link else {}
    def get(s, path, i=None, meta=None, ext=None):
        i = i or s.lookup(path)
        if i in s.bad: raise KeyError("bad%d" % i)
        return s.data.get(i, b"")
    def meta(s, i): return s.ino(i), {}
    def data_key(s, ino, xa, ext=None): return s.key.get(struct.unpack_from("<Q", ino, 8)[0])

def random_lines(v, seed):
    """a random list of tree, get and ls lines on random_volume(seed) (the generator of the review tool, continued after the volume)"""
    r = v.rng; ps = []
    def walk(i, p):
        for n, c in v.kids[i].items():
            ps.append((p + "/" + n, v.typ[c]))
            if v.typ[c] == 4: walk(c, p + "/" + n)
    walk(2, ""); dirs = ["/"] + [p for p, t in ps if t == 4]; fl = [p for p, t in ps if t != 4]; outs = ["t1", "t2", "t1/" + r.choice("abcdefgh") + "0", "t3"]; L = []
    for _ in range(r.randint(2, 9)):
        x = r.random(); dst = "R/" + r.choice(outs)
        if x < 0.45: L.append("\t".join(["tree", r.choice(dirs + ["/missing"]), dst] + r.choice([[], [], ["0"]])) + "\n")
        elif x < 0.92:
            src = r.choice(fl + ["/missing/x"]) if fl else "/missing/x"; tgt = dst + "/" + (src.strip("/") if r.random() < 0.6 else os.path.basename(src))
            if r.random() < 0.3: tgt = "R/o" + str(r.randint(0, 2))
            L.append("get\t%s\t%s\n" % (src, tgt))
        else: L.append("ls\t/\n")
    return L

def ref_run(v, w):
    """the tree and get lines of the code before 13.INIX-905: one line at a time, each file written as soon as it is read"""
    try:
        if w[0] == "tree":
            stack = [(v.lookup(w[1]), w[1], w[2])]
            while stack:
                i, sp, dp = stack.pop(); os.makedirs(dp, exist_ok=True)
                for name, (c, t) in sorted(v.entries(i).items()):
                    s2, d2 = sp + "/" + name, dp + "/" + name
                    if any(name.endswith(x) for x in w[3:]): continue
                    if t == 4: stack.append((c, s2, d2)); continue
                    if t == 10:
                        if not os.path.lexists(d2): os.symlink(v.xattrs(c)["com.apple.fs.symlink"][4:].split(b"\0")[0].decode(), d2)
                        continue
                    if t != 8 or os.path.exists(d2): continue
                    mode = struct.unpack_from("<H", v.fs(c, 3)[0][1], 80)[0]; d = v.get(s2, c)
                    with open(d2 + ".part", "wb") as f: f.write(d)
                    os.rename(d2 + ".part", d2); os.chmod(d2, 0o755 if mode & 0o111 else 0o644)
        elif w[0] == "get":
            d = v.get(w[1]); os.makedirs(os.path.dirname(os.path.abspath(w[2])), exist_ok=True); open(w[2], "wb").write(d)
            os.chmod(w[2], 0o755 if struct.unpack_from("<H", v.fs(v.lookup(w[1]), 3)[0][1], 80)[0] & 0o111 else 0o644)
    except KeyError: pass

def manifest2(root):
    """path -> (type, link target, or size, mode and sha256) of everything below root, links not followed"""
    out = {}
    for a, ds, fs in os.walk(root):
        for x in ds + fs:
            q = os.path.join(a, x); r = os.path.relpath(q, root)
            if os.path.islink(q): out[r] = ("link", os.readlink(q))
            elif os.path.isdir(q): out[r] = ("dir",)
            else: out[r] = ("file", os.stat(q).st_size, os.stat(q).st_mode & 0o777, hashlib.sha256(open(q, "rb").read()).hexdigest())
    return out

def in_dir(d, f, *a):
    here = os.getcwd(); shutil.rmtree(d, ignore_errors=True); os.makedirs(d); os.chdir(d)
    try:
        try: quiet(f, *a); r = None
        except Exception as e: r = type(e).__name__
        return r, "", manifest2(d)
    finally: os.chdir(here)

def one_at_a_time(v, lines):
    for ln in lines:
        w = ln.rstrip("\n").split("\t")
        if len(w) >= 2: ref_run(v, w)

def compare(what, v, lines, tmp, run=None):
    """run (default m.many) on all the lines at once against ref_run on one line at a time: the same error, files, links, modes and bytes"""
    run = run or (lambda: M.many(v, lines)); n = os.path.join(tmp, "g")
    e1, _, m1 = in_dir(n + "-ref", one_at_a_time, v, lines); e2, _, m2 = in_dir(n + "-new", run)
    if e1 != e2: return ["%s: error %r (ref %r)" % (what, e2, e1)]
    if m1 != m2: return ["%s: %d paths differ, for example %s" % (what, len([k for k in set(m1) | set(m2) if m1.get(k) != m2.get(k)]), sorted(k for k in set(m1) | set(m2) if m1.get(k) != m2.get(k))[:3])]
    return []

def test_g(m, img, want, tmp):
    global M
    M = m; bad = []; c = lambda *a, **k: bad.extend(compare(*a, tmp=tmp, **k))
    v = FakeVol(); a = v.d(2, "A"); v.f(a, "x", b"from-tree", 5); g = v.d(2, "G"); v.f(g, "y", b"get-y", 1)
    c("S1 get of a missing path, then a tree that holds it", v, ["get\t/nope\tR/A/x\n", "tree\t/A\tR/A\n"])
    c("S3 trailing slash: tree, then a get into it", v, ["tree\t/A\tR/t/\n", "get\t/G/y\tR/t/x\n"])
    c("S3b double slash: tree, then a get into it", v, ["tree\t/A\tR//t\n", "get\t/G/y\tR/t/x\n"])
    c("S3c trailing slash: get, then a tree", v, ["get\t/G/y\tR/t/x\n", "tree\t/A\tR/t/\n"])
    c("S3d two trees on one folder, one with a slash", v, ["tree\t/A\tR/t/\n", "tree\t/G\tR/t\n"])
    c("S3e a get above a tree folder", v, ["tree\t/A\tR/t/sub\n", "get\t/G/y\tR/t\n"])
    v = FakeVol(); fw = v.d(2, "F"); ver = v.d(fw, "Versions"); va = v.d(ver, "A"); v.f(va, "Foo", b"FOOBIN", 9); v.l(ver, "Current", "A"); v.l(fw, "Foo", "Versions/Current/Foo")
    c("S2 get, then a tree that makes the path a link", v, ["get\t/F/Versions/A/Foo\tR/F/Foo\n", "tree\t/F\tR/F\n"])
    c("S2b get inside a folder, then a tree whose link is above it", v, ["get\t/F/Versions/A/Foo\tR/F/Versions/Current/Foo\n", "tree\t/F\tR/F\n"])
    v = FakeVol(); a = v.d(2, "A"); v.f(a, "real", b"REAL", 40); v.l(a, "L", "real"); b = v.d(2, "B"); v.f(b, "L", b"OTHER", 1)
    c("S6 a tree with a link, then a tree with a file", v, ["tree\t/A\tR/t\n", "tree\t/B\tR/t\n"])
    c("S6b a tree with a file, then a tree with a link", v, ["tree\t/B\tR/t\n", "tree\t/A\tR/t\n"])
    v = FakeVol(); a = v.d(2, "A"); v.f(a, "x", b"first", 1); b = v.d(2, "B"); v.f(b, "x", b"second", 9)
    c("Y1 batch(): two trees on one folder, the first wins", v, ["tree\t/A\tR/t\n", "tree\t/B\tR/t\n"], run=lambda: M.batch(v, [("tree", "/A", "R/t", ()), ("tree", "/B", "R/t", ())]))
    c("Y2 batch(): the same, written with a slash and a double slash", v, ["tree\t/A\tR/t/\n", "tree\t/B\tR//t\n"], run=lambda: M.batch(v, [("tree", "/A", "R/t/", ()), ("tree", "/B", "R//t", ())]))
    c("Y3 batch(): a get first, then a tree on its folder", v, ["get\t/A/x\tR/t/x\n", "tree\t/B\tR/t/\n"], run=lambda: M.batch(v, [("get", "/A/x", "R/t/x"), ("tree", "/B", "R/t/", ())]))
    c("Y4 batch(): a get of a missing path, then a tree that holds it", v, ["get\t/nope\tR/t/x\n", "tree\t/A\tR/t\n"], run=lambda: M.batch(v, [("get", "/nope", "R/t/x"), ("tree", "/A", "R/t", ())]))
    # a KeyError while the directories are walked keeps the files before it, as one line at a time does
    v = FakeVol(); a = v.d(2, "P"); [v.f(a, "f%d" % k, b"d%d" % k, 10 - k) for k in range(4)]; z = v.d(a, "z"); v.baddir.add(z)
    c("P1 a directory that raises KeyError during the walk", v, ["tree\t/P\tR/p\n"])
    # a KeyError while data is read stops that item, and the other items complete
    v = FakeVol(); e = v.d(2, "E"); [v.f(e, "f%d" % k, b"d%d" % k, 10 + k) for k in range(6)]; v.bad.add(v.kids[e]["f3"]); v.key[v.kids[e]["f3"]] = 1; v.f(v.d(2, "G"), "ok", b"fine", 50)
    root = os.path.join(tmp, "g-dead"); shutil.rmtree(root, ignore_errors=True); os.makedirs(root); here = os.getcwd(); os.chdir(root)
    try: ns, out = quiet(m.batch, v, [("tree", "/E", "E", ()), ("get", "/G/ok", "ok")])
    finally: os.chdir(here)
    left = sorted(os.listdir(root + "/E")) if os.path.isdir(root + "/E") else None
    if ns != [0, 1] or left != [] or "not found" not in out or any(x.startswith("tree /E") for x in out.split("\n")) or not os.path.isfile(root + "/ok"): bad.append("D1 a failed read: returned %r, files left %r, output %r" % (ns, left, out[-60:]))
    # the two failing seeds of the review (a get into a folder that a later tree makes a link, and a get above a later tree), then random lists
    for seed in (1512, 2060) + tuple(range(150)):
        v = FakeVol.random(seed); c("random seed %d" % seed, v, random_lines(v, seed))
    return bad

def main():
    img, ino, want = build_image(); m = T.load(); base = os.environ.get("TMPDIR") or tempfile.gettempdir(); os.makedirs(base, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="selftest-sysvol905-", dir=base); fails = []
    try:
        for name, f in (("A", test_a), ("B", test_b), ("C", test_c), ("D", test_d), ("E", test_e), ("F", test_f), ("G", test_g)):
            try: bad = f(m, img, want, tmp)
            except Exception as e: bad = ["raised %r" % (e,)]
            print("Test %s: %s" % (name, "FAIL: " + "; ".join(bad) if bad else "PASS")); fails += bad and [name]
    finally: shutil.rmtree(tmp)
    print("selftest_sysvol905: " + ("FAIL (%s)" % " ".join(fails) if fails else "PASS")); sys.exit(1 if fails else 0)
if __name__ == "__main__": main()
