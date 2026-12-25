#!/usr/bin/env python3
"""Offline self-test for the XPC service, loadable plug-in and login item bundle kinds (INIX-165): positives, standalone checks and negative mutants.

  python3 -I selftest165.py
Scratch goes under $INIX_TEST_TMPDIR (default: the system temporary directory) and is removed afterwards.
"""
import os, plistlib, shutil, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import make_macho
from assemble import assemble
from check import check

T = tempfile.mkdtemp(prefix="inix165-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
SDK = {"canonical": "macosx27.0", "version": "27.0"}; APP = "uk.co.dynacom.inix.demo"
n = [0]

def exe(ftype=2):
    n[0] += 1; f = os.path.join(T, f"bin{n[0]}"); open(f, "wb").write(make_macho("macosx", ["/usr/lib/libSystem.B.dylib"], (), (14, 0), ftype=ftype)); return f

def spec(kind, name, suffix, **kw):
    return dict(kind=kind, platform="macosx", name=name, bundle_id=f"{APP}.{suffix}", min_os="14.0", sdk=SDK, executable=exe(8 if kind == "bundle" else 2), **kw)

def full():
    return dict(kind="app", platform="macosx", name="Demo", bundle_id=APP, min_os="14.0", sdk=SDK, executable=exe(),
                xpc_services=[spec("xpc", "Svc", "svc", info={"XPCService": {"ServiceType": "Application"}})],
                bundles=[spec("bundle", "Plug", "plug", info={"NSPrincipalClass": "Plug"})],
                login_items=[spec("loginitem", "Agent", "agent", info={"LSUIElement": True})])

def build(s, tag):
    out = os.path.join(T, tag); shutil.rmtree(out, ignore_errors=True); os.makedirs(out); return assemble(s, out)

def failed(path, **kw): return [k for k, v in check(path, **kw).items() if not v]

fails = []
def expect(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond: fails.append(msg)

def edit(path, fn):
    d = plistlib.load(open(path, "rb")); fn(d); plistlib.dump(d, open(path, "wb"), fmt=plistlib.FMT_XML)

try:
    app = build(full(), "ok"); f = failed(app)
    expect(not f, f"app with XPC service, plug-in and login item passes ({len(check(app))} checks)" + (f": {f[:3]}" if f else ""))
    expect(plistlib.load(open(app + "/Contents/XPCServices/Svc.xpc/Contents/Info.plist", "rb"))["CFBundlePackageType"] == "XPC!", "xpc package type is XPC!")
    expect(plistlib.load(open(app + "/Contents/PlugIns/Plug.bundle/Contents/Info.plist", "rb"))["CFBundlePackageType"] == "BNDL" and not os.path.exists(app + "/Contents/PlugIns/Plug.bundle/Contents/PkgInfo"), "plug-in is BNDL without PkgInfo")
    expect(open(app + "/Contents/Library/LoginItems/Agent.app/Contents/PkgInfo").read() == "APPL????", "login item is an app with PkgInfo")
    s = full(); s["xpc_services"][0].pop("info"); a2 = build(s, "defxpc")
    expect(plistlib.load(open(a2 + "/Contents/XPCServices/Svc.xpc/Contents/Info.plist", "rb"))["XPCService"] == {"ServiceType": "Application"} and not failed(a2), "xpc without info gets a default XPCService")
    for key in ("xpc_services", "bundles", "login_items"):
        expect(not failed(build(full()[key][0], "solo-" + key)), f"{key[:-1] if key != 'bundles' else 'bundle'} alone passes")

    # assemble refusals
    def refuses(label, s):
        try: assemble(s, os.path.join(T, "bad")); expect(False, f"assemble rejects {label}")
        except ValueError: expect(True, f"assemble rejects {label}")
    s = full(); s["platform"] = "iphoneos"; s["xpc_services"] = []; s["bundles"] = []; s["login_items"] = []; s["sdk"] = {"canonical": "iphoneos27.0", "version": "27.0"}; s["min_os"] = "17.0"
    s["xpc_services"] = [full()["xpc_services"][0]]; refuses("an XPC service in an iOS app", s)
    refuses("an xpc on iOS", dict(full()["xpc_services"][0], platform="iphoneos", sdk={"canonical": "iphoneos27.0", "version": "27.0"}))
    s = full(); s["bundles"] = [full()["xpc_services"][0]]; refuses("an xpc under bundles", s)
    s = full(); s["xpc_services"][0]["xpc_services"] = [full()["xpc_services"][0]]; refuses("an xpc inside an xpc", s)
    s = full(); s["kind"] = "appex"; refuses("an XPC service in an appex", s)

    # mutants
    mv = lambda a, b: (lambda app: (os.makedirs(os.path.dirname(f"{app}/{b}"), exist_ok=True), shutil.move(f"{app}/{a}", f"{app}/{b}")))
    inf = lambda sub, fn: (lambda app: edit(f"{app}/{sub}/Contents/Info.plist", fn))
    X, P, L = "Contents/XPCServices/Svc.xpc", "Contents/PlugIns/Plug.bundle", "Contents/Library/LoginItems/Agent.app"
    def setk(**kv): return lambda d: d.update(kv)
    def drop(k): return lambda d: d.pop(k)
    M = [
        ("xpc in PlugIns", mv(X, "Contents/PlugIns/Svc.xpc"), "sits in"),
        ("xpc in Frameworks", mv(X, "Contents/Frameworks/Svc.xpc"), "sits in"),
        ("plug-in in XPCServices", mv(P, "Contents/XPCServices/Plug.bundle"), "sits in"),
        ("plug-in in Frameworks", mv(P, "Contents/Frameworks/Plug.bundle"), "sits in"),
        ("login item in PlugIns", mv(L, "Contents/PlugIns/Agent.app"), "sits in"),
        ("xpc package type APPL", inf(X, setk(CFBundlePackageType="APPL")), "CFBundlePackageType"),
        ("plug-in package type XPC!", inf(P, setk(CFBundlePackageType="XPC!")), "CFBundlePackageType"),
        ("xpc without XPCService", inf(X, drop("XPCService")), "XPCService"),
        ("xpc with a bad ServiceType", inf(X, setk(XPCService={"ServiceType": "Daemon"})), "XPCService"),
        ("login item that is not an agent", inf(L, setk(LSUIElement=False)), "agent"),
        ("plug-in executable is MH_EXECUTE", lambda app: open(f"{app}/{P}/Contents/MacOS/Plug", "wb").write(make_macho("macosx", minos=(14, 0), ftype=2)), "MH_BUNDLE"),
        ("xpc executable is MH_BUNDLE", lambda app: open(f"{app}/{X}/Contents/MacOS/Svc", "wb").write(make_macho("macosx", minos=(14, 0), ftype=8)), "MH_BUNDLE"),
        ("xpc id outside the host namespace", inf(X, setk(CFBundleIdentifier="com.other.svc")), "extends the host"),
        ("plug-in id duplicates the host", inf(P, setk(CFBundleIdentifier=APP)), "unique"),
        ("xpc flat layout", lambda app: (shutil.move(f"{app}/{X}/Contents/Info.plist", f"{app}/{X}/Info.plist")), "Info.plist at Contents/Info.plist"),
        ("login item without PkgInfo", lambda app: os.remove(f"{app}/{L}/Contents/PkgInfo"), "PkgInfo"),
    ]
    for label, fn, want in M:
        a = build(full(), "mut"); fn(a); f = failed(a)
        good = bool(f) if want is None else any(want in x for x in f)
        expect(good, f"mutant rejected: {label}" + ("" if good else f" (expected '{want}', failed: {f[:3]})"))
    # A data bundle in Resources is not a plug-in.
    a = build(full(), "data"); shutil.copytree(f"{a}/{P}", f"{a}/Contents/Resources/Data.bundle"); expect(not failed(a), "a .bundle in Resources is not treated as a plug-in")
finally:
    shutil.rmtree(T, ignore_errors=True)
print(f"{len(fails)} failures"); sys.exit(1 if fails else 0)
