#!/usr/bin/env python3
"""10.INIX-712: find and fix the decmpfs type-9 files that sysvol.py read wrongly before 10.INIX-711.

Before 711, sysvol.py decoded an inline type-9 file as `d[:size]`: it kept the marker byte the xattr holds before the raw bytes and cut the
last byte. A root fetched before the fix holds those files in that form. This looks up every regular file of each ROOT on the image the
roots come from (the system volume, then the Data volume, at the same path), lists the files the image stores as type 9, and compares the
bytes on disk with what the fixed reader gives and with what the old reader gave.

  python3 -I scripts/darwinuser/type9check.py scan CACHE.json ROOT...      # read the image (INIX_PYDEPS, INIX_LAYER_CACHE, DXROOT_PIN as for
                                                                           # sysvol.py); CACHE.json keeps, per path, the type-9 bytes the fixed
                                                                           # reader gives (or none), so a second scan reads only new paths
  python3 -I scripts/darwinuser/type9check.py scan CACHE.json ROOT... --under /Applications/Xcode_26.app   # only paths below PREFIX (DXROOT_PIN=
                                                                           # xcode-26-cirrus for a root's Xcode 26 tree)
  python3 -I scripts/darwinuser/type9check.py check CACHE.json ROOT...     # no image: one line per type-9 file and a count per root
  python3 -I scripts/darwinuser/type9check.py fix CACHE.json ROOT...       # as check, then rewrite each file that holds the old reader's bytes
  python3 -I scripts/darwinuser/type9check.py --self-test

A file is `ok` (the fixed reader's bytes), `old` (the old reader's bytes: fix rewrites it), or `other` (neither, for example a file a
row wrote itself; it is reported and left alone). `fix` writes a new file and renames it over the old one, so a root that shares the file
through a hard link keeps its own copy. /var/tmp/inix-660 and /var/tmp/inix-661 are refused."""
import base64, hashlib, json, os, struct, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
U = struct.unpack_from
REFUSED = ("/var/tmp/inix-660", "/var/tmp/inix-661")


def refuse(root):
    r = os.path.realpath(root)
    if any(r == p or r.startswith(p + "/") for p in REFUSED): sys.exit(f"refused: {root} is off limits")


def files(root, under=""):
    """Relative paths of the regular files of ROOT below UNDER (symbolic links are not followed)."""
    out = []
    for d, ds, fs in os.walk(root + under):
        for f in fs:
            p = os.path.join(d, f)
            if not os.path.islink(p) and os.path.isfile(p): out.append("/" + os.path.relpath(p, root))
    return sorted(out)


def decmpfs_header(v, i):
    """The decmpfs header of inode I on volume V, or None."""
    xa = v.xattrs(i).get("com.apple.decmpfs")
    if xa is None: return None
    fl, dl = U("<HH", xa, 0)
    if fl & 2: return xa[4:4 + dl]
    sid, sz = U("<QQ", xa, 4); return v.read_stream(sid, sz)


class Image:
    """Path lookups on one or more volumes, with each directory's entries read once."""
    def __init__(s, vols): s.vols, s.dirs = vols, {}
    def lookup(s, name, v, path):
        i = 2
        for p in path.strip("/").split("/"):
            k = (name, i)
            if k not in s.dirs: s.dirs[k] = v.children(i)
            i = s.dirs[k][p]
        return i
    def probe(s, path):
        """{volume: {"fixed": b64, "old": b64}} for each volume that stores PATH as decmpfs type 9."""
        out = {}
        for name, v in s.vols:
            try: i = s.lookup(name, v, path)
            except KeyError: continue
            h = decmpfs_header(v, i)
            if not h or len(h) <= 16: continue
            magic, typ, size = U("<4sIQ", h)
            if magic != b"fpmc" or typ != 9: continue
            fixed = v.get(path, i); old = h[16:][:size]
            out[name] = {"size": size, "fixed": base64.b64encode(fixed).decode(), "old": base64.b64encode(old).decode()}
        return out


def open_image():
    import sysvol, lazy_sdks as L, apfs_extract as A
    L.PIN = L.xcode_images.PINS[os.environ.get("DXROOT_PIN", "xcode-27-cirrus")]
    reg = L.Registry(); disk = L.LazyDisk(reg.blob, reg.manifest(), int(os.environ.get("SYSVOL_KEEP", 48)))
    sl = A.Slice(disk, *A.gpt_container(disk))
    return Image([(n, sysvol.Vol(sl, n)) for n in ("Macintosh HD", "Data")]), reg


def load(cache):
    return json.load(open(cache)) if os.path.exists(cache) else {"pin": os.environ.get("DXROOT_PIN", "xcode-27-cirrus"), "under": "", "paths": {}}


def save(cache, c):
    tmp = cache + ".part"; json.dump(c, open(tmp, "w"), indent=0, sort_keys=True); os.replace(tmp, cache)


def scan(cache, roots, image=None, under=""):
    c = load(cache); pin = os.environ.get("DXROOT_PIN", "xcode-27-cirrus")
    if not c["paths"]: c["under"] = under
    if (c["pin"], c["under"]) != (pin, under): sys.exit(f"{cache} is for pin {c['pin']} below {c['under']!r}, not {pin} below {under!r}")
    want = sorted({p for r in roots for p in files(r, under)} - set(c["paths"]))
    print(len(want), "paths to look up", flush=True)
    reg = None
    if want and image is None: image, reg = open_image()
    for n, p in enumerate(want):
        c["paths"][p] = image.probe(p)
        if n % 2000 == 1999: save(cache, c); print(n + 1, "looked up", flush=True)
    save(cache, c)
    t9 = sorted(p for p, v in c["paths"].items() if v)
    print("type-9 files among the roots' paths:", len(t9))
    for p in t9: print("  type9", ",".join(sorted(c["paths"][p])), c["paths"][p][next(iter(sorted(c["paths"][p])))]["size"], p)
    if reg: print("downloaded", reg.down, file=sys.stderr)
    return c


def state(data, ent):
    """ok, old or other, and the fixed bytes to write for old."""
    for v in ent.values():
        if data == base64.b64decode(v["fixed"]): return "ok", None
    for v in ent.values():
        if data == base64.b64decode(v["old"]): return "old", base64.b64decode(v["fixed"])
    return "other", None


def check(cache, roots, fix=False):
    c = load(cache); t9 = {p: v for p, v in c["paths"].items() if v}; total = {}
    for r in roots:
        n = {"ok": 0, "old": 0, "other": 0, "fixed": 0}
        for p in sorted(t9):
            fp = r + p
            if os.path.islink(fp) or not os.path.isfile(fp): continue
            st, good = state(open(fp, "rb").read(), t9[p]); n[st] += 1
            print(f"{st:5} {r}{p}")
            if st == "old" and fix:
                m = os.stat(fp).st_mode & 0o7777
                fd, tmp = tempfile.mkstemp(dir=os.path.dirname(fp), prefix=".t9.")
                with os.fdopen(fd, "wb") as f: f.write(good)
                os.chmod(tmp, m); os.replace(tmp, fp); n["fixed"] += 1
        unscanned = len(set(files(r, c.get("under", ""))) - set(c["paths"]))
        print(f"root {r}: type9 {n['ok'] + n['old'] + n['other']} ok {n['ok']} old {n['old']} other {n['other']} fixed {n['fixed']}"
              + (f" unscanned {unscanned}" if unscanned else ""), flush=True)
        total[r] = n
    return total


def self_test():
    import contextlib, io, sysvol
    payload = b"bplist00" + bytes(range(95))                          # 103 bytes, as Container.User.Data.plist
    raw9 = b"fpmc" + struct.pack("<IQ", 9, len(payload)) + b"\xcc" + payload
    raw1 = b"fpmc" + struct.pack("<IQ", 1, 5) + b"hello"
    class FakeVol(sysvol.Vol):                                        # sysvol.Vol.get on records held in memory, not an image
        def __init__(s, tree): s.tree = tree
        def children(s, i): return {n: c for n, (c, _) in s.tree.get(i, {}).items()}
        def xattrs(s, i):
            for d in s.tree.values():
                for n, (c, x) in d.items():
                    if c == i: return {"com.apple.decmpfs": struct.pack("<HH", 2, len(x)) + x} if x else {}
            return {}
        def fs(s, i, typ): return [(b"", bytes(100))]
    vol = FakeVol({2: {"a": (10, None), "p": (11, raw9), "q": (12, raw1)}, 10: {"b": (13, raw9)}})
    img = Image([("Macintosh HD", vol)])
    assert img.probe("/p")["Macintosh HD"]["size"] == 103 and base64.b64decode(img.probe("/p")["Macintosh HD"]["fixed"]) == payload
    assert base64.b64decode(img.probe("/p")["Macintosh HD"]["old"]) == b"\xcc" + payload[:-1]
    assert img.probe("/q") == {} and img.probe("/missing") == {} and "Macintosh HD" in img.probe("/a/b")
    with tempfile.TemporaryDirectory() as t:
        roots = [os.path.join(t, n) for n in ("r1", "r2")]
        for r in roots: os.makedirs(r + "/a")
        open(roots[0] + "/p", "wb").write(b"\xcc" + payload[:-1]); os.chmod(roots[0] + "/p", 0o755)  # the old reader's bytes
        os.link(roots[0] + "/p", roots[1] + "/p")                                                     # shared by a hard link
        open(roots[0] + "/a/b", "wb").write(payload)                                                  # already right
        open(roots[1] + "/a/b", "wb").write(b"written by a row")                                     # neither
        open(roots[0] + "/q", "wb").write(b"hello"); open(roots[0] + "/local", "wb").write(b"x")
        os.symlink("p", roots[1] + "/q")
        cache = os.path.join(t, "c.json")
        with contextlib.redirect_stdout(io.StringIO()) as out: scan(cache, roots, img)
        assert "type-9 files among the roots' paths: 2" in out.getvalue(), out.getvalue()
        assert set(load(cache)["paths"]) == {"/p", "/a/b", "/q", "/local"}                            # the symbolic link is not a path
        with contextlib.redirect_stdout(io.StringIO()) as out: n = check(cache, roots)
        assert n[roots[0]] == {"ok": 1, "old": 1, "other": 0, "fixed": 0} and n[roots[1]] == {"ok": 0, "old": 1, "other": 1, "fixed": 0}, n
        with contextlib.redirect_stdout(io.StringIO()): n = check(cache, roots[:1], fix=True)
        assert n[roots[0]]["fixed"] == 1 and open(roots[0] + "/p", "rb").read() == payload
        assert os.stat(roots[0] + "/p").st_mode & 0o777 == 0o755 and os.stat(roots[0] + "/p").st_nlink == 1
        assert open(roots[1] + "/p", "rb").read() == b"\xcc" + payload[:-1]                          # the other root keeps its copy
        assert not [f for f in os.listdir(roots[0]) if f.startswith(".t9.")]
        with contextlib.redirect_stdout(io.StringIO()): n = check(cache, roots, fix=True)
        assert n[roots[0]] == {"ok": 2, "old": 0, "other": 0, "fixed": 0} and n[roots[1]]["fixed"] == 1 and n[roots[1]]["other"] == 1
        assert open(roots[1] + "/a/b", "rb").read() == b"written by a row"                           # `other` is left alone
        with contextlib.redirect_stdout(io.StringIO()) as out: check(cache, roots)
        assert out.getvalue().count("old   ") == 0
        open(roots[0] + "/new", "wb").write(b"y")
        with contextlib.redirect_stdout(io.StringIO()) as out: check(cache, roots[:1])
        assert "unscanned 1" in out.getvalue()
        c2 = os.path.join(t, "c2.json")
        with contextlib.redirect_stdout(io.StringIO()) as out: scan(c2, roots, img, under="/a")
        assert set(load(c2)["paths"]) == {"/a/b"} and "type-9 files among the roots' paths: 1" in out.getvalue()
        with contextlib.redirect_stdout(io.StringIO()) as out: check(c2, roots[:1])
        assert "unscanned" not in out.getvalue()
        try: scan(c2, roots, img); raise AssertionError("a cache for one prefix took another")
        except SystemExit as e: assert "below" in str(e)
    for bad in ("/var/tmp/inix-660", "/var/tmp/inix-661/root"):
        try: refuse(bad); raise AssertionError(bad + " accepted")
        except SystemExit as e: assert "off limits" in str(e)
    refuse("/var/tmp/inix-6600")
    print("type9check self-test ok")


def main(a):
    if a == ["--self-test"]: return self_test()
    under = ""
    if len(a) > 2 and a[-2] == "--under": under, a = "/" + a[-1].strip("/"), a[:-2]
    if len(a) < 3 or a[0] not in ("scan", "check", "fix") or (under and a[0] != "scan"): sys.exit(__doc__)
    for r in a[2:]: refuse(r)
    roots = [os.path.abspath(r) for r in a[2:]]
    if a[0] == "scan": scan(a[1], roots, under=under)
    else: check(a[1], roots, fix=a[0] == "fix")


if __name__ == "__main__": main(sys.argv[1:])
