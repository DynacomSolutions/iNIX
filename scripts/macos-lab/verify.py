#!/usr/bin/env python3 -I
"""Assertions for the examples/macos-lab bundle (INIX-032). Python standard library only.

  python3 -I scripts/macos-lab/verify.py MacLab.app [--minos 27.0] [--sdk 27.0] [--entitlements-dir examples/macos-lab/Resources] [--require-signed] [--rcodesign BIN] [--tamper-work DIR]

Runs the INIX-022 bundle checker (macOS Contents/ layout), then: the one arm64 slice (10.INIX-939: no x86_64 macOS output) of every executable with platform macos, minos and sdk;
the linked frameworks; Info.plist (LSMinimumSystemVersion, document types, exported UTIs); the nested code (XPC service in Contents/XPCServices, login item
in Contents/Library/LoginItems, tool in Contents/Helpers, plug-in in Contents/PlugIns); entitlements against the INIX-039 signing map and against the API the
binary uses (security-scoped bookmarks need the sandbox and a bookmark entitlement; URLSession needs network.client); and, when a signature is present, the
ad hoc flag, the hardened-runtime flag and that the embedded entitlements equal the committed file; then scripts/signing/adhoc.py (3.INIX-167: page hashes, Info and
Resources slots, sealed files, nested cdhashes) through rcodesign (--rcodesign, else $INIX_RCODESIGN, else rcodesign under $INIX_DOWNLOADS). --tamper-work DIR also runs the
tampered copies from scripts/signing/adhoc_tamper.py, each of which adhoc.py must reject. A bundle without a signature fails with --require-signed.
Nothing is executed. Bundle layout and plist keys follow Apple documentation and the SDK; no Xcode-built macOS bundle was compared.
"""
import argparse, glob, hashlib, json, os, plistlib, re, struct, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "bundle"))
from check import check  # the bundle checker; scripts/signing has a different check.py, so its folder goes last
from common import macho, slices
sys.path.append(os.path.join(HERE, "..", "signing"))
import adhoc, signlib
sys.path.append(os.path.join(HERE, "..", "metal-wine"))
import pipeline_assert  # noqa: E402

LINKED = ("AppKit", "SwiftUI", "Foundation", "Security", "ServiceManagement", "DiskImageKit", "UniformTypeIdentifiers")
ARCHS = ["arm64"]   # 10.INIX-939: iNIX makes arm64 macOS apps only; an x86_64 slice fails the "slices are" check
METAL_FUNCTIONS = [("lab_fill", "kernel"), ("lab_vertex", "vertex")]  # Resources/Lab.metal (4.INIX-169)
APP_ID = "uk.co.dynacom.inix.macoslab"
# bundle-relative path of each executable -> entitlements file name
PRODUCTS = {"Contents/MacOS/MacLab": "App.entitlements", "Contents/XPCServices/LabXPCService.xpc/Contents/MacOS/LabXPCService": "XPCService.entitlements",
            "Contents/Library/LoginItems/LabLoginItem.app/Contents/MacOS/LabLoginItem": "LoginItem.entitlements", "Contents/Helpers/lab-helper": "Tool.entitlements"}
CS_ADHOC, CS_RUNTIME = 0x2, 0x10000
BOOKMARK_KEYS = ("com.apple.security.files.bookmarks.app-scope", "com.apple.security.files.bookmarks.document-scope")
USER_FILES = ("com.apple.security.files.user-selected.read-only", "com.apple.security.files.user-selected.read-write")


def adhoc_entitlements(ents, identifier):
    """Swift Build adds application-identifier = PRODUCT_BUNDLE_IDENTIFIER to every ad hoc signature's entitlements (SWBServiceConsoleBuildCommand, the same for Xcode's
    build service, which has no team to prefix). Drop that one key only when its value is the signature's own identifier; any other value (a team-prefixed one included)
    or any other key stays and meets the signing map, which refuses application-identifier without a profile."""
    # 3.INIX-411: a Mach-O without an Info.plist gets the default identifier `<name>-<UUID hex>`; the application-identifier is the bare name (10.INIX-408).
    if ents and identifier and re.fullmatch(re.escape(str(ents.get("application-identifier"))) + "(-[0-9a-f]{32,40})?", identifier):
        return {k: v for k, v in ents.items() if k != "application-identifier"}
    return ents


def split(path):
    """[(cpu name, thin bytes)] of a thin or fat little-endian Mach-O."""
    d = open(path, "rb").read()
    names = [s[0] for s in slices(path)]
    if d[:4] != b"\xca\xfe\xba\xbe":
        return list(zip(names, [d]))
    n = struct.unpack(">I", d[4:8])[0]
    out = []
    for i in range(n):
        off, size = struct.unpack(">2I", d[8 + i * 20 + 8:8 + i * 20 + 16])
        out.append(d[off:off + size])
    return list(zip(names, out))


def thin_info(blob):
    with tempfile.NamedTemporaryFile(dir=os.environ.get("INIX_TEST_TMPDIR") or None) as f:
        f.write(blob); f.flush()
        return macho(f.name)


def signature(blob):
    """Code signature of a thin Mach-O: {identifier, flags, entitlements (dict or None)}, or None when there is none."""
    ncmds = struct.unpack("<I", blob[16:20])[0]; p = 32
    for _ in range(ncmds):
        cmd, size = struct.unpack("<2I", blob[p:p + 8])
        if cmd == 0x1D:
            off, n = struct.unpack("<2I", blob[p + 8:p + 16]); sb = blob[off:off + n]
            if len(sb) < 12 or struct.unpack(">I", sb[:4])[0] != 0xFADE0CC0:
                return None
            out = {"identifier": None, "flags": None, "entitlements": None}
            for i in range(struct.unpack(">I", sb[8:12])[0]):
                _, o = struct.unpack(">2I", sb[12 + 8 * i:20 + 8 * i]); magic, length = struct.unpack(">2I", sb[o:o + 8])
                if magic == 0xFADE0C02:
                    out["flags"] = struct.unpack(">I", sb[o + 12:o + 16])[0]
                    io = struct.unpack(">I", sb[o + 20:o + 24])[0]; out["identifier"] = sb[o + io:].split(b"\0")[0].decode()
                elif magic == 0xFADE7171:
                    out["entitlements"] = plistlib.loads(sb[o + 8:o + length])
            out["entitlements"] = adhoc_entitlements(out["entitlements"], out["identifier"])
            return out
        p += size
    return None


def entitlement_problems(requested, uses_bookmarks, uses_network, inherit=False):
    """Reasons an entitlement dictionary does not fit the binary that carries it (empty list: fits)."""
    bad = []
    try:
        signlib.check_entitlements(requested, {})  # INIX-039 map: sandbox keys are self-asserted; anything profile-gated or unknown is rejected without a grant
    except signlib.Reject as e:
        bad.append(f"signing map: {e}")
    if requested.get("com.apple.security.app-sandbox") is not True:
        bad.append("com.apple.security.app-sandbox is not true")
    if inherit != (requested.get("com.apple.security.inherit") is True):
        bad.append("com.apple.security.inherit " + ("missing on the inheriting tool" if inherit else "set on a product that must have its own sandbox"))
    if inherit:
        bad += [f"{k} is not allowed beside com.apple.security.inherit" for k in requested if k.startswith("com.apple.security.") and k not in ("com.apple.security.app-sandbox", "com.apple.security.inherit")]
    if uses_bookmarks and not any(requested.get(k) is True for k in BOOKMARK_KEYS):
        bad.append("security-scoped bookmarks used but no files.bookmarks entitlement")
    if uses_bookmarks and not any(requested.get(k) is True for k in USER_FILES):
        bad.append("security-scoped bookmarks used but no files.user-selected entitlement")
    if uses_network and requested.get("com.apple.security.network.client") is not True:
        bad.append("URLSession used but com.apple.security.network.client is not true")
    return bad


def default_rcodesign():
    """$INIX_RCODESIGN, else the rcodesign pinned under $INIX_DOWNLOADS, else None."""
    if os.environ.get("INIX_RCODESIGN"):
        return os.environ["INIX_RCODESIGN"]
    hits = glob.glob(os.path.join(os.environ.get("INIX_DOWNLOADS", "/nonexistent"), "rcodesign-*/*/rcodesign"))
    return hits[0] if hits else None


def verify(app, minos="27.0", sdk="27.0", ents_dir=None, require_signed=False, rcodesign=None, tamper_work=None):
    res = check(app, platform="macosx")
    ok = lambda label, cond: res.__setitem__(label, bool(cond))
    root = lambda *a: os.path.join(app, *a)
    if not os.path.isfile(root("Contents/Info.plist")):
        ok("Contents/Info.plist exists (a flat, iOS-style layout is not a macOS bundle)", False)
        return res
    info = plistlib.load(open(root("Contents/Info.plist"), "rb"))
    # --- Mach-O: every product, the arm64 slice
    sigs = {}
    for rel in PRODUCTS:
        if not os.path.isfile(root(rel)):
            ok(f"{rel} exists", False); continue
        sl = split(root(rel))
        ok(f"{rel}: slices are {ARCHS}", sorted(n for n, _ in sl) == sorted(ARCHS))
        for name, blob in sl:
            m = thin_info(blob) or {}
            ok(f"{rel} [{name}]: LC_BUILD_VERSION platform macos minos {minos} sdk {sdk}", m.get("platform") == 1 and m.get("minos") == minos and m.get("sdk") == sdk)
            if rel == "Contents/MacOS/MacLab":
                for fw in LINKED:
                    ok(f"{rel} [{name}]: links {fw}.framework", any(d.endswith(f"/{fw}.framework/Versions/{v}/{fw}") or d.endswith(f"/{fw}.framework/{fw}") for d in m.get("deps", []) for v in "ABC"))
            sigs[(rel, name)] = signature(blob)
    # --- Info.plist
    ok("LSMinimumSystemVersion is the deployment target " + minos, info.get("LSMinimumSystemVersion") == minos)
    ok("NSPrincipalClass is NSApplication", info.get("NSPrincipalClass") == "NSApplication")
    docs = info.get("CFBundleDocumentTypes") or []
    exported = {d.get("UTTypeIdentifier"): d for d in info.get("UTExportedTypeDeclarations") or []}
    ok("CFBundleDocumentTypes lists at least two document types", isinstance(docs, list) and len(docs) >= 2)
    for d in docs if isinstance(docs, list) else []:
        utis = d.get("LSItemContentTypes") or []
        n = d.get("CFBundleTypeName")
        ok(f"document type {n}: name, role Editor or Viewer, LSItemContentTypes", bool(n) and d.get("CFBundleTypeRole") in ("Editor", "Viewer") and bool(utis))
        ok(f"document type {n}: every UTI is exported in UTExportedTypeDeclarations", all(u in exported for u in utis))
    for u, d in exported.items():
        ok(f"exported UTI {u}: description, conformance and a filename extension", bool(d.get("UTTypeDescription")) and bool(d.get("UTTypeConformsTo")) and bool((d.get("UTTypeTagSpecification") or {}).get("public.filename-extension")))
    ok("a document type names an NSDocumentClass (the AppKit document)", any(d.get("NSDocumentClass") for d in docs if isinstance(d, dict)))
    # --- nested code in its Contents/ folders; anything of that kind anywhere else is wrong
    kinds = {".xpc": "Contents/XPCServices", ".bundle": "Contents/PlugIns"}
    for dp, dn, _ in os.walk(app):
        for d in list(dn):
            rel = os.path.relpath(os.path.join(dp, d), app); ext = os.path.splitext(d)[1]
            if ext in kinds:
                ok(f"{rel} sits in {kinds[ext]}", os.path.dirname(rel) == kinds[ext])
            elif ext == ".app" and rel != ".":
                ok(f"{rel} sits in Contents/Library/LoginItems", os.path.dirname(rel) == "Contents/Library/LoginItems")
    def sub(path, label, **want):
        p = root(path, "Contents/Info.plist")
        if not os.path.isfile(p):
            ok(f"{label}: {path} has Contents/Info.plist", False); return {}
        i = plistlib.load(open(p, "rb"))
        for k, v in want.items():
            ok(f"{label}: {k} is {v!r}", i.get(k) == v)
        return i
    x = sub("Contents/XPCServices/LabXPCService.xpc", "XPC service", CFBundlePackageType="XPC!", CFBundleIdentifier=APP_ID + ".xpc", CFBundleExecutable="LabXPCService")
    ok("XPC service: XPCService ServiceType is Application", (x.get("XPCService") or {}).get("ServiceType") == "Application")
    sub("Contents/Library/LoginItems/LabLoginItem.app", "login item", CFBundlePackageType="APPL", CFBundleIdentifier=APP_ID + ".loginitem", CFBundleExecutable="LabLoginItem", LSUIElement=True)
    sub("Contents/PlugIns/LabPlugIn.bundle", "plug-in", CFBundlePackageType="BNDL", CFBundleIdentifier=APP_ID + ".plugin", CFBundleExecutable="LabPlugIn", NSPrincipalClass="LabPlugIn")
    pe = root("Contents/PlugIns/LabPlugIn.bundle/Contents/MacOS/LabPlugIn")
    ok("plug-in executable is a MH_BUNDLE (arm64)", os.path.isfile(pe) and sorted(n for n, _ in split(pe)) == sorted(ARCHS) and all((thin_info(b) or {}).get("filetype") == 8 for _, b in split(pe)))
    ok("tool Contents/Helpers/lab-helper is executable", os.access(root("Contents/Helpers/lab-helper"), os.X_OK))
    nib = root("Contents/Resources/MainMenu.nib")
    ok("Contents/Resources/MainMenu.nib is a NIBArchive", os.path.isfile(nib) and open(nib, "rb").read(10) == b"NIBArchive")
    # --- Metal (4.INIX-169): default.metallib from Resources/Lab.metal, macOS target at the minos, with the shader's functions
    ml = root("Contents/Resources/default.metallib")
    if os.path.isfile(ml):
        for k, v in pipeline_assert.check(open(ml, "rb").read(), "macosx", minos, METAL_FUNCTIONS).items(): ok(f"default.metallib: {k}", v)
    else:
        ok("Contents/Resources/default.metallib present", False)
    # --- entitlements: expected from the committed files, embedded from the signature
    signed = require_signed or os.path.exists(root("Contents/_CodeSignature/CodeResources"))  # ld64.lld ad hoc signs arm64 slices by itself, so a signature alone does not mean the bundle was signed
    app_bin = open(root("Contents/MacOS/MacLab"), "rb").read() if os.path.isfile(root("Contents/MacOS/MacLab")) else b""
    uses_bm, uses_net = b"startAccessingSecurityScopedResource" in app_bin, b"NSURLSession" in app_bin
    ok("the app binary uses security-scoped bookmarks and URLSession (so the entitlement rules below apply)", uses_bm and uses_net)
    for rel, fname in PRODUCTS.items():
        filed = plistlib.load(open(os.path.join(ents_dir, fname), "rb")) if ents_dir and os.path.isfile(os.path.join(ents_dir, fname)) else None
        embedded = [s["entitlements"] for (r, _), s in sigs.items() if r == rel and s and s["entitlements"] is not None]
        ents = embedded[0] if embedded else filed
        ok(f"{rel}: entitlements are available (signature or file)", ents is not None)
        if signed:
            ok(f"{rel}: the arm64 slice's signature embeds entitlements", len(embedded) == len(ARCHS))
        if ents is None:
            continue
        main = rel == "Contents/MacOS/MacLab"
        for why in entitlement_problems(ents, uses_bm and main, uses_net and main, inherit=rel == "Contents/Helpers/lab-helper"):
            ok(f"{rel}: entitlements fit the binary ({why})", False)
        ok(f"{rel}: entitlements fit the binary and the signing map", not entitlement_problems(ents, uses_bm and main, uses_net and main, inherit=rel == "Contents/Helpers/lab-helper"))
        if embedded and filed is not None:
            ok(f"{rel}: the arm64 slice embeds the committed entitlements", all(e == filed for e in embedded) and len(embedded) == len(ARCHS))
    # --- signature
    if signed:
        for (rel, name), s in sorted(sigs.items()):
            ok(f"{rel} [{name}]: code signature present", s is not None)
            if s:
                ok(f"{rel} [{name}]: ad hoc and hardened runtime flags (CodeDirectory flags {s['flags']:#x})", bool(s["flags"] & CS_ADHOC) and bool(s["flags"] & CS_RUNTIME))
        cr_path = root("Contents/_CodeSignature/CodeResources")
        ok("Contents/_CodeSignature/CodeResources exists", os.path.isfile(cr_path))
        try:
            sealed = plistlib.load(open(cr_path, "rb")).get("files2", {})
        except (OSError, plistlib.InvalidFileException, ValueError):
            sealed = {}
        changed = sorted(rel for rel, e in sealed.items() if "hash2" in e and (not os.path.isfile(root("Contents", rel)) or hashlib.sha256(open(root("Contents", rel), "rb").read()).digest() != e["hash2"]))
        ok("CodeResources: every sealed file exists and equals its hash2" + "".join(f" (sealed file changed: {r})" for r in changed), not changed)
        ok("CodeResources seals Resources/MainMenu.nib and Resources/PrivacyInfo.xcprivacy", {"Resources/MainMenu.nib", "Resources/PrivacyInfo.xcprivacy"} <= set(sealed))
        # --- adhoc.py: page hashes, Info and Resources slots, sealed files, nested cdhashes
        if rcodesign is None:
            ok("adhoc.py ran (no rcodesign: pass --rcodesign or set INIX_RCODESIGN or INIX_DOWNLOADS)", not require_signed)
        else:
            try:
                rep = adhoc.verify(app, None, rcodesign)
                ok(f"adhoc.py: page hashes, slots, sealed files and nested cdhashes hold ({rep['slices']} slices, {rep['pages']} pages, {len(rep['nested'])} nested items)", True)
            except adhoc.Reject as e:
                ok(f"adhoc.py rejects the bundle: {e}", False)
            if tamper_work:
                r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "..", "signing", "adhoc_tamper.py"), "--rcodesign", rcodesign, "--work", tamper_work, app], capture_output=True, text=True)
                try:
                    cases = json.loads(r.stdout)
                except ValueError:
                    cases = []
                ok("adhoc_tamper.py: every tampered copy is rejected by adhoc.py" + ("" if r.returncode == 0 and cases else f" ({(r.stderr.strip().splitlines() or ['no result'])[-1]})"), r.returncode == 0 and bool(cases))
                for c in cases:
                    ok(f"adhoc_tamper.py {c['name']}: rejected ({c['expect']})", c["result"] == "rejected")
    return res


if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("bundle"); a.add_argument("--minos", default="27.0"); a.add_argument("--sdk", default="27.0")
    a.add_argument("--entitlements-dir"); a.add_argument("--require-signed", action="store_true")
    a.add_argument("--rcodesign"); a.add_argument("--tamper-work"); a = a.parse_args()
    r = verify(a.bundle, a.minos, a.sdk, a.entitlements_dir, a.require_signed, a.rcodesign or default_rcodesign(), a.tamper_work)
    for k, v in r.items():
        print(("ok   " if v else "FAIL ") + k)
    print(f"{sum(r.values())}/{len(r)} checks hold")
    sys.exit(0 if all(r.values()) else 1)
