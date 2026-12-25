#!/usr/bin/env python3
"""Root file system tarball for the rootless offline rebuild (2.INIX-211). No Docker, no root.

  image.py build  --strace LOG [--strace LOG ...] [--exe PATH ...] [--tree DIR ...] --out image.tar --index index.json
  image.py verify --index index.json --scan scan.json      (host_reads of a sandbox run are all image contents)
  image.py missing --index index.json --strace LOG          (failed opens of host paths the image lacks)
  image.py --self-test

`build` collects every host file that a traced run opened (successful absolute `openat`) or executed, outside the run, the
downloads, the data folder, the home tree and the kernel file systems, adds the --exe binaries with their shared libraries
(`ldd`), and writes them with their real directory layout into a tar (symlinks stay symlinks, so /bin -> usr/bin works).
The index records the sha256 of every file. /etc/passwd and /etc/group are synthetic (no host account data); the host
ld.so.cache and resolv.conf are left out (the loader falls back to /usr/lib, and the sandbox has no network).
"""
import argparse, collections, hashlib, io, json, os, re, subprocess, sys, tarfile, tempfile

OPEN = re.compile(r'^\d+\s+openat\([^,]+, "(/[^"]*)", [^)]*\) = (-?\d+)(?: (E[A-Z]+))?')
UNF = re.compile(r'^(\d+)\s+openat\([^,]+, "([^"]*)", .*<unfinished \.\.\.>$')  # strace -f splits an open that another thread interrupts
RES = re.compile(r'^(\d+)\s+<\.\.\. openat resumed>.*\)\s+= (-?\d+)(?: (E[A-Z]+))?')
EXEC = re.compile(r'^\d+\s+execve\("(/[^"]*)", .*\) = 0$')
PSEUDO = ("/proc/", "/sys/", "/dev/", "/run/")
SKIP = {"/etc/passwd", "/etc/group", "/etc/ld.so.cache", "/etc/resolv.conf", "/etc/localtime", "/etc/shadow"}
TOP_LINKS = ("/bin", "/sbin", "/lib", "/lib64", "/usr/sbin")  # usr-merged layout of the build host
PASSWD = "root:x:0:0:root:/root:/bin/bash\nnobody:x:65534:65534:nobody:/:/usr/bin/nologin\n"
GROUP = "root:x:0:\nnobody:x:65534:\n"


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""): h.update(b)
    return h.hexdigest()


def parse(logs, inside):
    """(opened ok, opened with ENOENT, executed) absolute host paths from strace logs."""
    ok, bad, ex = set(), set(), set()
    for log in logs:
        pend = {}
        for line in open(log, errors="replace"):
            m = UNF.match(line)
            if m: pend[m.group(1)] = m.group(2); continue
            m = RES.match(line)
            if m:
                p = pend.pop(m.group(1), "")
                if p.startswith("/"): p = os.path.normpath(p)
                if p.startswith("/") and not p.startswith(PSEUDO) and not any(p.startswith(r) for r in inside):
                    if int(m.group(2)) >= 0: ok.add(p)
                    elif m.group(3) == "ENOENT": bad.add(p)
                continue
            m = OPEN.match(line)
            if m:
                p = os.path.normpath(m.group(1))
                if p.startswith(PSEUDO) or any(p.startswith(r) for r in inside): continue
                if int(m.group(2)) >= 0: ok.add(p)
                elif m.group(3) == "ENOENT": bad.add(p)
                continue
            m = EXEC.match(line.rstrip("\n"))
            if m and not m.group(1).startswith(PSEUDO) and not any(m.group(1).startswith(r) for r in inside): ex.add(os.path.normpath(m.group(1)))
    return ok, bad, ex


def ldd(exe):
    r = subprocess.run(["ldd", exe], capture_output=True, text=True)
    return {m.group(1) for m in re.finditer(r"(?:=>\s+)?(/\S+)\s+\(0x", r.stdout)}


def collect(paths):
    """Expand host paths into tar entries: {arcname: ('file', realpath) | ('link', target) | ('dir', None)}."""
    ent = {}
    for t in TOP_LINKS:
        if os.path.islink(t): ent[t] = ("link", os.readlink(t))
    def add(p, depth=0):
        if depth > 20: return
        d, b = os.path.split(p)
        q = ""
        for c in d.split("/")[1:]:  # symlinked parent directories (/usr/lib64 -> lib) stay symlinks in the image
            q += "/" + c
            if os.path.islink(q): ent[q] = ("link", os.readlink(q)); q = os.path.realpath(q)
        a = os.path.join(os.path.realpath(d), b)  # directory part resolved: leaf link kept as a link
        if os.path.islink(a):
            ent[a] = ("link", os.readlink(a)); add(os.path.normpath(os.path.join(os.path.dirname(a), os.readlink(a))), depth + 1)
        elif os.path.isfile(a): ent[a] = ("file", a)
        elif os.path.isdir(a): ent[a] = ("dir", None)
    for p in sorted(paths): add(p)
    return ent


def tree(root):
    """All files under root except site-packages, test suites and bytecode caches (the Python standard library)."""
    for d, ds, fs in os.walk(root):
        ds[:] = [x for x in ds if x not in ("site-packages", "test", "tests", "__pycache__", "idlelib", "turtledemo", "tkinter")]
        for f in fs: yield os.path.join(d, f)


def build(logs, exes, out, index, inside, trees=()):
    ok, _, ex = parse(logs, inside)
    want = {p for p in ok | ex if p not in SKIP and not p.endswith(".pth")}  # .pth: host site-packages hooks, absent from the image
    for e in exes: want |= {os.path.realpath(e), e} | ldd(os.path.realpath(e))
    for t in trees: want |= set(tree(t))
    ent = collect(want)
    files = {}
    with tarfile.open(out, "w") as tar:
        def meta(n, **kw):
            ti = tarfile.TarInfo(n.lstrip("/")); ti.mtime = 0; ti.uid = ti.gid = 0
            for k, v in kw.items(): setattr(ti, k, v)
            return ti
        for a, (k, v) in sorted(ent.items()):
            if k == "dir": tar.addfile(meta(a, type=tarfile.DIRTYPE, mode=0o755))
            elif k == "link": tar.addfile(meta(a, type=tarfile.SYMTYPE, linkname=v, mode=0o777))
            else:
                st = os.stat(v); ti = meta(a, size=st.st_size, mode=st.st_mode & 0o777, mtime=0)
                with open(v, "rb") as f: tar.addfile(ti, f)
                files[a] = sha(v)
        for n, c in (("/etc/passwd", PASSWD), ("/etc/group", GROUP)):
            b = c.encode(); tar.addfile(meta(n, size=len(b), mode=0o644), io.BytesIO(b)); files[n] = hashlib.sha256(b).hexdigest()
    idx = {"schema": "inix-211-image-index-v1", "files": dict(sorted(files.items())), "links": {a: v for a, (k, v) in sorted(ent.items()) if k == "link"},
           "requested": sorted(want), "tar_sha256": sha(out), "tar_bytes": os.path.getsize(out)}
    json.dump(idx, open(index, "w"), indent=1)
    return idx


def resolve(idx, p):
    """Follow image symlinks the way the kernel would; return the arcname of a file or None."""
    for _ in range(20):
        if p in idx["files"]: return p
        d, b = os.path.split(p)
        for l, t in idx["links"].items():
            if p == l: p = os.path.normpath(os.path.join(os.path.dirname(l), t)); break
            if d == l or d.startswith(l + "/"):
                p = os.path.normpath(os.path.join(os.path.dirname(l), idx["links"][l], os.path.relpath(p, l))); break
        else: return None
    return None


def verify(idx, scan, inside=()):
    """Every host-read path (and its sha256 where the scan has one) is in the image. Returns the list of problems."""
    bad = []
    dirs = {os.path.dirname(f) for f in list(idx["files"]) + list(idx["links"])}  # a directory read is in the image when a file below it is
    for d in list(dirs):
        while d not in ("/", ""): d = os.path.dirname(d); dirs.add(d)
    for bucket, items in scan["host_reads"].items():
        for p, v in items.items():
            if re.match(r"/tmp/TemporaryDirectory\.\w+/", p) or (p + "/").startswith(tuple(inside)) or p in dirs: continue  # Swift scratch on the sandbox tmpfs; the bind-mounted checkout
            a = resolve(idx, p)
            if a is None and p not in idx["requested"]: bad.append((bucket, p, "not in image")); continue
            if a and v.get("sha256") and idx["files"][a] != v["sha256"]: bad.append((bucket, p, "sha256 differs"))
    return bad


def self_test():
    with tempfile.TemporaryDirectory() as t:
        t = os.path.realpath(t); open(f"{t}/a.h", "w").write("x"); os.symlink("a.h", f"{t}/b.h")
        log = f"{t}/s.log"
        open(log, "w").write(f'1 openat(AT_FDCWD, "{t}/b.h", O_RDONLY) = 3\n1 openat(AT_FDCWD, "{t}/nope.h", O_RDONLY) = -1 ENOENT (No such file)\n'
                             f'2 openat(AT_FDCWD, "{t}/u.h", O_RDONLY <unfinished ...>\n2 <... openat resumed>)           = 6\n1 openat(AT_FDCWD, "/proc/self/maps", O_RDONLY) = 4\n1 openat(AT_FDCWD, "/etc/passwd", O_RDONLY) = 5\n')
        os.symlink(t, f"{t}.lnk"); open(f"{t}/d.h", "w").write("y"); open(f"{t}/u.h", "w").write("z")
        open(log, "a").write(f'1 openat(AT_FDCWD, "{t}.lnk/d.h", O_RDONLY) = 3\n')
        idx = build([log], [], f"{t}/i.tar", f"{t}/i.json", ["/nonexistent-root/"])
        names = tarfile.open(f"{t}/i.tar").getnames()
        assert f"{t}/a.h".lstrip("/") in names and f"{t}/b.h".lstrip("/") in names and "etc/passwd" in names, names
        assert "root" in tarfile.open(f"{t}/i.tar").extractfile("etc/passwd").read().decode() and "thomas" not in PASSWD
        assert idx["links"][f"{t}/b.h"] == "a.h" and resolve(idx, f"{t}/b.h") == f"{t}/a.h"
        assert idx["links"][f"{t}.lnk"] == t and f"{t}/d.h" in idx["files"], idx["links"]
        os.remove(f"{t}.lnk"); h = sha(f"{t}/a.h")
        assert verify(idx, {"host_reads": {"headers": {f"{t}/b.h": {"sha256": h}}}}) == []
        assert verify(idx, {"host_reads": {"headers": {f"{t}/c.h": {}, f"{t}/a.h": {"sha256": "0" * 64}}}}) == [("headers", f"{t}/c.h", "not in image"), ("headers", f"{t}/a.h", "sha256 differs")]
        assert verify(idx, {"host_reads": {"other": {t: {}, "/mnt/x/y": {}}}}, ["/mnt/x/"]) == [], "directory read and mounted tree"
        ok, bad, _ = parse([log], ["/nonexistent-root/"])
        assert f"{t}/u.h" in ok and f"{t}/nope.h" in bad and "/proc/self/maps" not in ok
    print("image self-test ok")


if __name__ == "__main__":
    if "--self-test" in sys.argv: self_test(); sys.exit(0)
    ap = argparse.ArgumentParser(); sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build"); b.add_argument("--strace", action="append", required=True); b.add_argument("--exe", action="append", default=[])
    b.add_argument("--tree", action="append", default=[]); b.add_argument("--out", required=True); b.add_argument("--index", required=True); b.add_argument("--inside", action="append", default=["/home/", "/tmp/"])
    v = sub.add_parser("verify"); v.add_argument("--index", required=True); v.add_argument("--scan", required=True); v.add_argument("--checkout", default=os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../..")) + "/")
    m = sub.add_parser("missing"); m.add_argument("--index", required=True); m.add_argument("--strace", action="append", required=True); m.add_argument("--inside", action="append", default=["/home/", "/tmp/"])
    a = ap.parse_args()
    if a.cmd == "build":
        i = build(a.strace, a.exe, a.out, a.index, a.inside, a.tree); print(f"{len(i['files'])} files, {i['tar_bytes']} bytes, sha256 {i['tar_sha256']}")
    elif a.cmd == "verify":
        bad = verify(json.load(open(a.index)), json.load(open(a.scan)), [a.checkout, os.path.expanduser("~") + "/"])  # both are bwrap mounts (checkout bind, tmpfs home)
        for x in bad: print(*x)
        print(f"{len(bad)} host reads outside the image"); sys.exit(1 if bad else 0)
    else:
        idx = json.load(open(a.index)); _, bad, _ = parse(a.strace, a.inside)
        miss = sorted(p for p in bad if os.path.lexists(p) and resolve(idx, p) is None and p not in idx["requested"])
        print("\n".join(miss)); print(f"{len(miss)} paths exist on the host and are absent from the image")
