#!/usr/bin/env python3 -I
"""10.INIX-495: ad hoc sign an app, test bundle or a whole UI-test products layout on Linux with rcodesign (apple-codesign), without Xcode or a Mac. Standard library only.

  python3 -I scripts/xctest/linux_sign.py --rcodesign BIN BUNDLE_OR_PRODUCTS_DIR...
  python3 -I scripts/xctest/linux_sign.py --pack OUT.tar.gz --rcodesign BIN UIProbe.app TVLab.app   # sign copies of several apps, write one deterministic tarball

A products dir (scripts/xctest/uitest_layout.py output) is signed inside out like scripts/xctest/runner_oracle.sh: frameworks and dylibs, the test bundle, the runner, then the
target app. `rcodesign sign` on a bundle already signs its nested bundles, so a lone app or test bundle needs one call. Signing needs no key: no certificate means an ad hoc signature.
"""
import argparse, glob, os, plistlib, shutil, struct, subprocess, sys, tarfile, tempfile

# 10.INIX-508: an ad hoc signature cannot back these entitlements. AMFI kills the process at exec ("The file is adhoc signed but contains restricted entitlements", xpcproxy killed,
# launchd "job spawn failed", exit 137). `codesign --force --deep` starts from no entitlements; rcodesign keeps the old ones, so they are dropped here.
RESTRICTED_EXACT = {"application-identifier", "com.apple.application-identifier", "keychain-access-groups", "com.apple.security.application-groups", "com.apple.developer.team-identifier"}
RESTRICTED_PREFIX = ("com.apple.developer.",)


def restricted(key):
    return key in RESTRICTED_EXACT or key.startswith(RESTRICTED_PREFIX)


def entitlements_of(path):
    """The entitlements plist (dict) in the first embedded signature of a Mach-O file, or None. Reads the XML entitlements blob (magic 0xfade7171) by scanning; no tool needed."""
    d = open(path, "rb").read()
    i = d.find(b"\xfa\xde\x71\x71")
    while i >= 0:
        n = struct.unpack(">I", d[i + 4:i + 8])[0]
        try:
            return plistlib.loads(d[i + 8:i + n])
        except Exception:
            i = d.find(b"\xfa\xde\x71\x71", i + 4)
    return None


def is_macho(path):
    try:
        with open(path, "rb") as f:
            return struct.unpack(">I", f.read(4))[0] in {0xFEEDFACF, 0xCFFAEDFE, 0xCAFEBABE, 0xBEBAFECA}
    except (OSError, struct.error):
        return False


def drop_restricted(rcodesign, root):
    """Re-sign every Mach-O under root whose entitlements hold a restricted key, with those keys removed. Returns the files changed. A later bundle sign keeps the cleaned set."""
    fixed = []
    walk = [(os.path.dirname(root), [], [os.path.basename(root)])] if os.path.isfile(root) else os.walk(root)
    for r, _, fs in walk:
        for f in sorted(fs):
            p = os.path.join(r, f)
            if os.path.islink(p) or not is_macho(p):
                continue
            ent = entitlements_of(p)
            if not ent or not any(restricted(k) for k in ent):
                continue
            clean = {k: v for k, v in ent.items() if not restricted(k)}
            with tempfile.NamedTemporaryFile(suffix=".plist", delete=False) as t:
                plistlib.dump(clean, t)
            try:
                _run([rcodesign, "sign", "-e", t.name, p])
            finally:
                os.unlink(t.name)
            fixed.append(p)
    return fixed


def _run(argv):
    p = subprocess.run(argv, capture_output=True, text=True, timeout=600)
    if p.returncode:
        raise RuntimeError(f"{' '.join(argv[:2])} {argv[-1]}: {p.stderr.strip()[-400:]}")


def sign(rcodesign, path):
    drop_restricted(rcodesign, path)
    _run([rcodesign, "sign", path])


def sign_products(rcodesign, products):
    """Inside out: each runner's Frameworks, its test bundle, the runner, then every other .app in the same configuration folder (the target app)."""
    n = 0
    for d in sorted(glob.glob(os.path.join(products, "*/"))):
        apps = sorted(glob.glob(os.path.join(d, "*.app")))
        for r in (a for a in apps if a.endswith("-Runner.app")):
            base = os.path.join(r, "Contents") if os.path.isdir(os.path.join(r, "Contents")) else r
            for f in sorted(glob.glob(os.path.join(base, "Frameworks/*"))):
                sign(rcodesign, f); n += 1
            for f in sorted(glob.glob(os.path.join(base, "PlugIns/*.xctest"))):
                sign(rcodesign, f); n += 1
            sign(rcodesign, r); n += 1
        for a in (a for a in apps if not a.endswith("-Runner.app")):
            sign(rcodesign, a); n += 1
    return n


def pack(srcs, out):
    """Deterministic gzip tarball of the directories (sorted names, zero owner and time), each at the top level."""
    import gzip
    def flt(ti):
        ti.uid = ti.gid = 0; ti.uname = ti.gname = ""; ti.mtime = 0
        return ti
    with open(out, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0, filename="") as gz, tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as t:
        for src in sorted(srcs):
            for n in sorted([src] + [os.path.join(r, x) for r, ds, fs in os.walk(src) for x in ds + fs]):
                t.add(n, arcname=os.path.relpath(n, os.path.dirname(os.path.abspath(src))), recursive=False, filter=flt)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rcodesign", required=True)
    ap.add_argument("--pack", help="sign copies of the paths and write them to this tarball")
    ap.add_argument("--host-copy", action="append", default=[], help="with --pack: also pack a copy of this app without its PlugIns, named <Name>Host.app, signed on its own (a host app whose seal does not cover the test bundles)")
    ap.add_argument("paths", nargs="*")
    a = ap.parse_args()
    if a.pack:
        T = tempfile.mkdtemp(prefix="inix495-")
        try:
            cs = []
            for p in a.paths:
                c = os.path.join(T, os.path.basename(p.rstrip("/")))
                shutil.copytree(p, c, symlinks=True)
                sign(a.rcodesign, c); cs.append(c)
            for p in a.host_copy:
                n = os.path.basename(p.rstrip("/"))[:-4] + "Host.app"
                c = os.path.join(T, n)
                shutil.copytree(p, c, symlinks=True)
                for pi in (os.path.join(c, "PlugIns"), os.path.join(c, "Contents", "PlugIns")):
                    shutil.rmtree(pi, ignore_errors=True)
                sign(a.rcodesign, c); cs.append(c)
            pack(cs, a.pack)
        finally:
            shutil.rmtree(T, ignore_errors=True)
        print(a.pack)
        return
    for p in a.paths:
        if glob.glob(os.path.join(p, "*/*-Runner.app")):
            print(p, sign_products(a.rcodesign, p), "signed")
        else:
            sign(a.rcodesign, p); print(p, "signed")


if __name__ == "__main__":
    main()
