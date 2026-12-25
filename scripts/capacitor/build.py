#!/usr/bin/env python3
"""Build a generated Capacitor iOS project (SPM template) on Linux and assemble the .app (INIX-017).

  python3 -I build.py --project IOS_APP_DIR/App.xcodeproj --sdks SDKS_DIR --work WORK [--swift-bin DIR] [--cache DIR] [--actool FILE] [--cells iphoneos,iphonesimulator] [--plan-only]

Pipeline per cell: ingest.py plan (INIX-014) -> generated SwiftPM shell package for the App target that depends on the local
package the project references (INIX-013, `swift build --swift-sdk`, native build system) -> resources (public/, config, actool
stand-in for the asset catalogue) -> assemble.py (INIX-022) -> check.py plus Capacitor assertions. Writes WORK/report-<cell>.json.
Exit 1 on any failed check or on a clear refusal (CocoaPods project, script phase, missing plugin package). Gaps (what was not
produced) go in the report and do not fail the run. Nothing is signed or run.
"""
import argparse, glob, hashlib, json, os, plistlib, re, shlex, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__)); SCRIPTS = os.path.dirname(HERE)
sys.path.insert(0, SCRIPTS + "/bundle"); sys.path.insert(0, SCRIPTS + "/ib")
import assemble, check  # noqa: E402
from common import macho  # noqa: E402

CELLS = {"iphoneos": "arm64-apple-ios", "iphonesimulator": "arm64-apple-ios-simulator"}
SDK_DIRS = {"iphoneos": "iPhoneOS.platform/Developer/SDKs/iPhoneOS.sdk", "iphonesimulator": "iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk"}
HANDLED = {"PBXSourcesBuildPhase", "PBXFrameworksBuildPhase", "PBXResourcesBuildPhase"}

class Refuse(Exception): pass

def sh(argv, **kw):
    return subprocess.run(argv, capture_output=True, text=True, **kw)

def ingest(xcodeproj, sdks, out):
    argv = ["python3", "-I", SCRIPTS + "/xcodeproj-ingest/ingest.py", xcodeproj, "--out", out]
    for c, d in SDK_DIRS.items(): argv += ["--sdk", f"{c}={sdks}/{d}"]
    p = sh(argv)
    if p.returncode:
        root = os.path.dirname(xcodeproj)
        if os.path.exists(root + "/Podfile") and not os.path.isdir(root + "/Pods"):
            raise Refuse("CocoaPods project: Podfile present, Pods/ not generated. `pod install` (CocoaPods, Ruby, Xcode tools) did not run on Linux, "
                         "so the pbxproj points at missing Pods/Target Support Files xcconfigs. Use the SPM template (`cap add ios --packagemanager SPM`). "
                         "ingest.py: " + (p.stderr.strip().splitlines() or ["?"])[-1])
        raise Refuse("ingest.py failed: " + (p.stderr.strip().splitlines() or ["?"])[-1])
    return json.load(open(out))

def local_packages(plan, projdir):
    """Absolute dirs of the local Swift packages the project references; preflight their local dependencies (plugins) with a clear error."""
    found = []
    for pr in plan["projects"]:
        for pk in pr["packages"]:
            if pk["kind"] != "local": raise Refuse(f"remote package reference in the project ({pk}); only local packages are handled")
            d = os.path.normpath(os.path.join(projdir, pk["path"]))
            if not os.path.isfile(d + "/Package.swift"): raise Refuse(f"local Swift package {d} has no Package.swift (run `npx cap sync ios`)")
            for m in re.finditer(r'\.package\([^)]*path:\s*"([^"]+)"', open(d + "/Package.swift").read()):
                dep = os.path.normpath(os.path.join(d, m.group(1)))
                if not os.path.isfile(dep + "/Package.swift"):
                    raise Refuse(f"plugin package missing: {m.group(1)} -> {dep} has no Package.swift (npm dependency not installed? run `npm ci` then `npx cap sync ios`)")
            found.append(d)
    if not found: raise Refuse("no local Swift package reference in the project (CocoaPods template?)")
    return found

def shell_package(plan, target, settings, cellplan, pkgdirs, projdir, out):
    for ph in target["phases"]:
        if ph["kind"] not in HANDLED: raise Refuse(f"{ph['kind']} {ph.get('name') or ''} needs migration (script and copy phases are not run by this shell generator)")
    if target["dependencies"]: raise Refuse(f"target dependencies {target['dependencies']} are not handled")
    src = [f for ph in target["phases"] if ph["kind"] == "PBXSourcesBuildPhase" for f in ph["files"]]
    bad = [f for f in src if not f.endswith(".swift")]
    if bad: raise Refuse(f"non-Swift sources {bad}: the shell generator emits one Swift target")
    name = target["name"]; shutil.rmtree(out, ignore_errors=True); os.makedirs(f"{out}/Sources/{name}")
    for f in src: shutil.copy2(os.path.join(projdir, f), f"{out}/Sources/{name}/")
    flags = shlex.split(settings.get("OTHER_SWIFT_FLAGS", "")); defs = settings.get("SWIFT_ACTIVE_COMPILATION_CONDITIONS", "").split()
    defs += [flags[i + 1] for i, x in enumerate(flags[:-1]) if x == "-D"] + [x[2:] for x in flags if x.startswith("-D") and len(x) > 2]
    if not cellplan["swiftc"] or not cellplan["link"]: raise Refuse("ingest.py produced no swiftc or link step for the application target")
    plib = ", ".join(f'"{x}"' for x in cellplan["swiftc"] if x == "-parse-as-library")  # the plan decides, not this script
    rpath = ", ".join(f'"-Xlinker", "-rpath", "-Xlinker", "{r}"' for r in cellplan["link"]["run_paths"])
    deps = ", ".join(f'.product(name: "{p}", package: "{os.path.basename(d)}")' for d in pkgdirs for p in target["package_products"])
    open(out + "/Package.swift", "w").write(f"""// swift-tools-version: 5.9
// Generated by scripts/capacitor/build.py from the xcodeproj plan (INIX-017). Not hand-edited.
import PackageDescription
let package = Package(name: "{name}Shell", platforms: [.iOS("{settings['IPHONEOS_DEPLOYMENT_TARGET']}")],
    dependencies: [{", ".join(f'.package(path: "{d}")' for d in pkgdirs)}],
    targets: [.executableTarget(name: "{name}", dependencies: [{deps}],
        swiftSettings: [{", ".join(f'.define("{d}")' for d in sorted(set(defs)))}{", " if defs else ""}.unsafeFlags([{plib}])],
        linkerSettings: [.unsafeFlags([{rpath}])])])
""")

def subst(v, settings):
    def r(m):
        if m.group(1) not in settings: raise Refuse(f"Info.plist variable $({m.group(1)}) is not a resolved build setting")
        s = settings[m.group(1)]; return s.lower() if m.group(2) == ":lower" else s
    return re.sub(r"\$\(([A-Za-z0-9_]+)(:[a-z]+)?\)", r, v) if isinstance(v, str) else [subst(x, settings) for x in v] if isinstance(v, list) else {k: subst(x, settings) for k, x in v.items()} if isinstance(v, dict) else v

def sha(p): return hashlib.sha256(open(p, "rb").read()).hexdigest()

def run_cell(cell, a, plan, target, projdir, pkgdirs, report):
    settings = dict(target["resolved"]["Debug"][cell]["settings"]); name = target["name"]
    w = f"{a.work}/{cell}"; shutil.rmtree(w, ignore_errors=True); os.makedirs(w)
    shell_package(plan, target, settings, target["resolved"]["Debug"][cell], pkgdirs, projdir, f"{w}/shell")
    env = dict(os.environ, PATH=(a.swift_bin + ":" if a.swift_bin else "") + os.environ["PATH"])
    b = sh(["swift", "build", "--package-path", f"{w}/shell", "--swift-sdk", CELLS[cell], "--scratch-path", f"{a.work}/b-{cell}", "--cache-path", a.cache,
            "--build-system", "native", "-c", "debug", "-j", "8"], env=env)
    open(f"{w}/swift-build.log", "w").write(b.stdout + b.stderr)
    if b.returncode: raise Refuse("swift build failed: " + next((l for l in (b.stdout + b.stderr).splitlines() if "error:" in l), "?"))
    bdir = f"{a.work}/b-{cell}/{CELLS[cell]}/debug"; exe = f"{bdir}/{name}"; mo = macho(exe)
    # Embed the dynamic binary frameworks (Capacitor, Cordova XCFramework slices) the executable loads through @rpath.
    emb = []
    for d in mo["deps"]:
        m = re.match(r"@rpath/([^/]+\.framework)/", d)
        if m:
            if not os.path.isdir(f"{bdir}/{m.group(1)}"): raise Refuse(f"{d} is not in the SwiftPM build products")
            emb.append(f"{bdir}/{m.group(1)}")
    # Resources from the Resources phase: folder references and files are copied, .xcassets go to actool, storyboards need ibtool.
    res = f"{w}/res"; os.makedirs(res); info_extra = {}; assets_car = None; gaps = []; storyboards = []
    names = list(dict.fromkeys(f for ph in target["phases"] if ph["kind"] == "PBXResourcesBuildPhase" for f in ph["files"]))
    for r in names:
        p = os.path.join(projdir, r)
        if r.endswith(".xcassets"):
            if not a.actool: gaps.append({"what": r, "why": "no actool stand-in given; Assets.car not produced"}); continue
            os.makedirs(f"{w}/actool")
            # the INIX-078 stand-in gates the catalogue and routes the single-size app icon to the Linux writer (INIX-351); a.actool is the viraptor binary behind it
            q = sh(["python3", "-I", SCRIPTS + "/swiftbuild/standins/actool.py", "--platform", cell, "--minimum-deployment-target", settings["IPHONEOS_DEPLOYMENT_TARGET"], "--app-icon", settings["ASSETCATALOG_COMPILER_APPICON_NAME"],
                    "--output-partial-info-plist", f"{w}/partial.plist", "--compile", f"{w}/actool", p], env=dict(os.environ, INIX_VIRAPTOR_ACTOOL=a.actool))
            if q.returncode: raise Refuse("actool failed: " + q.stderr.strip()[-200:])
            assets_car = f"{w}/actool/Assets.car"; part = plistlib.load(open(f"{w}/partial.plist", "rb")); part.pop("com.apple.actool.compilation-results", None); info_extra.update(part)
        elif os.path.isdir(p) and os.path.basename(p) == name:  # variant-group entry: the lproj storyboards and XIBs
            for sb in sorted(glob.glob(p + "/*.lproj/*.storyboard") + glob.glob(p + "/*.lproj/*.xib")):
                rel = os.path.relpath(sb, projdir); lp = os.path.basename(os.path.dirname(sb)); base = os.path.splitext(os.path.basename(sb))[0]
                if sb.endswith(".xib"): gaps.append({"what": rel, "why": "XIB not compiled by this script"}); continue
                out = f"{res}/{lp}/{base}.storyboardc"  # the 3.INIX-078 ibtool stand-in (xib2nib.compile_storyboard) writes the bundle directory
                q = sh(["python3", "-I", SCRIPTS + "/swiftbuild/standins/ibtool.py", "--platform", cell, "--compile", out, sb])
                if q.returncode: gaps.append({"what": rel, "why": "ibtool stand-in rejects it: " + (q.stderr.strip().splitlines() or ["?"])[-1].split(": error: ", 1)[-1]})
                else: storyboards.append(f"{lp}/{base}.storyboardc")
        elif os.path.isdir(p): shutil.copytree(p, f"{res}/{os.path.basename(p)}")
        elif os.path.isfile(p): shutil.copy2(p, res)
    info = subst(plistlib.load(open(os.path.join(projdir, settings["INFOPLIST_FILE"]), "rb")), dict(settings, EXECUTABLE_NAME=name))
    info.update(info_extra)
    if info.get("UIMainStoryboardFile") and not os.path.isdir(f"{res}/Base.lproj/{info['UIMainStoryboardFile']}.storyboardc"):
        gaps.append({"what": "UIMainStoryboardFile", "why": f"{info['UIMainStoryboardFile']}.storyboardc is absent (see the storyboard gap above), so the app is structurally valid but would not launch (runtime unverified)"})
    sdk_settings = f"{a.sdks}/{SDK_DIRS[cell]}/SDKSettings.json"
    spec = {"kind": "app", "platform": cell, "name": name, "bundle_id": settings["PRODUCT_BUNDLE_IDENTIFIER"], "executable": exe, "min_os": mo["minos"], "sdk_settings": sdk_settings,
            "version": settings.get("MARKETING_VERSION", "1.0"), "build": settings.get("CURRENT_PROJECT_VERSION", "1"), "info": info,
            "resources": sorted(glob.glob(res + "/*")), "embed": emb}
    if assets_car: spec["assets_car"] = assets_car
    if mo["minos"] != settings["IPHONEOS_DEPLOYMENT_TARGET"]:
        gaps.append({"what": "IPHONEOS_DEPLOYMENT_TARGET", "why": f"project says {settings['IPHONEOS_DEPLOYMENT_TARGET']}, SwiftPM linked minos {mo['minos']} (Xcode 27 SDK MinimumDeploymentTarget); Info.plist uses {mo['minos']}"})
    app = assemble.assemble(spec, f"{w}/out", base=w)
    results = check.check(app); fails = []
    def ok(n, c): results[f"capacitor: {n}"] = bool(c)
    cfg = json.load(open(f"{app}/capacitor.config.json")); src_cfg = json.load(open(os.path.join(projdir, "App/capacitor.config.json")))
    ip = plistlib.load(open(f"{app}/Info.plist", "rb")); m2 = macho(f"{app}/{name}")
    ok("public/index.html is in the bundle", os.path.isfile(f"{app}/public/index.html"))
    ok("public/cordova.js and cordova_plugins.js are in the bundle", all(os.path.isfile(f"{app}/public/{x}") for x in ("cordova.js", "cordova_plugins.js")))
    ok("public/ equals the synced web assets byte for byte", all(sha(f"{app}/public/{os.path.relpath(f, os.path.join(projdir, 'App/public'))}") == sha(f) for f in glob.glob(os.path.join(projdir, "App/public") + "/**", recursive=True) if os.path.isfile(f)))
    ok("capacitor.config.json equals the synced one and keeps appId and appName", cfg == src_cfg and cfg.get("appId") == ip["CFBundleIdentifier"] and "appName" in cfg)
    ok("config.xml (Cordova) is in the bundle", os.path.isfile(f"{app}/config.xml"))
    ok("CFBundleIdentifier is the build setting PRODUCT_BUNDLE_IDENTIFIER", ip["CFBundleIdentifier"] == settings["PRODUCT_BUNDLE_IDENTIFIER"])
    ok("Info.plist has no unexpanded $(...) variable", "$(" not in json.dumps(ip))
    ok("Info.plist platform keys name the cell", ip["DTPlatformName"] == cell and ip["CFBundleSupportedPlatforms"] == [{"iphoneos": "iPhoneOS", "iphonesimulator": "iPhoneSimulator"}[cell]])
    ok(f"Mach-O platform is {'ios' if cell == 'iphoneos' else 'iossimulator'} ({2 if cell == 'iphoneos' else 7}) and arm64", m2["platform"] == (2 if cell == "iphoneos" else 7))
    ok("@executable_path/Frameworks is a run path", "@executable_path/Frameworks" in m2["rpaths"])
    ok("Capacitor and Cordova frameworks are embedded and loaded", {"Capacitor.framework", "Cordova.framework"} <= {os.path.basename(e) for e in emb} and all(os.path.isdir(f"{app}/Frameworks/{x}.framework") for x in ("Capacitor", "Cordova")))
    exe_bytes = open(f"{app}/{name}", "rb").read()
    classes = cfg.get("packageClassList", [])
    ok(f"every plugin class in packageClassList is linked into the executable ({', '.join(classes)})", bool(classes) and all(c.encode() in exe_bytes for c in classes))
    for sbc in storyboards:  # compiled storyboards: Info.plist entry point maps to a nib that is in the bundle
        d = f"{app}/{sbc}"; sp = plistlib.load(open(d + "/Info.plist", "rb")); ent = sp.get("UIStoryboardDesignatedEntryPointIdentifier")
        ok(f"{sbc} is in the bundle and its entry point {ent} names an existing nib", ent in sp.get("UIViewControllerIdentifiersToNibNames", {}) and os.path.isfile(f"{d}/{sp['UIViewControllerIdentifiersToNibNames'][ent]}.nib"))
    if ip.get("UIMainStoryboardFile"):
        ok("UIMainStoryboardFile names a compiled storyboard", f"Base.lproj/{ip['UIMainStoryboardFile']}.storyboardc" in storyboards)
    if ip.get("UILaunchStoryboardName"):
        ok("UILaunchStoryboardName names a compiled storyboard", f"Base.lproj/{ip['UILaunchStoryboardName']}.storyboardc" in storyboards)
    ok("Assets.car is in the bundle", assets_car is None or os.path.isfile(f"{app}/Assets.car"))
    for k, v in results.items(): print(("ok   " if v else "FAIL ") + k)
    fails = [k for k, v in results.items() if not v]
    report[cell] = {"swift_sdk": CELLS[cell], "app": app, "executable_sha256": sha(f"{app}/{name}"), "macho": {k: m2[k] for k in ("platform", "minos", "sdk", "rpaths", "deps")},
                    "embedded": [os.path.basename(e) for e in emb], "checks": results, "failed": fails, "gaps": gaps}
    return fails

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True); ap.add_argument("--sdks", required=True); ap.add_argument("--work", required=True)
    ap.add_argument("--swift-bin"); ap.add_argument("--cache", help="SwiftPM cache dir (default WORK/swiftpm-cache)"); ap.add_argument("--actool"); ap.add_argument("--cells", default="iphoneos,iphonesimulator"); ap.add_argument("--plan-only", action="store_true")
    a = ap.parse_args(); os.makedirs(a.work, exist_ok=True); a.project = os.path.abspath(a.project); a.work = os.path.abspath(a.work); a.cache = os.path.abspath(a.cache or a.work + "/swiftpm-cache")
    projdir = os.path.dirname(a.project); report = {}
    try:
        plan = ingest(a.project, a.sdks, f"{a.work}/plan.json")
        apps = [t for pr in plan["projects"] for t in pr["targets"] if t["product_type"] == "com.apple.product-type.application"]
        if len(apps) != 1: raise Refuse(f"expected one application target, found {[t['name'] for t in apps]}")
        pk = local_packages(plan, projdir)
        if a.plan_only: print("plan ok"); return 0
        fails = [f for c in a.cells.split(",") for f in run_cell(c, a, plan, apps[0], projdir, pk, report)]
    except Refuse as e:
        print(f"REFUSED: {e}"); return 1
    finally:
        if report: json.dump(report, open(f"{a.work}/report.json", "w"), indent=1, sort_keys=True)
    for c, r in report.items():
        for g in r["gaps"]: print(f"gap  {c}: {g['what']}: {g['why']}")
    return 1 if fails else 0

if __name__ == "__main__": sys.exit(main())
