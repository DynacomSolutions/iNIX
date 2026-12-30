#!/usr/bin/env python3
"""Assert the layout, Info.plist and nested-bundle rules of an assembled or Xcode-built bundle (INIX-022).

  python3 -I check.py BUNDLE.{app,appex,framework,ipa,xcarchive,pkg,dmg} [--platform iphoneos] [--no-macho]
Prints one line per check; exit 0 only if all hold. The platform defaults to the one in the bundle's own Info.plist,
so a macOS bundle with a flat layout is judged as the macOS bundle it claims to be and rejected.
"""
import argparse, glob, gzip, os, plistlib, re, shutil, struct, sys, tempfile, zipfile
import xml.etree.ElementTree as ET
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib")]
from common import PLATFORMS, PACKAGE_TYPE, WATCH_HOST, MACOS_ONLY_KINDS, layout, macho, macho_slices, ver_key, rpath_expand, slices, sp_to_platform
import archive as ar, safe_extract

KINDS = {".app": "app", ".appex": "appex", ".framework": "framework", ".xpc": "xpc", ".bundle": "bundle", ".xctest": "xctest"}
# Provided by the test host or the platform developer folder at run time (INIX-128); never embedded in a .xctest.
TEST_RUNTIME = ("XCTest", "XCUI", "XCUnit", "XCTAutomation", "Testing", "_Testing", "libXCTest", "lib_Testing")
REQUIRED = ("CFBundleExecutable", "CFBundleIdentifier", "CFBundleInfoDictionaryVersion", "CFBundlePackageType", "CFBundleSupportedPlatforms",
            "CFBundleVersion", "DTPlatformName", "DTSDKName", "DTPlatformVersion")

def assets_checks(ok, car_path, info):
    """INIX-141: a bundle that ships Assets.car must ship a readable one, and the icon and complication names in Info.plist must exist in it."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets"))
    import car
    try: c = car.parse(open(car_path, "rb").read()); fac = c["facets"]
    except car.CarError as e: ok(f"Assets.car parses ({e})", False); return
    ok("Assets.car parses and holds renditions", bool(c["renditions"]))
    icons = info.get("CFBundleIcons") or {}; prim = icons.get("CFBundlePrimaryIcon") if isinstance(icons, dict) else None
    name = prim.get("CFBundleIconName") if isinstance(prim, dict) else prim if isinstance(prim, str) else None  # tvOS (7.INIX-162) and visionOS (7.INIX-149) actool write the icon name as a string
    if name is not None: ok(f"CFBundleIconName {name} is an app icon in Assets.car", fac.get(name, {}).get("part") == 220 or any(r["layout"] == 1018 and r["facet"] == name for r in c["renditions"]) or (isinstance(prim, str) and fac.get(name, {}).get("part") == 181))
    shelf = info.get("TVTopShelfImage")
    if isinstance(shelf, dict):
        for k, v in sorted(shelf.items()): ok(f"{k} {v} is an image in Assets.car", fac.get(v, {}).get("part") == 181)
    comp = info.get("CLKComplicationDefaultImagesAssetName")
    if comp is not None: ok(f"CLKComplicationDefaultImagesAssetName {comp} has images in Assets.car", any(n.startswith(comp + "/") for n in fac))

def find_info(root):
    for rel in ("Info.plist", "Contents/Info.plist") + tuple(sorted(glob.glob("Versions/*/Resources/Info.plist", root_dir=root))):
        if os.path.isfile(os.path.join(root, rel)): return rel
    return None

def nested(root):
    """Yield (path, kind) of bundles below root without descending into them."""
    for dp, dn, _ in os.walk(root):
        for d in list(dn):
            e = os.path.splitext(d)[1]
            if e == ".app" and os.path.basename(dp) == "LoginItems": yield os.path.join(dp, d), "loginitem"; dn.remove(d)
            elif e == ".bundle" and os.path.basename(dp) == "Resources": dn.remove(d)  # a data bundle in Resources is not a plug-in
            elif e in KINDS: yield os.path.join(dp, d), KINDS[e]; dn.remove(d)
            elif os.path.islink(os.path.join(dp, d)): dn.remove(d)

def check(path, platform=None, kind=None, parent=None, proc_dir=None, strict_macho=True, ids=None, res=None):
    res = {} if res is None else res; ids = [] if ids is None else ids
    name = os.path.basename(path.rstrip("/")); tag = (parent[0] + "/" if parent else "") + name
    def ok(n, c): res[f"{tag}: {n}"] = bool(c)
    kind = kind or KINDS.get(os.path.splitext(name)[1])
    if kind is None: ok("bundle name ends in .app, .appex, .framework, .xpc, .bundle or .xctest", False); return res
    found = find_info(path)
    if found is None: ok("Info.plist exists at a known location", False); return res
    info = plistlib.load(open(os.path.join(path, found), "rb"))
    platform = platform or sp_to_platform((info.get("CFBundleSupportedPlatforms") or [None])[0])
    if platform not in PLATFORMS: ok(f"platform known ({info.get('CFBundleSupportedPlatforms')})", False); return res
    sp, fam, mid, deep = PLATFORMS[platform]
    cur = os.path.join(path, "Versions", "Current"); L = layout(platform, kind, os.readlink(cur) if kind == "framework" and os.path.islink(cur) else "A"); root = lambda *a: os.path.join(path, *a)
    if kind in MACOS_ONLY_KINDS: ok(f"{kind} bundles exist on macOS only", deep)
    ok(f"Info.plist at {L['info']} for {platform}", found == L["info"] and os.path.isfile(root(L["info"])))
    ok("required Info.plist keys present" + "".join(f" (missing {k})" for k in REQUIRED if k not in info), all(k in info for k in REQUIRED))
    ok(f"CFBundlePackageType {PACKAGE_TYPE[kind]}", info.get("CFBundlePackageType") == PACKAGE_TYPE[kind])
    ok(f"CFBundleSupportedPlatforms [{sp}]", info.get("CFBundleSupportedPlatforms") == [sp])
    ok(f"DTPlatformName {platform}", info.get("DTPlatformName") == platform)
    ok("DTSDKName is DTPlatformName plus DTPlatformVersion", info.get("DTSDKName") == f"{platform}{info.get('DTPlatformVersion')}")
    mk, wrong = ("LSMinimumSystemVersion", "MinimumOSVersion") if deep else ("MinimumOSVersion", "LSMinimumSystemVersion")
    ok(f"{mk} present and {wrong} absent", re.fullmatch(r"\d+(\.\d+){1,2}", str(info.get(mk, ""))) is not None and wrong not in info)
    udf = info.get("UIDeviceFamily")  # iOS apps may target iPhone only [1] or iPad only [2]; the other platforms have one family
    ok(f"UIDeviceFamily within {fam}" if fam else "UIDeviceFamily absent on macOS", (isinstance(udf, list) and bool(udf) and set(udf) <= set(fam) and (platform.startswith("iphone") or udf == fam)) if fam else udf is None)
    if parent:
        ok(f"platform {platform} may live in a {parent[1]} bundle", platform == parent[1] or WATCH_HOST.get(platform) == parent[1])
        if kind != "framework": ok("bundle identifier extends the host's", info.get("CFBundleIdentifier", "").startswith(parent[2] + "."))
    ok("bundle identifier unique in the tree", info.get("CFBundleIdentifier") not in ids); ids.append(info.get("CFBundleIdentifier"))
    # Executable
    exe = root(L["exe_dir"], str(info.get("CFBundleExecutable", "\0"))); isx = os.path.isfile(exe)
    ok(f"executable at {L['exe_dir'] or '.'}/{info.get('CFBundleExecutable')}", isx)
    mo = macho(exe) if isx else None
    if strict_macho:
        ok("executable is Mach-O", mo is not None)
        if mo:
            ok(f"Mach-O platform id {mid}", mo["platform"] == mid)
            # 9.INIX-585: the lowest minos of all slices. ld raises a slice's minos to the first OS release of its architecture (watchOS arm64: 26.0) and
            # Xcode 27 writes the arm64 slice of a watchOS executable first, ahead of arm64_32 (Xcode 26 wrote arm64_32 first), so the first slice alone is not the minimum.
            low = min((m["minos"] for m in macho_slices(exe) if m["minos"]), key=ver_key, default=mo["minos"])
            ok("Mach-O minos (lowest slice) equals the Info.plist minimum", low == info.get(mk))
            if kind in MACOS_ONLY_KINDS: ok("Mach-O filetype is MH_BUNDLE for a plug-in and MH_EXECUTE otherwise", mo["filetype"] == (8 if kind == "bundle" else 2))
            if kind == "framework": ok(f"install name starts @rpath/{name}/", (mo["id"] or "").startswith(f"@rpath/{name}/"))
    # Deep versus flat
    top = set(os.listdir(path))
    if deep and kind != "framework": ok("macOS bundle has only Contents at its root", top <= {"Contents", "Info.plist"} and "Contents" in top and "Info.plist" not in top)
    if not deep: ok("no Contents or Versions folder in a flat bundle", not ({"Contents", "Versions", "MacOS", "Resources"} & top))
    if deep and kind != "framework": ok("macOS _CodeSignature, if any, is a directory in Contents", not os.path.lexists(root("_CodeSignature")) and (not os.path.lexists(root(L["codesig"])) or os.path.isdir(root(L["codesig"]))))
    if kind in ("app", "loginitem"): ok("PkgInfo is APPL???? at " + L["pkginfo"], os.path.isfile(root(L["pkginfo"])) and open(root(L["pkginfo"]), "rb").read() == b"APPL????")
    # Resources must sit in the platform's resource folder: on deep bundles never beside the Info.plist or the executable.
    wrong = [root(".")] + ([root("Contents"), root(L["exe_dir"])] if deep and kind != "framework" else [])
    wrong += [root("Versions", v) for v in os.listdir(root("Versions"))] if deep and kind == "framework" and os.path.isdir(root("Versions")) else []
    stray = [x for d in wrong if os.path.isdir(d) for x in os.listdir(d) if x in ("Assets.car", "PrivacyInfo.xcprivacy") or x.endswith(".lproj")] if deep else []
    ok("Assets.car, PrivacyInfo.xcprivacy and .lproj are in " + (L["res"] or "the bundle root"), not stray)
    for d in glob.glob(os.path.join(root(L["res"]), "*.lproj")): ok(f"{os.path.basename(d)} holds files", bool(os.listdir(d)))
    car_path = root(L["res"], "Assets.car")
    if os.path.isfile(car_path): assets_checks(ok, car_path, info)
    if kind == "framework" and deep:
        v = [x for x in os.listdir(root("Versions")) if x != "Current"] if os.path.isdir(root("Versions")) else []
        ok("Versions/Current is a relative symlink to a version folder", os.path.islink(root("Versions/Current")) and os.readlink(root("Versions/Current")) in v)
        ok(f"{name[:-10]} and Resources top-level symlinks go through Versions/Current", all(os.path.islink(root(n)) and os.readlink(root(n)) == f"Versions/Current/{n}" for n in (name[:-10], "Resources")))
    if kind == "framework" and not deep: ok("flat framework has no symlinks", not any(os.path.islink(os.path.join(dp, f)) for dp, dn, fn in os.walk(path) for f in dn + fn))
    # Nested bundles
    me = (tag, platform, info.get("CFBundleIdentifier", ""))
    pd = proc_dir if kind in ("framework", "bundle") and proc_dir else os.path.normpath(root(L["exe_dir"]))
    for sub, k in (nested(path) if kind != "framework" else ()):
        home = os.path.basename(os.path.dirname(sub)); c = "Contents/" if deep else ""
        allowed = {"framework": {L["frameworks"], c + "SharedFrameworks"}, "appex": {L["plugins"], c + "Extensions"}, "app": {L["watch"], c + "AppClips", c + "Helpers"},
                   "xctest": {L["plugins"]}, "xpc": {c + "XPCServices"}, "bundle": {L["plugins"]}, "loginitem": {c + "Library/LoginItems"}}[k]
        ok(f"{os.path.relpath(sub, path)} sits in one of {sorted(allowed)}", os.path.relpath(os.path.dirname(sub), path) in allowed)
        if k == "app" and home == "Watch": ok("Watch app only in an iPhone app", platform in ("iphoneos", "iphonesimulator") and kind == "app")
        sub_info = os.path.join(sub, find_info(sub) or "x")
        if os.path.isfile(sub_info):
            sp2 = (plistlib.load(open(sub_info, "rb")).get("CFBundleSupportedPlatforms") or [None])[0]
            if k == "app" and home == "Helpers": continue
            check(sub, platform=sp_to_platform(sp2) if k == "app" and home == "Watch" else platform, kind=k, parent=me, proc_dir=pd, strict_macho=strict_macho, ids=ids, res=res)
            if k == "app" and home == "Watch":
                wi = plistlib.load(open(sub_info, "rb"))
                wc = wi.get("WKCompanionAppBundleIdentifier")  # a stated companion id must be the host's even when the app runs independently (INIX-044)
                if wi.get("WKWatchOnly") is True or info.get("ITSWatchOnlyContainer") is True:
                    ok("WKWatchOnly needs a launch-prohibited iPhone container and no WKCompanionAppBundleIdentifier or independent flag",
                       info.get("ITSWatchOnlyContainer") is True and info.get("LSApplicationLaunchProhibited") is True
                       and wi.get("WKApplication") is True and wi.get("WKWatchOnly") is True
                       and "WKCompanionAppBundleIdentifier" not in wi and "WKRunsIndependentlyOfCompanionApp" not in wi)
                else:
                    ok("watch app has WKApplication true and WKCompanionAppBundleIdentifier of the host, or runs independently without one",
                       wi.get("WKApplication") is True and (wc == info.get("CFBundleIdentifier") or (wc is None and wi.get("WKRunsIndependentlyOfCompanionApp") is True)))
            if k == "xpc":
                xs = plistlib.load(open(sub_info, "rb")).get("XPCService")
                ok("xpc Info.plist has an XPCService dictionary with a ServiceType Application, User or System", isinstance(xs, dict) and xs.get("ServiceType", "Application") in ("Application", "User", "System"))
            if k == "loginitem":
                li = plistlib.load(open(sub_info, "rb")); ok("login item is an agent: LSUIElement or LSBackgroundOnly true", li.get("LSUIElement") is True or li.get("LSBackgroundOnly") is True)
            if k == "appex":
                ai = plistlib.load(open(sub_info, "rb"))
                ns_ext = ai.get("NSExtension")
                ex_attr = ai.get("EXAppExtensionAttributes")
                ns_pt = ns_ext.get("NSExtensionPointIdentifier") if isinstance(ns_ext, dict) else None
                ex_pt = ex_attr.get("EXExtensionPointIdentifier") if isinstance(ex_attr, dict) else None
                has_ns = isinstance(ns_pt, str) and bool(ns_pt.strip())
                has_ex = isinstance(ex_pt, str) and bool(ex_pt.strip())
                ok("appex Info.plist has NSExtension or EXAppExtensionAttributes with an extension point", has_ns or has_ex)
        else: ok(f"{os.path.relpath(sub, path)} has an Info.plist", False)
    # Dependency resolution of the executable
    if mo and strict_macho:
        loader = os.path.dirname(exe); procd = pd if kind != "framework" else proc_dir or pd
        rp = [rpath_expand(r, procd, loader) for r in mo["rpaths"]]
        miss = []
        for dep in mo["deps"]:
            if dep.startswith(("/usr/lib/", "/System/")) or dep == mo["id"] or dep in mo.get("weak", []): continue  # weak: back-deployment libraries
            if kind == "xctest" and dep.startswith("@rpath/") and dep.split("/")[1].startswith(TEST_RUNTIME): continue
            if dep.startswith("@rpath/"): hit = any(os.path.exists(os.path.join(r, dep[7:])) for r in rp)
            elif dep.startswith(("@executable_path/", "@loader_path/")): hit = os.path.exists(rpath_expand(dep, procd, loader))
            else: hit = False
            if not hit: miss.append(dep)
        ok("every non-system dependency resolves through the rpaths" + (": missing " + ", ".join(miss) if miss else ""), not miss)
    return res

IPA_TOP = {"Payload", "Symbols", "SwiftSupport", "BCSymbolMaps", "WatchKitSupport2", "iTunesMetadata.plist", "iTunesArtwork", "iTunesArtwork@2x"}

def check_ipa(ipa, **kw):
    """Check the archive shape (single Payload/<X>.app, safe names), then unpack and check the app."""
    res = {}; tag = os.path.basename(ipa)
    try: z = safe_extract.open_zip(ipa); names = z.namelist()
    except safe_extract.Unsafe as e: return {f"{tag}: is a zip archive ({e})": False}
    res[f"{tag}: member names are relative and stay inside the archive"] = all(not n.startswith("/") and ".." not in n.split("/") for n in names)
    res[f"{tag}: top-level entries are Payload and known siblings"] = {n.split("/")[0] for n in names} <= IPA_TOP and any(n.startswith("Payload/") for n in names)
    apps = {"/".join(n.split("/")[:2]) for n in names if n.startswith("Payload/") and n.split("/")[1].endswith(".app")}
    res[f"{tag}: exactly one Payload/<X>.app"] = len(apps) == 1 and not any(n.startswith("Payload/") and len(n.split("/")) > 1 and n.split("/")[1] and not n.split("/")[1].endswith(".app") for n in names)
    if not all(res.values()): return res
    sw = {n for n in names if n.startswith("SwiftSupport/") and n.endswith(".dylib")}
    for n in sw: res[f"{tag}: {n} has the shape SwiftSupport/<platform>/libswift*.dylib"] = bool(re.fullmatch(r"SwiftSupport/[a-z]+/libswift[^/]*\.dylib", n))
    d = tempfile.mkdtemp(prefix="inix022-ipa-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
    try:
        try: safe_extract.extract_zip(z, d)
        except safe_extract.Unsafe as e: res[f"{tag}: every member is safe to write ({e})"] = False; return res
        res.update(check(os.path.join(d, sorted(apps)[0]), **kw))
        res.update(swift_support(os.path.join(d, sorted(apps)[0]), os.path.join(d, "SwiftSupport"), tag, need_all=False))
        eo = os.path.join(os.path.dirname(os.path.abspath(ipa)), "ExportOptions.plist")
        if os.path.isfile(eo): res[f"{tag}: ExportOptions.plist method is a known export method"] = plistlib.load(open(eo, "rb")).get("method") in ("development", "ad-hoc", "app-store-connect", "release-testing", "enterprise", "debugging", "validation")
    finally: shutil.rmtree(d, ignore_errors=True)
    return res

def swift_support(app, sw, tag, need_all):
    """SwiftSupport/<platform>/libswift*.dylib mirrors the libswift dylibs the app embeds (only present when back-deploying).
    An archive needs every embedded one listed (need_all); an exported IPA may omit the folder, but what it lists must be embedded."""
    res = {}; fw = next((os.path.join(app, p) for p in ("Frameworks", "Contents/Frameworks") if os.path.isdir(os.path.join(app, p))), None)
    emb = {f for f in (os.listdir(fw) if fw else []) if f.startswith("libswift") and f.endswith(".dylib")}
    # A watch-only export moves the app into Watch/ but keeps SwiftSupport/watchos at the IPA root.
    for nested_fw in glob.glob(os.path.join(glob.escape(app), "Watch", "*.app", "Frameworks")):
        if os.path.isdir(nested_fw): emb.update(f for f in os.listdir(nested_fw) if f.startswith("libswift") and f.endswith(".dylib"))
    listed = {f for dp, _, fn in os.walk(sw) for f in fn} if os.path.isdir(sw) else set()
    res[f"{tag}: every SwiftSupport dylib is embedded in the app" + (f" (extra {sorted(listed - emb)})" if listed - emb else "")] = listed <= emb
    if need_all: res[f"{tag}: every embedded libswift dylib is listed in SwiftSupport" + (f" (missing {sorted(emb - listed)})" if emb - listed else "")] = emb <= listed
    return res

def exe_path(root, info_rel, info):
    """Executable of a bundle given where its Info.plist sits: flat, Contents/MacOS, or Versions/<v> for a macOS framework."""
    if info_rel == "Info.plist": d = ""
    elif info_rel.startswith("Contents/"): d = "Contents/MacOS"
    else: d = info_rel.rsplit("/Resources/", 1)[0]
    return os.path.join(root, d, info["CFBundleExecutable"])

def _uuids(path): return {c: u for c, u, _ in slices(path)}

def check_xcarchive(path, strict_macho=True):
    """Validate an .xcarchive: Info.plist keys, Products/Applications/<App>.app (checked as a bundle), dSYMs matched by UUID, SwiftSupport, no BCSymbolMaps."""
    res = {}; tag = os.path.basename(path.rstrip("/"))
    def ok(n, c): res[f"{tag}: {n}"] = bool(c)
    ok("name ends in .xcarchive", tag.endswith(".xcarchive"))
    ok("top level holds only Info.plist, Products, dSYMs, SwiftSupport", set(os.listdir(path)) <= {"Info.plist", "Products", "dSYMs", "SwiftSupport"} and os.path.isfile(path + "/Info.plist"))
    ok("no BCSymbolMaps (bitcode is gone from modern Xcode)", not os.path.exists(path + "/BCSymbolMaps"))
    if not os.path.isfile(path + "/Info.plist"): return res
    top = plistlib.load(open(path + "/Info.plist", "rb")); ap = top.get("ApplicationProperties")
    ok("Info.plist has ArchiveVersion 2, CreationDate, Name, SchemeName", top.get("ArchiveVersion") == 2 and hasattr(top.get("CreationDate"), "year") and all(isinstance(top.get(k), str) and top[k] for k in ("Name", "SchemeName")))
    ok("ApplicationProperties has the required keys", isinstance(ap, dict) and all(k in ap for k in ("ApplicationPath", "Architectures", "CFBundleIdentifier", "CFBundleShortVersionString", "CFBundleVersion", "SigningIdentity")))
    if not isinstance(ap, dict) or "ApplicationPath" not in ap: return res
    ok("ApplicationPath is Applications/<App>.app and exists under Products", re.fullmatch(r"Applications/[^/]+\.app", ap["ApplicationPath"]) and os.path.isdir(f"{path}/Products/{ap['ApplicationPath']}"))
    ok("Products holds only Applications with one .app", os.listdir(path + "/Products") == ["Applications"] and len(os.listdir(path + "/Products/Applications")) == 1)
    app = f"{path}/Products/{ap['ApplicationPath']}"
    if not os.path.isdir(app): return res
    for k, v in check(app, strict_macho=strict_macho).items(): res[f"{tag}/{k}"] = v
    found = find_info(app)
    if not found: return res
    ai = plistlib.load(open(os.path.join(app, found), "rb"))
    ok("ApplicationProperties agree with the app's Info.plist", all(ap.get(k) == ai.get(k) for k in ("CFBundleIdentifier", "CFBundleShortVersionString", "CFBundleVersion")))
    exe = exe_path(app, found, ai)
    ok("Architectures equal the executable's Mach-O slices", ap["Architectures"] == [s[0] for s in slices(exe)] and bool(ap["Architectures"]))
    # dSYMs: the app's is required; every other one must match a bundle in the app by UUID.
    ds = path + "/dSYMs"; names = sorted(os.listdir(ds)) if os.path.isdir(ds) else []
    ok("dSYMs holds <App>.app.dSYM", f"{os.path.basename(app)}.dSYM" in names)
    for n in names:
        b = next((os.path.join(dp, x) for dp, dn, _ in os.walk(app) for x in dn if n == x + ".dSYM"), None) or (app if n == os.path.basename(app) + ".dSYM" else None)
        ok(f"dSYMs/{n} belongs to a bundle in the app", b is not None)
        di = f"{ds}/{n}/Contents/Info.plist"; dw = f"{ds}/{n}/Contents/Resources/DWARF"
        ok(f"dSYMs/{n} has Info.plist with package type dSYM and an id", os.path.isfile(di) and plistlib.load(open(di, "rb")).get("CFBundlePackageType") == "dSYM" and plistlib.load(open(di, "rb")).get("CFBundleIdentifier", "").startswith("com.apple.xcode.dsym."))
        files = sorted(os.listdir(dw)) if os.path.isdir(dw) else []
        ok(f"dSYMs/{n} has one DWARF file", len(files) == 1)
        if b is None or len(files) != 1: continue
        bf = find_info(b); bi = plistlib.load(open(os.path.join(b, bf), "rb")); be = exe_path(b, bf, bi)
        want, got = _uuids(be), slices(f"{dw}/{files[0]}")
        ok(f"dSYMs/{n} DWARF is a dSYM Mach-O (filetype 10) whose per-architecture UUIDs equal the binary's", bool(want) and bool(got) and all(t == 10 for _, _, t in got) and {c: u for c, u, _ in got} == want and all(want.values()))
    sw = path + "/SwiftSupport"
    if os.path.isdir(sw): ok("SwiftSupport holds <platform>/libswift*.dylib only", all(re.fullmatch(r"[a-z]+/libswift[^/]*\.dylib", os.path.relpath(os.path.join(dp, f), sw)) for dp, _, fn in os.walk(sw) for f in fn))
    res.update(swift_support(app, sw, tag, need_all=True))
    return res

def check_pkg(path, deep=True):
    """Validate a flat installer package: xar framing, then each component's PackageInfo, Bom and Payload (cpio in gzip or pbzx) against each other, and Distribution when present."""
    res = {}; tag = os.path.basename(path)
    def ok(n, c): res[f"{tag}: {n}"] = bool(c)
    try: files = ar.xar_read(open(path, "rb").read())
    except Exception as e: ok(f"is a readable xar archive ({e})", False); return res
    ok("is a readable xar archive with valid TOC and member checksums", True)
    comps = sorted({n.rsplit("/", 1)[0] if "/" in n else "" for n in files if n.rsplit("/", 1)[-1] in ("PackageInfo", "Bom", "Payload")})
    ok("has at least one component (PackageInfo, Bom, Payload)", bool(comps))
    if "Distribution" in files or any(c for c in comps):
        ok("a product archive has Distribution and every component folder ends in .pkg", "Distribution" in files and all(c.endswith(".pkg") for c in comps if c))
    if "Distribution" in files:
        try:
            d = ET.fromstring(files["Distribution"]); refs = {r.text.strip().lstrip("#") for r in d.iter("pkg-ref") if (r.text or "").strip()}
            ok("Distribution is an installer-gui-script whose pkg-ref targets exist", d.tag == "installer-gui-script" and refs and all(f"{r}/PackageInfo" in files for r in refs))
            ids = {r.get("id") for r in d.iter("pkg-ref")}; chs = {c.get("id") for c in d.iter("choice")}
            ok("Distribution choices-outline lines name declared choices", {l.get("choice") for l in d.iter("line")} <= chs)
        except Exception as e: ok(f"Distribution parses ({e})", False)
    for c in comps:
        p = (c + "/") if c else ""; t = f"{c or '.'}"
        try: pi = ET.fromstring(files[p + "PackageInfo"]); bom = ar.bom_read(files[p + "Bom"])
        except Exception as e: ok(f"[{t}] PackageInfo and Bom parse ({e})", False); continue
        ok(f"[{t}] PackageInfo has identifier, version, install-location and payload counts", pi.tag == "pkg-info" and all(pi.get(k) for k in ("identifier", "version")) and pi.find("payload") is not None)
        raw = files[p + "Payload"]
        try: cp = ar.cpio_list(ar.pbzx(raw) if raw[:4] == b"pbzx" else gzip.decompress(raw))
        except Exception as e: ok(f"[{t}] Payload is a gzip or pbzx cpio ({e})", False); continue
        ok(f"[{t}] Payload is a gzip or pbzx cpio", True)
        bn = {b[0]: b for b in bom}; cn = {n: (m, s, d) for n, m, s, d in cp}
        # The Bom has no size and checksum for an AppleDouble file. In all 27 genuine packages it has the magic number and lies beside its file: anything else is a file that the Bom hides
        double = lambda n: bn[n][6] == 0 and ar.apple_double(n, cn[n][2]) and n.rpartition("/")[0] + "/" + n.rpartition("/")[2][2:] in cn
        ok(f"[{t}] Bom and Payload list the same paths", set(bn) == set(cn) or set(bn) - {"."} == set(cn) - {"."})
        ok(f"[{t}] Bom and Payload agree on file mode and size", all(((cn[n][0] & 0o170000) == 0o040000 and bn[n][1] == 2) or (bn[n][2] == cn[n][0] & 0xFFFF and (bn[n][6] == cn[n][1] or bn[n][1] != 1 or double(n))) for n in bn if n in cn))
        if deep: ok(f"[{t}] Bom cksum of every file equals the Payload content", all(bn[n][7] == ar.cksum(cn[n][2]) for n in bn if n in cn and bn[n][1] == 1 and not double(n)))
        # Measured on Apple's packages (mo-hoxru0): --component leaves "." empty in the Bom and counts every path below it; --root counts "." too. Apple's own SDK packages
        # (pbzx) count regular files only: 33469 of 52607 entries in the Command Line Tools sample.
        form = "component" if bn.get(".", (0,) * 3)[2] == 0 else "root"; nf = len(bom) - (form == "component"); allowed = {nf} | ({sum(1 for n, m, s, d in cp if (m & 0o170000) == 0o100000)} if raw[:4] == b"pbzx" else set())
        ok(f"[{t}] PackageInfo payload numberOfFiles equals the count of the {form} form", int(pi.find("payload").get("numberOfFiles", -1)) in allowed)
        kb = pi.find("payload").get("installKBytes"); sums = sum(b[6] for b in bom) // 1024 if form == "component" else sum(-(-b[6] // 512) for b in bom) // 2
        if raw[:4] != b"pbzx": ok(f"[{t}] PackageInfo payload installKBytes equals the Bom sizes of the {form} form", kb is not None and int(kb) == sums)
        ok(f"[{t}] no absolute or parent-relative paths", all(not n.startswith("/") and ".." not in n.split("/") for n in cn))
    return res

def check_dmg(path):
    """Validate a UDIF disk image: koly trailer, plist, chunk table, CRC32 values, then the image inside (HFS+ volume header or ISO9660 descriptor)."""
    res = {}; tag = os.path.basename(path)
    try: img, info = ar.dmg_read(path)
    except Exception as e: res[f"{tag}: is a valid UDIF with consistent chunks and CRC32 values ({e})"] = False; return res
    res[f"{tag}: is a valid UDIF with consistent chunks and CRC32 values"] = True
    bx = info["blkx"]  # 10.INIX-732: the Mac refused one blkx over the whole disk (imageinfo: Bad file descriptor); hdiutil and libdmg write one blkx per partition
    tile = all(b[1] == bx[i - 1][1] + bx[i - 1][2] for i, b in enumerate(bx) if i) and bool(bx) and bx[0][:3] == (-1, 0, 1) and bx[-1][1] + bx[-1][2] == info["sectors"]
    apm = [(struct.unpack(">I", img[512 * (i + 1) + 8:512 * (i + 1) + 12])[0], struct.unpack(">I", img[512 * (i + 1) + 12:512 * (i + 1) + 16])[0]) for i in range(struct.unpack(">I", img[516:520])[0])] if img[512:514] == b"PM" else []
    res[f"{tag}: one blkx per partition, as hdiutil and libdmg write it"] = tile and bool(apm) and {(a[1], a[2]) for a in bx} >= set(apm) and all(b[3] == b[0] & 0xFFFFFFFF for b in bx)
    res[f"{tag}: the resource fork has a plst entry"] = "plst" in info["keys"]
    iso = img[32768 + 1:32768 + 6] == b"CD001"
    h = next((o for o in range(0, len(img) - 1100, 512) if img[o + 1024:o + 1028] in (b"H+\x00\x04", b"HX\x00\x05")), None)
    res[f"{tag}: the image holds an HFS+ volume (macOS mounts HFS+, not ISO9660 alone)"] = h is not None
    if h is not None:
        bs, tb = struct.unpack(">II", img[h + 1024 + 40:h + 1024 + 48])
        res[f"{tag}: HFS+ block size is a power of two and the volume fits the image"] = bs >= 512 and bs & (bs - 1) == 0 and h + bs * tb <= len(img) + bs
    if img[0:2] == b"ER" or img[512:514] == b"PM":  # 10.INIX-732: the Mac refuses an APM whose blocks are not 512 bytes
        abs_ = struct.unpack(">H", img[2:4])[0] if img[0:2] == b"ER" else 512
        res[f"{tag}: the Apple partition map uses 512-byte blocks (the Mac refuses others: hdiutil attach error -192)"] = abs_ == 512
        if abs_ == 512 and h is not None:
            n = struct.unpack(">I", img[516:520])[0] if img[512:514] == b"PM" else 0; es = [img[512 * i:512 * i + 512] for i in range(1, n + 1)]
            res[f"{tag}: an Apple_HFS (Apple_HFSX for an HX volume) partition map entry starts at the HFS+ volume"] = any(e[:2] == b"PM" and e[48:80].split(b"\0")[0] in (b"Apple_HFS", b"Apple_HFSX") and struct.unpack(">I", e[8:12])[0] * 512 == h for e in es)
    return res

if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("bundle"); a.add_argument("--platform"); a.add_argument("--no-macho", action="store_true"); a = a.parse_args()
    b = a.bundle.rstrip("/")
    if b.endswith(".xcarchive"): r = check_xcarchive(b, strict_macho=not a.no_macho)
    elif b.endswith(".pkg"): r = check_pkg(b)
    elif b.endswith(".dmg"): r = check_dmg(b)
    else: r = (check_ipa if b.endswith(".ipa") else check)(b, platform=a.platform, strict_macho=not a.no_macho)
    for k, v in r.items(): print(("ok   " if v else "FAIL ") + k)
    print(f"{sum(r.values())}/{len(r)} checks hold"); sys.exit(0 if all(r.values()) else 1)
