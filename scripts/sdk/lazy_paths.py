#!/usr/bin/env python3
"""4.INIX-608: extract named platform paths (not SDKs) of an Xcode release from its public Cirrus tart image, without reassembling the disk.

  python3 -I scripts/sdk/lazy_paths.py extract --pin NAME --out DIR PATH [PATH ...]   (PATH relative to Xcode.app/Contents/Developer/Platforms)
  python3 -I scripts/sdk/lazy_paths.py --self-test

Uses lazy_sdks.py (layer reader) and apfs_extract.py as they are. Writes DIR/<PATH> and DIR/SHA256SUMS (relative path, sha256 of every file).
A PATH that is not in the image is an error. Needs pyfsapfs and pyliblzfse (INIX_PYDEPS).
"""
import hashlib, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path += [os.environ["INIX_PYDEPS"]] if os.environ.get("INIX_PYDEPS") else []


def sums(root):
    out = []
    for d, _, fs in os.walk(root):
        for f in fs:
            p = os.path.join(d, f)
            if f != "SHA256SUMS" and not os.path.islink(p):
                out.append("%s  %s" % (hashlib.sha256(open(p, "rb").read()).hexdigest(), os.path.relpath(p, root)))
    return sorted(out, key=lambda l: l[66:])


def extract(pin, out, paths):
    import lazy_sdks as L, apfs_extract as A, xcode_images, pyfsapfs
    L.PIN = xcode_images.PINS[pin]
    app = L.PIN.get("app") or "Xcode_27.app"
    reg = L.Registry(); disk = L.LazyDisk(reg.blob, reg.manifest(), 6)
    c = pyfsapfs.container(); c.open_file_object(A.Slice(disk, *A.gpt_container(disk)))
    vol = next(c.get_volume(i) for i in range(c.number_of_volumes) if c.get_volume(i).name == L.VOLUME)
    prefix = f"/Applications/{app}/Contents/Developer/Platforms"
    files = []
    for p in paths:
        e = vol.get_file_entry_by_path(f"{prefix}/{p}")
        if e is None: raise SystemExit(f"{p} is not in {app} of {pin}")
        files += A.collect_tree(e, p, out)
    n = A.write_files(files, ordered=True)
    open(os.path.join(out, "SHA256SUMS"), "w").write("\n".join(sums(out)) + "\n")
    return {"pin": pin, "app": app, "paths": paths, "files": n, "bytes_downloaded": reg.down}


def self_test():
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        os.makedirs(os.path.join(t, "a/b")); open(os.path.join(t, "a/b/x"), "wb").write(b"x")
        os.symlink("b/x", os.path.join(t, "a/l"))
        s = sums(t)
        assert s == [hashlib.sha256(b"x").hexdigest() + "  a/b/x"], s
    print("lazy_paths self-test: ok")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--self-test"]: self_test()
    elif a[:1] == ["extract"] and "--pin" in a and "--out" in a:
        pin, out = a[a.index("--pin") + 1], a[a.index("--out") + 1]
        rest = [x for i, x in enumerate(a[1:], 1) if x not in ("--pin", "--out") and a[i - 1] not in ("--pin", "--out")]
        print(json.dumps(extract(pin, out, rest)))
    else: sys.exit(__doc__)
