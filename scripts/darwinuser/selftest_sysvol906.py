#!/usr/bin/env python3
"""10.INIX-906: sysvol.py keeps metadata blocks, resumes without layer loads and writes files through .part
(python3 -I selftest_sysvol906.py [SYSVOL.py]; offline, under 10 s, exits 1 on a failure).

A small synthetic APFS container is built in memory: container omap, a decoy volume and a volume named Data with a volume omap, a file system
tree of several levels, directories, files with data and older omap versions that must lose. Its blocks are spread over 8 fake layers.
The fake disk counts layer loads with an LRU of 2 layers, as LazyDisk does with SYSVOL_KEEP.
  Test A  two passes of 22 lookups: no metadata block is read twice, and the second pass loads no layer
  Test B  closure() into a root that holds every file already: zero layer loads (also for a library found locally)
  Test C  a closure write that stops half way leaves no file at the final path, and a resume completes it
  Test D  both caches stay inside their bounds (small bounds set through the module attributes)
  Test E  omap_get gives the results of the uncached code (last matching entry, KeyError for a missing oid), also with tiny bounds
  Test F  closure() into a fresh root writes the same bytes and modes as before and leaves no .part file
  Test G  closure() follows a local symbolic link without a volume lookup
The optional argument is another copy of sysvol.py (used to show that the tests fail on the code before the change)."""
import collections, contextlib, importlib.util, io, os, shutil, struct, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sdk"))  # dyldcache and apfs_extract, also when SYSVOL.py is a copy elsewhere
SRC = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(HERE, "sysvol.py")
P = struct.pack
BS, LB, NL = 4096, 64, 8  # block size, blocks per layer, layers

# ---- the synthetic volume

FILES = {  # path -> data
    "/bin/prog": b"", "/bin/sh": b"", "/bin/ls": b"ls" * 20, "/bin/data1": bytes(range(256)) * 11, "/bin/libx.dylib": b"",
    "/usr/lib/libz.dylib": b"z" * 100, "/usr/lib/libc++.dylib": b"c" * 100, "/usr/lib/swift/libswiftCore.dylib": b"s" * 100,
    "/usr/lib/swift/libswiftFoundation.dylib": b"f" * 100, "/opt/tools/bin/tool": b"tool", "/opt/tools/lib/libtool.dylib": b"lt",
    "/opt/tools/lib/libother.dylib": b"lo", "/System/Library/Frameworks/Foo.framework/Versions/A/Foo": b"foo",
    "/System/Library/Frameworks/Foo.framework/Versions/A/Resources/Info.plist": b"plist",
    "/System/Library/Frameworks/Bar.framework/Versions/A/Bar": b"bar", "/Library/Apple/usr/lib/libmd.dylib": b"md",
    "/Library/Apple/System/Library/PrivateFrameworks/MD.framework/Versions/A/MD": b"mdfw", "/etc/hosts": b"127.0.0.1 localhost\n",
    "/etc/ssh/ssh_config": b"cfg", "/var/db/x": b"x", "/var/db/y": b"y", "/var/log/z": b"z",
}

def macho(*libs):
    cmds = b""
    for l in libs:
        n = l.encode() + b"\0"; n += b"\0" * (-len(n) % 8); cmds += P("<6I", 0xc, 24 + len(n), 24, 0, 0, 0) + n
    return P("<8I", 0xfeedfacf, 0x100000c, 2, 2, len(libs), len(cmds), 0, 0) + cmds

FILES["/bin/prog"] = macho("@loader_path/libx.dylib")  # the program of Test B, F and G
FILES["/bin/libx.dylib"] = b""

class Img:
    """Block allocator that hands out blocks round the layers (or in the given order), and the blocks written so far."""
    def __init__(s, order=None):
        s.blocks = {}; s.free = list(order) if order else [l * LB + k for k in range(LB) for l in range(NL) if l * LB + k > 2]
    def alloc(s): return s.free.pop(0)
    def put(s, n, b): assert len(b) <= BS; s.blocks[n] = b.ljust(BS, b"\0")

def node(flags, lvl, kvs, fixed, root):
    """A B-tree node: fixed size (16 and 16 byte) or variable key and value records."""
    nk = len(kvs); es = 4 if fixed else 8; b = bytearray(BS); tl = nk * es
    b[32:44] = P("<HHIHH", flags | (1 if root else 0) | (4 if fixed else 0), lvl, nk, 0, tl)
    ks = 56 + tl; end = BS - (40 if root else 0); kp = vp = 0
    for i, (k, v) in enumerate(kvs):
        if fixed:
            assert len(k) == 16 and len(v) == 16; b[56 + 4 * i:60 + 4 * i] = P("<HH", kp, vp + 16); b[ks + kp:ks + kp + 16] = k; b[end - vp - 16:end - vp] = v; kp += 16; vp += 16
        else:
            vp += len(v); b[56 + 8 * i:64 + 8 * i] = P("<HHHH", kp, len(k), vp, len(v)); b[ks + kp:ks + kp + len(k)] = k; b[end - vp:end - vp + len(v)] = v; kp += len(k)
    assert ks + kp < end - vp
    return bytes(b)

def build_tree(img, kvs, fixed, cap, virt, omap_out):
    """The root reference of a tree over sorted (key, value) records. virt: children are named by virtual oid (their omap entries go to omap_out)."""
    oid = [0x1000 + len(omap_out)]; lvl = 0
    while True:
        chunks = [kvs[i:i + cap] for i in range(0, len(kvs), cap)]; root = len(chunks) == 1; up = []
        for c in chunks:
            b = img.alloc(); img.put(b, node(2 if lvl == 0 else 0, lvl, c, fixed, root))
            if virt: ref = oid[0]; oid[0] += 1; omap_out.append((ref, 2, b))
            else: ref = b
            up.append((c[0][0], ref))
        if root: return up[0][1]
        kvs = [(k, P("<Q", ref).ljust(16 if fixed else 8, b"\0")) for k, ref in up]; lvl += 1

def build(files=None, img=None, alloc_data=None, xattrs=None, forks=None):
    """(image bytes, expected inode of every path and directory, omap entries). 13.INIX-905: the optional arguments let another test use the builder.
    files: path -> data (default FILES). img: an Img with its own block order. alloc_data(img, key): the block of a data stream (default img.alloc()).
    xattrs: path -> [(name, value)] stored inline. forks: path -> bytes stored as the data stream of a ResourceFork xattr."""
    files = FILES if files is None else files; img = img or Img(); ino = {"/": 2}; nxt = [16]; recs = []; xattrs = xattrs or {}; forks = forks or {}
    data_block = lambda key: alloc_data(img, key) if alloc_data else img.alloc()
    def mk(path, isdir):
        if path in ino: return ino[path]
        par = mk(os.path.dirname(path) or "/", True); i = nxt[0]; nxt[0] += 1; ino[path] = i
        nm = os.path.basename(path).encode() + b"\0"
        recs.append((i_key(par, 9) + P("<I", len(nm)) + nm, P("<QQH", i, 0, 4 if isdir else 8)))
        return i
    def i_key(i, t): return P("<Q", i | t << 60)
    for p in files: mk(p, False)
    for p, i in list(ino.items()):
        if p == "/": continue
        isdir = any(q.startswith(p + "/") for q in files)
        mode = 0o040755 if isdir else 0o100644; v = bytearray(P("<8x") + P("<Q", i)); v += b"\0" * (80 - len(v)); v += P("<H", mode)
        if isdir: recs.append((i_key(i, 3), bytes(v).ljust(104, b"\0"))); continue
        v = bytes(v).ljust(92, b"\0") + P("<HH", 1, 40) + P("<BBH", 8, 0, 40) + P("<Q", len(files[p])) + b"\0" * 32; recs.append((i_key(i, 3), v))
        if files[p]:
            b = data_block(p); img.put(b, files[p]); recs.append((i_key(i, 8) + P("<Q", 0), P("<QQ", BS, b)))
        for name, val in xattrs.get(p, []):
            nm = name.encode() + b"\0"; recs.append((i_key(i, 4) + P("<H", len(nm)) + nm, P("<HH", 2, len(val)) + val))
        if p in forks:
            sid = 0x9000 + i; b = data_block(p + "#rf"); img.put(b, forks[p]); recs.append((i_key(sid, 8) + P("<Q", 0), P("<QQ", BS, b)))
            nm = b"com.apple.ResourceFork\0"; recs.append((i_key(i, 4) + P("<H", len(nm)) + nm, P("<HH", 0, 16) + P("<QQ", sid, len(forks[p]))))
    d = bytearray(104); d[80:82] = P("<H", 0o040755); d[8:16] = P("<Q", 2); recs.append((i_key(2, 3), bytes(d)))
    # extent records have a 16 byte key; the others are sorted by (id, type, rest)
    recs.sort(key=lambda r: (U(r[0]) & (1 << 60) - 1, U(r[0]) >> 60, r[0][8:]))
    omap = []; froot = build_tree(img, recs, False, 4, True, omap)
    # older versions of some nodes (xid 1) must lose against xid 2: they point to a junk block
    junk = img.alloc(); img.put(junk, b"\xff" * BS)
    omap += [(oid, 1, junk) for oid, _, _ in omap[::3]]
    omap.sort(key=lambda e: (e[0], e[1]))
    oroot = build_tree(img, [(P("<QQ", o, x), P("<IIQ", 0, BS, p)) for o, x, p in omap], True, 4, False, [])
    vomap = img.alloc(); b = bytearray(BS); b[48:56] = P("<Q", oroot); img.put(vomap, bytes(b))
    def apsb(name, vm, root):
        b = bytearray(BS); b[32:36] = b"APSB"; b[56:64] = P("<Q", 0); b[128:144] = P("<QQ", vm, root); b[704:704 + len(name)] = name.encode(); b[1032:1040] = P("<Q", 0)
        n = img.alloc(); img.put(n, bytes(b)); return n
    sysb, datab = apsb("System", 0, 0), apsb("Data", vomap, froot)
    coroot = build_tree(img, [(P("<QQ", 0x402, 1), P("<IIQ", 0, BS, sysb)), (P("<QQ", 0x403, 1), P("<IIQ", 0, BS, datab))], True, 4, False, [])
    cmap = img.alloc(); b = bytearray(BS); b[48:56] = P("<Q", coroot); img.put(cmap, bytes(b))
    def nxsb(xid, cm):
        b = bytearray(BS); b[16:24] = P("<Q", xid); b[32:36] = b"NXSB"; b[36:40] = P("<I", BS); b[104:108] = P("<I", 2); b[112:120] = P("<Q", 1); b[160:168] = P("<Q", cm)
        b[184:200] = P("<QQ", 0x402, 0x403); return bytes(b)
    img.put(0, nxsb(5, cmap)); img.put(1, nxsb(1, 0)); img.put(2, nxsb(5, cmap))
    out = bytearray(NL * LB * BS)
    for n, b in img.blocks.items(): out[n * BS:(n + 1) * BS] = b
    return bytes(out), ino, omap

def U(b, o=0): return struct.unpack_from("<Q", b, o)[0]

class Disk:
    """seek/read over the image in layers of LB blocks, an LRU of 2 layers (as LazyDisk), counting loads and block reads."""
    def __init__(s, img): s.img, s.pos, s.keep = img, 0, 2; s.reset()
    def reset(s): s.cache = collections.OrderedDict(); s.loads = 0; s.touched = set(); s.reads = collections.Counter()
    def seek(s, o, w=0): s.pos = o
    def read(s, n):
        out = []
        if n == BS: s.reads[s.pos] += 1
        while n > 0:
            i = s.pos // (LB * BS); o = s.pos % (LB * BS); c = min(n, LB * BS - o); s.touched.add(i)
            if i in s.cache: s.cache.move_to_end(i)
            else:
                s.loads += 1; s.cache[i] = 1
                while len(s.cache) > s.keep: s.cache.popitem(last=False)
            out.append(s.img[s.pos:s.pos + c]); s.pos += c; n -= c
        return b"".join(out)

# ---- the tests

def load():
    spec = importlib.util.spec_from_file_location("sysvol_under_test", SRC); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m

def quiet(f, *a):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf): f(*a)
    return buf.getvalue()

def test_a(m, img, ino):
    d = Disk(img); v = m.Vol(d, "Data"); paths = sorted(p for p in ino if p != "/")[::2][:22]; bad = []
    for p in paths:
        if v.lookup(p) != ino[p]: bad.append("lookup of " + p + " is wrong")
    first = d.loads
    for p in paths:
        if v.lookup(p) != ino[p]: bad.append("lookup of " + p + " is wrong")
    if len(d.touched) < 6: bad.append("the test volume touches only %d layers" % len(d.touched))
    if max(d.reads.values()) > 1: bad.append("a metadata block was read %d times from the disk" % max(d.reads.values()))
    if d.loads != first: bad.append("the second pass loaded %d layers (first pass %d, %d layers touched)" % (d.loads - first, first, len(d.touched)))
    return bad

def test_b(m, img, ino, tmp):
    bad = []
    for name, files in (("empty program", {"/bin/sh": b""}), ("program with a library found locally", {"/bin/prog": FILES["/bin/prog"], "/bin/libx.dylib": b""})):
        root = tempfile.mkdtemp(dir=tmp, prefix="b-")
        for p, b in files.items(): os.makedirs(root + os.path.dirname(p), exist_ok=True); open(root + p, "wb").write(b)
        d = Disk(img); v = m.Vol(d, "Data"); d.reset(); exe = next(iter(files))
        try: out = quiet(m.closure, v, exe, root)
        except Exception as e: bad.append("%s: closure raised %r" % (name, e)); continue
        if d.loads: bad.append("%s: %d layer loads for a root that holds every file" % (name, d.loads))
        if "closure " + exe not in out or " images" not in out: bad.append("%s: output lines changed: %r" % (name, out))
    return bad

class HalfOpen:
    """open() that stops a write of a binary file half way."""
    def __init__(s, real): s.real = real
    def __call__(s, path, mode="r", *a, **k):
        f = s.real(path, mode, *a, **k)
        if "w" not in mode: return f
        return HalfFile(f)

class HalfFile:
    def __init__(s, f): s.f = f
    def write(s, d): s.f.write(d[:len(d) // 2]); s.f.flush(); raise OSError("stopped")
    def __enter__(s): return s
    def __exit__(s, *a): s.f.close(); return False
    def close(s): s.f.close()

def test_c(m, img, ino, tmp):
    bad = []; root = tempfile.mkdtemp(dir=tmp, prefix="c-"); dst = root + "/bin/data1"; d = Disk(img); v = m.Vol(d, "Data")
    m.open = HalfOpen(open)
    try:
        try: quiet(m.closure, v, "/bin/data1", root)
        except OSError: pass
        else: bad.append("the stopped write did not raise")
    finally: del m.open
    if os.path.exists(dst): bad.append("a stopped write left %d bytes at the final path" % os.path.getsize(dst))
    quiet(m.closure, v, "/bin/data1", root)
    if not os.path.exists(dst) or open(dst, "rb").read() != FILES["/bin/data1"]: bad.append("the resume did not write the whole file")
    elif os.stat(dst).st_mode & 0o777 != 0o755: bad.append("mode after the resume is %o" % (os.stat(dst).st_mode & 0o777))
    return bad

@contextlib.contextmanager
def bounds(m, n):
    """Set both cache bounds of the module under test to n, and put the old values back."""
    old = {k: m.__dict__.get(k) for k in ("BLK_CACHE_MAX", "OMAP_MEMO_MAX")}
    m.BLK_CACHE_MAX = m.OMAP_MEMO_MAX = n
    try: yield
    finally:
        for k, x in old.items():
            if x is None: m.__dict__.pop(k, None)
            else: setattr(m, k, x)

def test_d(m, img, ino):
    bad = []
    try:
        with bounds(m, 8):
            d = Disk(img); v = m.Vol(d, "Data")
            for p in sorted(ino):
                if v.lookup(p) != ino[p]: bad.append("lookup of " + p + " is wrong with small caches")
                if len(v.bcache) > 8 or len(v.omemo) > 8: bad.append("caches hold %d blocks and %d oids, bounds are 8" % (len(v.bcache), len(v.omemo))); break
            if not bad and (len(v.bcache) < 8 or len(v.omemo) < 8): bad.append("the caches hold %d blocks and %d oids, not the bound of 8" % (len(v.bcache), len(v.omemo)))
    except AttributeError as e: bad.append("no cache: %s" % e)
    if m.__dict__.get("BLK_CACHE_MAX") != 32768 or m.__dict__.get("OMAP_MEMO_MAX") != 262144: bad.append("the default bounds are not 32768 blocks and 262144 oids")
    return bad

def test_e(m, img, ino, omap):
    """omap_get against a reference over the entries that were put in: the last matching entry (highest xid) of an oid, KeyError for a missing one."""
    want = {}
    for o, x, p in sorted(omap): want[o] = p
    bad = []
    for bound in (None, 8):
        with bounds(m, bound) if bound else contextlib.nullcontext():
            d = Disk(img); v = m.Vol(d, "Data"); vomap = v.vomap
            for o in list(want) + list(reversed(list(want))) + list(want):
                if v.omap_get(vomap, o) != want[o]: bad.append("omap_get %#x is wrong (bound %s)" % (o, bound)); break
            for o in (max(want) + 1, max(want) + 0x1000):  # the code before the change also raises KeyError here (an oid below every key is a TypeError there)
                try: v.omap_get(vomap, o); bad.append("omap_get of the missing oid %#x returned" % o)
                except KeyError: pass
    return bad

def test_f(m, img, ino, tmp):
    bad = []; root = tempfile.mkdtemp(dir=tmp, prefix="f-"); d = Disk(img); v = m.Vol(d, "Data"); out = quiet(m.closure, v, "/bin/prog", root)
    for p in ("/bin/prog", "/bin/libx.dylib"):
        if not os.path.isfile(root + p) or open(root + p, "rb").read() != FILES[p]: bad.append(p + " is missing or has other bytes")
        elif os.stat(root + p).st_mode & 0o777 != 0o755: bad.append(p + " has mode %o" % (os.stat(root + p).st_mode & 0o777))
    left = [os.path.join(a, f) for a, _, fs in os.walk(root) for f in fs if f.endswith(".part")]
    if left: bad.append(".part files are left: " + " ".join(left))
    lines = [l.split()[:2] for l in out.splitlines()]
    if ["closure", "/bin/prog"] not in lines or ["closure", "empty"] not in [l[:2] for l in lines] or not out.rstrip().endswith("closure /bin/prog 2 images"): bad.append("output lines changed: %r" % out)
    return bad

def test_g(m, img, ino, tmp):
    bad = []; root = tempfile.mkdtemp(dir=tmp, prefix="g-"); os.makedirs(root + "/bin")
    open(root + "/bin/real", "wb").write(b""); os.symlink("real", root + "/bin/lnk")
    d = Disk(img); v = m.Vol(d, "Data"); d.reset()
    try: out = quiet(m.closure, v, "/bin/lnk", root)
    except Exception as e: return ["closure of a local link raised %r" % (e,)]
    if d.loads: bad.append("%d layer loads for a local link" % d.loads)
    if "closure empty /bin/real" not in out: bad.append("the link was not followed: %r" % out)
    return bad

def main():
    img, ino, omap = build(); m = load(); base = os.environ.get("TMPDIR") or tempfile.gettempdir(); os.makedirs(base, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="selftest-sysvol906-", dir=base); fails = []
    try:
        for name, f in (("A", lambda: test_a(m, img, ino)), ("B", lambda: test_b(m, img, ino, tmp)), ("C", lambda: test_c(m, img, ino, tmp)), ("D", lambda: test_d(m, img, ino)),
                        ("E", lambda: test_e(m, img, ino, omap)), ("F", lambda: test_f(m, img, ino, tmp)), ("G", lambda: test_g(m, img, ino, tmp))):
            try: bad = f()
            except Exception as e: bad = ["raised %r" % (e,)]
            print("Test %s: %s" % (name, "FAIL: " + "; ".join(bad) if bad else "PASS")); fails += bad and [name]
    finally: shutil.rmtree(tmp)
    print("selftest_sysvol906: " + ("FAIL (%s)" % " ".join(fails) if fails else "PASS")); sys.exit(1 if fails else 0)
if __name__ == "__main__": main()
