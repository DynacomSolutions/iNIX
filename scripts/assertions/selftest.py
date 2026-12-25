#!/usr/bin/env python3
"""Offline self-test for assertlib.py (10.INIX-052): a good iOS bundle passes every assertion, and each negative fixture is rejected for its own reason.

  python3 -I selftest.py
Negatives: wrong platform, wrong architecture, wrong minos, missing dylib dependency, missing privacy manifest, wrong extension set, corrupted Mach-O (bundle and IPA), tampered signature.
Scratch goes under $INIX_TEST_TMPDIR (default: the system temporary directory) and is removed afterwards.
"""
import hashlib, os, plistlib, shutil, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import assertlib
sys.path[:0] = [os.path.join(HERE, "../bundle")]
from assemble import assemble, make_ipa
from common import make_macho
import adhoc

T = tempfile.mkdtemp(prefix="inix052-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
SDK = {"canonical": "iphoneos27.0", "version": "27.0"}
fails = []

def expect(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond: fails.append(msg)

def reasons(res): return [k for k, v in res.items() if not v]

def write(name, data):
    p = os.path.join(T, name); open(p, "wb").write(data); return p

def app(tag, deps=(), privacy=True, cpu=(0x100000c, 0), minos=(17, 0), ext=True):
    """An iOS app with a framework Core, an extension and (optionally) a privacy manifest."""
    fid = "@rpath/Core.framework/Core"; rp = ["@executable_path/Frameworks"]
    mk = lambda n, **k: write(f"{tag}-{n}", make_macho("iphoneos", minos=minos, cpu=cpu, **k))
    s = dict(kind="app", platform="iphoneos", name="Demo", bundle_id="uk.co.dynacom.inix.demo", min_os="%d.%d" % minos, sdk=SDK, executable=mk("exe", deps=[fid, "/usr/lib/libSystem.B.dylib", *deps], rpaths=rp),
             frameworks=[dict(kind="framework", platform="iphoneos", name="Core", bundle_id="uk.co.dynacom.inix.core", min_os="%d.%d" % minos, sdk=SDK, executable=mk("core", dylib_id=fid, ftype=6))])
    if privacy: s["privacy"] = write(f"{tag}.xcprivacy", plistlib.dumps({"NSPrivacyTracking": False}))
    if ext: s["plugins"] = [dict(kind="appex", platform="iphoneos", name="Widget", bundle_id="uk.co.dynacom.inix.demo.widget", min_os="%d.%d" % minos, sdk=SDK, info={"NSExtension": {"NSExtensionPointIdentifier": "com.apple.widgetkit-extension"}}, executable=mk("wx", deps=[fid], rpaths=["@executable_path/Frameworks", "@executable_path/../../Frameworks"]))]
    out = os.path.join(T, tag); os.makedirs(out); return assemble(s, out)

def expect_reject(res, needle, msg):
    bad = reasons(res); expect(bool(bad) and any(needle in b for b in bad), f"{msg} -> {bad[:2]}")

try:
    good = app("good"); EXT = {"com.apple.widgetkit-extension"}
    exe = good + "/Demo"
    r = assertlib.bundle(good, platform="iphoneos", privacy=True, extensions=EXT); expect(not reasons(r), f"good bundle passes ({len(r)} checks)")
    r = assertlib.binary(exe, platform="iphoneos", arch="arm64", minos="17.0", sdk="27.0", filetype=2, deps=["@rpath/Core.framework/Core"], no_deps=["/usr/lib/libMissing.dylib"]); expect(not reasons(r) and len(r) == 8, f"good binary passes ({len(r)} checks)")
    # wrong platform, arch, minos
    expect_reject(assertlib.binary(exe, platform="appletvos"), "platform appletvos", "binary built for iOS rejected as tvOS")
    expect_reject(assertlib.bundle(good, platform="macosx"), "Info.plist at", "iOS bundle rejected as macOS")
    expect_reject(assertlib.binary(exe, arch="x86_64"), "architecture x86_64", "arm64 binary rejected as x86_64")
    x86 = app("x86", cpu=(0x1000007, 3)); expect_reject(assertlib.binary(x86 + "/Demo", arch="arm64"), "architecture arm64", "x86_64 binary rejected as arm64")
    expect_reject(assertlib.binary(exe, minos="18.0"), "minos 18.0", "minos 17.0 rejected as 18.0")
    expect_reject(assertlib.binary(exe, sdk="26.0"), "sdk 26.0", "sdk 27.0 rejected as 26.0")
    odd = app("odd-minos"); p = odd + "/Info.plist"; i = plistlib.load(open(p, "rb")); i["MinimumOSVersion"] = "16.0"; plistlib.dump(i, open(p, "wb"))
    expect_reject(assertlib.bundle(odd), "(lowest slice) equals the Info.plist minimum", "Mach-O minos differing from MinimumOSVersion rejected")
    # missing dylib dependency
    expect_reject(assertlib.binary(exe, deps=["@rpath/Missing.framework/Missing"]), "links @rpath/Missing", "required dependency absent rejected")
    nodep = app("nodep", deps=["@rpath/Missing.framework/Missing"]); expect_reject(assertlib.bundle(nodep), "every non-system dependency resolves", "unresolvable dependency rejected")
    expect_reject(assertlib.binary(exe, no_deps=["/usr/lib/libSystem.B.dylib"]), "does not link", "forbidden dependency present rejected")
    # missing privacy manifest, wrong extensions
    nopriv = app("nopriv", privacy=False); expect_reject(assertlib.bundle(nopriv, privacy=True), "PrivacyInfo.xcprivacy", "missing privacy manifest rejected")
    expect(not reasons(assertlib.bundle(nopriv)), "missing privacy manifest tolerated when not required")
    expect_reject(assertlib.bundle(good, extensions={"com.apple.share-services"}), "embedded extension points", "wrong extension point rejected")
    expect_reject(assertlib.bundle(app("noext", ext=False), extensions=EXT), "embedded extension points", "missing extension rejected")
    # corrupted Mach-O: bad magic, truncated load commands, empty file, corrupted IPA
    raw = open(exe, "rb").read()
    expect_reject(assertlib.binary(write("bad-magic", b"\0\0\0\0" + raw[4:])), "readable Mach-O", "bad magic rejected")
    expect_reject(assertlib.binary(write("trunc", raw[:40])), "readable Mach-O", "truncated load commands rejected")
    expect_reject(assertlib.binary(write("empty", b"")), "readable Mach-O", "empty file rejected")
    bad = app("corrupt"); open(bad + "/Demo", "wb").write(raw[:40]); expect_reject(assertlib.bundle(bad), "readable", "bundle with a truncated executable rejected")
    ipa = os.path.join(T, "good.ipa"); make_ipa(good, ipa); expect(not reasons(assertlib.bundle(ipa, privacy=True, extensions=EXT)), "good IPA passes")
    cp = write("corrupt.ipa", open(ipa, "rb").read()[:200]); expect_reject(assertlib.bundle(cp), "readable", "truncated IPA rejected")
    # tampered signature: a fake rcodesign over a registry of signed-time digests; adhoc.verify reads the real bytes
    sha = lambda b: hashlib.sha256(b).hexdigest(); db = {}
    def fake(args):
        cd = db.get(args[-1])
        if cd is None: return 1, b"", "Error: no code signature"
        if args[1] == "code-directory-raw": return 0, repr(sorted(cd.items())).encode(), ""
        return 0, ("CodeDirectoryBlob {\n flags: CodeSignatureFlags(\n  ADHOC,\n ),\n code_limit: %d,\n digest_type: Sha256,\n page_size: 4096,\n code_digests: [\n%s ],\n special_digests: {\n%s }\n}\n"
                   % (cd["limit"], "".join(f"  {h},\n" for h in cd["pages"]), "".join(f"  {k} ({i}): {v},\n" for i, (k, v) in enumerate(cd["special"].items())))).encode(), ""
    def signed(tag):
        a = os.path.join(T, tag, "S.app"); os.makedirs(a + "/_CodeSignature"); e = a + "/S"; open(e, "wb").write(make_macho("iphoneos") + bytes(range(256)) * 20)
        plistlib.dump({"CFBundleExecutable": "S"}, open(a + "/Info.plist", "wb")); open(a + "/r.dat", "wb").write(b"res")
        cr = a + "/_CodeSignature/CodeResources"
        plistlib.dump({"files2": {"r.dat": {"hash2": hashlib.sha256(b"res").digest()}}, "rules2": {"^.*": True, "^Info\\.plist$": {"omit": True, "weight": 20.0}}}, open(cr, "wb"))
        d = open(e, "rb").read(); db[e] = {"adhoc": True, "limit": len(d), "pages": [sha(d[j:j + 4096]) for j in range(0, len(d), 4096)], "special": {"Info": sha(open(a + "/Info.plist", "rb").read()), "Resources": sha(open(cr, "rb").read())}}
        return a
    s = signed("s-ok"); expect(not reasons(assertlib.signature(s, fake)), "signed bundle verifies")
    s = signed("s-exe"); d = bytearray(open(s + "/S", "rb").read()); d[300] ^= 1; open(s + "/S", "wb").write(bytes(d)); expect_reject(assertlib.signature(s, fake), "executable pages differ", "tampered executable rejected")
    s = signed("s-res"); open(s + "/r.dat", "ab").write(b"x"); expect_reject(assertlib.signature(s, fake), "sealed file changed", "tampered resource rejected")
    s = signed("s-info"); open(s + "/Info.plist", "ab").write(b" "); expect_reject(assertlib.signature(s, fake), "Info slot differs", "tampered Info.plist rejected")
    s = signed("s-extra"); open(s + "/extra", "w").write("x"); expect_reject(assertlib.signature(s, fake), "not sealed", "unsealed added file rejected")
    s = signed("s-none"); db.pop(s + "/S"); expect_reject(assertlib.signature(s, fake), "no code signature", "unsigned executable rejected")
    s = signed("s-corrupt"); open(s + "/S", "wb").write(b"junk"); expect_reject(assertlib.signature(s, fake), "not a Mach-O", "corrupted signed executable rejected")
    # lab walker
    import cli
    root = os.path.join(T, "lab"); shutil.copytree(good, root + "/out/t/Demo.app", symlinks=True); shutil.copytree(bad, root + "/out/t/mut-x/Demo.app")
    expect(not reasons(cli.lab(root, None)), "lab walker passes good bundles and skips mut-* mutants")
    shutil.copytree(bad, root + "/out/u/Demo.app"); expect_reject(cli.lab(root, None), "readable", "lab walker rejects a corrupted lab output")
    expect_reject(cli.lab(os.path.join(T, "empty"), None), "at least one bundle", "lab walker rejects an empty root")
    # 10.INIX-260: declared lab expectations
    spec = {"Demo.app": {"platform": "iphoneos", "privacy": True, "extensions": sorted(EXT), "executables": {"Demo": {"platform": "iphoneos", "archs": ["arm64"]}}}}
    ex = lambda **k: {"Demo.app": {**spec["Demo.app"], **k}}
    r2 = os.path.join(T, "lab2"); shutil.copytree(good, r2 + "/Demo.app", symlinks=True)
    expect(not reasons(cli.lab(r2, None, spec)), "declared expectation holds on the good lab")
    expect_reject(cli.lab(r2, None, ex(executables={"Demo": {"platform": "iphoneos", "archs": ["x86_64"]}})), "architecture x86_64", "declared architecture absent from the lab rejected")
    expect_reject(cli.lab(r2, None, ex(executables={"Demo": {"platform": "appletvos", "archs": ["arm64"]}})), "platform", "declared platform differing from the lab rejected")
    expect_reject(cli.lab(r2, None, ex(extensions=["com.apple.share-services"])), "embedded extension points", "declared extension point absent rejected")
    shutil.copytree(nopriv, T + "/lab3/Demo.app"); expect_reject(cli.lab(T + "/lab3", None, spec), "PrivacyInfo.xcprivacy", "declared privacy manifest missing rejected")
    shutil.copytree(good, T + "/lab4/signed/Demo.app", symlinks=True); expect_reject(cli.lab(T + "/lab4", None, spec), "carries a _CodeSignature", "unsigned bundle under signed/ rejected")
finally: shutil.rmtree(T, ignore_errors=True)
print("FAILED: " + ", ".join(fails) if fails else "self-test ok"); sys.exit(1 if fails else 0)
