#!/usr/bin/env python3
"""Owner, group and mode bits of a flat installer package's Payload (cpio) and Bom, against Apple's productbuild (10.INIX-603).

  pkg_ownership.py fixture DIR    writes DIR/App.app, the same tree on macOS and Linux: regular members (0755 directories, 0644 files, a 0755 executable)
                                  and private ones (a 0600 embedded.provisionprofile, a 0700 directory holding a 0600 file), the shape that made
                                  App Store Connect refuse the Linux-built macOS package with error 90255 (files only readable by root).
                                  EXE: optional path of a real Mach-O to use as the executable (the macOS job compiles one); otherwise a stub.
  pkg_ownership.py dump PKG       prints one line per member: `cpio|bom MODE UID GID PATH`, sorted by source and path (the macOS job runs it on Apple's output)
  pkg_ownership.py --self-test    builds the fixture on Linux, packs it with assemble.make_macos_pkg (the Mac App Store form) and compares every line with
                                  docs/research/oracle/productbuild-ownership.txt, Apple's productbuild on the same fixture. Regular members must be equal
                                  to Apple's; private members must come out readable by everyone (Apple keeps them root-only, which is what 90255 refuses).
"""
import gzip, os, plistlib, shutil, stat, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import archive

ORACLE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "docs", "research", "oracle", "productbuild-ownership.txt")
# relative path under App.app -> mode; the private ones are what a careless writer (0600 secrets, mkdtemp) leaves in a bundle
REGULAR = {"Contents": 0o755, "Contents/MacOS": 0o755, "Contents/Resources": 0o755, "Contents/Resources/sub": 0o755,
           "Contents/Info.plist": 0o644, "Contents/PkgInfo": 0o644, "Contents/MacOS/App": 0o755, "Contents/Resources/a.txt": 0o644, "Contents/Resources/sub/b.txt": 0o644}
PRIVATE = {"Contents/embedded.provisionprofile": 0o600, "Contents/Resources/priv": 0o700, "Contents/Resources/priv/c.txt": 0o600}


def fixture(d, exe=None):
    app = os.path.join(d, "App.app")
    for rel, m in sorted({**REGULAR, **PRIVATE}.items()):
        p = os.path.join(app, rel)
        if m & 0o111 and rel != "Contents/MacOS/App": os.makedirs(p, exist_ok=True); continue
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if rel == "Contents/Info.plist":
            plistlib.dump({"CFBundleIdentifier": "dev.inix.throwaway", "CFBundleName": "App", "CFBundleExecutable": "App", "CFBundlePackageType": "APPL",
                           "CFBundleShortVersionString": "1.0", "CFBundleVersion": "7", "LSMinimumSystemVersion": "27.0"}, open(p, "wb"), fmt=plistlib.FMT_XML)
        elif rel == "Contents/MacOS/App":
            if exe: shutil.copyfile(exe, p)
            else: open(p, "wb").write(b"\xcf\xfa\xed\xfe" + b"\0" * 3000)
        elif rel == "Contents/PkgInfo": open(p, "wb").write(b"APPL????")
        else: open(p, "wb").write(rel.encode() + b"\n")
    for rel, m in {**REGULAR, **PRIVATE}.items(): os.chmod(os.path.join(app, rel), m)   # after creation: independent of the umask, files before their directory loses x
    os.chmod(app, 0o755)
    return app


def members(pkg):
    """[(source, mode, uid, gid, path)] for the Payload cpio and the Bom of a product or component package."""
    m = archive.xar_read(open(pkg, "rb").read())
    pre = [k[:-len("Payload")] for k in m if k.endswith("Payload")][0]
    p = m[pre + "Payload"]; raw = gzip.decompress(p) if p[:2] == b"\x1f\x8b" else archive.pbzx(p) if p[:4] == b"pbzx" else p
    out = []; pos = 0
    while True:
        h = raw[pos:pos + 76]
        if h[:6] != b"070707": raise ValueError("Payload is not odc cpio: %r" % h[:6])
        mode, uid, gid, ns, fs = int(h[18:24], 8), int(h[24:30], 8), int(h[30:36], 8), int(h[59:65], 8), int(h[65:76], 8)
        name = raw[pos + 76:pos + 75 + ns].decode("utf-8", "surrogateescape"); pos += 76 + ns + fs
        if name == "TRAILER!!!": break
        out.append(("cpio", mode, uid, gid, name))
    out += [("bom", e[2], e[3], e[4], e[0]) for e in archive.bom_read(m[pre + "Bom"])]
    return sorted(out, key=lambda r: (r[0], r[4]))


def lines(rows): return ["%s %06o %d %d %s" % r for r in rows]


def root_only(rows):
    """Members a non-root user cannot read (files without o+r, directories without o+rx): what error 90255 names. The Bom's "." is not one: Apple leaves it empty."""
    rows = [r for r in rows if (r[0], r[4]) != ("bom", ".")]
    return [r for r in rows if (r[1] & 0o005) != 0o005 if stat.S_ISDIR(r[1])] + [r for r in rows if not stat.S_ISDIR(r[1]) and not stat.S_ISLNK(r[1]) and not r[1] & 0o004]


def oracle():
    """{(source, path): (mode, uid, gid)} from the oracle file's `== members` section."""
    out = {}; on = False
    for ln in open(ORACLE, encoding="utf-8").read().split("\n"):
        if ln.startswith("== "): on = ln.startswith("== members"); continue
        if on and ln.strip():
            src, mode, uid, gid, path = ln.split(" ", 4); out[(src, path)] = (int(mode, 8), int(uid), int(gid))
    return out


def private(path): return any(path == "./App.app/" + k or path.startswith("./App.app/" + k + "/") for k in PRIVATE)


def compare(rows, want):
    """Differences between a Linux package's rows and Apple's: [] when regular members are equal and private members are Apple's owners with group and other read added."""
    got = {(r[0], r[4]): (r[1], r[2], r[3]) for r in rows}; diff = []
    if set(got) != set(want): diff.append("member sets differ: only Linux %s, only Apple %s" % (sorted(set(got) - set(want)), sorted(set(want) - set(got))))
    for k in sorted(set(got) & set(want)):
        am, au, ag = want[k]; lm, lu, lg = got[k]
        if (lu, lg) != (au, ag): diff.append("%s %s owner %d:%d, Apple %d:%d" % (k[0], k[1], lu, lg, au, ag))
        exp = am if not private(k[1]) else am | (0o055 if stat.S_ISDIR(am) else 0o044)
        if lm != exp: diff.append("%s %s mode %06o, expected %06o (Apple %06o)" % (k[0], k[1], lm, exp, am))
    return diff


def self_test():
    want = oracle(); assert want, "oracle has no members section"
    # Apple keeps the private modes: the oracle shows what 90255 refuses, so the comparison's expectation for private members is a deliberate change
    assert all(want[("cpio", "./App.app/" + k)][0] & 0o777 == m for k, m in PRIVATE.items()), "oracle: Apple's productbuild no longer keeps the private modes; revisit compare()"
    d = tempfile.mkdtemp(prefix="inix603-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
    try:
        import assemble
        app = fixture(d); pkg = os.path.join(d, "o.pkg"); assemble.make_macos_pkg(app, pkg, min_os="27.0"); rows = members(pkg)
        diff = compare(rows, want); assert not diff, "Linux package differs from Apple's productbuild:\n" + "\n".join(diff)
        assert not root_only(rows), root_only(rows)
        assert stat.S_IMODE(os.stat(os.path.join(app, "Contents/embedded.provisionprofile")).st_mode) == 0o600, "make_macos_pkg must not change the caller's tree"
        # the comparison catches the 90255 shape (a 0600 member as the old writer packed it), an owner change, and a changed regular mode
        bad = [(s, 0o100600 if p.endswith("embedded.provisionprofile") else m, u, g, p) for s, m, u, g, p in rows]
        assert compare(bad, want) and root_only(bad)
        assert compare([(s, m, u, 20 if p == "./App.app" else g, p) for s, m, u, g, p in rows], want)
        assert compare([(s, 0o100664 if p.endswith("a.txt") else m, u, g, p) for s, m, u, g, p in rows], want)
        # the component form gets the same modes
        cp = os.path.join(d, "c.pkg"); assemble.make_macos_pkg(app, cp, product=False); assert not root_only(members(cp)), root_only(members(cp))
        print("self-test pkg_ownership: %d Payload and Bom members, owners and modes equal Apple's productbuild; private members readable by everyone (no 90255 shape)" % len(rows))
    finally: shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--self-test"]: self_test()
    elif a[:1] == ["fixture"] and len(a) in (2, 3): print(fixture(a[1], a[2] if len(a) == 3 else None))
    elif a[:1] == ["dump"] and len(a) == 2:
        rows = members(a[1]); print("\n".join(lines(rows))); print("root-only members: %d" % len(root_only(rows)))
    else: sys.exit(__doc__)
