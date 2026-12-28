#!/usr/bin/env python3
"""INIX-593: static launch-readiness checks for a built Apple app, on Linux. The result is static: it names causes that make a launch fail, it never says that an app runs.

  check.py facts APP|ZIP|IPA --out FACTS.json [--name N]          read the bundle once: Mach-O load commands, imports, exports, signatures, Info.plists, profiles, metallibs
  check.py slice --sdk SDK_DIR --label L --facts F.json... --target KIND --out SLICE.json   the SDK answers those facts need (dylibs present, exports), for offline use
  check.py check FACTS.json (--sdk SDK_DIR | --slice SLICE.json) --target KIND --os V [--mode simctl|exec|launchservices] [--component REL] [--now YYYY-MM-DD] [--json OUT]
  check.py gate GATE.json [--out RESULTS.json] [--table]          every evidence case: the static verdict against the observed launch result
  check.py verdict (APP|IPA | --product-json F) (--swift-sdks DIR | --xcode-sdks DIR | --sdk DIR) [--os V] [--mode M] [--strict] [--out JSON]   the hook of `inix build` and `inix sign` (INIX-607): target from the executable, SDK from the bundle
  check.py sdkcheck GATE.json --downloads DIR [--downloads DIR ...] [--present-only]    every gate case against the SDK trees; the findings must equal those from the committed slices
  check.py --self-test

KIND: ios-sim, tvos-sim, watchos-sim, xros-sim (simulators on Apple silicon), ios, tvos, watchos, xros (devices), macos (Apple silicon Mac; Mac Catalyst apps too).
Rules (rule id: what is checked; the evidence row that showed Apple acting on it):
  plist.*        Info.plist: executable, identifier, version, MinimumOSVersion / LSMinimumSystemVersion against the host, UIDeviceFamily, app extension display name and identifier prefix
  load.platform  LC_BUILD_VERSION platform against the target (a device build on a simulator)          load.minos  LC_BUILD_VERSION minos against the host OS
  load.arch      no slice the host runs (x86_64 simulator binaries on Apple silicon, INIX-245)            load.dylib  a non-weak LC_LOAD_DYLIB that resolves neither in the bundle nor in the host SDK
  load.symbol    a non-weak import its two-level library (with re-exports) does not export in the host SDK's .tbd or the bundled dylib's export trie
  arm64e.abi     a macOS / Mac Catalyst arm64e executable with ptrauth ABI version 0 (killed, 7.INIX-206 and 7.INIX-429)   arm64e.sim  an arm64e simulator executable (spawn fails, INIX-206)
  arm64e.fixups  arm64e without chained fixups (dyld: bad bind opcode, INIX-429)
  sig.*          missing signature, page hashes, entitlement / requirement / Info.plist / CodeResources slot hashes of the CodeDirectory
  amfi.*         simulator binaries signed with entitlements (8.INIX-424), ad hoc plus restricted entitlements (10.INIX-508), identity signature plus restricted entitlements and no
                 embedded profile (AMFI -413, 11.INIX-573), profile against signature (certificate, App ID, entitlements, team, expiry), an App Store profile on a device,
                 XML and DER entitlements, library validation
  lifecycle.*    the app executable has no run loop entry point and returns from main (11.INIX-573 media_hw_probes); a UIKit app without a scene manifest on iOS 27 (3.INIX-537)
  metal.*        every metallib: MTLB container, platform byte against the bundle's platform, library OS version against the host
Severities: install (refused at install), launch (killed or aborted at launch), exit (returns from main), nested (an extension or nested app would fail), resource (a Metal library
would not load), verify (macOS: codesign --verify and Gatekeeper would reject the seal; a direct exec does not check it).
Verdict: static-fail when an install, launch or exit finding is present; static-warn for nested or resource findings only; static-clean otherwise (no static cause found, NOT a runtime pass).
Standard library, plus the openssl CLI to name the signing certificate (optional). No Apple tool, no Mac, no network.
"""
import argparse, datetime, hashlib, json, os, plistlib, posixpath, re, shutil, struct, subprocess, sys, tempfile, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import macho, tbd  # noqa: E402

REPO = os.path.dirname(os.path.dirname(HERE))
SIM = {"ios-sim": "ios-simulator", "tvos-sim": "tvos-simulator", "watchos-sim": "watchos-simulator", "xros-sim": "xros-simulator"}
DEVICE = {"ios": "ios", "tvos": "tvos", "watchos": "watchos", "xros": "xros"}
PLATFORMS = {**{k: [v] for k, v in SIM.items()}, **{k: [v] for k, v in DEVICE.items()}, "macos": ["macos", "maccatalyst"]}
FAMILY = {"ios": {1, 2}, "tvos": {3}, "watchos": {4}, "xros": {7, 1, 2}}
METAL_OS = {"macos": 0x81, "ios": 0x82, "tvos": 0x83, "maccatalyst": 0x86, "ios-simulator": 0x87, "tvos-simulator": 0x88, "xros": 0x8B, "xros-simulator": 0x8C}
# 10.INIX-508 (scripts/xctest/linux_sign.py): an ad hoc signature cannot back these; without a profile an identity signature cannot either.
RESTRICTED_EXACT = {"application-identifier", "com.apple.application-identifier", "keychain-access-groups", "com.apple.security.application-groups", "com.apple.developer.team-identifier"}
RESTRICTED_PREFIX = ("com.apple.developer.",)
# Calls that keep an app process alive after main starts it (any of them in the imports of the app executable).
RUNLOOP = ("UIApplicationMain", "NSApplicationMain", "WKApplicationMain", "7SwiftUI3AppPAAE4main", "_dispatch_main", "_CFRunLoopRun", "_NSExtensionMain", "_xpc_main",
           "8RunLoopC3run")
SWIFTUI_APP = "7SwiftUI3AppPAAE4main"
INFO_KEYS = ("CFBundleIdentifier", "CFBundleExecutable", "CFBundleDisplayName", "CFBundleName", "CFBundleVersion", "CFBundleShortVersionString", "MinimumOSVersion",
             "LSMinimumSystemVersion", "UIDeviceFamily", "UIRequiredDeviceCapabilities", "CFBundleSupportedPlatforms", "DTPlatformName", "WKApplication", "WKWatchOnly",
             "WKCompanionAppBundleIdentifier", "WKRunsIndependentlyOfCompanionApp", "CFBundlePackageType", "LSApplicationLaunchProhibited", "ITSWatchOnlyContainer")
BUNDLE_EXT = (".app", ".appex", ".xpc", ".framework", ".bundle", ".plugin")
SEVERE = ("install", "launch", "exit")
RULES = ("plist.identifier", "plist.executable", "plist.version", "plist.appex-display-name", "plist.id-prefix", "plist.minos", "plist.family", "load.platform", "load.minos", "load.arch",
         "load.dylib", "load.symbol", "arm64e.abi", "arm64e.sim", "arm64e.fixups", "sig.missing", "sig.invalid", "sig.pages", "sig.slots", "sig.seal", "amfi.sim-entitlements",
         "amfi.adhoc-restricted", "amfi.no-profile", "amfi.profile", "amfi.der-missing", "amfi.device-adhoc", "amfi.library-validation", "amfi.ent-mismatch", "amfi.team", "amfi.store-profile",
         "lifecycle.no-runloop", "lifecycle.no-scene", "metal.container", "metal.platform", "metal.os")
# Extension points whose extensions installd refuses without a CFBundleDisplayName. Evidence: Share (11.INIX-573, iOS 27.0 simulator). Widget extensions without one install and
# run (3.INIX-537 MultiApp on iOS 27.0, the WatchLab complication on watchOS 26.0), so the rule is not applied to every extension point.
DISPLAY_NAME_POINTS = ("com.apple.share-services",)
WATCH_KIND = ("ios-sim", "ios")


def restricted(k): return k in RESTRICTED_EXACT or k.startswith(RESTRICTED_PREFIX)
def vt(v): return tuple(int(x) for x in re.findall(r"\d+", str(v))[:3]) or (0,)
def jsonable(x):
    if isinstance(x, dict): return {str(k): jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)): return [jsonable(v) for v in x]
    if isinstance(x, bytes): return x.hex()
    if isinstance(x, (datetime.datetime, datetime.date)): return x.isoformat()
    return x


# ---------- facts: read a bundle once ----------

def unpack(path, d):
    """An archive (.zip, .ipa) is unpacked into d with its symlinks and modes; returns the top .app (or the bundle directory itself)."""
    if os.path.isdir(path): return path
    with zipfile.ZipFile(path) as z:
        for i in z.infolist():
            dest = os.path.realpath(os.path.join(d, i.filename))
            if not dest.startswith(os.path.realpath(d) + os.sep): raise SystemExit("unsafe path in archive: " + i.filename)
            mode = i.external_attr >> 16
            if (mode & 0o170000) == 0o120000:
                os.makedirs(os.path.dirname(dest), exist_ok=True); os.symlink(z.read(i).decode(), dest)
            elif i.is_dir(): os.makedirs(dest, exist_ok=True)
            else: z.extract(i, d)
    for pat in ("Payload", ""):
        base = os.path.join(d, pat)
        if os.path.isdir(base):
            apps = sorted(x for x in os.listdir(base) if x.endswith(".app"))
            if apps: return os.path.join(base, apps[0])
    raise SystemExit(f"{path}: no .app inside")


def info_path(b):
    return os.path.join(b, "Contents", "Info.plist") if os.path.isfile(os.path.join(b, "Contents", "Info.plist")) else os.path.join(b, "Info.plist")


def cert_of(cms):
    """(cn, team, sha1) of the signing certificate in a CMS signature, read with openssl; None without openssl."""
    if not shutil.which("openssl"): return None
    with tempfile.TemporaryDirectory() as t:
        open(os.path.join(t, "c.der"), "wb").write(cms)
        p = subprocess.run(["openssl", "pkcs7", "-inform", "DER", "-in", os.path.join(t, "c.der"), "-print_certs"], capture_output=True, text=True, timeout=60)
        pems = re.findall(r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", p.stdout, re.S)
        for pem in pems:
            s = subprocess.run(["openssl", "x509", "-noout", "-subject", "-nameopt", "RFC2253"], input=pem, capture_output=True, text=True, timeout=60).stdout
            if re.search(r"CN=(Apple Development|Apple Distribution|Developer ID|iPhone |Mac Developer|3rd Party Mac)", s):
                der = subprocess.run(["openssl", "x509", "-outform", "DER"], input=pem.encode(), capture_output=True, timeout=60).stdout
                cn = re.search(r"CN=((?:\\,|[^,])*)", s); ou = re.search(r"OU=([A-Z0-9]{10})", s)
                return {"cn": cn.group(1) if cn else None, "team": ou.group(1) if ou else None, "sha1": hashlib.sha1(der).hexdigest().upper()}
    return {"cn": None, "team": None, "sha1": None}


def profile_of(b):
    for rel in ("embedded.mobileprovision", "Contents/embedded.provisionprofile"):
        p = os.path.join(b, rel)
        if os.path.isfile(p):
            raw = open(p, "rb").read(); i, j = raw.find(b"<?xml"), raw.find(b"</plist>")
            if i < 0 or j < 0: return {"path": rel, "error": "no plist payload"}
            d = plistlib.loads(raw[i:j + 8])
            return {"path": rel, "name": d.get("Name"), "teams": d.get("TeamIdentifier", []), "platforms": d.get("Platform", []), "expires": jsonable(d.get("ExpirationDate")),
                    "entitlements": jsonable(d.get("Entitlements", {})), "certs": [hashlib.sha1(c).hexdigest().upper() for c in d.get("DeveloperCertificates", [])],
                    "all_devices": bool(d.get("ProvisionsAllDevices")), "devices": len(d.get("ProvisionedDevices") or [])}
    return None


def facts(path, name=None):
    with tempfile.TemporaryDirectory() as t:
        app = unpack(path, t)
        out = {"schema": "inix-593-facts-v1", "name": name or os.path.basename(path), "source_sha256": None if os.path.isdir(path) else hashlib.sha256(open(path, "rb").read()).hexdigest(),
               "bundles": [], "machos": {}, "links": {}, "metallibs": {}}
        def rel(p):
            r = os.path.relpath(p, app).replace(os.sep, "/")
            return "" if r == "." else r
        for dp, dn, fn in os.walk(app):
            for x in sorted(dn + fn):
                p = os.path.join(dp, x); r = rel(p)
                if os.path.islink(p): out["links"][r] = os.readlink(p); continue
                if os.path.isdir(p): continue
                with open(p, "rb") as f: head = f.read(4)
                if macho.is_macho(head):
                    d = open(p, "rb").read(); sl = []
                    for off, size in macho.slices(d):
                        m = macho.parse(d, off, size); s = m.get("signature", {})
                        if s.get("cms_blob"): s["cert"] = cert_of(s["cms_blob"])
                        s.pop("cms_blob", None); s["entitlements"] = jsonable(s.get("entitlements")); s["der_entitlements"] = jsonable(s.get("der_entitlements"))
                        m["imports"] = [list(x) for x in m["imports"]]; sl.append(m)
                    out["machos"][r] = sl
                elif x.endswith(".metallib"):
                    out["metallibs"][r] = metallib(open(p, "rb").read())
        bdirs = [app] + sorted(os.path.join(dp, x) for dp, dn, _ in os.walk(app) for x in dn if x.endswith(BUNDLE_EXT) and not os.path.islink(os.path.join(dp, x)))
        for b in bdirs:
            ip = info_path(b)
            if not os.path.isfile(ip): continue
            raw = open(ip, "rb").read()
            try: info = plistlib.loads(raw)
            except Exception: info = {}
            sel = {k: jsonable(info[k]) for k in INFO_KEYS if k in info}
            sel["has_scene_manifest"] = "UIApplicationSceneManifest" in info
            ext = info.get("NSExtension") or {}; exa = info.get("EXAppExtensionAttributes") or {}
            sel["extension_point"] = ext.get("NSExtensionPointIdentifier") or exa.get("EXExtensionPointIdentifier")
            cr = os.path.join(b, "Contents/_CodeSignature/CodeResources" if os.path.isdir(os.path.join(b, "Contents")) else "_CodeSignature/CodeResources")
            crb = open(cr, "rb").read() if os.path.isfile(cr) else None
            br = rel(b); exe = info.get("CFBundleExecutable")
            exe_rel = None
            if exe:
                for c in ("Contents/MacOS/" + exe, exe, "Versions/A/" + exe):
                    if os.path.lexists(os.path.join(b, c)): exe_rel = posixpath.join(br, c) if br else c; break
            dig = lambda x: None if x is None else {"sha1": hashlib.sha1(x).hexdigest(), "sha256": hashlib.sha256(x).hexdigest(), "sha384": hashlib.sha384(x).hexdigest()}
            out["bundles"].append({"path": br, "ext": os.path.splitext(b)[1].replace(".app-id", ".app"), "macos_layout": os.path.isdir(os.path.join(b, "Contents")), "info": sel,
                                   "info_digest": dig(raw), "resources_digest": dig(crb), "executable": exe_rel, "profile": profile_of(b)})
        wanted = {x[1] for sl in out["machos"].values() for m in sl for x in m.get("imports", [])}
        for sl in out["machos"].values():
            for m in sl: m["exports"] = sorted(set(m.get("exports", [])) & wanted)
        return out


def metallib(b):
    sys.path.insert(0, os.path.join(REPO, "scripts", "metal-wine"))
    import mtlb  # noqa: E402
    try:
        r = mtlb.parse(b)
        return {"platform_word": r["platform_word"], "os": r["os"], "os_version": r["os_version"], "functions": len(r["functions"]),
                "hash_ok": all(f["hash_ok"] for f in r["functions"]), "air": sorted({tuple(f["air"]) for f in r["functions"]})}
    except Exception as e:
        return {"error": str(e)}


# ---------- rules ----------

class Ctx:
    def __init__(self, f, resolver, target):
        self.f, self.r, self.t = f, resolver, target
        self.kind, self.os, self.mode = target["kind"], target["os"], target.get("mode") or ("exec" if target["kind"] == "macos" else "simctl")
        self.findings = []

    def add(self, rule, sev, where, detail):
        self.findings.append({"rule": rule, "severity": sev, "where": where, "detail": detail})


def norm(path, links):
    """A bundle-relative path with symlinks (Versions/Current, F.framework/F) followed."""
    parts, out, n = [p for p in path.split("/") if p not in ("", ".")], [], 0
    while parts:
        p = parts.pop(0)
        if p == "..":
            if not out: return None
            out.pop(); continue
        cur = "/".join(out + [p])
        if cur in links and n < 40:
            n += 1; tgt = links[cur]
            if tgt.startswith("/"): return None
            parts = [x for x in tgt.split("/") if x] + parts; continue
        out.append(p)
    return "/".join(out)


def pick(slices, kind, image_is_exec):
    """The slice the host would run. macOS: arm64e with ptrauth ABI 1 or later, then arm64, then any arm64e; simulators: arm64, then arm64e."""
    by = {}
    for s in slices: by.setdefault(s["arch"], s)
    if kind == "macos":
        e = by.get("arm64e")
        if e and (not image_is_exec or (e.get("ptrauth_abi") or 0) >= 1): return e
        return by.get("arm64") or e or by.get("x86_64")
    if kind == "watchos": return by.get("arm64_32") or by.get("arm64")
    if kind in DEVICE: return by.get("arm64e") or by.get("arm64")
    return by.get("arm64") or by.get("arm64e") or by.get("x86_64")


def expand(name, loader_dir, exe_dir, rpaths):
    """Candidate paths for an install name: bundle-relative ('@bundle/x') or absolute."""
    def one(p):
        if p.startswith("@executable_path/"): return ["@bundle/" + posixpath.join(exe_dir, p[len("@executable_path/"):])]
        if p.startswith("@loader_path/"): return ["@bundle/" + posixpath.join(loader_dir, p[len("@loader_path/"):])]
        if p.startswith("@rpath/"):
            out = []
            for rp in rpaths:
                for base in one(rp.rstrip("/") + "/"):
                    out.append(base.rstrip("/") + "/" + p[len("@rpath/"):])
            return out
        if p.startswith("@"): return []
        return [p]
    return one(name)


def has_symbol(ctx, lib, sym, target, arch, seen=None):
    seen = seen or set()
    if lib in seen: return False
    seen.add(lib)
    if lib.startswith("@bundle/"):
        m = ctx.bundle_slice(lib[8:], arch)
        if m is None: return False
        if sym in m["exports"]: return True
        return any(has_symbol(ctx, n, sym, target, arch, seen) for n in ctx.resolved.get((lib, "rex"), []))
    L = ctx.r.lookup(lib, target, arch)
    if L is None: return False
    if sym in L.exports: return True
    return any(has_symbol(ctx, n, sym, target, arch, seen) for n in L.reexports)


def check_process(ctx, exe_rel, scope):
    """Load the main executable as dyld would: slices, dependent dylibs (bundle, then SDK), symbols, signatures, AMFI rules."""
    f, kind = ctx.f, ctx.kind
    sev = "launch" if scope == "main" else "nested"
    sl = f["machos"].get(exe_rel)
    if not sl:
        ctx.add("plist.executable", "install" if scope == "main" else "nested", exe_rel, "the executable is not a Mach-O file"); return None
    main = pick(sl, kind, True)
    host_ok = {"macos": ("arm64e", "arm64"), "watchos": ("arm64_32", "arm64")}.get(kind, ("arm64", "arm64e"))
    if main is None or main["arch"] not in host_ok:
        ctx.add("load.arch", sev, exe_rel, f"no slice the host runs: {[s['arch'] for s in sl]} (host runs {list(host_ok)})"); return None
    arch = main["arch"]; plat = main.get("platform")
    if plat not in PLATFORMS[kind]:
        ctx.add("load.platform", "install" if scope == "main" and kind != "macos" else sev, exe_rel, f"built for {plat}, the target runs {PLATFORMS[kind]}"); return None
    if main.get("minos") and vt(main["minos"]) > vt(ctx.os):
        if kind != "macos" or ctx.mode != "exec":   # dyld loads a newer-minos macOS image; LaunchServices refuses it (10.INIX-526: the 27.0 Catalyst lab runs by exec on 26.5, open fails -10825)
            ctx.add("load.minos", "install" if scope == "main" and kind != "macos" else sev, exe_rel, f"minos {main['minos']} > host {ctx.os}")
    if arch == "arm64e":
        if kind in SIM: ctx.add("arm64e.sim", sev, exe_rel, "arm64e simulator executable: launchd_sim refuses to spawn it (7.INIX-206, rc 111)")
        if kind == "macos" and plat in ("macos", "maccatalyst") and main["filetype"] == "execute" and (main.get("ptrauth_abi") or 0) < 1:
            ctx.add("arm64e.abi", sev, exe_rel, f"arm64e macOS executable with ptrauth ABI version {main.get('ptrauth_abi')} (cpusubtype {main['cpusubtype']:#x}); the kernel kills it (7.INIX-206, 7.INIX-429)")
    exe_dir = posixpath.dirname(exe_rel)
    rpaths_main = main.get("rpaths", [])
    queue, loaded, order, libs_of = [(exe_rel, main)], {exe_rel: main}, [], {}
    ctx.resolved = {}
    while queue:
        rel, m = queue.pop(0); order.append((rel, m))
        if m["arch"] == "arm64e" and not m.get("chained_fixups"):
            ctx.add("arm64e.fixups", sev, rel, "arm64e image without LC_DYLD_CHAINED_FIXUPS (dyld: bad bind opcode, 7.INIX-429)")
        rp = list(m.get("rpaths", [])) + [x for x in rpaths_main if x not in m.get("rpaths", [])]
        libs_of[rel] = []
        for d in m.get("dylibs", []):
            got = None; tried = []
            for c in expand(d["name"], posixpath.dirname(rel), exe_dir, rp):
                tried.append(c)
                if c.startswith("@bundle/"):
                    n = norm(c[8:], f["links"])
                    if n is not None and n in f["machos"]:
                        got = "@bundle/" + n; break
                elif ctx.r.lookup(c, plat, arch) is not None: got = c; break
            libs_of[rel].append(got)
            if d["kind"] == "reexport" and got: ctx.resolved.setdefault(("@bundle/" + rel, "rex"), []).append(got)
            if got is None:
                if d["kind"] != "weak": ctx.add("load.dylib", sev, rel, f"Library not loaded: {d['name']} (tried {tried[:4] or ['nothing: unknown prefix']})")
                continue
            if got.startswith("@bundle/") and got[8:] not in loaded:
                cand = [s for s in f["machos"][got[8:]] if s["arch"] == arch]
                if not cand:
                    ctx.add("load.arch", sev, got[8:], f"no {arch} slice (has {[s['arch'] for s in f['machos'][got[8:]]]}): incompatible architecture"); continue
                loaded[got[8:]] = cand[0]; queue.append((got[8:], cand[0]))
    ctx.bundle_slice = lambda r, a: next((s for s in f["machos"].get(r, []) if s["arch"] == a), None)
    missing = []
    for rel, m in order:
        libs = libs_of[rel]
        for o, sym, weak in m.get("imports", []):
            if weak: continue
            if o > 0:
                if o > len(libs): missing.append((rel, sym, f"ordinal {o} out of range")); continue
                lib = libs[o - 1]
                if lib is None: continue          # reported as load.dylib, or a weak dylib (its symbols bind to 0)
                if not has_symbol(ctx, lib, sym, plat, arch): missing.append((rel, sym, lib))
            elif o == -2:
                if not any(l and has_symbol(ctx, l, sym, plat, arch) for l in libs): missing.append((rel, sym, "flat namespace"))
    if missing:
        by = {}
        for rel, sym, lib in missing: by.setdefault((rel, lib), []).append(sym)
        for (rel, lib), syms in sorted(by.items()):
            ctx.add("load.symbol", sev, rel, f"{len(syms)} symbol(s) not found in {lib}: {sorted(syms)[:6]}")
    # signatures and AMFI, for every image of the process
    ents = None
    for rel, m in order:
        s = m.get("signature") or {}
        if not s.get("present"): ctx.add("sig.missing", sev, rel, "no code signature: arm64 code must be at least ad hoc signed"); continue
        if not s.get("valid_superblob") or not s.get("cds"): ctx.add("sig.invalid", sev, rel, "unreadable signature superblob"); continue
        for cd in s["cds"]:
            if cd.get("pages_ok") is False: ctx.add("sig.pages", sev, rel, f"CodeDirectory slot {cd['slot']:#x}: page hashes do not match the file")
            for slot, ok in cd.get("slots_ok", {}).items():
                if not ok: ctx.add("sig.slots", sev, rel, f"special slot {slot} hash does not match its blob")
        if rel == exe_rel: ents = s.get("entitlements") if isinstance(s.get("entitlements"), dict) else {}
    s = main.get("signature") or {}
    if s.get("present") and s.get("valid_superblob"):
        amfi(ctx, exe_rel, main, s, ents or {}, sev, order)
    return main


def bundle_of(f, exe_rel):
    for b in sorted(f["bundles"], key=lambda b: -len(b["path"])):
        if b["executable"] == exe_rel: return b
    return None


def amfi(ctx, rel, m, s, ents, sev, order):
    kind, f = ctx.kind, ctx.f
    b = bundle_of(f, rel)
    xml, der = s.get("entitlements"), s.get("der_entitlements")
    if kind in SIM:
        rk = sorted(k for k in ents if restricted(k))
        if rk:
            ctx.add("amfi.sim-entitlements", sev, rel, f"simulator binary signed with restricted entitlements {rk[:5]}: launchd_sim refuses to spawn it (11.INIX-573: 163 Security policy issue, iOS 26.0 and 27.0)")
        elif ents and vt(ctx.os) < (27,):
            ctx.add("amfi.sim-entitlements", sev, rel, f"simulator binary signed with entitlements {sorted(ents)[:5]}: the 26.x simulator refuses to spawn it (8.INIX-424 LaunchdSimError 162; "
                    "on iOS 27.0 a get-task-allow signature launched, 3.INIX-537)")
    else:
        rk = sorted(k for k in ents if restricted(k))
        prof = b and b.get("profile")
        if rk and s.get("adhoc") and ctx.t.get("sip", True):   # the SIP-disabled mac-vm-apple macOS 26.0 VM ran such a MacLab (INIX-408 macos-native-lifecycle-api)
            ctx.add("amfi.adhoc-restricted", sev, rel, f"ad hoc signature with restricted entitlements {rk[:4]}: AMFI refuses it (10.INIX-508)")
        elif rk and not s.get("adhoc") and not prof:
            ctx.add("amfi.no-profile", sev, rel, f"restricted entitlements {rk[:4]} and no embedded provisioning profile: AMFI -413 'No matching profile found' (11.INIX-573)")
        if prof and not prof.get("error"):
            team = s.get("team"); cert = s.get("cert") or {}
            if team and prof["teams"] and team not in prof["teams"]: ctx.add("amfi.profile", sev, rel, f"signature team {team} not in the profile's {prof['teams']}")
            if cert.get("sha1") and prof["certs"] and cert["sha1"] not in prof["certs"]: ctx.add("amfi.profile", sev, rel, "signing certificate is not in the profile's DeveloperCertificates")
            now = ctx.t.get("now")
            if now and prof.get("expires") and prof["expires"][:10] < now: ctx.add("amfi.profile", sev, rel, f"profile expired {prof['expires'][:10]}")
            pe = prof.get("entitlements") or {}
            sys.path.insert(0, os.path.join(REPO, "scripts", "signing"))
            from signlib import ent_granted  # noqa: E402
            for k, v in ents.items():
                if k.startswith("com.apple.security.") and k != "com.apple.security.application-groups": continue
                if k not in pe or not ent_granted(k, v, pe[k]): ctx.add("amfi.profile", sev, rel, f"entitlement {k} is not granted by the profile")
        if kind in DEVICE and prof and not prof.get("error") and not prof.get("all_devices") and not prof.get("devices"):
            # INIX-607: an App Store profile lists no devices; installd accepts such an app only from the App Store or TestFlight (Apple's distribution documentation)
            # verify, not install: the IPA is valid for its purpose, so strict mode must not fail every App Store build
            ctx.add("amfi.store-profile", "verify", rel, f"profile {prof.get('name')!r} provisions no device (an App Store profile): a device install outside the App Store or TestFlight is refused")
        if kind in DEVICE and xml and der is None:
            ctx.add("amfi.der-missing", "install", rel, "XML entitlements without DER entitlements: iOS 15 and later refuse the install")
        if kind in DEVICE and s.get("adhoc"):
            ctx.add("amfi.device-adhoc", "install", rel, "ad hoc signature: a device needs a profile-backed signature")
        if kind == "macos" and s.get("runtime") and not s.get("adhoc") and not ents.get("com.apple.security.cs.disable-library-validation"):
            for r2, m2 in order[1:]:
                s2 = m2.get("signature") or {}
                if s2.get("team") != s.get("team") or s2.get("adhoc"):
                    ctx.add("amfi.library-validation", sev, r2, f"hardened runtime with library validation: team {s2.get('team')} of the library is not the app's {s.get('team')}")
    if isinstance(xml, dict) and isinstance(der, dict) and jsonable(xml) != der:
        ctx.add("amfi.ent-mismatch", sev, rel, "XML and DER entitlements differ")
    if isinstance(der, str): ctx.add("amfi.ent-mismatch", sev, rel, f"DER entitlements {der}")
    team = s.get("team")
    if team and not s.get("adhoc"):
        aid = ents.get("application-identifier") or ents.get("com.apple.application-identifier")
        if aid and not str(aid).startswith(team + "."): ctx.add("amfi.team", sev, rel, f"application-identifier {aid} is not prefixed by the signing team {team}")
        tid = ents.get("com.apple.developer.team-identifier")
        if tid and tid != team: ctx.add("amfi.team", sev, rel, f"team-identifier entitlement {tid} is not the signing team {team}")
    # the signature seals the bundle's Info.plist and CodeResources
    if b:
        vsev = "verify" if kind == "macos" else ("install" if sev == "launch" else sev)   # macOS: exec does not check the seal (codesign --verify and Gatekeeper do); iOS: installd does
        for cd in s.get("cds", []):
            trunc = 40 if cd.get("hash_type") == 3 else None
            for key, dg, what in (("info_plist_hash", b.get("info_digest"), "Info.plist"), ("resources_hash", b.get("resources_digest"), "CodeResources")):
                want = cd.get(key)
                if want is None: continue
                have = (dg or {}).get("sha1" if cd.get("hash_type") == 1 else "sha384" if cd.get("hash_type") == 4 else "sha256")
                if have is None or (have[:trunc] if trunc else have) != want:
                    ctx.add("sig.seal", vsev, rel, f"the signature's {what} hash does not match the bundle's {what}" + (" (missing)" if have is None else ""))


def check_plists(ctx, top):
    f, kind = ctx.f, ctx.kind
    ios_family = kind != "macos"
    tb = next(b for b in f["bundles"] if b["path"] == top)
    for b in f["bundles"]:
        if not (b["path"] == top or b["path"].startswith(top + "/") or top == ""): continue
        if b["ext"] not in (".app", ".appex", ".xpc"): continue
        main = b["path"] == top; sev = "install" if main and ios_family else ("launch" if main else "nested")
        if ios_family and not main: sev = "install"   # installd validates every nested app and extension
        info = b["info"]; where = b["path"] or "."
        if not info.get("CFBundleIdentifier"): ctx.add("plist.identifier", sev, where, "no CFBundleIdentifier")
        if not info.get("CFBundleExecutable") or not b.get("executable"): ctx.add("plist.executable", sev, where, f"CFBundleExecutable {info.get('CFBundleExecutable')!r} names no file")
        if ios_family and not info.get("CFBundleVersion"): ctx.add("plist.version", sev, where, "no CFBundleVersion")
        if ios_family and b["ext"] == ".appex" and info.get("extension_point") in DISPLAY_NAME_POINTS and not str(info.get("CFBundleDisplayName") or "").strip():
            ctx.add("plist.appex-display-name", "install", where, f"{info['extension_point']} extension without a non-empty CFBundleDisplayName: installd refuses the app (11.INIX-573, iOS 27.0 simulator)")
        if ios_family and not main and b["ext"] in (".appex", ".app") and info.get("CFBundleIdentifier") and tb["info"].get("CFBundleIdentifier"):
            parent = next((p for p in sorted(f["bundles"], key=lambda x: -len(x["path"])) if p["ext"] == ".app" and p["path"] != b["path"] and b["path"].startswith((p["path"] + "/") if p["path"] else "")), None)
            pid = parent and parent["info"].get("CFBundleIdentifier")
            if pid and not info["CFBundleIdentifier"].startswith(pid + "."):
                ctx.add("plist.id-prefix", "install", where, f"{info['CFBundleIdentifier']} is not prefixed by its parent's {pid}.")
        if main:
            mos = info.get("LSMinimumSystemVersion") if kind == "macos" else info.get("MinimumOSVersion")
            if mos and vt(mos) > vt(ctx.os):
                if kind == "macos":
                    if ctx.mode == "launchservices": ctx.add("plist.minos", "launch", where, f"LSMinimumSystemVersion {mos} > host {ctx.os}: LaunchServices refuses (-10825, 10.INIX-544)")
                else: ctx.add("plist.minos", "install", where, f"MinimumOSVersion {mos} > host {ctx.os}: installd refuses ('Requires a Newer Version', 11.INIX-573)")
            fam = FAMILY.get(kind.replace("-sim", ""))
            if fam and info.get("UIDeviceFamily") and not (set(info["UIDeviceFamily"]) & fam):
                ctx.add("plist.family", "install", where, f"UIDeviceFamily {info['UIDeviceFamily']} has none of {sorted(fam)}")


def lifecycle(ctx, exe_rel, main, top):
    if main is None: return
    b = bundle_of(ctx.f, exe_rel)
    if not b or b["ext"] != ".app": return
    # The watch-only iPhone stub is deliberately non-launchable. Its executable and seal still need to pass check_process.
    if (ctx.kind == "ios" and not top and b["info"].get("ITSWatchOnlyContainer") is True
            and b["info"].get("LSApplicationLaunchProhibited") is True
            and any(x["path"].startswith("Watch/") and x["ext"] == ".app" and x["info"].get("WKWatchOnly") is True for x in ctx.f["bundles"])):
        return
    names = [x[1] for x in main.get("imports", [])]
    if not any(any(k in n for k in RUNLOOP) for n in names):
        ctx.add("lifecycle.no-runloop", "exit", exe_rel, "the app executable imports no run loop entry point (UIApplicationMain, NSApplicationMain, SwiftUI App.main, dispatch_main, ...): main returns and the process exits")
        return
    if ctx.kind in ("ios", "ios-sim") and vt(ctx.os) >= (27,) and main.get("platform") in ("ios", "ios-simulator") and not b["info"].get("has_scene_manifest"):
        if any("UIApplicationMain" in n for n in names) and not any(SWIFTUI_APP in n for n in names):
            ctx.add("lifecycle.no-scene", "exit", exe_rel, "UIKit app without UIApplicationSceneManifest on iOS 27: the app exits at once (3.INIX-537 run 40909277049)")


def metal(ctx, top):
    for rel, r in sorted(ctx.f["metallibs"].items()):
        if top and not rel.startswith(top + "/"): continue
        b = next((x for x in sorted(ctx.f["bundles"], key=lambda x: -len(x["path"])) if rel.startswith((x["path"] + "/") if x["path"] else "")), None)
        exe = b and b.get("executable") and ctx.f["machos"].get(b["executable"])
        plat = exe and pick(exe, ctx.kind, True) and pick(exe, ctx.kind, True).get("platform")
        if r.get("error"): ctx.add("metal.container", "resource", rel, r["error"]); continue
        if not r.get("hash_ok"): ctx.add("metal.container", "resource", rel, "a function's bitcode hash does not match")
        want = METAL_OS.get(plat)
        if want is not None and r["os"] != want: ctx.add("metal.platform", "resource", rel, f"metallib OS byte {r['os']:#x}, the bundle is {plat} ({want:#x}): the library will not load")
        osv = r.get("os_version")
        if isinstance(osv, int) and osv and (osv >> 16 if osv > 0xFFFF else osv) > vt(ctx.os)[0]:
            ctx.add("metal.os", "resource", rel, f"metallib built for OS {osv >> 16 if osv > 0xFFFF else osv}, host {ctx.os}")


def evaluate(f, resolver, target):
    ctx = Ctx(f, resolver, target)
    top = target.get("component") or ""
    tb = next((b for b in f["bundles"] if b["path"] == top), None)
    if tb is None: raise SystemExit(f"{f['name']}: no bundle at {top!r}")
    check_plists(ctx, top)
    main = check_process(ctx, tb["executable"], "main") if tb.get("executable") else None
    lifecycle(ctx, tb.get("executable"), main, top)
    for b in f["bundles"]:
        if b["path"] != top and b["path"].startswith((top + "/") if top else "") and b["ext"] in (".appex", ".app", ".xpc") and b.get("executable"):
            if b["path"].startswith("Watch/") and ctx.kind in WATCH_KIND: continue   # the watch app and its extensions run on the paired watch
            check_process(ctx, b["executable"], "nested")
    metal(ctx, top)
    sev = {x["severity"] for x in ctx.findings}
    verdict = "static-fail" if sev & set(SEVERE) else "static-warn" if sev else "static-clean"
    seen, uniq = set(), []
    for x in ctx.findings:
        k = (x["rule"], x["where"], x["detail"])
        if k not in seen: seen.add(k); uniq.append(x)
    return {"name": f["name"], "target": target, "verdict": verdict, "findings": uniq,
            "note": "static result: a static-clean verdict means no static cause was found, never that the app launched"}


# ---------- verdict: the hook of `inix build` and the sign stage (INIX-607) ----------

KIND_OF = {"ios": "ios", "ios-simulator": "ios-sim", "tvos": "tvos", "tvos-simulator": "tvos-sim", "watchos": "watchos", "watchos-simulator": "watchos-sim",
           "xros": "xros", "xros-simulator": "xros-sim", "macos": "macos", "maccatalyst": "macos"}
TRIPLE_OS = {"ios": "ios", "ios-sim": "ios-simulator", "tvos": "tvos", "tvos-sim": "tvos-simulator", "watchos": "watchos", "watchos-sim": "watchos-simulator",
             "xros": "xros", "xros-sim": "xros-simulator", "macos": "macosx"}


def sdk_settings_version(root):
    try: return json.load(open(os.path.join(root, "SDKSettings.json")))["Version"]
    except (OSError, ValueError, KeyError): return None


SDK_DIR = {"ios": "iPhoneOS", "ios-sim": "iPhoneSimulator", "tvos": "AppleTVOS", "tvos-sim": "AppleTVSimulator", "watchos": "WatchOS", "watchos-sim": "WatchSimulator",
           "xros": "XROS", "xros-sim": "XRSimulator", "macos": "MacOSX"}


def verdict(path, swift_sdks=None, sdk=None, os_=None, mode=None, now=None, xcode_sdks=None):
    """Facts of the bundle at path, the target kind from its main executable's LC_BUILD_VERSION, the SDK from the Darwin Swift SDK bundle's triple of that
    platform (or sdk), the host OS from that SDK's SDKSettings.json (or os_). Returns the evaluate() result, or {"verdict": "unchecked", "reason"}."""
    f = facts(path, os.path.basename(path.rstrip("/")))
    tb = next((b for b in f["bundles"] if b["path"] == ""), None)
    exe = tb and tb.get("executable")
    sl = (f["machos"].get(exe) or [None])[0] if exe else None
    if not sl: return {"name": f["name"], "verdict": "unchecked", "reason": "no main executable", "findings": []}
    kind = KIND_OF.get(sl["platform"])
    if not kind: return {"name": f["name"], "verdict": "unchecked", "reason": f"platform {sl['platform']} has no launch target", "findings": []}
    if sdk is None and xcode_sdks:   # INIX-610: an Xcode sdks folder as the downloads trees lay it out (DOWNLOADS/xcode-27-cirrus/sdks)
        d = SDK_DIR[kind]; sdk = os.path.join(xcode_sdks, f"{d}.platform/Developer/SDKs/{d}.sdk")
    if sdk is None and swift_sdks:
        m = os.path.join(swift_sdks, "darwin.artifactbundle", "swift-sdk.json")
        try: tt = json.load(open(m))["targetTriples"]
        except (OSError, ValueError, KeyError): tt = {}
        want = "apple-" + TRIPLE_OS[kind]
        keys = sorted(k for k in tt if k.endswith(want)); keys.sort(key=lambda k: not k.startswith(sl["arch"] + "-"))
        if keys: sdk = os.path.join(os.path.dirname(m), tt[keys[0]]["sdkRootPath"])
    if not sdk or not os.path.isdir(sdk):
        return {"name": f["name"], "verdict": "unchecked", "reason": f"no SDK for {kind} (sdk {sdk!r}, swift_sdks {swift_sdks!r})", "findings": []}
    host = os_ or sdk_settings_version(sdk)
    if not host: return {"name": f["name"], "verdict": "unchecked", "reason": f"{sdk} has no SDKSettings.json Version; pass --os", "findings": []}
    tg = {"kind": kind, "os": host}
    if kind == "macos": tg["mode"] = mode or "launchservices"   # an app is opened through LaunchServices; --mode exec for a direct exec
    if now: tg["now"] = now
    r = evaluate(f, tbd.Sdk(sdk), tg); r["sdk"] = sdk
    return r


# ---------- slices and the gate ----------

def wanted(fs):
    return {x[1] for f in fs for sl in f["machos"].values() for m in sl for x in m.get("imports", [])}


def outcome(r):
    """launched, install-refused, launch-failed, exited or not-run, from one trimmed launch record of 11.INIX-573."""
    if r.get("refused"): return "not-run"
    if r.get("install_exit"): return "install-refused"
    if r.get("alive"): return "launched"
    return "exited" if r.get("launch_exit") == 0 else "launch-failed"


def gate(path, table=False):
    g = json.load(open(path)); base = os.path.dirname(os.path.abspath(path))
    load = lambda p: json.load(open(os.path.join(base, p)))
    slices, factc, rows, bad = {}, {}, [], []
    records = {r: load(r) for r in g.get("launch_records", [])}
    used = set()
    for c in g["cases"]:
        if "record" in c:   # the observed result comes from the raw launch record, so a case cannot claim another outcome
            fn, name = c["record"]; hit = next((x for x in records[fn]["cases"] if x["case"] == name), None); used.add((fn, name))
            if hit is None or outcome(hit) != c["observed"]:
                bad.append(c["id"]); rows.append({"id": c["id"], "evidence": c["evidence"], "observed": c["observed"], "observed_detail": "", "verdict": "-", "static_fail_rules": [], "all_rules": [], "match": False,
                                                  "why": f"record {name} says {hit and outcome(hit)}", "findings": []}); continue
        f = factc.setdefault(c["facts"], load(c["facts"]))
        sl = slices.setdefault(c["slice"], tbd.Slice(load(c["slice"])))
        r = evaluate(f, sl, c["target"])
        fails = sorted({x["rule"] for x in r["findings"] if x["severity"] in SEVERE})
        obs = c["observed"]; ok, why = True, ""
        if obs == "not-run":
            why = "not run: " + (c.get("undetectable") or "") + f"; static prediction only: {r['verdict']} {fails}"
            if "predict" in c and sorted(c["predict"]) != fails: ok, why = False, f"predicted {sorted(c['predict'])}, flagged {fails}"
        elif obs == "launched":
            if r["verdict"] == "static-fail": ok, why = False, f"false positive: {fails}"
            else: why = "no static fail, so no false positive (the launch is the evidence's, not this tool's)"
        elif c.get("undetectable"):
            if fails: ok, why = False, f"listed as not statically detectable but flagged {fails}"
            else: why = "not statically detectable: " + c["undetectable"]
        else:
            miss = [x for x in c.get("expect", []) if x not in fails]
            if not c.get("expect"): ok, why = False, "a failure with neither expected rules nor an undetectable reason"
            elif miss: ok, why = False, f"missed {miss}"
            else: why = "explained by " + ", ".join(c["expect"])
        rows.append({"id": c["id"], "evidence": c["evidence"], "observed": obs, "observed_detail": c.get("detail", ""), "verdict": r["verdict"], "static_fail_rules": fails,
                     "all_rules": sorted({x["rule"] for x in r["findings"]}), "match": ok, "why": why, "findings": r["findings"]})
        if not ok: bad.append(c["id"])
    doc = g.get("documented", [])
    for d in doc:
        if not d.get("evidence") or not (d.get("undetectable") or (d.get("rule") and d.get("self_test"))): bad.append("documented " + d.get("id", "?"))
        elif d.get("rule") and d["rule"] not in RULES: bad.append(f"documented {d['id']}: unknown rule {d['rule']}")
    for fn, d in records.items():
        for x in d["cases"]:
            if (fn, x["case"]) not in used: bad.append(f"unlisted record {fn}:{x['case']}")
    res = {"schema": "inix-593-gate-v1", "cases": len(rows), "mismatches": bad, "explained": sum(1 for x in rows if x["why"].startswith("explained")),
           "launched_clean": sum(1 for x in rows if x["observed"] == "launched" and x["match"]), "not_run": sum(1 for x in rows if x["observed"] == "not-run"),
           "predicted": sum(1 for c in g["cases"] if c["observed"] == "not-run" and "predict" in c),
           "documented_static": [d["id"] for d in doc if d.get("rule")], "undetectable": [d["id"] for d in doc if d.get("undetectable")], "rows": rows,
           "note": "static results only; a launched case that the checker does not flag shows no false positive, it is not a runtime pass by this tool"}
    return res


def print_table(res):
    print("| Case | Observed | Static verdict | Static fail rules | Gate |")
    print("|---|---|---|---|---|")
    for x in res["rows"]:
        print(f"| {x['id']} | {x['observed']}{(': ' + x['observed_detail']) if x['observed_detail'] else ''} | {x['verdict']} | {', '.join(x['static_fail_rules']) or '-'} | {'ok' if x['match'] else 'MISMATCH'}: {x['why']} |")


# ---------- self-test: synthetic Mach-O files ----------

def _cd(code, ident, flags, special, team=None, page=12, htype=2):
    H = hashlib.sha256; hs = 32
    ident_b = ident.encode() + b"\0"; team_b = (team.encode() + b"\0") if team else b""
    hdr_len = 88
    ioff = hdr_len; toff = ioff + len(ident_b) if team else 0
    nspecial = max(special) if special else 0
    hoff = hdr_len + len(ident_b) + len(team_b) + nspecial * hs
    ps = 1 << page; npages = (len(code) + ps - 1) // ps
    total = hoff + npages * hs
    b = struct.pack(">IIIIIIIIIBBBBI", 0xFADE0C02, total, 0x20400, flags, hoff, ioff, nspecial, npages, len(code), hs, htype, 0, page, 0)
    b += struct.pack(">II", 0, toff) + struct.pack(">IQ", 0, 0) + struct.pack(">QQQ", 0, 0, 0)
    assert len(b) == hdr_len, len(b)
    b += ident_b + team_b
    for n in range(nspecial, 0, -1): b += special.get(n, b"\0" * hs)
    for p in range(npages): b += H(code[p * ps:(p + 1) * ps]).digest()
    return b


def _der(x):
    def tlv(tag, body):
        n = len(body); ln = bytes([n]) if n < 128 else bytes([0x80 | ((n.bit_length() + 7) // 8)]) + n.to_bytes((n.bit_length() + 7) // 8, "big")
        return bytes([tag]) + ln + body
    if isinstance(x, bool): return tlv(0x01, b"\xff" if x else b"\0")
    if isinstance(x, int): return tlv(0x02, x.to_bytes(max(1, (x.bit_length() + 8) // 8), "big", signed=True))
    if isinstance(x, str): return tlv(0x0C, x.encode())
    if isinstance(x, list): return tlv(0x30, b"".join(_der(v) for v in x))
    if isinstance(x, dict): return tlv(0xB0, b"".join(tlv(0x30, _der(k) + _der(v)) for k, v in sorted(x.items())))


def _trie(names):
    """A flat export trie (root with one edge per name)."""
    kids = b""; offs = []
    root_len = 1 + 1 + sum(len(n) + 1 + 2 for n in names)   # terminal 0, count, edges with 2-byte uleb offsets
    off = root_len; leaves = b""
    for n in names:
        leaf = b"\x02\x00\x00\x00"  # terminal size 2 (flags 0, address 0), no children
        kids += n.encode() + b"\0" + bytes([0x80 | (off & 0x7F), off >> 7]); leaves += leaf; off += len(leaf)
    return b"\x00" + bytes([len(names)]) + kids + leaves


def mk(arch="arm64", ftype=2, platform=7, minos=(26, 0), dylibs=(), rpaths=(), imports=(), exports=(), ents=None, der=True, adhoc=True, team=None, cms=False,
       chained=True, abi=None, identifier="t", tamper=False, info_hash=None):
    """A minimal thin Mach-O: header, LC_BUILD_VERSION, dylibs, rpaths, LC_MAIN, LC_DYLD_CHAINED_FIXUPS or LC_DYLD_INFO_ONLY, LC_DYLD_EXPORTS_TRIE, LC_CODE_SIGNATURE."""
    cpu, sub = 0x0100000C, 0
    if arch == "arm64e": sub = 2 | ((0x80000000 | (abi << 24)) if abi is not None else 0)
    if arch == "x86_64": cpu, sub = 0x01000007, 3
    cmds = []
    pad = lambda b: b + b"\0" * (-len(b) % 8)
    mi = lambda v: (v[0] << 16) | (v[1] << 8)
    cmds.append(struct.pack("<IIIIII", 0x32, 24, platform, mi(minos), mi((27, 0)), 0))
    for name, kind in dylibs:
        c = {"load": 0xC, "weak": 0x80000018, "reexport": 0x8000001F}[kind]
        body = pad(struct.pack("<IIIIII", c, 0, 24, 2, 0x10000, 0x10000) + name.encode() + b"\0"); cmds.append(body[:4] + struct.pack("<I", len(body)) + body[8:])
    for rp in rpaths:
        body = pad(struct.pack("<III", 0x8000001C, 0, 12) + rp.encode() + b"\0"); cmds.append(body[:4] + struct.pack("<I", len(body)) + body[8:])
    if ftype == 2: cmds.append(struct.pack("<IIQQ", 0x80000028, 24, 0, 0))
    if ftype == 6:
        body = pad(struct.pack("<IIIIII", 0xD, 0, 24, 2, 0x10000, 0x10000) + b"@rpath/x\0"); cmds.append(body[:4] + struct.pack("<I", len(body)) + body[8:])
    # linkedit payloads
    if chained:
        pool = b"\0"; ent_tbl = b""
        for o, n, w in imports:
            ent_tbl += struct.pack("<I", (o & 0xFF) | (int(w) << 8) | (len(pool) << 9)); pool += n.encode() + b"\0"
        fix = struct.pack("<7I", 0, 28, 28, 28 + len(ent_tbl), len(imports), 1, 0) + ent_tbl + pool
    else:
        fix = b""
        for o, n, w in imports: fix += bytes([0x10 | (o & 0xF), 0x40 | int(w)]) + n.encode() + b"\0" + b"\x90"
        fix += b"\0"
    fix = pad(fix); trie = pad(_trie(list(exports))) if exports else b""
    ncmd_extra = 3 + (1 if exports else 0)
    hdr_size = 32 + sum(len(c) for c in cmds) + 16 * ncmd_extra + 80 + 72
    hdr_size = (hdr_size + 15) & ~15
    fix_off = 0x1000; trie_off = fix_off + len(fix); sig_off = (trie_off + len(trie) + 15) & ~15
    cmds.append(struct.pack("<II16sQQQQIIII", 0x19, 72 + 80, b"__TEXT", 0, 0x1000, 0, 0x1000, 5, 5, 1, 0) + struct.pack("<16s16sQQIIIIIIII", b"__text", b"__TEXT", 0, 0, 0, 0, 0, 0, 0, 0, 0, 0))
    cmds.append(struct.pack("<IIII", 0x80000034 if chained else 0x80000022, 16, fix_off, len(fix)) if chained else struct.pack("<II10I", 0x80000022, 48, 0, 0, fix_off, len(fix), 0, 0, 0, 0, 0, 0))
    if exports: cmds.append(struct.pack("<IIII", 0x80000033, 16, trie_off, len(trie)))
    cs_cmd_index = len(cmds); cmds.append(None)
    body = b"".join(c for c in cmds if c is not None)
    ncmds = len(cmds)
    head = struct.pack("<IiIIIIII", 0xFEEDFACF, cpu, sub, ftype, ncmds, len(body) + 16, 0x200085, 0)
    # signature
    blobs = []
    xml = plistlib.dumps(ents) if ents is not None else None
    if xml is not None: blobs.append((5, struct.pack(">II", 0xFADE7171, 8 + len(xml)) + xml))
    if ents is not None and der:
        dd = _der(ents); dd = bytes([0x70]) + (bytes([len(dd) + 3]) if len(dd) + 3 < 128 else bytes([0x82]) + (len(dd) + 3).to_bytes(2, "big")) + b"\x02\x01\x01" + dd
        blobs.append((7, struct.pack(">II", 0xFADE7172, 8 + len(dd)) + dd))
    reqs = struct.pack(">III", 0xFADE0C01, 12, 0); blobs.append((2, reqs))
    pre = head + body + struct.pack("<IIII", 0x1D, 16, sig_off, 0)
    code_len = sig_off
    # code (to sig_off) is known once the signature size is known; signature size does not depend on code bytes
    def build(cslen):
        h = pre[:-8] + struct.pack("<II", sig_off, cslen)
        h = h + b"\0" * (fix_off - len(h))
        code = h + fix + trie; code = code + b"\0" * (sig_off - len(code))
        special = {k: hashlib.sha256(bl).digest() for k, bl in blobs}
        if info_hash: special[1] = bytes.fromhex(info_hash)
        cd = _cd(code, identifier, (0x2 if adhoc else 0), special, team=team)
        items = [(0, cd)] + blobs + ([(0x10000, struct.pack(">II", 0xFADE0B01, 8 + 32) + b"\x30" * 32)] if cms else [])
        idx = b"".join(struct.pack(">II", t, 0) for t, _ in items)
        off = 12 + 8 * len(items); tab = b""; data = b""
        for t, bl in items: tab += struct.pack(">II", t, off + len(data)); data += bl
        sb = struct.pack(">III", 0xFADE0CC0, 12 + len(tab) + len(data), len(items)) + tab + data
        return code, sb
    code, sb = build(0)
    code, sb = build(len(sb))
    out = bytearray(code + sb)
    if tamper: out[fix_off - 1] ^= 1
    return bytes(out)


def self_test():
    t0 = tempfile.mkdtemp(prefix="inix593-")
    try:
        sdk = os.path.join(t0, "sdk")
        def w(p, s): os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "w").write(s)
        w(f"{sdk}/usr/lib/libSystem.B.tbd", """--- !tapi-tbd
tbd-version:     4
targets:         [ arm64-ios-simulator, arm64e-macos, arm64-maccatalyst ]
install-name:    '/usr/lib/libSystem.B.dylib'
reexported-libraries:
  - targets:         [ arm64-ios-simulator, arm64e-macos, arm64-maccatalyst ]
    libraries:       [ '/usr/lib/system/libdispatch.dylib' ]
exports:
  - targets:         [ arm64-ios-simulator, arm64e-macos ]
    symbols:         [ _exit, _malloc,
                       '_quoted$sym' ]
--- !tapi-tbd
tbd-version:     4
targets:         [ arm64-ios-simulator, arm64e-macos, arm64-maccatalyst ]
install-name:    '/usr/lib/system/libdispatch.dylib'
exports:
  - targets:         [ arm64-ios-simulator, arm64e-macos, arm64-maccatalyst ]
    symbols:         [ _dispatch_main ]
...
""")
        w(f"{sdk}/System/Library/Frameworks/UIKit.framework/UIKit.tbd", """--- !tapi-tbd
tbd-version:     4
targets:         [ arm64-ios-simulator ]
install-name:    '/System/Library/Frameworks/UIKit.framework/UIKit'
exports:
  - targets:         [ arm64-ios-simulator ]
    symbols:         [ _UIApplicationMain ]
    objc-classes:    [ UIView ]
...
""")
        S = tbd.Sdk(sdk)
        assert S.lookup("/usr/lib/libSystem.B.dylib", "ios-simulator", "arm64").exports >= {"_exit", "_quoted$sym"}
        assert S.lookup("/usr/lib/libSystem.B.dylib", "macos", "arm64").exports >= {"_exit"}, "an arm64 process binds to an arm64e-macos stub"
        assert S.lookup("/usr/lib/libSystem.B.dylib", "tvos-simulator", "arm64") is None
        assert "_OBJC_CLASS_$_UIView" in S.lookup("/System/Library/Frameworks/UIKit.framework/UIKit", "ios-simulator", "arm64").exports
        assert tbd.flow_list("a, 'b''c', \"d\"") == ["a", "b'c", "d"]
        LS, UI = "/usr/lib/libSystem.B.dylib", "/System/Library/Frameworks/UIKit.framework/UIKit"
        base_imp = [(1, "_exit", False), (2, "_UIApplicationMain", False), (2, "_OBJC_CLASS_$_UIView", False), (1, "_dispatch_main", False)]

        def app(name, exe=None, info=None, extra=(), ios=True, profile=None, metallib=None):
            a = os.path.join(t0, name, "X.app"); shutil.rmtree(os.path.dirname(a), ignore_errors=True)
            os.makedirs(a)
            inf = {"CFBundleIdentifier": "uk.t.x", "CFBundleExecutable": "X", "CFBundleVersion": "1", "MinimumOSVersion": "26.0", "UIDeviceFamily": [1, 2], **(info or {})}
            mac = not ios
            ip = os.path.join(a, "Contents/Info.plist" if mac else "Info.plist"); os.makedirs(os.path.dirname(ip), exist_ok=True)
            raw = plistlib.dumps(inf); open(ip, "wb").write(raw)
            ep = os.path.join(a, "Contents/MacOS/X" if mac else "X"); os.makedirs(os.path.dirname(ep), exist_ok=True)
            open(ep, "wb").write(exe(hashlib.sha256(raw).hexdigest()) if callable(exe) else exe)
            for rel, data in extra:
                p = os.path.join(a, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
                open(p, "wb").write(data(a) if callable(data) else data)
            if profile: open(os.path.join(a, "Contents/embedded.provisionprofile" if mac else "embedded.mobileprovision"), "wb").write(b"\x30\x80junk" + plistlib.dumps(profile) + b"tail")
            if metallib: open(os.path.join(a, "default.metallib"), "wb").write(metallib)
            return facts(a, name)

        def run(f, kind="ios-sim", os_="26.0", **kw):
            return evaluate(f, S, {"kind": kind, "os": os_, **kw})
        rules = lambda r: sorted({x["rule"] for x in r["findings"]})
        good = lambda h: mk(dylibs=[(LS, "load"), (UI, "load")], imports=base_imp, info_hash=h)
        r = run(app("good", good)); assert r["verdict"] == "static-clean", r
        # INIX-607 verdict(): target from the executable, SDK from the Darwin Swift SDK bundle, host OS from SDKSettings.json
        ss = os.path.join(t0, "ss", "darwin.artifactbundle"); os.makedirs(ss)
        json.dump({"targetTriples": {"arm64-apple-ios-simulator": {"sdkRootPath": os.path.relpath(sdk, ss)}}}, open(os.path.join(ss, "swift-sdk.json"), "w"))
        w(f"{sdk}/SDKSettings.json", '{"Version": "26.0"}')
        r = verdict(os.path.join(t0, "good", "X.app"), os.path.dirname(ss)); assert r["verdict"] == "static-clean" and r["target"] == {"kind": "ios-sim", "os": "26.0"}, r
        app("vtv", lambda h: mk(platform=8, dylibs=[(LS, "load")], imports=[(1, "_exit", False)], info_hash=h))
        r = verdict(os.path.join(t0, "vtv", "X.app"), os.path.dirname(ss)); assert r["verdict"] == "unchecked" and "no SDK for tvos-sim" in r["reason"], r
        r = verdict(os.path.join(t0, "good", "X.app"), os.path.dirname(ss), os_="25.0"); assert "load.minos" in [x["rule"] for x in r["findings"]] and r["target"]["os"] == "25.0", r
        xs = os.path.join(t0, "xs"); os.makedirs(os.path.join(xs, "iPhoneSimulator.platform/Developer/SDKs")); os.symlink(sdk, os.path.join(xs, "iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk"))
        r = verdict(os.path.join(t0, "good", "X.app"), xcode_sdks=xs); assert r["verdict"] == "static-clean" and r["sdk"].endswith("iPhoneSimulator.sdk"), r
        os.remove(f"{sdk}/SDKSettings.json")
        # minos and platform
        r = run(app("newer", lambda h: mk(minos=(27, 0), dylibs=[(LS, "load"), (UI, "load")], imports=base_imp, info_hash=h), {"MinimumOSVersion": "27.0"}))
        assert {"plist.minos", "load.minos"} <= set(rules(r)) and r["verdict"] == "static-fail", r
        r = run(app("device", lambda h: mk(platform=2, dylibs=[(LS, "load")], imports=[(1, "_exit", False)], info_hash=h))); assert "load.platform" in rules(r), r
        # dylibs and symbols
        r = run(app("nolib", lambda h: mk(dylibs=[(LS, "load"), ("/Library/Frameworks/MultiKit.framework/MultiKit", "load"), (UI, "load")], imports=[(1, "_exit", False), (3, "_UIApplicationMain", False)], info_hash=h)))
        assert "load.dylib" in rules(r), r
        r = run(app("weaklib", lambda h: mk(dylibs=[(LS, "load"), ("/System/Library/Frameworks/New.framework/New", "weak"), (UI, "load")], imports=[(1, "_exit", False), (2, "_n", False), (3, "_UIApplicationMain", False)], info_hash=h)))
        assert r["verdict"] == "static-clean", r
        r = run(app("nosym", lambda h: mk(dylibs=[(LS, "load"), (UI, "load")], imports=base_imp + [(2, "_UIFontTextStyleBody", False), (2, "_weakone", True)], info_hash=h)))
        assert rules(r) == ["load.symbol"] and "_UIFontTextStyleBody" in r["findings"][0]["detail"] and "_weakone" not in r["findings"][0]["detail"], r
        fw = mk(ftype=6, dylibs=[(LS, "load")], exports=["_fw_fn"], imports=[(1, "_exit", False)])
        r = run(app("rpath", lambda h: mk(dylibs=[(LS, "load"), (UI, "load"), ("@rpath/K.framework/K", "load")], rpaths=["@executable_path/Frameworks"], imports=base_imp + [(3, "_fw_fn", False)], info_hash=h),
                    extra=[("Frameworks/K.framework/K", fw), ("Frameworks/K.framework/Info.plist", plistlib.dumps({"CFBundleIdentifier": "k", "CFBundleExecutable": "K"}))]))
        assert r["verdict"] == "static-clean", r
        r = run(app("rpath2", lambda h: mk(dylibs=[(LS, "load"), (UI, "load"), ("@rpath/K.framework/K", "load")], rpaths=["@executable_path/Frameworks"], imports=base_imp + [(3, "_gone", False)], info_hash=h),
                    extra=[("Frameworks/K.framework/K", fw)]))
        assert rules(r) == ["load.symbol"], r
        r = run(app("rpath3", lambda h: mk(dylibs=[(LS, "load"), (UI, "load"), ("@rpath/K.framework/K", "load")], imports=base_imp, info_hash=h), extra=[("Frameworks/K.framework/K", fw)]))
        assert rules(r) == ["load.dylib"], "no LC_RPATH: @rpath does not resolve"
        r = run(app("bind", lambda h: mk(chained=False, dylibs=[(LS, "load"), (UI, "load")], imports=base_imp + [(2, "_nope", False)], info_hash=h)))
        assert rules(r) == ["load.symbol"], r
        # signatures and AMFI
        r = run(app("siments", lambda h: mk(dylibs=[(LS, "load"), (UI, "load")], imports=base_imp, ents={"get-task-allow": True}, info_hash=h))); assert rules(r) == ["amfi.sim-entitlements"], r
        r = run(app("siments27", lambda h: mk(dylibs=[(LS, "load"), (UI, "load")], imports=base_imp, ents={"get-task-allow": True}, info_hash=h), {"UIApplicationSceneManifest": {}}), "ios-sim", "27.0")
        assert r["verdict"] == "static-clean", r
        r = run(app("siments27r", lambda h: mk(dylibs=[(LS, "load"), (UI, "load")], imports=base_imp, ents={"keychain-access-groups": ["x"]}, info_hash=h), {"UIApplicationSceneManifest": {}}), "ios-sim", "27.0")
        assert rules(r) == ["amfi.sim-entitlements"], r
        r = run(app("tamper", lambda h: mk(dylibs=[(LS, "load"), (UI, "load")], imports=base_imp, tamper=True, info_hash=h))); assert "sig.pages" in rules(r), r
        r = run(app("seal", lambda h: mk(dylibs=[(LS, "load"), (UI, "load")], imports=base_imp, info_hash="11" * 32))); assert rules(r) == ["sig.seal"], r
        r = run(app("unsigned", b"\xcf\xfa\xed\xfe" + struct.pack("<iIIIIII", 0x0100000C, 0, 2, 1, 24, 0, 0) + struct.pack("<IIIIII", 0x32, 24, 7, 26 << 16, 27 << 16, 0)))
        assert "sig.missing" in rules(r), r
        mimp = [(1, "_exit", False), (1, "_dispatch_main", False)]
        mac = lambda **kw: (lambda h: mk(platform=1, dylibs=[(LS, "load")], imports=mimp, info_hash=h, **kw))
        minfo = {"LSMinimumSystemVersion": "26.0"}
        r = run(app("macok", mac(), minfo, ios=False), "macos", "26.5"); assert r["verdict"] == "static-clean", r
        r = run(app("adhocr", mac(ents={"application-identifier": "T.uk.t.x"}), minfo, ios=False), "macos", "26.5"); assert rules(r) == ["amfi.adhoc-restricted"], r
        r = run(app("adhocr2", mac(ents={"application-identifier": "T.uk.t.x"}), minfo, ios=False), "macos", "26.0", sip=False); assert r["verdict"] == "static-clean", r
        r = run(app("noprof", mac(ents={"keychain-access-groups": ["T.uk"]}, adhoc=False, team="ABCDE12345", cms=True), minfo, ios=False), "macos", "26.5")
        assert rules(r) == ["amfi.no-profile"], r
        prof = {"Name": "p", "TeamIdentifier": ["ABCDE12345"], "Entitlements": {"application-identifier": "ABCDE12345.uk.t.*"}, "DeveloperCertificates": [], "ExpirationDate": datetime.datetime(2030, 1, 1)}
        r = run(app("prof", mac(ents={"application-identifier": "ABCDE12345.uk.t.x", "keychain-access-groups": ["ABCDE12345.uk"]}, adhoc=False, team="ABCDE12345", cms=True), minfo, ios=False, profile=prof), "macos", "26.5")
        assert rules(r) == ["amfi.profile"] and "keychain-access-groups" in r["findings"][0]["detail"], r
        r = run(app("team", mac(ents={"application-identifier": "OTHER12345.uk.t.x"}, adhoc=False, team="ABCDE12345", cms=True), minfo, ios=False, profile={**prof, "Entitlements": {"application-identifier": "OTHER12345.uk.t.x"}}), "macos", "26.5")
        assert "amfi.team" in rules(r), r
        dev = lambda **kw: (lambda h: mk(platform=2, dylibs=[(LS, "load"), (UI, "load")], imports=base_imp, info_hash=h, adhoc=False, team="ABCDE12345", cms=True,
                                         ents={"application-identifier": "ABCDE12345.uk.t.x"}, **kw))
        amfi_rules = lambda r: [x for x in rules(r) if x.startswith("amfi.")]   # the stub SDK has no device platform, so load.* findings are expected here
        r = run(app("store", dev(), profile=prof), "ios", "26.0"); assert amfi_rules(r) == ["amfi.store-profile"], r
        r = run(app("devprof", dev(), profile={**prof, "ProvisionedDevices": ["00008110-00000000000000AA"]}), "ios", "26.0"); assert amfi_rules(r) == [], r
        r = run(app("dermis", mac(ents={"com.apple.security.app-sandbox": True}, der=False), minfo, ios=False), "macos", "26.5"); assert r["verdict"] == "static-clean", "DER is required on devices only"
        r = run(app("macnew", mac(minos=(27, 0)), {"LSMinimumSystemVersion": "27.0"}, ios=False), "macos", "26.5"); assert r["verdict"] == "static-clean", "direct exec of a newer-minos app"
        r = run(app("macnew2", mac(minos=(27, 0)), {"LSMinimumSystemVersion": "27.0"}, ios=False), "macos", "26.5", mode="launchservices"); assert "plist.minos" in rules(r) and "load.minos" in rules(r), r
        # arm64e
        e = lambda **kw: app("e" + str(len(kw)) + "".join(map(str, kw.values())), mac(arch="arm64e", **kw), minfo, ios=False)
        assert rules(run(e(abi=0), "macos", "26.5")) == ["arm64e.abi"]
        assert run(e(abi=1), "macos", "26.5")["verdict"] == "static-clean"
        assert "arm64e.fixups" in rules(run(e(abi=1, chained=False), "macos", "26.5"))
        r = run(app("esim", lambda h: mk(arch="arm64e", dylibs=[(LS, "load"), (UI, "load")], imports=base_imp, info_hash=h))); assert "arm64e.sim" in rules(r), r
        r = run(app("x86sim", lambda h: mk(arch="x86_64", dylibs=[(LS, "load"), (UI, "load")], imports=base_imp, info_hash=h))); assert rules(r) == ["load.arch"], r
        # plists, lifecycle
        appex = lambda bid, disp: [("PlugIns/E.appex/E", mk(dylibs=[(LS, "load")], imports=[(1, "_exit", False)])),
                                   ("PlugIns/E.appex/Info.plist", plistlib.dumps({"CFBundleIdentifier": bid, "CFBundleExecutable": "E", "CFBundleVersion": "1", **({"CFBundleDisplayName": disp} if disp else {}),
                                                                                   "NSExtension": {"NSExtensionPointIdentifier": "com.apple.share-services"}}))]
        r = run(app("appex", good, extra=appex("uk.t.x.e", "E"))); assert r["verdict"] == "static-clean", r
        r = run(app("appex2", good, extra=appex("uk.t.other", None))); assert {"plist.appex-display-name", "plist.id-prefix"} <= set(rules(r)), r
        r = run(app("loop", lambda h: mk(dylibs=[(LS, "load")], imports=[(1, "_exit", False)], info_hash=h))); assert rules(r) == ["lifecycle.no-runloop"] and r["verdict"] == "static-fail", r
        r = run(app("scene", good), "ios-sim", "27.0"); assert rules(r) == ["lifecycle.no-scene"], r
        r = run(app("scene2", good, {"UIApplicationSceneManifest": {}}), "ios-sim", "27.0"); assert r["verdict"] == "static-clean", r
        r = run(app("family", good, {"UIDeviceFamily": [3]})); assert rules(r) == ["plist.family"], r
        # metallib
        lib = bytearray(b"MTLB" + struct.pack("<HHHBBI", 1, 2, 9, 0, 0x82, 26) + struct.pack("<9Q", 88, 88, 4, 0, 0, 0, 0, 0, 0)); lib[88:] = struct.pack("<I", 0)
        struct.pack_into("<Q", lib, 0x10, len(lib))
        r = run(app("metal", good, metallib=bytes(lib))); assert rules(r) == ["metal.platform"] and r["verdict"] == "static-warn", r
        lib[0x0B] = 0x87; r = run(app("metal2", good, metallib=bytes(lib))); assert r["verdict"] == "static-clean", r
        # DER parse matches XML
        d = {"a": True, "b": ["x", "y"], "c": 3, "d": {"e": "f"}}
        assert macho.der_value(bytes([0x70, len(_der(d)) + 3]) + b"\x02\x01\x01" + _der(d), 0)[0] == d
        # segment section table bounds check (32-bit 84-byte Mach-O and 64-bit 104-byte Mach-O claiming 0xffffffff sections)
        for bad_seg in (
            struct.pack("<7I", 0xFEEDFACE, 0x0200000C, 0, 2, 1, 56, 0) + struct.pack("<II16s8I", macho.LC_SEGMENT, 56, b"__TEXT", 0, 0, 0, 0, 0, 0, 0xFFFFFFFF, 0),
            struct.pack("<8I", 0xFEEDFACF, 0x0100000C, 0, 2, 1, 72, 0, 0) + struct.pack("<II16s4Q4I", macho.LC_SEGMENT_64, 72, b"__TEXT", 0, 0, 0, 0, 0, 0, 0xFFFFFFFF, 0),
        ):
            try: macho.parse(bad_seg); raise AssertionError("overflowing nsects accepted")
            except ValueError as e: assert "overflows load command" in str(e), str(e)
        # slice record and replay give the same verdicts
        f = app("slice", lambda h: mk(dylibs=[(LS, "load"), (UI, "load")], imports=base_imp + [(2, "_UIFontTextStyleBody", False)], info_hash=h))
        rec = tbd.Recorder(tbd.Sdk(sdk), "test", wanted([f]))
        a = evaluate(f, rec, {"kind": "ios-sim", "os": "26.0"}); b = evaluate(f, tbd.Slice(rec.dump()), {"kind": "ios-sim", "os": "26.0"})
        assert a["findings"] == b["findings"] and rules(a) == ["load.symbol"], (a, b)
        # gate: a missed rule and a false positive both fail it; an undetectable case that the checker flags fails it
        gd = os.path.join(t0, "gate"); os.makedirs(gd)
        json.dump(f, open(f"{gd}/f.json", "w")); json.dump(rec.dump(), open(f"{gd}/s.json", "w"))
        tg = {"kind": "ios-sim", "os": "26.0"}
        cases = [{"id": "ok", "evidence": "e", "facts": "f.json", "slice": "s.json", "target": tg, "observed": "launch-failed", "expect": ["load.symbol"]},
                 {"id": "fp", "evidence": "e", "facts": "f.json", "slice": "s.json", "target": tg, "observed": "launched"},
                 {"id": "miss", "evidence": "e", "facts": "f.json", "slice": "s.json", "target": tg, "observed": "install-refused", "expect": ["plist.minos"]},
                 {"id": "und", "evidence": "e", "facts": "f.json", "slice": "s.json", "target": tg, "observed": "launch-failed", "undetectable": "x"}]
        json.dump({"cases": cases}, open(f"{gd}/g.json", "w"))
        res = gate(f"{gd}/g.json"); assert res["mismatches"] == ["fp", "miss", "und"], res["mismatches"]
        used = set(re.findall(r'ctx\.add\("([a-z0-9.-]+)"', open(os.path.abspath(__file__)).read()))
        assert used == set(RULES), used ^ set(RULES)
        print("launch-static self-test ok")
    finally:
        shutil.rmtree(t0, ignore_errors=True)


def main():
    if sys.argv[1:] == ["--self-test"]: return self_test()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("facts"); p.add_argument("path"); p.add_argument("--out", required=True); p.add_argument("--name")
    p = sp.add_parser("slice"); p.add_argument("--sdk", required=True); p.add_argument("--label", required=True); p.add_argument("--facts", nargs="+", required=True)
    p.add_argument("--target", action="append", required=True, help="KIND:OS[:COMPONENT[:MODE]], repeatable"); p.add_argument("--out", required=True)
    p = sp.add_parser("check"); p.add_argument("facts"); g = p.add_mutually_exclusive_group(required=True); g.add_argument("--sdk"); g.add_argument("--slice")
    p.add_argument("--target", required=True); p.add_argument("--os", required=True); p.add_argument("--mode"); p.add_argument("--component")
    p.add_argument("--now"); p.add_argument("--json")
    p = sp.add_parser("verdict", help="the build and sign stage hook: facts and check of one bundle; exit 1 on static-fail only with --strict")
    p.add_argument("path", nargs="?"); p.add_argument("--product-json", help="INIX-610: a build's product.json; its `product` is the bundle to check")
    p.add_argument("--swift-sdks"); p.add_argument("--xcode-sdks"); p.add_argument("--sdk"); p.add_argument("--os", help="the host OS to judge against (launch_host_os); default the SDK version")
    p.add_argument("--mode"); p.add_argument("--now")
    p.add_argument("--strict", action="store_true"); p.add_argument("--out")
    p = sp.add_parser("sdkcheck", help="re-run every gate case against the SDK trees and require the same findings as the committed slices give")
    p.add_argument("gate"); p.add_argument("--downloads", required=True, action="append", help="a root of SDK trees; repeatable, the first that holds a lane's tree is used (INIX-610)")
    p.add_argument("--present-only", action="store_true", help="skip the lanes whose SDK tree is not under --downloads (CI has only the xcode-inputs tree); fail if none is left")
    p = sp.add_parser("gate"); p.add_argument("gate"); p.add_argument("--out"); p.add_argument("--table", action="store_true"); p.add_argument("--compare", help="committed results file that must be equal")
    a = ap.parse_args()
    if a.cmd == "facts":
        f = facts(a.path, a.name); json.dump(f, open(a.out, "w"), indent=1, sort_keys=True); print(f"{a.out}: {len(f['machos'])} Mach-O files, {len(f['bundles'])} bundles")
    elif a.cmd == "slice":
        fs = [json.load(open(x)) for x in a.facts]; rec = tbd.Recorder(tbd.Sdk(a.sdk), a.label, wanted(fs))
        for f in fs:
            for t in a.target:
                k, o, *rest = t.split(":"); tg = {"kind": k, "os": o}
                if rest and rest[0]: tg["component"] = rest[0]
                if len(rest) > 1: tg["mode"] = rest[1]
                try: evaluate(f, rec, tg)
                except SystemExit: pass
        json.dump(rec.dump(), open(a.out, "w"), indent=0, sort_keys=True); print(f"{a.out}: {len(rec.libs)} dylib answers")
    elif a.cmd == "check":
        f = json.load(open(a.facts)); r = tbd.Sdk(a.sdk) if a.sdk else tbd.Slice(json.load(open(a.slice)))
        tg = {"kind": a.target, "os": a.os}
        for k in ("mode", "component", "now"):
            if getattr(a, k): tg[k] = getattr(a, k)
        res = evaluate(f, r, tg)
        if a.json: json.dump(res, open(a.json, "w"), indent=1)
        print(f"{res['name']} on {a.target} {a.os}: {res['verdict']} (static)")
        for x in res["findings"]: print(f"  {x['severity']:8} {x['rule']:26} {x['where']}: {x['detail']}")
        return 1 if res["verdict"] == "static-fail" else 0
    elif a.cmd == "verdict":
        if (a.path is None) == (a.product_json is None): raise SystemExit("verdict: give exactly one of PATH and --product-json")
        path = a.path
        if a.product_json:
            path = json.load(open(a.product_json)).get("product")
            if not path: raise SystemExit(f"verdict: {a.product_json} names no product")
        r = verdict(path, a.swift_sdks, a.sdk, a.os, a.mode, a.now or datetime.date.today().isoformat(), a.xcode_sdks); r["mode"] = "strict" if a.strict else "warn"
        if a.out: json.dump(r, open(a.out, "w"), indent=1, sort_keys=True)
        fails = sorted({x["rule"] for x in r["findings"] if x["severity"] in SEVERE})
        word = "FAIL" if a.strict and r["verdict"] in ("static-fail", "unchecked") else "WARN" if r["verdict"] in ("static-fail", "unchecked") else "ok"
        print(f"launch-static {word}: {r['name']} {r.get('target', {}).get('kind', '-')} {r.get('target', {}).get('os', '-')}: {r['verdict']} {fails or r.get('reason', '')} (static, not a runtime pass)")
        return 1 if word == "FAIL" else 0
    elif a.cmd == "sdkcheck":
        g = json.load(open(a.gate)); base = os.path.dirname(os.path.abspath(a.gate)); live, n, bad, skipped = {}, 0, [], set()
        for c in g["cases"]:
            f = json.load(open(os.path.join(base, c["facts"]))); lane = os.path.basename(c["slice"])[:-5]
            root = next((r for r in a.downloads if os.path.isdir(os.path.join(r, g["lanes"][lane]))), None)
            if root is None:
                if a.present_only: skipped.add(lane); continue
                raise SystemExit(f"sdkcheck: no SDK tree {g['lanes'][lane]} under {a.downloads}")
            sdk = live.setdefault(lane, tbd.Sdk(os.path.join(root, g["lanes"][lane])))
            x = evaluate(f, sdk, c["target"])["findings"]; y = evaluate(f, tbd.Slice(json.load(open(os.path.join(base, c["slice"])))), c["target"])["findings"]
            n += 1
            if x != y: bad.append(c["id"])
        print(f"sdkcheck: {n} cases, {len(bad)} differ between the SDK and the committed slices {bad}" + (f"; lanes without an SDK tree here, skipped: {sorted(skipped)}" if skipped else ""))
        return 1 if bad or not n else 0
    elif a.cmd == "gate":
        res = gate(a.gate)
        if a.table: print_table(res)
        if a.out: json.dump(res, open(a.out, "w"), indent=1, sort_keys=True)
        print(f"gate: {res['cases']} cases, {res['explained']} failures explained by a static rule, {res['launched_clean']} launched cases with no static fail, {res['not_run']} not run ({res['predicted']} with an asserted prediction), "
              f"{len(res['mismatches'])} mismatches {res['mismatches']}")
        print(f"gate: documented failures without a committed app, covered by a self-test fixture: {len(res['documented_static'])}; not statically detectable: {len(res['undetectable'])} {res['undetectable']}")
        if a.compare:
            old = json.load(open(a.compare))
            strip = lambda r: [{k: v for k, v in x.items() if k != "findings"} for x in r["rows"]]
            if strip(old) != strip(res): print("gate: results differ from " + a.compare); return 1
        return 1 if res["mismatches"] else 0


if __name__ == "__main__":
    sys.exit(main() or 0)
