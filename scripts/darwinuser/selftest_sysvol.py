#!/usr/bin/env python3
"""14.INIX-814: bundles() of sysvol.py links Frameworks in an umbrella framework (python3 -I selftest_sysvol.py [SYSVOL.py]; under a second, exits 1 on a failure).

A fake cache .map file lists ApplicationServices.framework with the sub-framework ATS.framework under Versions/A/Frameworks, and a plain
framework without sub-frameworks. A fake volume serves their Info.plist files. Expected: ApplicationServices.framework/Frameworks is a link to
Versions/Current/Frameworks, it resolves to a directory, the sub-framework skeleton is in it, and the plain framework gets no Frameworks link.
The optional argument is another copy of sysvol.py (used to show that the test fails on the code before the fix)."""
import importlib.util, os, shutil, struct, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(HERE, "sysvol.py")
AS = "/System/Library/Frameworks/ApplicationServices.framework"
ATS = AS + "/Versions/A/Frameworks/ATS.framework"
PLAIN = "/System/Library/Frameworks/Plain.framework"

class FakeVol:
    plists = {AS + "/Versions/A/Resources/Info.plist": b"as", ATS + "/Versions/A/Resources/Info.plist": b"ats", PLAIN + "/Versions/A/Resources/Info.plist": b"pl"}
    def lookup(s, p): return p
    def fs(s, i, n): return [(0, struct.pack("<80xH", 0o040755))]  # a directory, not a link
    def xattrs(s, i): return {}
    def get(s, p):
        if p in s.plists: return s.plists[p]
        raise KeyError(p)

def main():
    spec = importlib.util.spec_from_file_location("sysvol_under_test", SRC); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    base = os.environ.get("TMPDIR") or tempfile.gettempdir(); os.makedirs(base, exist_ok=True)
    root = tempfile.mkdtemp(prefix="selftest-sysvol-", dir=base); bad = []
    try:
        os.makedirs(root + "/System/Library/dyld")
        open(root + "/System/Library/dyld/dyld_shared_cache_arm64e.map", "w").write("\n".join([AS + "/Versions/A/ApplicationServices", ATS + "/Versions/A/ATS", PLAIN + "/Versions/A/Plain"]) + "\n/System/Library/Frameworks/X.framework/x\n")
        m.bundles(FakeVol(), root)
        l = root + AS + "/Frameworks"
        if not os.path.islink(l): bad.append("ApplicationServices.framework/Frameworks is not a link")
        elif os.readlink(l) != "Versions/Current/Frameworks": bad.append("link target is " + os.readlink(l))
        elif not os.path.isdir(l): bad.append("Frameworks does not resolve to a directory")
        elif not os.path.isfile(l + "/ATS.framework/Versions/A/Resources/Info.plist"): bad.append("ATS.framework not reachable through Frameworks")
        if os.path.lexists(root + PLAIN + "/Frameworks"): bad.append("plain framework got a Frameworks link")
    finally: shutil.rmtree(root)
    sys_txt = os.path.join(HERE, "root", "system.txt")
    rows = [ln.split("\t") for ln in open(sys_txt).read().splitlines() if ln.strip()]
    for r in rows:
        if r[0] == "get" and len(r) != 3: bad.append(f"system.txt malformed get line: {r!r}")
        elif r[0] == "tree" and len(r) < 3: bad.append(f"system.txt malformed tree line: {r!r}")
    if ["get", "/usr/bin/ditto", "$ROOT/usr/bin/ditto"] not in rows:
        bad.append("system.txt lacks get\\t/usr/bin/ditto\\t$ROOT/usr/bin/ditto")
    print("selftest_sysvol: " + ("FAIL: " + "; ".join(bad) if bad else "PASS")); sys.exit(1 if bad else 0)
main()
