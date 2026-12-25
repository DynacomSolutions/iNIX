#!/usr/bin/env python3
"""mo-v3vqcw: write untrusted archive entries below one folder. Standard library only.

  Tree(dest)              collect entries: .folder(rel), .file(rel, data, mode), .link(rel, target); then .finish()
  open_zip(path)          a zipfile.ZipFile; a file that is not a readable zip archive is Unsafe
  extract_zip(zf, dest)   write every member of a zipfile.ZipFile with its Unix mode and symlinks

Every file is written before any symlink exists, so no entry can be written through a link of the same archive. A name that is absolute, holds "..",
occurs twice or lies below a symlink is refused. `dest` must be a folder that the caller made for this archive and removes after an error.

  python3 -I scripts/lib/safe_extract.py --self-test
"""
import contextlib, errno, os, shutil, struct, sys, tempfile, zipfile

S_IFMT, S_IFLNK = 0o170000, 0o120000
PATH_MAX, NAME_MAX = 4095, 255  # bytes; Linux creates no longer path, link target or name


class Unsafe(ValueError): pass


class Tree:
    """outside_links: keep a link whose target leaves the folder (a disk image holds Applications -> /Applications). It is still created last.
    A link in a top-level .app must then stay in that .app, as codesign wants it in a bundle, because the checks open the files of the app: a link to
    another folder of the image could reach a link there that leaves the image. A reader of anything else in the result must not follow a link (inside()).

    The links wait in an unlinked file below dest, not in memory: a few kilobytes of an archive can state a gigabyte of link targets."""
    def __init__(self, dest, outside_links=False):
        self.root = os.path.realpath(dest); self.spool = None; self.outside_links = outside_links

    def _path(self, rel):
        parts = rel.split("/")
        if not rel or "\0" in rel or any(p in ("", ".", "..") for p in parts): raise Unsafe(f"unsafe path {rel!r}")
        p = os.path.join(self.root, *parts)
        if len(os.fsencode(p)) > PATH_MAX or any(len(os.fsencode(x)) > NAME_MAX for x in parts): raise Unsafe(f"path too long: {rel[:80]!r}")
        return p

    def room(self, n):
        """Refuse an archive that states more bytes than the disk has free."""
        free = shutil.disk_usage(self.root).free
        if n > free: raise Unsafe(f"the archive holds {n} bytes, and the disk has {free} bytes free")

    def folder(self, rel):
        p = self._path(rel)
        try: os.makedirs(p, exist_ok=True)
        except (FileExistsError, NotADirectoryError): raise Unsafe(f"{rel!r} is both a folder and a file")
        return p

    def file(self, rel, data, mode=0o644):
        """data is bytes, a binary file object or an iterator of bytes."""
        p = self._path(rel)
        if "/" in rel: self.folder(rel.rsplit("/", 1)[0])
        try: f = open(p, "xb")
        except (FileExistsError, IsADirectoryError): raise Unsafe(f"{rel!r} occurs twice")
        with f:
            if isinstance(data, (bytes, bytearray, memoryview)): f.write(data)
            elif hasattr(data, "read"): shutil.copyfileobj(data, f, 1 << 20)
            else: f.writelines(data)
        os.chmod(p, mode)

    def link(self, rel, target):
        self._path(rel); r, t = os.fsencode(rel), os.fsencode(target)
        if not t or b"\0" in t or len(t) > PATH_MAX: raise Unsafe(f"symlink {rel!r} has no usable target")
        if self.spool is None: self.spool = tempfile.TemporaryFile(dir=self.root)
        self.spool.write(struct.pack(">HH", len(r), len(t)) + r + t)

    def _links(self):
        """(rel, target) of every link, in the order of the calls."""
        if self.spool is None: return
        self.spool.seek(0)
        while head := self.spool.read(4):
            n, m = struct.unpack(">HH", head); yield os.fsdecode(self.spool.read(n)), os.fsdecode(self.spool.read(m))

    def finish(self):
        made = 0
        try:
            for rel, target in self._links():
                p = self._path(rel); up = os.path.dirname(p)
                if os.path.realpath(up) != up: raise Unsafe(f"{rel!r} lies below a symlink")
                if "/" in rel: self.folder(rel.rsplit("/", 1)[0])
                try: os.symlink(target, p)
                except FileExistsError: raise Unsafe(f"{rel!r} is both a symlink and another entry, or occurs twice")
                except OSError as e:
                    if e.errno != errno.ENAMETOOLONG: raise
                    raise Unsafe(f"symlink {rel!r} has a target of {len(os.fsencode(target))} bytes, which is too long for this disk")  # XFS takes 1,024
                made += 1
            to = _Targets(self.root)
            for rel, target in self._links():  # with all links in place, so a chain is followed as the system follows it
                top, _, rest = rel.partition("/")
                if self.outside_links: ok = not (rest and top.endswith(".app")) or to.stays(rel, top)
                else: ok = to.stays(rel)
                if not ok: raise Unsafe(f"symlink {rel!r} -> {target!r} leaves the {'app' if self.outside_links else 'archive'} or is a loop")
        except BaseException:  # leave no link of a refused archive
            for (rel, _), _i in zip(self._links(), range(made)): os.unlink(self._path(rel))
            raise
        finally:
            if self.spool is not None: self.spool.close(); self.spool = None


class _Node:
    """One entry of the tree that a link names. to: UNKNOWN (a link not followed yet), BUSY (being followed), None (leaves the tree, or a loop) or (node, depth):
    `depth` missing names below `node`. An entry that is no link leads to itself."""
    __slots__ = ("up", "name", "path", "kids", "to")
    def __init__(self, up, name, path=None): self.up = up; self.name = name; self.path = path; self.kids = None; self.to = (self, 0)


class _Targets:
    """Where the links of one tree lead. Each link is followed once, so the time grows with the size of the links and not with the length of their chains,
    and no target stays in memory. A link that leaves the tree has left it, also when its next names would lead back. A loop leads nowhere and is refused."""
    UNKNOWN, BUSY = "unknown", "busy"

    def __init__(self, root): self.top = _Node(None, "", root)

    def _path(self, n):
        names, m = [], n
        while m.path is None: names.append(m.name); m = m.up
        p = "/".join([m.path, *reversed(names)])
        if len(names) > 64: n.path = p  # so a deep folder is not walked up again; one path for 64 folders or more
        return p

    def _kid(self, n, name):
        """The entry `name` in the folder n, or None when there is none."""
        k = n.kids and n.kids.get(name)
        if k: return k
        try: st = os.lstat(self._path(n) + "/" + name)
        except OSError: return None
        k = _Node(n, name)
        if st.st_mode & S_IFMT == S_IFLNK: k.to = self.UNKNOWN
        if n.kids is None: n.kids = {}
        n.kids[name] = k; return k

    def _follow(self, link):
        """The value of link.to. Not recursive: a chain can have as many links as the archive."""
        stack = [(link, link.up, 0, 0)]
        while stack:
            at, n, depth, pos = stack.pop(); target = os.readlink(self._path(at)); at.to = self.BUSY
            if target.startswith("/"): n = None
            while n is not None and pos <= len(target):
                end = target.find("/", pos); end = len(target) if end < 0 else end; name = target[pos:end]; start, pos = pos, end + 1
                if name in ("", "."): continue
                if name == "..":
                    if depth: depth -= 1
                    else: n = n.up  # None above the tree
                    continue
                k = None if depth else self._kid(n, name)
                if k is None: depth += 1; continue  # a missing name
                if k.to is self.BUSY: n = None; break  # a loop
                if k.to is self.UNKNOWN: stack += [(at, n, depth, start), (k, n, 0, 0)]; break
                n, depth = k.to or (None, 0)
            if at.to is self.BUSY and not (stack and stack[-1][0].to is self.UNKNOWN): at.to = n and (n, depth)
        return link.to

    def stays(self, rel, top=None):
        """Does the link rel lead to a place in the tree, or in its folder `top`?"""
        n = self.top
        for name in rel.split("/"):
            n = self._kid(n, name)
            if n is None: return False
        to = self._follow(n) if n.to is self.UNKNOWN else n.to
        if to is None or top is None: return to is not None
        n = to[0]; want = self._kid(self.top, top)
        while n is not None and n is not want: n = n.up
        return n is not None


def inside(root, rel):
    """True when rel, with every symlink followed, stays in the folder root."""
    root = os.path.realpath(root); real = os.path.realpath(os.path.join(root, rel))
    return real == root or real.startswith(root + os.sep)


def read_file(root, rel):
    """The bytes of a regular file of an extracted tree. A link that leaves the tree is refused, so /dev/zero or a host file is never read."""
    if not inside(root, rel) or not os.path.isfile(os.path.join(root, rel)): raise Unsafe(f"{rel!r} is not a regular file of the archive")
    with open(os.path.join(root, rel), "rb") as f: return f.read()


@contextlib.contextmanager
def _damage(what):
    """Whatever zipfile and its codecs raise for a damaged archive is Unsafe: each codec has its own error, and a bad LZMA header asks for gigabytes.
    An error of the system (no such file, no space left) is not a fault of the archive and stays as it is."""
    try: yield
    except Unsafe: raise
    except Exception as e:
        if isinstance(e, OSError) and e.errno not in (None, errno.EINVAL): raise  # bzip2 sets no errno; a bad offset in the archive gives EINVAL
        raise Unsafe(f"{what}: {type(e).__name__}: {e}") from e


def open_zip(path):
    with _damage("not a readable zip archive"): return zipfile.ZipFile(path)


def extract_zip(zf, dest):
    with _damage("the archive is damaged or not supported"): _extract_zip(zf, dest)


def _extract_zip(zf, dest):
    t = Tree(dest); t.room(sum(i.file_size for i in zf.infolist()))  # zipfile never returns more than file_size for a member
    for i in zf.infolist():
        mode = i.external_attr >> 16
        if i.is_dir(): t.folder(i.filename.rstrip("/"))
        elif mode & S_IFMT == S_IFLNK:
            if i.file_size > PATH_MAX: raise Unsafe(f"symlink {i.filename!r} has a target of {i.file_size} bytes")
            try: t.link(i.filename, zf.read(i).decode())
            except UnicodeDecodeError: raise Unsafe(f"symlink {i.filename!r} has a target that is not UTF-8")
        else:
            with zf.open(i) as src: t.file(i.filename, src, (mode & 0o777) or 0o644)
    t.finish()


def self_test():
    import io, random, time, tracemalloc, warnings
    warnings.simplefilter("ignore")  # zipfile warns about the duplicate names that this test writes
    def build(entries):
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            for name, body, mode in entries:
                i = zipfile.ZipInfo(name); i.create_system = 3; i.external_attr = mode << 16; z.writestr(i, body)
        return zipfile.ZipFile(io.BytesIO(b.getvalue()))
    L, F, X = 0o120777, 0o100644, 0o100755
    top = os.path.realpath(tempfile.mkdtemp(prefix="safe-extract-", dir=os.environ.get("INIX_TEST_TMPDIR") or None))
    try:
        out = os.path.join(top, "outside"); os.mkdir(out); n = 0
        def run(entries):
            nonlocal n
            n += 1; d = os.path.join(top, f"d{n}"); os.mkdir(d); extract_zip(build(entries), d); return d
        d = run([("A.app/V/Current", "B", L), ("A.app/V/B/bin", "x", X), ("A.app/empty/", "", 0o40755), ("A.app/plain", "y", 0o100000)])
        assert os.readlink(d + "/A.app/V/Current") == "B" and os.path.isdir(d + "/A.app/empty")
        assert os.stat(d + "/A.app/V/Current/bin").st_mode & 0o777 == 0o755 and os.stat(d + "/A.app/plain").st_mode & 0o777 == 0o644
        for why, entries in {
            "file below an outside link": [("a/link", out, L), ("a/link/pwned", "x", F)],
            "file before the outside link": [("a/link/pwned", "x", F), ("a/link", out, L)],
            "absolute link": [("a/link", "/etc", L)],
            "relative link outside": [("a/link", "../../x", L)],
            "chained link outside": [("a/b/c/s", "../../..", L), ("e", "a/b/c/s/../x", L)],
            "link below a link": [("a", "b", L), ("a/c", "d", L)],
            "parent path": [("a/../../x", "x", F)], "absolute path": [("/x", "x", F)],
            "duplicate file": [("x", "1", F), ("x", "2", F)], "duplicate link": [("x", "a", L), ("x", "b", L)],
            "file and folder": [("x", "1", F), ("x/y", "2", F)],
            "long link": [("x", "a" * 5000, L)], "long name": [("a" * 300, "x", F)],
        }.items():
            try: run(entries)
            except Unsafe: pass
            else: raise AssertionError(f"accepted: {why}")
            assert os.listdir(out) == [], why
            assert not [x for r, ds, fs in os.walk(os.path.join(top, f"d{n}")) for x in ds + fs if os.path.islink(os.path.join(r, x))], f"left a link: {why}"
        assert sorted(x for x in os.listdir(top) if not x.startswith("d")) == ["outside"], os.listdir(top)
        d = os.path.join(top, "dmg"); os.mkdir(d); t = Tree(d, outside_links=True); t.link("Applications", "/Applications"); t.finish()
        assert os.readlink(d + "/Applications") == "/Applications"
        t = Tree(d, outside_links=True); t.link("A.app/Info.plist", "/dev/zero")
        try: t.finish(); raise AssertionError("accepted: an outside link in a folder of an image")
        except Unsafe: assert not os.path.lexists(d + "/A.app/Info.plist")
        t = Tree(d, outside_links=True); t.link("Extras/Applications", "/Applications"); t.link("A.app/x", "../Extras/Applications")
        try: t.finish(); raise AssertionError("accepted: a link of an app that leaves the image through another link")
        except Unsafe: pass
        t = Tree(d, outside_links=True); os.mkdir(d + "/B.app"); t.link("B.app/Contents", "../Extras/Contents"); t.link("Extras/Contents/Info.plist", "/etc/passwd")
        try: t.finish(); raise AssertionError("accepted: a folder of an app that is a link to another folder of the image")
        except Unsafe: assert os.listdir(d + "/B.app") == []
        t = Tree(d, outside_links=True); t.file("B.app/V/A/x", b""); t.link("B.app/V/Current", "A"); t.link("B.app/x", "V/Current/x"); t.finish(); assert os.path.isfile(d + "/B.app/x")
        t = Tree(d, outside_links=True); t.link("Extras/Applications", "/Applications"); t.finish(); assert os.readlink(d + "/Extras/Applications") == "/Applications"
        z = io.BytesIO()
        with zipfile.ZipFile(z, "w") as w: w.writestr("A.app/x", "y" * 100)
        raw = bytearray(z.getvalue()); raw[raw.find(b"y" * 100)] = 0; bad = os.path.join(top, "d.zip"); os.mkdir(os.path.join(top, "dbad"))
        for body in (b"junk" * 99, b"", bytes(raw)):
            with open(bad, "wb") as f: f.write(body)
            try:
                with open_zip(bad) as w: extract_zip(w, os.path.join(top, "dbad"))
                raise AssertionError("read a damaged zip archive")
            except Unsafe: pass
        # every codec has its own errors: a damaged archive is Unsafe, whatever was hit
        rnd = random.Random(3); methods = [zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED, zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA] + ([zipfile.ZIP_ZSTANDARD] if hasattr(zipfile, "ZIP_ZSTANDARD") else [])
        hits = 0; dz = os.path.join(top, "dfuzz")
        for k in range(1500):
            z = io.BytesIO()
            with zipfile.ZipFile(z, "w", methods[k % len(methods)]) as w: w.writestr("A.app/x", rnd.randbytes(200) + b"y" * 400); w.writestr("A.app/\u00e9", b"q" * 50)
            raw = bytearray(z.getvalue())
            for _ in range(rnd.randint(1, 4)): raw[rnd.randrange(len(raw))] = rnd.randrange(256)
            with open(bad, "wb") as f: f.write(raw)
            os.mkdir(dz)
            try:
                with open_zip(bad) as w: extract_zip(w, dz)
            except Unsafe: hits += 1
            shutil.rmtree(dz)
        assert hits > 700, hits
        try: open_zip(os.path.join(top, "dabsent.zip")); raise AssertionError("opened a file that is not there")
        except FileNotFoundError: pass
        # the links lead where realpath says; only a link that leaves the tree on its way is refused although it comes back
        same = kept = 0
        for k in range(1500):
            dr = os.path.join(top, "drnd"); os.mkdir(dr); names = [f"{rnd.choice('ab')}/{x}" for x in "cdef"] + list("gh"); tr = Tree(dr); tr.file("a/f0", b""); tr.folder("b/k"); links = {}
            for name in names: links[name] = "/".join(rnd.choice(["..", "..", ".", "a", "b", "k", "c", "d", "e", "g", "h", "f0", "no"]) for _ in range(rnd.randint(1, 6)))
            for name, target in links.items(): os.symlink(target, os.path.join(dr, name))
            t2 = _Targets(tr.root)
            for name in links:
                new, old = t2.stays(name), inside(dr, name); same += new == old; kept += new
                assert old or not new, (links, name)
                if new:
                    n, depth = t2._kid(t2._kid(t2.top, name.split("/")[0]), name.split("/")[1]).to if "/" in name else t2._kid(t2.top, name).to
                    real = os.path.realpath(os.path.join(dr, name)); assert t2._path(n) == (real if not depth else "/".join(real.split("/")[:-depth])), (links, name)
            shutil.rmtree(dr)
        assert kept > 3000 and same > 8000, (kept, same)
        # a chain of links that name one another many times takes time for its size only
        dc = os.path.join(top, "dchain"); os.mkdir(dc); tc = Tree(dc); tc.file("d/x", b""); began = time.process_time()
        for k in range(1500): tc.link(f"l{1500 - k}", f"l{1499 - k}/../" * 80 + f"l{1499 - k}" if k < 1499 else "d")
        tc.finish(); took = time.process_time() - began; assert took < 20 and os.path.realpath(dc + "/l2") == os.path.realpath(dc + "/d"), took
        # a target that the disk refuses is a fault of the archive
        real_symlink = os.symlink
        def refuse(*a): raise OSError(errno.ENAMETOOLONG, "File name too long")
        try: os.symlink = refuse; tx = Tree(dc); tx.link("long", "a" * 2300); tx.finish(); raise AssertionError("accepted a target that the disk refused")
        except Unsafe: pass
        finally: os.symlink = real_symlink
        # 20,000 links with long targets and paths are not kept in memory
        dl = os.path.join(top, "dlinks"); os.mkdir(dl); tl = Tree(dl); long = "/".join(["d" * 200] * 15); tracemalloc.start()
        for k in range(20000): tl.link(f"{long}/{k}", "a" * 4000)
        peak = tracemalloc.get_traced_memory()[1]; tracemalloc.stop(); assert peak < 1 << 20 and sum(1 for _ in tl._links()) == 20000 and os.listdir(dl) == [], peak
        os.symlink("/dev/zero", d + "/.DS_Store"); t.file("ok", iter([b"a", b"b"])); assert read_file(d, "ok") == b"ab"
        for call in (lambda: read_file(d, ".DS_Store"), lambda: read_file(d, "Applications"), lambda: t.room(1 << 62)):
            try: call(); raise AssertionError("accepted: a link to a device, a folder or a size above the disk")
            except Unsafe: pass
    finally: shutil.rmtree(top, ignore_errors=True)
    print("ok   safe_extract self-test")


if __name__ == "__main__":
    if sys.argv[1:] != ["--self-test"]: sys.exit(__doc__)
    self_test()
