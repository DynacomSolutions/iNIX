#!/usr/bin/env python3
"""Compare the assembler and checker with real inputs (INIX-022). Needs downloads that CI does not have.

  python3 -I oracle.py roundtrip XCODE_BUNDLE...            re-assemble Xcode-built bundles and compare the trees, every byte of every file and the executable bits
  python3 -I oracle.py sdk-table SDKS_DIR                   compare common.PLATFORMS with SDKSettings.json and platform Info.plist
  python3 -I oracle.py products SCRATCH SDKS_DIR OUT_DIR    assemble every platform from compiled Mach-O products of earlier rows and check
Exit 0 only if every comparison holds.
"""
import glob, json, os, plistlib, shutil, sys, zipfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import PLATFORMS, layout, macho, sp_to_platform
from assemble import assemble, make_ipa
from check import check, find_info

SKIP = {"Info.plist", "PkgInfo", "_CodeSignature", "embedded.mobileprovision", "Info 2.plist", "CodeResources"}
IGNORE_DIFF = {"_CodeSignature", "embedded.mobileprovision", "Info 2.plist", "CodeResources"}

def tree(root):
    out = set()
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if d not in IGNORE_DIFF]
        out |= {os.path.relpath(os.path.join(dp, x), root) for x in dn + fn if x not in IGNORE_DIFF}
    return out

def changed(xcode, mine, paths):
    """The PATHS that are not the same in both bundles: another kind of entry, link target or content, or executable in one only (mo-hoxru0)."""
    def entry(root, rel):
        p = os.path.join(root, rel)
        if os.path.islink(p): return "link", os.readlink(p)
        if os.path.isdir(p): return "directory",
        with open(p, "rb") as f: return "file", os.stat(p).st_mode & 0o100, f.read()
    return sorted(p for p in paths if entry(xcode, p) != entry(mine, p))

def spec_from(bundle, kind):
    info = plistlib.load(open(os.path.join(bundle, find_info(bundle)), "rb")); p = sp_to_platform(info["CFBundleSupportedPlatforms"][0]); deep = PLATFORMS[p][3]
    L = layout(p, kind); name = os.path.splitext(os.path.basename(bundle))[0]; res = os.path.join(bundle, L["res"])
    s = dict(kind=kind, platform=p, name=name, bundle_id=info["CFBundleIdentifier"], executable=os.path.join(bundle, L["exe_dir"], info["CFBundleExecutable"]),
             min_os=info["LSMinimumSystemVersion" if deep else "MinimumOSVersion"], sdk={"canonical": info["DTSDKName"], "version": info["DTPlatformVersion"]}, info=info)
    if not deep: s["device_family"] = info["UIDeviceFamily"]
    exe = info["CFBundleExecutable"]
    skip = SKIP | {exe} | ({"Frameworks", "PlugIns", "Watch", "MacOS", "Resources", "Contents"} if kind != "framework" and not deep else set())
    s["resources"] = [os.path.join(res, x) for x in sorted(os.listdir(res)) if x not in skip and not (x == "Frameworks" and kind != "framework" and not deep)]
    if kind != "framework":
        fd, pd = os.path.join(bundle, L["frameworks"]), os.path.join(bundle, L["plugins"])
        if os.path.isdir(fd):  # iOS-style frameworks are re-assembled; macOS frameworks, dylibs and anything else are embedded verbatim
            s["frameworks"] = [spec_from(os.path.join(fd, x), "framework") for x in sorted(os.listdir(fd)) if x.endswith(".framework") and not deep]
            s["embed"] = [os.path.join(fd, x) for x in sorted(os.listdir(fd)) if not (x.endswith(".framework") and not deep)]
        if os.path.isdir(pd): s["plugins"] = [spec_from(os.path.join(pd, x), "appex") for x in sorted(os.listdir(pd)) if x.endswith(".appex")]
        wd = os.path.join(bundle, L["watch"])
        if os.path.isdir(wd) and not deep: s["watch"] = [spec_from(os.path.join(wd, x), "app") for x in sorted(os.listdir(wd)) if x.endswith(".app")]
        hd = os.path.join(bundle, "Contents/Helpers")
        if deep and os.path.isdir(hd): s["helpers"] = [os.path.join(hd, x) for x in sorted(os.listdir(hd))]
    return s

def roundtrip(bundles, work):
    bad = 0
    for b in bundles:
        out = os.path.join(work, str(len(os.listdir(work)) if os.path.isdir(work) else 0)); shutil.rmtree(out, ignore_errors=True); os.makedirs(out)
        spec = spec_from(b, "app")
        mine = assemble(spec, out)
        a, c = tree(b), tree(mine)
        c = {x for x in c if not x.startswith("Contents/_CodeSignature")}; a = {x for x in a if not x.startswith("Contents/_CodeSignature")}
        other = changed(b, mine, a & c)
        r = check(mine); fails = [k for k, v in r.items() if not v]
        real_ipa = glob.glob(os.path.dirname(os.path.dirname(b)) + "/*.ipa"); ipa_eq = "n/a"
        if real_ipa and not spec["platform"] == "macosx":  # the archive of the re-assembled app has the same member names as the Xcode-exported IPA
            keep = lambda n: not any(x in n.split("/") for x in IGNORE_DIFF) and n.startswith("Payload/") and n.rstrip("/") != "Payload"
            nm = lambda z: {n.rstrip("/") for n in z.namelist() if keep(n)}
            ipa_eq = nm(zipfile.ZipFile(real_ipa[0])) == nm(zipfile.ZipFile(make_ipa(mine, mine + ".ipa")))
        ok = a == c and not other and not fails and ipa_eq is not False; bad += not ok
        print(("ok   " if ok else "FAIL ") + f"{os.path.basename(b)} ({spec['platform']}): {len(a)} paths equal={a == c}, every byte equal={not other}, ipa members equal={ipa_eq}, checker {len(r) - len(fails)}/{len(r)}"
              + (f", only in Xcode: {sorted(a - c)[:3]}, only mine: {sorted(c - a)[:3]}" if a != c else "") + (f", other bytes in {other[:3]}" if other else "") + (f", failed {fails[:2]}" if fails else "") )
    return bad

def sdk_table(sdks):
    bad = 0
    for plat in sorted(glob.glob(sdks + "/*.platform")):
        pi = plistlib.load(open(plat + "/Info.plist", "rb"))["AdditionalInfo"]; p = pi["DTPlatformName"]
        sdk = json.load(open(glob.glob(plat + "/Developer/SDKs/*27.0.sdk/SDKSettings.json")[0])); t = sdk["SupportedTargets"][p]
        if p not in PLATFORMS: print(f"skip {p} (not a bundle platform in scope)"); continue
        sp, fam, mid, deep = PLATFORMS[p]
        fams = [int(d["Identifier"]) for d in t.get("DeviceFamilies", []) if "Identifier" in d]
        checks = {"CFBundleSupportedPlatforms": pi["CFBundleSupportedPlatforms"] == [sp], "BuildVersionPlatformID": int(t["BuildVersionPlatformID"]) == mid,
                  "minimum-key": ("LSMinimumSystemVersion" in pi) == deep and ("MinimumOSVersion" in pi) == (not deep),
                  "DeviceFamilies": (fams == [] if deep else set(fam) <= set(fams) or fam == fams) , "CanonicalName": sdk["CanonicalName"] == p + sdk["Version"]}
        bad += not all(checks.values()); print(("ok   " if all(checks.values()) else "FAIL ") + f"{p}: {checks} families in SDK {fams}")
    return bad

def products(scratch, sdks, out):
    names = {1: "macosx", 2: "iphoneos", 3: "appletvos", 4: "watchos", 7: "iphonesimulator", 8: "appletvsimulator", 9: "watchsimulator", 11: "xros", 12: "xrsimulator"}
    cand = {}
    for pat in ("20261017-inix-007-ios27/**/Hello", "20261017-inix-007/Hello-device.app/Hello", "inix-009/work/out/*-arm64", "inix-010/w*/out/*", "20261016-linux-toolchain-probes/app27-container3/*arm64.app/Contents/MacOS/*"):
        for f in sorted(glob.glob(os.path.join(scratch, pat), recursive=True)):
            m = os.path.isfile(f) and macho(f)
            if m and m["filetype"] == 2 and m["platform"] in names and m["minos"]: cand.setdefault(names[m["platform"]], []).append((m["sdk"] != "27.0", len(m["deps"]) > 5, f, m))
    bad = 0; made = {}
    asset = os.path.join(scratch, "inix-018/vi/Assets.car"); part = os.path.join(scratch, "inix-018/oracle/ios--Colour-Dark.colorset/partial.plist")
    res = os.path.join(scratch, "inix-020/work/Hello.app")
    for p in PLATFORMS:
        if p not in cand: print(f"FAIL {p}: no compiled executable found"); bad += 1; continue
        f, m = sorted(cand[p], key=lambda c: c[:2])[0][2:]; sdkf = glob.glob(f"{sdks}/*/Developer/SDKs/*27.0.sdk/SDKSettings.json"); sdkf = [x for x in sdkf if json.load(open(x))["CanonicalName"] == p + "27.0"][0]
        s = dict(kind="app", platform=p, name="Hello", bundle_id=f"uk.co.dynacom.inix.bundles.{p}", executable=f, min_os=m["minos"], sdk_settings=sdkf, partial_plists=[part],
                 resources=[res + "/en.lproj", res + "/fr.lproj"], assets_car=asset, privacy=res + "/PrivacyInfo.xcprivacy")
        w = {"iphoneos": "watchos", "iphonesimulator": "watchsimulator"}.get(p)
        if w:
            wf = sorted(cand[w], key=lambda c: c[:2])[0][2:]
            s["watch"] = [dict(kind="app", platform=w, name="HelloWatch", bundle_id=f"uk.co.dynacom.inix.bundles.{p}.watchkitapp", executable=wf[0], min_os=wf[1]["minos"], sdk_settings=None)]
            ws = [x for x in glob.glob(f"{sdks}/*/Developer/SDKs/*27.0.sdk/SDKSettings.json") if json.load(open(x))["CanonicalName"] == w + "27.0"][0]; s["watch"][0]["sdk_settings"] = ws
        d = os.path.join(out, p); shutil.rmtree(d, ignore_errors=True); os.makedirs(d); app = assemble(s, d, base=scratch); r = check(app); fails = [k for k, v in r.items() if not v]
        bad += bool(fails); made[p] = app
        print(("ok   " if not fails else "FAIL ") + f"{p}: {os.path.relpath(f, scratch)} (sdk {m['sdk']}) -> {os.path.basename(app)}, {len(r) - len(fails)}/{len(r)} checks" + (", with companion watch app" if w else "") + (f"; failed {fails[:2]}" if fails else ""))
    return bad

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "roundtrip": w = os.environ.get("ORACLE_WORK") or __import__("tempfile").mkdtemp(prefix="inix022-rt-"); bad = roundtrip(sys.argv[2:], w)
    elif cmd == "sdk-table": bad = sdk_table(sys.argv[2])
    elif cmd == "products": bad = products(*sys.argv[2:5])
    else: sys.exit(__doc__)
    print(f"{bad} mismatches"); sys.exit(1 if bad else 0)
