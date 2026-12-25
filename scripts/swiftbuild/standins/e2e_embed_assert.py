#!/usr/bin/env python3 -I
"""Assert the 3.INIX-190 result for one cell of e2e_embed.sh: an iOS app with an embedded Swift framework (Fw) and app extension (Ext) built by `swbuild build`.

  e2e_embed_assert.py --log BUILD.log --products DIR --dev DEVELOPER_DIR --rcodesign BIN --toolchain TC --work DIR [--async app,fw,ext] [--json OUT]
--async names the targets built with -DASYNC, which are the only ones that may link libswift_Concurrency.dylib. Checks, in order (exit 1 on the first failure):
  1. the build succeeded and ran one CopySwiftLibs task (the builtin swift-stdlib-tool) that scans Frameworks and PlugIns;
  2. which of app, Fw and Ext link libswift_Concurrency.dylib (read from their load commands) is exactly --async, so a cell isolates the folder the scan must find it in;
  3. Frameworks holds Fw.framework and libswift_Concurrency.dylib exactly once if any of the three links it, else nothing else; no other bundle holds a Swift library;
     the copy has no `__LLVM` segment, is ad hoc signed and, for iphoneos, much smaller than the toolchain copy (the simulator copy had no bitcode);
  4. patches 0009 and 0010 (no build-setting workarounds in the PIF): Ext compiles with -application-extension and its clang link has -fapplication-extension (3.INIX-571: Xcode's form; 0009 only acts on a swiftc link); the copy phase runs the DEVELOPER_DIR bitcode_strip (device builds; the simulator copy phase does not strip);
  5. order: Fw and Ext are signed before they are copied, the copy of Fw is signed before CopySwiftLibs, CopySwiftLibs ends before the app is signed, every CodeSign
     task runs the DEVELOPER_DIR stand-in;
  6. scripts/signing/adhoc.py accepts the whole app and, on their own, Fw.framework and Ext.appex. The app's CodeResources seals the files of the
     nested bundles and the library by hash (rcodesign does not write `cdhash` entries for iOS-layout nested code); eight tampered copies are rejected, each for its own reason.
"""
import argparse, json, os, plistlib, shutil, struct, subprocess, sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "../../signing")); sys.path.insert(0, HERE)
import adhoc, dt_assert

CONC = "libswift_Concurrency.dylib"
LOADS = (0xc, 0x80000018, 0x8000001f, 0x20, 0x80000023)  # LOAD, LOAD_WEAK, REEXPORT, LAZY_LOAD, LOAD_UPWARD


class Fail(Exception): pass


def fail(msg): raise Fail(msg)


def macho(path):
    """(file type, linked library paths, segment names) of a thin little-endian 64-bit Mach-O or a fat file of them (type and libraries of the first slice, segments of all)."""
    b = open(path, "rb").read()
    if b[:4] == b"\xca\xfe\xba\xbe":
        sl = [struct.unpack(">II", b[16 + 20 * i:24 + 20 * i]) for i in range(struct.unpack(">I", b[4:8])[0])]
        parts = [macho_thin(b[o:o + n], path) for o, n in sl]
        return parts[0][0], parts[0][1], [x for p in parts for x in p[2]]
    return macho_thin(b, path)


def macho_thin(b, path):
    if b[:4] != b"\xcf\xfa\xed\xfe": fail(f"{path} is not a (fat or thin) 64-bit little-endian Mach-O")
    ftype, ncmds = struct.unpack_from("<II", b, 12); off = 32; libs, segs = [], []
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<II", b, off)
        if cmd in LOADS: libs.append(b[off + struct.unpack_from("<I", b, off + 8)[0]:off + size].split(b"\0")[0].decode())
        if cmd == 0x19: segs.append(b[off + 8:off + 24].split(b"\0")[0].decode())
        off += size
    return ftype, libs, segs


def messages(log):
    out = []
    for line in open(log, errors="replace"):
        try: j = json.loads(line)
        except ValueError: continue
        if isinstance(j, dict): out.append(j)
    return out


def check_build(msgs, app, dev, toolchain):
    """Task order and the CopySwiftLibs command. Returns a report dict."""
    done = [m for m in msgs if m.get("kind") == "buildCompleted"]
    if not done or done[-1].get("result") != "ok": fail(f"build did not complete ok: {done}")
    pos = {}  # task id -> (index of start, index of completion, ruleInfo, command)
    for i, m in enumerate(msgs):
        if m.get("kind") == "taskStarted": pos[m["id"]] = [i, None, m.get("ruleInfo", ""), m.get("commandLineDisplayString", ""), None]
        elif m.get("kind") == "taskComplete" and m.get("id") in pos: pos[m["id"]][1] = i; pos[m["id"]][4] = m.get("result")
    rule = lambda prefix: sorted((v for v in pos.values() if v[2].startswith(prefix)), key=lambda v: v[0])
    csl = rule("CopySwiftLibs ")
    if len(csl) != 1: fail(f"expected one CopySwiftLibs task, found {len(csl)}")
    csl = csl[0]
    if csl[4] != "success": fail("CopySwiftLibs did not succeed")
    if "builtin-swiftStdLibTool --copy" not in csl[3]: fail("CopySwiftLibs is not the builtin swift-stdlib-tool")
    folders = [w for a, w in zip(csl[3].split(), csl[3].split()[1:]) if a == "--scan-folder"]
    for sub in ("Frameworks", "PlugIns"):
        if os.path.join(app, sub) not in folders: fail(f"CopySwiftLibs does not scan {sub}: {folders}")
    signs = rule("CodeSign ")
    if not signs: fail("no CodeSign task")
    bad = [s[2] for s in signs if [l.strip() for l in s[3].splitlines() if l.strip()][-1].split()[0] != f"{dev}/usr/bin/codesign"]
    if bad: fail(f"CodeSign tasks that do not run the stand-in: {bad}")
    sign_of = lambda path: [s for s in signs if s[2].split(" ", 1)[1] == path]
    products = os.path.dirname(app)
    steps = {}
    for name, path in (("sign_fw", f"{products}/Fw.framework"), ("sign_ext", f"{products}/Ext.appex"), ("sign_fw_copy", f"{app}/Frameworks/Fw.framework"), ("sign_app", app)):
        s = sign_of(path)
        if len(s) != 1 or s[0][4] != "success": fail(f"expected one successful CodeSign of {path}, found {len(s)}")
        steps[name] = s[0]
    copy = lambda dst: [v for v in rule("Copy ") if v[2].split(" ")[1] == dst]
    for name, dst in (("copy_fw", f"{app}/Frameworks/Fw.framework"), ("copy_ext", f"{app}/PlugIns/Ext.appex")):
        c = copy(dst)
        if len(c) != 1: fail(f"expected one Copy into {dst}, found {len(c)}")
        steps[name] = c[0]
    steps["stdlib"] = csl
    val = rule("ValidateEmbeddedBinary ")
    if len(val) != 1 or val[0][4] != "success" or not val[0][2].endswith("PlugIns/Ext.appex"): fail(f"expected one successful ValidateEmbeddedBinary of the extension: {[v[2] for v in val]}")
    if not val[0][3].strip().splitlines()[-1].strip().startswith(f"{dev}/usr/bin/embeddedBinaryValidationUtility "): fail(f"ValidateEmbeddedBinary is not the stand-in: {val[0][3]}")
    steps["validate"] = val[0]
    # (earlier, later): the earlier task must have completed before the later one started
    for a, b in (("sign_fw", "copy_fw"), ("sign_ext", "copy_ext"), ("copy_fw", "sign_fw_copy"), ("sign_fw_copy", "stdlib"), ("copy_ext", "stdlib"), ("stdlib", "sign_app"), ("sign_app", "validate")):
        if steps[a][1] is None or steps[a][1] > steps[b][0]: fail(f"order: {a} must finish before {b} starts")
    # the extension compiles with -application-extension and its clang link has -fapplication-extension, as in Xcode (3.INIX-571; patch 0009 only acts on a swiftc link)
    ext_compile = [v for v in pos.values() if v[2].startswith("SwiftDriver") and " Ext " in v[2] and "-application-extension" in v[3].split()]
    ext_link = [v for v in rule("Ld ") if f"{products}/Ext.appex/Ext" in v[2].split(" ")[1] or v[2].split(" ")[1].endswith("Ext.appex/Ext")]
    if not ext_compile: fail("no Ext Swift compile with -application-extension")
    if len(ext_link) != 1 or ext_link[0][4] != "success" or "-fapplication-extension" not in ext_link[0][3].split(): fail(f"Ext link: expected one successful Ld with -fapplication-extension: {[v[2][:80] for v in ext_link]}")
    # patch 0010: every copy that strips bitcode finds bitcode_strip in the DEVELOPER_DIR (default STRIP_BITCODE_FROM_COPIED_FILES), never /usr/bin
    strips = [v for v in rule("Copy ") if "-bitcode-strip" in v[3].split()]
    if (not strips and "simulator" not in app) or any(v[4] != "success" or v[3].split()[v[3].split().index("-bitcode-strip-tool") + 1] != f"{dev}/usr/bin/bitcode_strip" for v in strips): fail(f"copy-phase bitcode strip does not use the stand-in: {[v[3][-200:] for v in strips]}")
    return {"tasks_in_order": sorted(steps, key=lambda k: steps[k][0]), "scan_folders": [os.path.relpath(f, app) for f in folders],
            "ext_compile_application_extension": True, "ext_link_fapplication_extension": True, "bitcode_strip_copies": len(strips)}


def check_layout(app, roles, source_lib, rcodesign):
    """Library placement. `roles` maps app/fw/ext to its Mach-O path. Returns the report."""
    found = {}
    for r, p in roles.items():
        ftype, libs, _ = macho(p)
        if ftype != {"app": 2, "fw": 6, "ext": 2}[r]: fail(f"{r}: unexpected Mach-O file type {ftype}")
        found[r] = any(os.path.basename(l) == CONC for l in libs)
    swift_files = sorted(os.path.relpath(os.path.join(d, f), app) for d, _, fs in os.walk(app) for f in fs if f.startswith("libswift") and f.endswith(".dylib"))
    want = [CONC] if any(found.values()) else []
    placed = ["Frameworks/" + w for w in want]
    if swift_files != placed: fail(f"Swift libraries in the app: {swift_files}, expected {placed} (once, in Frameworks)")
    top = sorted(os.listdir(os.path.join(app, "Frameworks")))
    if top != sorted(["Fw.framework"] + want): fail(f"Frameworks holds {top}")
    rep = {"links_concurrency": found, "embedded": want}
    if want:
        lib = os.path.join(app, "Frameworks", CONC)
        segs = macho(lib)[2]
        if "__LLVM" in segs: fail("bitcode segment still present")
        has_bitcode = "__LLVM" in macho(source_lib)[2]  # the iphoneos library carries 7 MB of bitcode, the (fat) iphonesimulator one none
        if has_bitcode != ("simulator" not in source_lib) or (has_bitcode and os.path.getsize(source_lib) <= os.path.getsize(lib)): fail("toolchain copy: unexpected bitcode state or size")
        if "CodeSignatureFlags(ADHOC)" not in subprocess.run([rcodesign, "print-signature-info", lib], capture_output=True, text=True).stdout: fail("embedded library is not ad hoc signed")
        rep.update(bytes=os.path.getsize(lib), source_bytes=os.path.getsize(source_lib), source_has_bitcode=has_bitcode)
    return rep


def main():
    ap = argparse.ArgumentParser()
    for n in ("log", "products", "dev", "rcodesign", "toolchain", "work"): ap.add_argument("--" + n, required=True)
    ap.add_argument("--async", dest="uses_async", default=""); ap.add_argument("--json"); a = ap.parse_args()
    app = os.path.join(a.products, "EmbedApp.app")
    roles = {"app": f"{app}/EmbedApp", "fw": f"{app}/Frameworks/Fw.framework/Fw", "ext": f"{app}/PlugIns/Ext.appex/Ext"}
    out = {"order": check_build(messages(a.log), app, a.dev, a.toolchain)}
    out["layout"] = check_layout(app, roles, f"{a.toolchain}/usr/lib/swift-5.5/{'iphonesimulator' if 'simulator' in a.products else 'iphoneos'}/{CONC}", a.rcodesign)
    expect = {r: r in a.uses_async.split(",") for r in roles}
    if out["layout"]["links_concurrency"] != expect: fail(f"targets linking {CONC}: {out['layout']['links_concurrency']}, expected {expect}")
    for rel in ("Info.plist", "PlugIns/Ext.appex/Info.plist"):  # 3.INIX-388: DT* keys as Xcode writes them, in the app and in its extension
        bad = dt_assert.check(plistlib.load(open(os.path.join(app, rel), "rb")))
        if bad: fail(f"{rel} DT keys differ from Xcode's: " + "; ".join(bad))
    try: rep = adhoc.verify(app, "EmbedApp", a.rcodesign)
    except adhoc.Reject as e: fail(f"ad hoc check rejected the build output: {e}")
    res = plistlib.load(open(os.path.join(app, "_CodeSignature/CodeResources"), "rb"))["files2"]
    nested = ["Frameworks/Fw.framework/Fw", "Frameworks/Fw.framework/Info.plist", "Frameworks/Fw.framework/_CodeSignature/CodeResources",
              "PlugIns/Ext.appex/Ext", "PlugIns/Ext.appex/Info.plist", "PlugIns/Ext.appex/_CodeSignature/CodeResources"] + ["Frameworks/" + w for w in out["layout"]["embedded"]]
    if sorted(res) != sorted(nested) or any("hash2" not in res[k] for k in res): fail(f"files sealed by the app's CodeResources: {sorted(res)}")
    try:
        for b, exe in (("Frameworks/Fw.framework", "Fw"), ("PlugIns/Ext.appex", "Ext")): adhoc.verify(os.path.join(app, b), exe, a.rcodesign)
    except adhoc.Reject as e: fail(f"nested code is not validly signed on its own: {e}")
    out["verify"] = {"sealed": len(res), "pages": rep["pages"]}
    # negatives on copies: each tamper is rejected for its own reason
    negs = []
    def tamper(name, expect_msg, fn, skip=False, sub=None, exe="EmbedApp"):
        if skip: return
        d = os.path.join(a.work, name); shutil.rmtree(d, ignore_errors=True); shutil.copytree(app, d, symlinks=True); fn(d)
        try: adhoc.verify(os.path.join(d, sub) if sub else d, exe, a.rcodesign)
        except adhoc.Reject as e:
            if expect_msg not in str(e): fail(f"{name}: rejected for another reason: {e}")
            negs.append({"name": name, "expect": expect_msg}); return
        fail(f"{name}: tampered bundle accepted")
    def poke(rel):
        def go(d): p = os.path.join(d, rel); b = bytearray(open(p, "rb").read()); b[100] ^= 1; open(p, "wb").write(b)
        return go
    def resign(rel):  # a consistent re-signing of nested code after the app was sealed (wrong order): the app's CodeResources no longer matches
        def go(d):
            p = os.path.join(d, rel); ip = os.path.join(p, "Info.plist"); info = plistlib.load(open(ip, "rb")); info["Resigned"] = True; plistlib.dump(info, open(ip, "wb"))
            r = subprocess.run([a.rcodesign, "sign", "--exclude", "**", p], capture_output=True, text=True)
            if r.returncode: fail(f"cannot re-sign {rel}: {r.stderr.strip()[-300:]}")
        return go
    embedded = bool(out["layout"]["embedded"])
    tamper("tamper-fw-executable", "sealed file changed: Frameworks/Fw.framework/Fw", poke("Frameworks/Fw.framework/Fw"))
    tamper("tamper-fw-executable-alone", "executable pages differ", poke("Frameworks/Fw.framework/Fw"), sub="Frameworks/Fw.framework", exe="Fw")
    tamper("tamper-ext-executable", "sealed file changed: PlugIns/Ext.appex/Ext", poke("PlugIns/Ext.appex/Ext"))
    tamper("tamper-library", "sealed file changed: Frameworks/" + CONC, poke("Frameworks/" + CONC), skip=not embedded)
    tamper("resign-fw-after-app", "sealed file changed: Frameworks/Fw.framework/", resign("Frameworks/Fw.framework"))
    tamper("resign-ext-after-app", "sealed file changed: PlugIns/Ext.appex/", resign("PlugIns/Ext.appex"))
    tamper("remove-ext", "sealed file missing: PlugIns/Ext.appex/", lambda d: shutil.rmtree(os.path.join(d, "PlugIns/Ext.appex")))
    tamper("unsealed-library-in-ext", "files not sealed", lambda d: shutil.copy(roles["fw"], os.path.join(d, "PlugIns/Ext.appex/libswiftExtra.dylib")))
    d = os.path.join(a.work, "duplicate-library"); shutil.rmtree(d, ignore_errors=True); shutil.copytree(app, d, symlinks=True)  # our own once-only check must catch a second copy
    if out["layout"]["embedded"]:
        os.makedirs(os.path.join(d, "PlugIns/Ext.appex/Frameworks")); shutil.copy(os.path.join(d, "Frameworks", CONC), os.path.join(d, "PlugIns/Ext.appex/Frameworks", CONC))
        try: check_layout(d, {r: p.replace(app, d) for r, p in roles.items()}, f"{a.toolchain}/usr/lib/swift-5.5/{'iphonesimulator' if 'simulator' in a.products else 'iphoneos'}/{CONC}", a.rcodesign)
        except Fail as e:
            if "Swift libraries in the app" not in str(e): fail(f"duplicate-library: rejected for another reason: {e}")
            negs.append({"name": "duplicate-library", "expect": "Swift libraries in the app"})
        else: fail("duplicate-library: a second copy was accepted")
    out["negatives"] = negs
    print("ok", json.dumps(out)[:400])
    if a.json: json.dump(out, open(a.json, "w"), indent=1)


try: main()
except Fail as e:
    print("FAIL:", e); sys.exit(1)
