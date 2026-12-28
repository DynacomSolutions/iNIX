#!/usr/bin/env python3
"""Lay out an Apple bundle tree on Linux from compiled products and resources (INIX-022). Unsigned; signing is epic 8.

  python3 -I assemble.py SPEC.json OUT_DIR

SPEC is one JSON object (see docs/research/inix-022-bundle-layouts.md section 3):
  kind app|appex|framework|xctest (BNDL test bundle, hosted in an app's plugins)|xpc|bundle|loginitem (the last three macOS only), platform (key of common.PLATFORMS), name, bundle_id, executable (file), min_os,
  sdk {"canonical": "iphoneos27.0", "version": "27.0"} or sdk_settings (SDKSettings.json path), version, build,
  device_family (iOS only, subset of [1, 2]), info (extra Info.plist keys), partial_plists [paths], resources [paths copied into the resources folder],
  assets_car, privacy, frameworks [spec], embed [paths of prebuilt frameworks or dylibs copied verbatim into the frameworks folder],
  catalyst (true: a Mac Catalyst app, platform macosx, built for the macabi triple; 10.INIX-526), helpers [macOS tool paths copied to Contents/Helpers], plugins [spec], xpc_services [spec, kind xpc, to Contents/XPCServices],
  bundles [spec, kind bundle, loadable plug-ins, to Contents/PlugIns], login_items [spec, kind loginitem, to Contents/Library/LoginItems] (these three only in a macOS app), watch [spec, platform watchos|watchsimulator], independent.
Child paths in a spec file are relative to the spec file. Output: OUT_DIR/<name>.<app|appex|framework|xpc|bundle>. An xpc gets a default XPCService {"ServiceType": "Application"}; a bundle has no PkgInfo.
With --ipa FILE an app is also zipped as Payload/<name>.app (iOS-style archive; not for macOS).
"""
import json, os, plistlib, shutil, stat, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
from common import PLATFORMS, PACKAGE_TYPE, WATCH_HOST, MACOS_ONLY_KINDS, layout
import apple_pkg, ditto_zip, safe_extract, xcode_plist
from archive import dmg_write

EXT = {"app": "app", "appex": "appex", "framework": "framework", "xpc": "xpc", "bundle": "bundle", "loginitem": "app", "xctest": "xctest"}

def _sdk(spec):
    if "sdk_settings" in spec:
        d = json.load(open(spec["sdk_settings"])); return d["CanonicalName"], d["Version"]
    return spec["sdk"]["canonical"], spec["sdk"]["version"]

def _put(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.isdir(src): shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=True)
    else: shutil.copy2(src, dst)

def build_info(spec, parent_id=None):
    """Merge order: generated defaults, then partial plists (actool/ibtool), then explicit spec info, then platform keys that always win."""
    p, kind = spec["platform"], spec["kind"]; sp, fam, _, deep = PLATFORMS[p]; canon, ver = _sdk(spec)
    info = {"CFBundleDevelopmentRegion": "en", "CFBundleExecutable": spec["name"], "CFBundleIdentifier": spec["bundle_id"],
            "CFBundleInfoDictionaryVersion": "6.0", "CFBundleName": spec["name"], "CFBundlePackageType": PACKAGE_TYPE[kind],
            "CFBundleShortVersionString": spec.get("version", "1.0"), "CFBundleVersion": spec.get("build", "1")}
    for f in spec.get("partial_plists", []): info.update(plistlib.load(open(f, "rb")))
    info.update(spec.get("info", {}))
    if kind == "xpc": info.setdefault("XPCService", {"ServiceType": "Application"})
    if kind == "app" and p in WATCH_HOST:
        info["WKApplication"] = True
        if parent_id: info["WKCompanionAppBundleIdentifier"] = parent_id
        if spec.get("independent"): info["WKRunsIndependentlyOfCompanionApp"] = True
    # Platform keys: CFBundleSupportedPlatforms and DT* come from the platform Info.plist AdditionalInfo; the SDK supplies name and version.
    info.update({"CFBundleSupportedPlatforms": [sp], "DTPlatformName": p, "DTSDKName": canon, "DTPlatformVersion": ver})
    for k in ("DTSDKBuild", "DTPlatformBuild", "DTXcode", "DTXcodeBuild", "DTCompiler", "BuildMachineOSBuild"):
        if k in spec.get("toolchain", {}): info[k] = spec["toolchain"][k]
    if deep:
        info["LSMinimumSystemVersion"] = spec["min_os"]
        for k in ("MinimumOSVersion", "UIDeviceFamily"): info.pop(k, None)
        if spec.get("catalyst"): info["UIDeviceFamily"] = list(spec.get("device_family", [2]))  # 10.INIX-526: Xcode writes the UIKit idiom of a Catalyst app: 2 (iPad scale) or 6 (Mac idiom)
    else:
        info["MinimumOSVersion"] = spec["min_os"]; info["UIDeviceFamily"] = list(spec.get("device_family", fam)); info.pop("LSMinimumSystemVersion", None)
    return info

def assemble(spec, out, parent_id=None, base=None):
    base = base or os.getcwd(); rel = lambda x: x if os.path.isabs(x) else os.path.join(base, x)
    p, kind, name = spec["platform"], spec["kind"], spec["name"]
    if p not in PLATFORMS or kind not in EXT: raise ValueError(f"unsupported platform/kind {p}/{kind}")
    if spec.get("helpers") and not PLATFORMS[p][3]: raise ValueError("helpers exist on macOS only")
    if kind in MACOS_ONLY_KINDS and not PLATFORMS[p][3]: raise ValueError(f"a {kind} bundle exists on macOS only")
    L = layout(p, kind); root = os.path.join(out, f"{name}.{EXT[kind]}")
    if os.path.lexists(root): shutil.rmtree(root)
    j = lambda *a: os.path.join(root, *[x for x in a if x])
    os.makedirs(j(L["exe_dir"]), exist_ok=True); os.makedirs(j(L["res"]), exist_ok=True)
    s = dict(spec, partial_plists=[rel(x) for x in spec.get("partial_plists", [])])
    if "sdk_settings" in s: s["sdk_settings"] = rel(s["sdk_settings"])
    info = build_info(s, parent_id)
    exe = os.path.join(j(L["exe_dir"]), info["CFBundleExecutable"]); shutil.copy2(rel(spec["executable"]), exe); os.chmod(exe, 0o755)
    # Binary plist on shallow platforms, XML on macOS: matches the Xcode-built samples (INIX-086 ground truth), byte for byte (mo-hoxru0).
    os.makedirs(os.path.dirname(j(L["info"])) or root, exist_ok=True)
    with open(j(L["info"]), "wb") as f: f.write(plistlib.dumps(info) if PLATFORMS[p][3] else xcode_plist.binary(info))
    for r in spec.get("resources", []): _put(rel(r), j(L["res"], os.path.basename(r.rstrip("/"))))
    if spec.get("assets_car"): _put(rel(spec["assets_car"]), j(L["res"], "Assets.car"))
    if spec.get("privacy"): _put(rel(spec["privacy"]), j(L["res"], "PrivacyInfo.xcprivacy"))
    for e in spec.get("embed", []): _put(rel(e), j(L["frameworks"], os.path.basename(e.rstrip("/"))))
    for e in spec.get("helpers", []): _put(rel(e), j(L["frameworks"].rsplit("/", 1)[0], "Helpers", os.path.basename(e)))
    if kind in ("app", "loginitem"): open(j(L["pkginfo"]), "w").write("APPL????")
    if kind == "framework" and PLATFORMS[p][3]:
        for link, tgt in (("Versions/Current", "A"), (name, f"Versions/Current/{name}"), ("Resources", "Versions/Current/Resources")): os.symlink(tgt, j(link))
    elif kind != "framework" and PLATFORMS[p][3]: os.makedirs(j(L["codesig"]))  # empty placeholder; no CodeResources is invented
    if kind != "framework":
        for key, dest in (("frameworks", "frameworks"), ("plugins", "plugins"), ("watch", "watch"), ("xpc_services", "xpc"), ("bundles", "plugins"), ("login_items", "loginitem")):
            for c in spec.get(key, []):
                if key in ("xpc_services", "bundles", "login_items"):
                    if kind != "app" or c["kind"] != {"xpc_services": "xpc", "bundles": "bundle", "login_items": "loginitem"}[key] or c["platform"] != p or not PLATFORMS[p][3]:
                        raise ValueError(f"{key} cannot hold {c['kind']}/{c['platform']} in a {p} {kind}")
                elif key == "frameworks" and c["kind"] != "framework" or key == "plugins" and c["kind"] not in ("appex", "xctest") or key == "watch" and (c["kind"] != "app" or c["platform"] != next((w for w, h in WATCH_HOST.items() if h == p), None)):
                    raise ValueError(f"{key} cannot hold {c['kind']}/{c['platform']} in a {p} {kind}")
                assemble(c, j(L[dest]), parent_id=info["CFBundleIdentifier"], base=base)
    elif spec.get("frameworks") or spec.get("plugins") or spec.get("watch") or spec.get("embed") or spec.get("helpers") or spec.get("xpc_services") or spec.get("bundles") or spec.get("login_items"): raise ValueError("a framework cannot embed bundles here")
    return root

def make_ipa(app, ipa, extra=None, times=None, log=None):
    """Pack app as Payload/<App>.app in the bytes of Xcode's last export step, `ditto -c -k --norsrc` (ditto_zip.py, mo-hoxru0).
    extra maps a top-level IPA folder (SwiftSupport, Symbols) to a directory whose content is stored below it.
    times: one time in seconds for every member; default SOURCE_DATE_EPOCH, else 1980-01-01, so one tree gives one file; "disk" keeps the times on disk.
    log: a list that gets a line when the archive is too big for ditto's layout; without it the line goes to standard error."""
    if not app.endswith(".app") or os.path.isdir(os.path.join(app, "Contents")): raise ValueError("an .ipa holds a flat .app")
    when = None if times == "disk" else int(times if times is not None else os.environ.get("SOURCE_DATE_EPOCH") or 315532800); members = []
    for src, arc in [(app, "Payload/" + os.path.basename(app))] + sorted((d, k) for k, d in (extra or {}).items()):
        top = [os.path.dirname(app), src] if arc.startswith("Payload/") else [src]  # the time of Payload/ is that of the folder around the app
        for p, a in zip(top, ["Payload", arc] if len(top) == 2 else [arc]): t = int(os.stat(p).st_mtime) if when is None else when; members.append(ditto_zip.Member(a, 0o40755, t, t))
        members += ditto_zip.scan(src, arc + "/", when)
    for m in members:  # Xcode installs every product with u+w,go-w,a+rX (INSTALL_MODE_FLAG), so the umask of the build host does not show
        if not stat.S_ISLNK(m.mode): m.mode = stat.S_IFMT(m.mode) | (0o755 if stat.S_ISDIR(m.mode) or m.mode & 0o111 else 0o644)
    note = ditto_zip.save(ipa, members)
    if note and log is None: print(f"warning: {os.path.basename(ipa)}: {note}", file=sys.stderr)
    elif note: log.append("gap: " + note)
    return ipa

# ---------- INIX-124: dSYM, .xcarchive, IPA export, .pkg, .dmg ----------
def make_dsym(dwarf, exe_name, out, version="1.0", build="1", bundle_id=None):
    """Lay out <out> (a *.dSYM) around a DWARF companion file (dsymutil output, thin or fat) with the Info.plist dsymutil writes. bundle_id: of the bundle with the code; a tool or a dylib has none."""
    os.makedirs(os.path.join(out, "Contents/Resources/DWARF"), exist_ok=True)
    with open(os.path.join(out, "Contents/Info.plist"), "wb") as f: f.write(xcode_plist.dsym(bundle_id or os.path.splitext(os.path.basename(out))[0], version, build))
    shutil.copy2(dwarf, os.path.join(out, "Contents/Resources/DWARF", exe_name)); return out

def make_xcarchive(spec, out, scheme=None, dwarf=None, created=None, signing_identity="-", team=None, base=None):
    """Build <out>/<name>.xcarchive from one app spec. dwarf maps a bundle file name to its DWARF file and can come from the spec.
    SwiftSupport/<platform>/ receives every libswift*.dylib the app embeds (back-deployment only). Unsigned: SigningIdentity is a placeholder."""
    import datetime
    from common import slices
    if spec["kind"] != "app": raise ValueError("an archive holds an app")
    name = spec["name"]; arc = os.path.join(out, name + ".xcarchive"); shutil.rmtree(arc, ignore_errors=True)
    app = assemble(spec, os.path.join(arc, "Products/Applications"), base=base)
    L = layout(spec["platform"], "app"); info = plistlib.load(open(os.path.join(app, L["info"]), "rb"))
    exe = os.path.join(app, L["exe_dir"], info["CFBundleExecutable"])
    props = {"ApplicationPath": "Applications/" + os.path.basename(app), "Architectures": [s[0] for s in slices(exe)], "CFBundleIdentifier": info["CFBundleIdentifier"],
             "CFBundleShortVersionString": info["CFBundleShortVersionString"], "CFBundleVersion": info["CFBundleVersion"], "SigningIdentity": signing_identity}
    if team: props["Team"] = team
    top = {"ApplicationProperties": props, "ArchiveVersion": 2, "CreationDate": created or datetime.datetime(2025, 1, 1), "Name": name, "SchemeName": scheme or name}
    with open(os.path.join(arc, "Info.plist"), "wb") as f: plistlib.dump(top, f, fmt=plistlib.FMT_XML)
    dwarf_files = {**spec.get("dwarf", {}), **(dwarf or {})}
    for bundle, d in sorted(dwarf_files.items()):
        b = next((os.path.join(dp, x) for dp, dn, _ in os.walk(app) for x in dn if x == bundle), None) or (app if bundle == os.path.basename(app) else None)
        if b is None: raise ValueError(f"dwarf names {bundle}, which is not in the app")
        bl = layout(spec["platform"], next(k for k, e in EXT.items() if bundle.endswith("." + e)), "A")
        bi = plistlib.load(open(os.path.join(b, bl["info"]), "rb"))
        make_dsym(rel_path(d, base), bi["CFBundleExecutable"], os.path.join(arc, "dSYMs", bundle + ".dSYM"), bi["CFBundleShortVersionString"], bi["CFBundleVersion"], bi["CFBundleIdentifier"])
    fw = os.path.join(app, L["frameworks"])
    libs = sorted(f for f in (os.listdir(fw) if os.path.isdir(fw) else []) if f.startswith("libswift") and f.endswith(".dylib"))
    for lib in libs: _put(os.path.join(fw, lib), os.path.join(arc, "SwiftSupport", spec["platform"], lib))
    return arc

def rel_path(p, base): return p if os.path.isabs(p) or base is None else os.path.join(base, p)

STORE_METHODS = ("app-store", "app-store-connect", "validation")
EXPORT_METHODS = ("development", "ad-hoc", *STORE_METHODS, "release-testing", "enterprise", "debugging")

def export_ipa(archive, outdir, method="development", **watch_options):
    """What `xcodebuild -exportArchive` leaves for an iOS-family archive, without signing: <outdir>/<Name>.ipa (Payload/, and for App Store Connect SwiftSupport/ when the archive has it) and
    ExportOptions.plist. The full export, signed, with all of Xcode's files, is export_archive.py."""
    if method not in EXPORT_METHODS: raise ValueError("unknown export method " + method)
    top = plistlib.loads(safe_extract.read_file(archive, "Info.plist")); path = os.path.join("Products", top["ApplicationProperties"]["ApplicationPath"]); app, sw = os.path.join(archive, path), os.path.join(archive, "SwiftSupport")
    if "/" in top["Name"] or not safe_extract.inside(archive, path) or os.path.islink(sw): raise ValueError("the archive leads out of its own folder: by its Name, its ApplicationPath or a link for SwiftSupport")
    os.makedirs(outdir, exist_ok=True)
    ipa = os.path.join(outdir, top["Name"] + ".ipa")
    if method in STORE_METHODS:
        sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "distribute"))
        import watch_container
        with tempfile.TemporaryDirectory(prefix="inix-watch-") as work:
            result = watch_container.store_app(app, work, **watch_options)
            make_ipa(result["app"] if result else app, ipa, {"SwiftSupport": sw} if os.path.isdir(sw) else None)
    else: make_ipa(app, ipa)
    with open(os.path.join(outdir, "ExportOptions.plist"), "wb") as f: plistlib.dump({"method": method}, f, fmt=plistlib.FMT_XML)
    return ipa

def make_macos_pkg(app, out, version=None, product=True, min_os=None):
    """Install a macOS .app under /Applications in a flat installer package (unsigned), with the bytes of Apple's tools (apple_pkg.py): `productbuild --component`, or `pkgbuild --component`
    for product=False. version: the package version of the component form (default: from the app). min_os: must be the app's LSMinimumSystemVersion, which is where productbuild reads it (8.INIX-274)."""
    with open(os.path.join(app, "Contents/Info.plist"), "rb") as f: low = plistlib.load(f).get("LSMinimumSystemVersion")
    if min_os and min_os != low: raise ValueError(f"min_os is {min_os}, the app's LSMinimumSystemVersion is {low}")
    return apple_pkg.write(app, out, product, None if product else version)

def make_macos_dmg(app, out, volname=None, via="xorriso"):
    """App plus an /Applications link in a hybrid ISO9660/HFS+ image (xorriso), wrapped in a UDIF. Needs xorriso. selftest124 runs it with a stand-in xorriso that writes libisofs's APM layout, and with the real xorriso when one is on PATH."""
    import subprocess, tempfile
    volname = volname or os.path.basename(app)[:-4]; d = tempfile.mkdtemp(prefix="inix124-dmg-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
    try:
        shutil.copytree(app, os.path.join(d, "src", os.path.basename(app)), symlinks=True); os.symlink("/Applications", os.path.join(d, "src/Applications"))
        # Reproducible image: xorriso records the file times of the staging tree, so pin them when SOURCE_DATE_EPOCH is set (2.INIX-112).
        if os.environ.get("SOURCE_DATE_EPOCH"):
            t = int(os.environ["SOURCE_DATE_EPOCH"])
            for dp, dn, fn in os.walk(os.path.join(d, "src"), topdown=False):
                for n in dn + fn + ["."]: os.utime(os.path.join(dp, n), (t, t), follow_symlinks=False)
        # 10.INIX-732: the Mac refuses an APM with 2048-byte blocks (hdiutil attach error -192, Mac oracle run 42808374106). libisofs permits 512 with -hfsplus when it writes no GPT.
        subprocess.run(["xorriso", "-as", "mkisofs", "-r", "-V", volname, "-hfsplus", "-apm-block-size", "512", "-o", d + "/raw.iso", d + "/src"], check=True, capture_output=True)
        return dmg_write(open(d + "/raw.iso", "rb").read(), out, volname)
    finally: shutil.rmtree(d, ignore_errors=True)

if __name__ == "__main__":
    args = sys.argv[1:]; ipa = args[args.index("--ipa") + 1] if "--ipa" in args else None
    if ipa: args.remove("--ipa"); args.remove(ipa)
    if len(args) != 2: sys.exit(__doc__)
    root = assemble(json.load(open(args[0])), args[1], base=os.path.dirname(os.path.abspath(args[0]))); print(root)
    if ipa: print(make_ipa(root, ipa))
