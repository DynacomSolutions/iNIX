#!/usr/bin/env python3 -I
"""Offline self-test for verify.py (INIX-032): a synthetic macOS bundle passes, and each required property, removed, is rejected. Standard library only.

  python3 -I scripts/macos-lab/selftest.py
The bundle is assembled by the INIX-022 assembler around structurally valid thin arm64 Mach-O files (load commands only) with synthetic ad hoc signatures.
Scratch goes under $INIX_TEST_TMPDIR (default: the system temporary directory) and is removed afterwards.
"""
import hashlib, os, plistlib, shutil, struct, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "bundle")]
from assemble import assemble
from common import make_fat, make_macho
import embed
import verify as V
from verify import ARCHS, CS_ADHOC, CS_RUNTIME, LINKED, PRODUCTS, verify

REPO = os.path.join(HERE, "..", "..")
RES = os.path.join(REPO, "examples/macos-lab/Resources")
T = tempfile.mkdtemp(prefix="inix032-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
CPU = {"arm64": (0x100000C, 0), "x86_64": (0x1000007, 3)}
fails, count = [], [0]


def expect(cond, msg):
    count[0] += 1
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def with_sig(thin, flags, ents):
    """Insert LC_CODE_SIGNATURE and append a SuperBlob with a CodeDirectory (flags, identifier) and an entitlements blob."""
    ncmds, size = struct.unpack("<2I", thin[16:24])
    body = thin[32:32 + size] + struct.pack("<4I", 0x1D, 16, 0, 0)  # dataoff and size patched below
    tail = thin[32 + size:]
    ident = b"uk.co.dynacom.inix.test\0"
    cd = struct.pack(">8I", 0xFADE0C02, 32 + len(ident), 0x20400, flags, 0, 32, 0, 0) + ident
    eb = struct.pack(">2I", 0xFADE7171, 8 + len(ents)) + ents if ents is not None else b""
    base = 12 + 8 * (2 if eb else 1)
    idx = struct.pack(">2I", 0, base) + (struct.pack(">2I", 5, base + len(cd)) if eb else b"")
    sb = struct.pack(">3I", 0xFADE0CC0, base + len(cd) + len(eb), 2 if eb else 1) + idx + cd + eb
    dataoff = 32 + len(body) + len(tail)
    body = body[:-8] + struct.pack("<2I", dataoff, len(sb))
    return thin[:16] + struct.pack("<2I", ncmds + 1, size + 16) + thin[24:32] + body + tail + sb


def fat(platform="macosx", ftype=2, deps=(), extra=b"", sig=None, archs=ARCHS, minos=(27, 0), sdk=(27, 0)):
    thin = []
    for a in archs:
        t = make_macho(platform, deps=list(deps) + ["/usr/lib/libSystem.B.dylib"], minos=minos, sdk=sdk, ftype=ftype, cpu=CPU[a]) + extra
        thin.append(with_sig(t, sig[0], sig[1]) if sig else t)
    return thin[0] if len(thin) == 1 else make_fat(thin)


def ents_bytes(d):
    return plistlib.dumps(d, fmt=plistlib.FMT_XML)


sys.path.insert(0, os.path.join(REPO, "scripts", "appletools"))
import metal as _metal, msl as _msl

_LAB_METAL = open(os.path.join(REPO, "examples/macos-lab/Resources/Lab.metal")).read()
_SYNTH_LIBS = {}


def _compile_mlib(src, platform, name="Lab.metal", os_ver=None):
    key = (src, platform, name, os_ver)
    if key not in _SYNTH_LIBS:
        if os_ver is not None:
            saved = dict(_metal.PLATFORM[platform])
            patched = dict(saved, osver=os_ver, triple=saved["triple"].replace("26.0.0", f"{os_ver}.0.0"))
            _metal.PLATFORM[platform] = patched
            try:
                _, data = _msl.compile_library_native(src, platform, name)
            finally:
                _metal.PLATFORM[platform] = saved
        else:
            _, data = _msl.compile_library_native(src, platform, name)
        p = os.path.join(T, f"synth-{len(_SYNTH_LIBS)}.metallib")
        open(p, "wb").write(data)
        _SYNTH_LIBS[key] = p
    return _SYNTH_LIBS[key]


MLIB = _compile_mlib(_LAB_METAL, "macosx27", os_ver=27)


def build(tag, info=None, ents_dir=RES, sign=None, where=None, archs=ARCHS, nib=True, platform="macosx", lib=None, **kw):
    """sign: None (unsigned) or {"flags": int, "override": {entitlements file name: dict}}."""
    d = os.path.join(T, tag); os.makedirs(d)
    files = {k: os.path.join(RES, v) for k, v in PRODUCTS.items()}
    def exe(name, rel, **fk):
        sg = None
        if sign:
            e = (sign.get("override") or {}).get(PRODUCTS.get(rel)) or plistlib.load(open(files[rel], "rb")) if rel in files else None
            if "appid" in sign: e = {**(e or {}), "application-identifier": sign["appid"]}
            sg = (sign["flags"], None if rel in sign.get("no_ents", ()) else ents_bytes(e if e is not None else {}))
        p = os.path.join(d, name); open(p, "wb").write(fat(sig=sg, archs=archs, **fk)); return p
    main = exe("MacLab", "Contents/MacOS/MacLab", platform=platform, deps=[f"/System/Library/Frameworks/{n}.framework/Versions/A/{n}" for n in LINKED],
               extra=b"\0startAccessingSecurityScopedResource\0NSURLSession\0")
    ex = {"xpc": exe("xpc", "Contents/XPCServices/LabXPCService.xpc/Contents/MacOS/LabXPCService"),
          "loginitem": exe("li", "Contents/Library/LoginItems/LabLoginItem.app/Contents/MacOS/LabLoginItem"),
          "plugin": exe("pl", "plugin", ftype=8)}
    tool = os.path.join(d, "lab-helper"); shutil.copy2(exe("tool", "Contents/Helpers/lab-helper"), tool); os.chmod(tool, 0o755)
    nb = os.path.join(d, "MainMenu.nib"); open(nb, "wb").write(b"NIBArchive" + b"\0" * 20)
    ml = os.path.join(d, "default.metallib")
    if lib != "none": shutil.copy(lib or MLIB, ml)
    spec = dict(kind="app", platform="macosx", name="MacLab", bundle_id=embed.APP_ID, min_os="27.0", sdk={"canonical": "macosx27.0", "version": "27.0"}, executable=main,
                partial_plists=[os.path.join(RES, "Info.plist")], privacy=os.path.join(RES, "PrivacyInfo.xcprivacy"), resources=([nb] if nib else []) + ([ml] if lib != "none" else []), helpers=[tool], info=info or {})
    app = embed.build_app(spec, d, ex, where)
    if sign:
        os.makedirs(os.path.join(app, "Contents/_CodeSignature"), exist_ok=True)
        seal = {f"Resources/{n}": {"hash2": hashlib.sha256(open(os.path.join(app, "Contents/Resources", n), "rb").read()).digest()} for n in ("MainMenu.nib", "PrivacyInfo.xcprivacy") if nib or n != "MainMenu.nib"}
        plistlib.dump({"files2": seal}, open(os.path.join(app, "Contents/_CodeSignature/CodeResources"), "wb"))
    return app


def failed(app, **kw):
    kw.setdefault("ents_dir", RES)
    return [k for k, v in verify(app, **kw).items() if not v]


def ents_dir_with(tag, name, mutate):
    d = os.path.join(T, tag); shutil.copytree(RES, d)
    e = plistlib.load(open(os.path.join(d, name), "rb")); mutate(e); plistlib.dump(e, open(os.path.join(d, name), "wb"))
    return d


def rejects(label, want, app, **kw):
    f = failed(app, **kw)
    expect(any(want in k for k in f), f"{label} is rejected ({want})" + ("" if any(want in k for k in f) else f": got {f[:3]}"))


try:
    good = build("good"); f = failed(good)
    expect(not f, f"unsigned bundle passes ({len(verify(good, ents_dir=RES))} checks)" + (f": {f[:3]}" if f else ""))
    expect(any("code signature present" in k for k in failed(good, require_signed=True)), "an unsigned bundle fails --require-signed")
    real = V.adhoc.verify  # adhoc.py needs real rcodesign signatures and has its own self-test; here it is stubbed to accept
    V.adhoc.verify = lambda app, name, rc: {"slices": 1, "pages": 3, "nested": {}}
    signed = build("signed", sign={"flags": CS_ADHOC | CS_RUNTIME}); f = failed(signed, require_signed=True, rcodesign="x")
    expect(not f, f"ad hoc, hardened-runtime bundle passes ({len(verify(signed, ents_dir=RES, require_signed=True, rcodesign='x'))} checks)" + (f": {f[:3]}" if f else ""))
    # 3.INIX-223: Swift Build's application-identifier (the signature's own identifier) is accepted on every product; any other value is not.
    ident = "uk.co.dynacom.inix.test"
    sw = build("swbuild", sign={"flags": CS_ADHOC | CS_RUNTIME, "appid": ident}); f = failed(sw, require_signed=True, rcodesign="x")
    expect(not f, "bundle whose entitlements carry application-identifier = its identifier passes" + (f": {f[:3]}" if f else ""))
    rejects("application-identifier with a team prefix", "signing map", build("appid-team", sign={"flags": CS_ADHOC | CS_RUNTIME, "appid": "TEAM1234." + ident}), require_signed=True, rcodesign="x")
    rejects("application-identifier of another product", "signing map", build("appid-other", sign={"flags": CS_ADHOC | CS_RUNTIME, "appid": "uk.co.dynacom.other"}), require_signed=True, rcodesign="x")
    expect(V.adhoc_entitlements({"application-identifier": "a", "k": 1}, "a") == {"k": 1} and V.adhoc_entitlements({"application-identifier": "a"}, "b") == {"application-identifier": "a"}
           and V.adhoc_entitlements({"application-identifier": "a", "k": 1}, "a-" + "5" * 40) == {"k": 1}
           and V.adhoc_entitlements({"application-identifier": "a"}, "ab-" + "5" * 40) == {"application-identifier": "a"} and V.adhoc_entitlements({"application-identifier": "a"}, None) == {"application-identifier": "a"}, "adhoc_entitlements drops only the key equal to the identifier")
    _other_metal = _LAB_METAL.replace("lab_fill", "other_fill").replace("lab_vertex", "other_vertex")
    rejects("no default.metallib", "default.metallib present", build("no-metallib", lib="none"))
    rejects("an iOS library in the macOS bundle", "OS byte", build("ios-metallib", lib=_compile_mlib(_LAB_METAL, "iphoneos27")))
    rejects("a library for another deployment target", "OS version", build("old-metallib", lib=_compile_mlib(_LAB_METAL, "macosx27", os_ver=14)))
    rejects("a library without the lab's functions", "function list", build("other-functions", lib=_compile_mlib(_other_metal, "macosx27", "Other.metal")))
    rejects("signature without the hardened-runtime flag", "ad hoc and hardened runtime flags", build("no-runtime", sign={"flags": CS_ADHOC}))
    rejects("signature without the ad hoc flag", "ad hoc and hardened runtime flags", build("no-adhoc", sign={"flags": CS_RUNTIME}))
    ov = {"App.entitlements": {"com.apple.security.app-sandbox": True}}
    rejects("embedded entitlements that differ from the committed file", "embeds the committed entitlements", build("ents-differ", sign={"flags": CS_ADHOC | CS_RUNTIME, "override": ov}))
    # Embedded entitlements are what counts once signed: a signature without the bookmark entitlement is rejected even though the file is right.
    rejects("signed without the bookmark entitlement", "no files.bookmarks entitlement", build("signed-nobm", sign={"flags": CS_ADHOC | CS_RUNTIME, "override": ov}))
    tampered = build("tampered", sign={"flags": CS_ADHOC | CS_RUNTIME})
    open(f"{tampered}/Contents/Resources/MainMenu.nib", "ab").write(b"x")
    rejects("a sealed resource changed after signing", "sealed file changed: Resources/MainMenu.nib", tampered)
    rejects("a nested tool signed without any entitlements blob", "signature embeds entitlements", build("no-ents", sign={"flags": CS_ADHOC | CS_RUNTIME, "no_ents": ("Contents/Helpers/lab-helper",)}))
    # adhoc.py (3.INIX-193): called on a signed bundle; a fake rcodesign has no signature to give, so it rejects. The accepting side is stubbed (adhoc.py has its own self-test).
    V.adhoc.verify = real
    rejects("adhoc.py rejection of a signed bundle", "adhoc.py rejects the bundle: ", signed, rcodesign=lambda args: (1, b"", "Error: no code signature"))
    rejects("signed bundle with no rcodesign under --require-signed", "adhoc.py ran", signed, require_signed=True)
    expect(not any("adhoc.py" in k for k in failed(signed)), "no rcodesign and no --require-signed: adhoc.py is skipped")
    V.adhoc.verify = lambda app, name, rc: {"slices": 1, "pages": 3, "nested": {}}
    try:
        rejects("tamper run with an rcodesign that cannot run", "adhoc_tamper.py: every tampered copy is rejected", signed, rcodesign="/nonexistent/rcodesign", tamper_work=os.path.join(T, "tw"))
    finally:
        V.adhoc.verify = real
    # Entitlement files.
    A = "App.entitlements"
    for label, want, mut in (
            ("missing app-sandbox", "app-sandbox is not true", lambda e: e.pop("com.apple.security.app-sandbox")),
            ("missing bookmark entitlement", "no files.bookmarks entitlement", lambda e: e.pop("com.apple.security.files.bookmarks.app-scope")),
            ("missing user-selected files entitlement", "no files.user-selected entitlement", lambda e: e.pop("com.apple.security.files.user-selected.read-write")),
            ("missing network.client", "network.client is not true", lambda e: e.pop("com.apple.security.network.client")),
            ("profile-gated keychain-access-groups without a profile", "signing map: entitlement keychain-access-groups (Keychain Sharing) not granted", lambda e: e.update({"keychain-access-groups": ["T.x"]})),
            ("unknown entitlement key", "signing map: unknown entitlement com.apple.foo", lambda e: e.update({"com.apple.foo": True}))):
        rejects(label, want, good, ents_dir=ents_dir_with("e-" + label.split()[1], A, mut))
    rejects("tool without com.apple.security.inherit", "inherit missing on the inheriting tool", good, ents_dir=ents_dir_with("e-tool", "Tool.entitlements", lambda e: e.pop("com.apple.security.inherit")))
    rejects("tool with its own sandbox keys beside inherit", "is not allowed beside com.apple.security.inherit", good, ents_dir=ents_dir_with("e-tool2", "Tool.entitlements", lambda e: e.update({"com.apple.security.network.client": True})))
    rejects("XPC service without the sandbox", "app-sandbox is not true", good, ents_dir=ents_dir_with("e-xpc", "XPCService.entitlements", lambda e: e.pop("com.apple.security.app-sandbox")))
    # Layout.
    rejects("XPC service in Contents/Resources", "sits in Contents/XPCServices", build("xpc-wrong", where=("Contents/Resources", "Contents/Library/LoginItems", "Contents/PlugIns")))
    rejects("login item in Contents/Helpers", "sits in Contents/Library/LoginItems", build("li-wrong", where=("Contents/XPCServices", "Contents/Helpers", "Contents/PlugIns")))
    rejects("plug-in in Contents/Resources", "sits in Contents/PlugIns", build("pl-wrong", where=("Contents/XPCServices", "Contents/Library/LoginItems", "Contents/Resources")))
    rejects("XPC service in Contents/PlugIns", "sits in Contents/XPCServices", build("xpc-wrong2", where=("Contents/PlugIns", "Contents/Library/LoginItems", "Contents/PlugIns")))
    rejects("missing nib", "MainMenu.nib is a NIBArchive", build("no-nib", nib=False))
    # Mach-O.
    rejects("x86_64 slice added (arm64 macOS only, 10.INIX-939)", "slices are", build("x86", archs=("arm64", "x86_64")))
    rejects("x86_64-only slice", "slices are", build("x86only", archs=("x86_64",)))
    rejects("iOS platform in the main executable", "LC_BUILD_VERSION platform macos", build("ios-exe", platform="iphoneos"))
    rejects("minos 99.0", "minos 99.0", good, minos="99.0")
    rejects("sdk 26.0", "sdk 26.0", good, sdk="26.0")
    # Info.plist.
    def drop(app, key):
        p = f"{app}/Contents/Info.plist"; i = plistlib.load(open(p, "rb")); i.pop(key); plistlib.dump(i, open(p, "wb"), fmt=plistlib.FMT_XML); return app
    rejects("no document types", "lists at least two document types", drop(build("m1"), "CFBundleDocumentTypes"))
    rejects("UTI not exported", "every UTI is exported", drop(build("m2"), "UTExportedTypeDeclarations"))
    rejects("no LSMinimumSystemVersion", "LSMinimumSystemVersion", drop(build("m3"), "LSMinimumSystemVersion"))
    rejects("no NSPrincipalClass", "NSPrincipalClass", drop(build("m4"), "NSPrincipalClass"))
    # Flat (iOS-style) layout.
    flat = build("flat")
    for n in os.listdir(f"{flat}/Contents"):
        shutil.move(f"{flat}/Contents/{n}", f"{flat}/{n}")
    os.rmdir(f"{flat}/Contents")
    rejects("flat, iOS-style layout", "Contents/Info.plist exists", flat)
finally:
    shutil.rmtree(T, ignore_errors=True)
print(f"{len(fails)} failed of {count[0]}" if fails else f"self-test passed ({count[0]} assertions)")
sys.exit(1 if fails else 0)
