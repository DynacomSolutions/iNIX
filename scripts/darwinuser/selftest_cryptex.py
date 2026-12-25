#!/usr/bin/env python3
"""14.INIX-814 G2: mkroot.py cryptex and cryptex_check.sh on a fake cryptex volume, no Apple bytes (python3 -I selftest_cryptex.py [MKROOT.py]; a few seconds, exits 1 on a failure).

A fake volume holds WebKit.framework with the 6 XPC services (Info.plist, an executable, a non-executable resource), the Versions/Current and
framework links, and one more framework the list does not name. A list names WebKit.framework and a path the volume lacks. Expected: the files land under
ROOT/System/Cryptexes/OS, the executable bit and the links are kept, the unnamed framework is left out, the missing path is skipped (no failure), a second
run changes nothing, the link ROOT/System/Library/Frameworks/WebKit.framework of a root resolves into the tree, and cryptex_check.sh passes on it. On a
root without the tree (the layout before 14.INIX-814) cryptex_check.sh fails, and so does a root whose services lack their executables.
The optional argument is another copy of mkroot.py (used to show that the test fails on the code before the change)."""
import importlib.util, os, shutil, struct, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(HERE, "mkroot.py")
SERVICES = ["GPU", "Networking", "WebContent", "WebContent.CaptivePortal", "WebContent.Development", "WebContent.EnhancedSecurity"]
WK = "/System/Library/Frameworks/WebKit.framework"

def fake_tree():
    t = {WK: "d", "/System/Library/Frameworks/Other.framework": "d", WK + "/Versions": "d", WK + "/Versions/A": "d", WK + "/Versions/A/XPCServices": "d",
         WK + "/Versions/Current": ("l", "A"), WK + "/XPCServices": ("l", "Versions/Current/XPCServices"), WK + "/Versions/A/WebKit": ("f", 0o755, b"\xcf\xfa\xed\xfe wk"),
         "/System/Library/Frameworks/Other.framework/Other": ("f", 0o755, b"other")}
    for s in SERVICES:
        x = WK + "/Versions/A/XPCServices/com.apple.WebKit.%s.xpc/Contents" % s
        t[os.path.dirname(x)] = "d"; t[x] = "d"; t[x + "/MacOS"] = "d"; t[x + "/_CodeSignature"] = "d"
        t[x + "/Info.plist"] = ("f", 0o644, b"plist " + s.encode()); t[x + "/MacOS/com.apple.WebKit.%s" % s] = ("f", 0o755, b"\xcf\xfa\xed\xfe " + s.encode())
        t[x + "/_CodeSignature/CodeResources"] = ("f", 0o644, b"sig")
    return t

class FakeVol:
    def __init__(s, f, name=None): s.t = fake_tree()
    def lookup(s, p):
        if p not in s.t: raise KeyError(p)
        return p
    def entries(s, i):
        out = {}
        for p, v in s.t.items():
            if os.path.dirname(p) == i: out[os.path.basename(p)] = (p, 4 if v == "d" else 10 if v[0] == "l" else 8)
        return out
    def xattrs(s, c): return {"com.apple.fs.symlink": b"\0\0\0\0" + s.t[c][1].encode() + b"\0"}
    def fs(s, c, typ): return [(0, b"\0" * 80 + struct.pack("<H", s.t[c][1]))]
    def get(s, p, c=None): return s.t[c or p][2]

def main():
    sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "sdk"))
    import sysvol; sysvol.Vol = FakeVol
    spec = importlib.util.spec_from_file_location("mkroot_under_test", SRC); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    base = os.environ.get("TMPDIR") or tempfile.gettempdir(); os.makedirs(base, exist_ok=True)
    work = tempfile.mkdtemp(prefix="selftest-cryptex-", dir=base); bad = []
    def check(ok, what):
        print(("ok   " if ok else "FAIL ") + what)
        if not ok: bad.append(what)
    def chk(root): return subprocess.run(["sh", os.path.join(HERE, "cryptex_check.sh"), root], capture_output=True, text=True)
    try:
        lst = work + "/cryptex.txt"; open(lst, "w").write("# a comment\n" + WK + "\n\n/System/Library/Missing.framework  # not in the volume\n")
        dmg = work + "/os.dmg"; open(dmg, "wb").write(b"x")
        root = work + "/root"; os.makedirs(root + "/System/Library/Frameworks")
        os.symlink("../../../System/Cryptexes/OS" + WK, root + WK)   # the link of the real root, as the dyld cache bundles step makes it
        before = chk(root); check(before.returncode == 1 and "lacks" in before.stderr, "cryptex_check.sh fails on a root without the cryptex tree")
        m.cryptex(dmg, root, lst)
        c = root + "/System/Cryptexes/OS"
        exe = c + WK + "/Versions/A/XPCServices/com.apple.WebKit.GPU.xpc/Contents/MacOS/com.apple.WebKit.GPU"
        check(os.path.isfile(exe) and os.access(exe, os.X_OK), "a service executable lands with its executable bit")
        check(not os.access(c + WK + "/Versions/A/XPCServices/com.apple.WebKit.GPU.xpc/Contents/Info.plist", os.X_OK), "Info.plist is not executable")
        check(os.path.isfile(c + WK + "/Versions/A/XPCServices/com.apple.WebKit.WebContent.xpc/Contents/_CodeSignature/CodeResources"), "_CodeSignature is copied")
        check(os.readlink(c + WK + "/Versions/Current") == "A" and os.readlink(c + WK + "/XPCServices") == "Versions/Current/XPCServices", "symbolic links are kept")
        check(not os.path.exists(c + "/System/Library/Frameworks/Other.framework"), "a framework outside the list is left out")
        check(os.path.isfile(root + WK + "/Versions/A/XPCServices/com.apple.WebKit.Networking.xpc/Contents/Info.plist"), "the root's WebKit.framework link resolves into the tree")
        r = chk(root); check(r.returncode == 0 and "6 XPC services" in r.stderr, "cryptex_check.sh passes on the extracted root")
        def snap(): return sorted((os.path.join(d, f), os.lstat(os.path.join(d, f)).st_mtime_ns) for d, _, fs in os.walk(c) for f in fs)
        s1 = snap(); m.cryptex(dmg, root, lst)
        check(s1 == snap(), "a second run changes nothing")
        os.chmod(exe, 0o644)
        r = chk(root); check(r.returncode == 1 and "com.apple.WebKit.GPU.xpc" in r.stderr, "cryptex_check.sh fails when a service executable is not executable")
        try: m.cryptex_paths("relative/path\n"); check(False, "a relative path in the list is refused")
        except SystemExit: check(True, "a relative path in the list is refused")
    finally: shutil.rmtree(work, ignore_errors=True)
    if bad: sys.exit("selftest_cryptex: %d failed" % len(bad))
    print("selftest_cryptex: all passed")

if __name__ == "__main__": main()
