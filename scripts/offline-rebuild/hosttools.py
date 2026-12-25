#!/usr/bin/env python3
"""Pin and confine the host executables of the offline build (2.INIX-113).

  hosttools.py build  --list host-tools.txt --out DIR [--extra NAME=PATH ...] [--pins pins.json]
  hosttools.py verify --pins pins.json          (current host binaries still match the pins)
  hosttools.py --self-test

`build` links every listed name into DIR (the only host directory on the build PATH) and records the resolved path and the
sha256 of the real file. --extra entries (NAME=PATH, from the input manifest) are linked first and override a host tool of
the same name (for example dsymutil from LLVM 23.1.3). Names missing on the host are listed, not fatal.
"""
import argparse, hashlib, json, os, shutil, subprocess, sys, tempfile


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""): h.update(b)
    return h.hexdigest()


def names(path):
    return [n for l in open(path) for n in l.split("#")[0].split()]


def version(p):
    try:
        r = subprocess.run([p, "--version"], capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
        return (r.stdout or r.stderr).splitlines()[0][:120] if r.returncode == 0 and (r.stdout or r.stderr) else ""
    except Exception: return ""


def build(listfile, out, extra, search=None):
    os.makedirs(out, exist_ok=True); pins = {}; missing = []
    for e in extra:
        n, p = e.split("=", 1); pins[n] = {"source": "manifest", "path": p, "sha256": sha(p)}
    for n in names(listfile):
        if n in pins: continue
        p = shutil.which(n, path=search)
        if not p: missing.append(n); continue
        r = os.path.realpath(p); pins[n] = {"source": "host", "path": p, "real": r, "sha256": sha(r), "version": version(r) if n in ("git", "cmake", "make", "gcc", "python3", "pkg-config") else ""}
    for n, v in pins.items():
        d = os.path.join(out, n)
        if os.path.lexists(d): os.remove(d)
        os.symlink(v["path"], d)  # keep the invoked name: busybox-style multi-call tools and gcc driver names depend on argv[0]
    return {"schema": "host-tools-v1", "tools": dict(sorted(pins.items())), "missing_on_host": missing}


def verify(pins):
    bad = [n for n, v in pins["tools"].items() if v["source"] == "host" and (not os.path.exists(v["path"]) or sha(os.path.realpath(v["path"])) != v["sha256"])]
    return bad


def self_test():
    with tempfile.TemporaryDirectory() as t:
        l = os.path.join(t, "l.txt"); open(l, "w").write("# c\nsh nosuchtool-xyz  # trailing\n")
        x = os.path.join(t, "x"); open(x, "w").write("x")
        p = build(l, os.path.join(t, "bin"), [f"dsymutil={x}"])
        assert p["missing_on_host"] == ["nosuchtool-xyz"] and set(p["tools"]) == {"dsymutil", "sh"}, p
        assert os.path.realpath(os.path.join(t, "bin", "dsymutil")) == os.path.realpath(x)
        assert verify(p) == []
        p["tools"]["sh"]["sha256"] = "0" * 64
        assert verify(p) == ["sh"]
    print("hosttools self-test ok")


if __name__ == "__main__":
    if "--self-test" in sys.argv: self_test(); sys.exit(0)
    ap = argparse.ArgumentParser(); sp = ap.add_subparsers(dest="cmd", required=True)
    b = sp.add_parser("build"); b.add_argument("--list", required=True); b.add_argument("--out", required=True); b.add_argument("--extra", nargs="*", default=[]); b.add_argument("--pins")
    v = sp.add_parser("verify"); v.add_argument("--pins", required=True)
    a = ap.parse_args()
    if a.cmd == "build":
        r = build(a.list, a.out, a.extra)
        if a.pins: json.dump(r, open(a.pins, "w"), indent=1)
        print(f"linked {len(r['tools'])} tools, missing on host: {r['missing_on_host']}")
    else:
        bad = verify(json.load(open(a.pins))); print("verify:", "ok" if not bad else f"changed {bad}"); sys.exit(1 if bad else 0)
