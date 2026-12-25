#!/usr/bin/env python3 -I
"""Fixture and comparison for 3.INIX-228: the nested-code seal of the codesign stand-in against Apple's codesign.

  seal_fixture.py build --llvm DIR --out DIR   unsigned iOS-layout app (Frameworks/Fw.framework, PlugIns/Ext.appex, Frameworks/libswiftCore.dylib) -> OUT/unsigned.zip
  seal_fixture.py sign --out DIR               the stand-in signs OUT/unsigned.zip nested code first, then the app (what Swift Build does) -> OUT/standin.zip   (needs INIX_RCODESIGN)
  seal_fixture.py compare LOG                  read the log of vm_codesign_seal.sh and print the differences between the Apple-signed and the stand-in-signed CodeResources
  seal_fixture.py --self-test
"""
import json, os, plistlib, re, subprocess, sys, tempfile, zipfile
HERE = os.path.dirname(os.path.realpath(__file__))
STANDIN = os.path.join(HERE, "..", "swiftbuild", "standins", "codesign.py")
NESTED = ["Frameworks/Fw.framework", "PlugIns/Ext.appex", "Frameworks/libswiftCore.dylib"]  # signing order: nested code first


def run(*a, **k):
    r = subprocess.run([str(x) for x in a], capture_output=True, text=True, **k)
    if r.returncode: raise SystemExit(f"seal_fixture: {' '.join(map(str, a))}\n{r.stdout}{r.stderr}")


def pack(src, zpath):
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for d, ds, fs in sorted(os.walk(src)):
            ds.sort()
            for f in sorted(fs):
                p = os.path.join(d, f); i = zipfile.ZipInfo(os.path.relpath(p, src), (2026, 1, 1, 0, 0, 0)); i.external_attr = (os.stat(p).st_mode & 0o777) << 16
                z.writestr(i, open(p, "rb").read(), zipfile.ZIP_DEFLATED)


def unpack(zpath, dst):
    with zipfile.ZipFile(zpath) as z:
        for i in z.infolist():
            z.extract(i, dst); os.chmod(os.path.join(dst, i.filename), (i.external_attr >> 16) or 0o644)


def info(name, ident, ptype, exe):
    return plistlib.dumps({"CFBundleIdentifier": ident, "CFBundleExecutable": exe, "CFBundleName": name, "CFBundlePackageType": ptype, "CFBundleVersion": "1", "CFBundleShortVersionString": "1.0",
                           "CFBundleSupportedPlatforms": ["iPhoneOS"], "MinimumOSVersion": "17.0"} | ({"NSExtension": {"NSExtensionPointIdentifier": "com.apple.widget-extension"}} if ptype == "XPC!" else {}))


def build(llvm, out):
    os.makedirs(out, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="seal-", dir=out) as w:
        s = f"{w}/f.s"; open(s, "w").write("\t.text\n\t.globl _fx\n_fx:\n\tret\n")
        run(f"{llvm}/clang", "-target", "arm64-apple-ios17.0", "-c", s, "-o", s + ".o")
        def link(path, *extra):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            run(f"{llvm}/ld64.lld", "-arch", "arm64", "-platform_version", "ios", "17.0", "17.0", "-o", path, s + ".o", "-undefined", "dynamic_lookup", *extra); os.chmod(path, 0o755)
        app = f"{w}/App.app"; os.makedirs(app)
        for rel, kind, ident, ptype, exe in (("", "exe", "org.inix.seal", "APPL", "App"), ("Frameworks/Fw.framework", "dylib", "org.inix.seal.Fw", "FMWK", "Fw"), ("PlugIns/Ext.appex", "exe", "org.inix.seal.Ext", "XPC!", "Ext")):
            d = f"{app}/{rel}" if rel else app; os.makedirs(d, exist_ok=True)
            link(f"{d}/{exe}", *(["-dylib", "-install_name", f"@rpath/{exe}.framework/{exe}"] if kind == "dylib" else ["-e", "_fx"]))
            open(f"{d}/Info.plist", "wb").write(info(exe, ident, ptype, exe))
        link(f"{app}/Frameworks/libswiftCore.dylib", "-dylib", "-install_name", "@rpath/libswiftCore.dylib")
        open(f"{app}/data.txt", "w").write("resource\n")
        pack(w, f"{out}/unsigned.zip")


def sign(out):
    with tempfile.TemporaryDirectory(prefix="seal-", dir=out) as w:
        unpack(f"{out}/unsigned.zip", w)
        for p in NESTED + [""]:
            run(sys.executable, "-I", STANDIN, "--force", "--sign", "-", "--timestamp=none", f"{w}/App.app/{p}".rstrip("/"))
        pack(w, f"{out}/standin.zip")


def files(cr):
    """CodeResources plist -> {path: kind}: kind is 'cdhash' (nested code entry), 'hash2' (file by hash) or 'symlink', 'optional' is ignored."""
    return {k: ("cdhash" if "cdhash" in v else "hash2" if "hash2" in v else "symlink" if "symlink" in v else "other") for k, v in cr.get("files2", {}).items()}


def diff(a, b):
    return [f"{k}: Apple {a.get(k)}, stand-in {b.get(k)}" for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)]


def compare(text):
    """Log blocks `##### NAME` with a `=====CR-BEGIN=====` ... `=====CR-END=====` XML plist each -> differences."""
    crs = {m[1]: plistlib.loads(m[2].encode()) for m in re.finditer(r"##### (\S+)\n=====CR-BEGIN=====\n(.*?)=====CR-END=====", text, re.S)}
    if not {"apple", "standin"} <= set(crs): raise SystemExit(f"REJECT: need CodeResources blocks apple and standin, got {sorted(crs)}")
    return {"apple": files(crs["apple"]), "standin": files(crs["standin"]), "differences": diff(files(crs["apple"]), files(crs["standin"])),
            "requirement_keys": {n: sorted({k for v in c.get("files2", {}).values() for k in v if k not in ("hash2", "cdhash", "optional", "symlink")} | {k for v in c.get("files2", {}).values() for k in v if k == "requirement"}) for n, c in crs.items()}}


def self_test():
    cr = lambda d: f"##### {d[0]}\n=====CR-BEGIN=====\n" + plistlib.dumps({"files2": d[1]}).decode() + "=====CR-END=====\n"
    t = cr(("apple", {"Frameworks/Fw.framework": {"cdhash": b"x", "requirement": "r"}, "data.txt": {"hash2": b"y"}})) + cr(("standin", {"Frameworks/Fw.framework/Fw": {"hash2": b"z"}, "data.txt": {"hash2": b"y"}}))
    r = compare(t); assert r["differences"] == ["Frameworks/Fw.framework: Apple cdhash, stand-in None", "Frameworks/Fw.framework/Fw: Apple None, stand-in hash2"], r
    assert compare(t.replace("data.txt", "d2"))["differences"][0].startswith("Frameworks"), "renamed"
    try: compare("nothing")
    except SystemExit: pass
    else: raise AssertionError("empty log accepted")
    print("seal_fixture self-test ok")


if __name__ == "__main__":
    a = sys.argv[1:]; arg = lambda n: a[a.index(n) + 1]
    if a == ["--self-test"]: self_test()
    elif a[:1] == ["build"]: build(arg("--llvm"), arg("--out"))
    elif a[:1] == ["sign"]: sign(arg("--out"))
    elif a[:1] == ["compare"]: print(json.dumps(compare(open(a[1]).read()), indent=1))
    else: sys.exit(__doc__)
