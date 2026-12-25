#!/usr/bin/env python3
"""INIX-433: content hash of a pinned-toolchain folder, for toolchains.lock.

  python3 -I toolchain_tree.py hash DIR            print "<sha256> <files> <bytes>"
  python3 -I toolchain_tree.py lock ROOT ITEM...   write the lock JSON (stdout) for ROOT/ITEM
  python3 -I toolchain_tree.py get LOCK ITEM       print the tree sha256 of ITEM from the lock
  python3 -I toolchain_tree.py --self-test

Left out, at most two levels down: Wine prefixes (prefix, prefix-*) and *.lock files, which cells create and rewrite (metal-wine-cache). tar in
toolchains-inputs.sh excludes the same names.
The hash covers sorted relative paths, file contents (symlinks by target) and the executable bit, so a restored folder compares equal.
"""
import hashlib, json, os, sys, tempfile


def tree(root):
    h, n, size = hashlib.sha256(), 0, 0
    skip = lambda r: r.count("/") < 2 and (r.rsplit("/", 1)[-1].endswith(".lock") or r.rsplit("/", 1)[-1] == "prefix" or r.rsplit("/", 1)[-1].startswith("prefix-"))
    for d, ds, fs in os.walk(root):
        ds[:] = sorted(x for x in ds if not skip(os.path.relpath(os.path.join(d, x), root)))
        for f in sorted(fs + [x for x in ds if os.path.islink(os.path.join(d, x))]):
            p = os.path.join(d, f); r = os.path.relpath(p, root)
            if skip(r): continue
            if os.path.islink(p): v = "L:" + os.readlink(p)
            else:
                fh = hashlib.sha256()
                with open(p, "rb") as fp:
                    for c in iter(lambda: fp.read(1 << 20), b""): fh.update(c)
                v = fh.hexdigest() + (":x" if os.stat(p).st_mode & 0o111 else ""); size += os.path.getsize(p)
            h.update(f"{r}\0{v}\n".encode()); n += 1
    return h.hexdigest(), n, size


def self_test():
    with tempfile.TemporaryDirectory() as t:
        os.makedirs(t + "/a/b"); open(t + "/a/b/f", "w").write("x"); os.symlink("b/f", t + "/a/l")
        h1 = tree(t + "/a"); assert h1[1] == 2
        os.makedirs(t + "/a/b/prefix-x"); open(t + "/a/b/prefix-x/f", "w").write("y"); open(t + "/a/z.lock", "w").write("y"); assert tree(t + "/a") == h1
        os.chmod(t + "/a/b/f", 0o755); assert tree(t + "/a")[0] != h1[0]
    print("self-test ok")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--self-test"]: self_test()
    elif a[:1] == ["hash"]: print(*tree(a[1]))
    elif a[:1] == ["lock"]: print(json.dumps({i: dict(zip(("tree_sha256", "files", "bytes"), tree(os.path.join(a[1], i)))) for i in a[2:]}, indent=1, sort_keys=True))
    elif a[:1] == ["get"]: print(json.load(open(a[1]))[a[2]]["tree_sha256"][:32])
    else: sys.exit(__doc__)
