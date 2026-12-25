#!/usr/bin/env python3
"""Offline self-test for caps.py and the coverage manifest (INIX-027): no SDK, no Swift, no network.

  python3 -I scripts/system-caps/selftest.py
Synthetic bundles come from the 022 assembler and make_macho (load commands plus string literals). Every mutant must be rejected for the named reason.
Scratch goes under $INIX_TEST_TMPDIR (default: system temporary directory) and is removed afterwards.
"""
import copy, json, os, plistlib, re, shutil, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import caps
from common import make_macho
from assemble import assemble
import check as bundle_check

T = tempfile.mkdtemp(prefix="inix027-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
INV = caps.inventory(ROOT); CFG = json.load(open(f"{ROOT}/examples/system-caps/config/info.json"))
ALL = ["UserNotifications", "AppIntents", "StoreKit", "CloudKit", "CoreLocation", "Foundation"]
LITS = [b"registerForRemoteNotifications", b"group.uk.co.dynacom.inix.syscaps", b"iCloud.uk.co.dynacom.inix.syscaps", b"caps.inix.example", b"inixcaps",
        b"uk.co.dynacom.inix.syscaps.refresh", b"uk.co.dynacom.inix.syscaps.processing", b"uk.co.dynacom.inix.syscaps.pro"]
PLAT = {"iphoneos": 17, "iphonesimulator": 17, "macosx": 14, "appletvos": 17, "watchos": 10, "xros": 1}
BG = {"iphoneos", "iphonesimulator", "appletvos", "xros"}
EXT_PLATS = {"iphoneos", "iphonesimulator", "macosx"}
n = [0]

def exe(platform, fws, lits=LITS):
    n[0] += 1; f = os.path.join(T, f"bin{n[0]}")
    open(f, "wb").write(make_macho(platform, ["/System/Library/Frameworks/%s.framework/%s" % (x, x) for x in fws], minos=(PLAT[platform], 0)) + b"\0".join(lits)); return f

def entitlements(p):
    return plistlib.load(open(f"{ROOT}/examples/system-caps/config/{'macos' if p == 'macosx' else 'ios'}.entitlements", "rb"))

def build(p, tag="good"):
    """A bundle the way run.py assembles it, with synthetic executables."""
    mac = p == "macosx"; bg = p in BG; mo = f"{PLAT[p]}.0"
    sdk = {"canonical": f"{p}27.0", "version": "27.0"}
    plugins = []
    for e, fw in (("NotificationService", ["UserNotifications"]), ("Widget", ["WidgetKit", "SwiftUI"])):
        if p in EXT_PLATS: plugins.append(dict(kind="appex", platform=p, name=e, bundle_id=f"uk.co.dynacom.inix.syscaps.{e.lower()}", executable=exe(p, fw, []), min_os=mo, sdk=sdk, info=CFG["extensions"][e]))
    info = dict(CFG["common"], **(CFG["background"] if bg else {}))
    spec = dict(kind="app", platform=p, name="SysCaps", bundle_id="uk.co.dynacom.inix.syscaps", executable=exe(p, ALL + (["BackgroundTasks"] if bg else [])), min_os=mo, sdk=sdk,
                info=info, privacy=f"{ROOT}/examples/system-caps/config/PrivacyInfo.xcprivacy", plugins=plugins, independent=p == "watchos")
    d = os.path.join(T, f"{tag}-{p}"); os.makedirs(d); return assemble(spec, d)

AASA = f"{ROOT}/examples/system-caps/fixtures/apple-app-site-association"; SK = f"{ROOT}/examples/system-caps/fixtures/Products.storekit"
XE = {f"{e}.appex": plistlib.load(open(f"{ROOT}/examples/system-caps/config/extension.entitlements", "rb")) for e in ("NotificationService", "Widget")}

def judge(app, p, ents, ext=XE):
    r = bundle_check.check(app); caps.check(app, p, ents, ext, AASA, SK, INV, res=r); return [k for k, v in r.items() if not v]

def expect(label, app, p, want, ents=None, ext=XE):
    f = judge(app, p, entitlements(p) if ents is None else ents, ext)
    if not any(want in k for k in f): sys.exit(f"FAIL {label}: wanted '{want}' in {f}")
    print(f"  rejected: {label} -> {want}")

def plist_edit(path, fn):
    with open(path, "rb") as fh: d = plistlib.load(fh)
    fn(d)
    with open(path, "wb") as fh: plistlib.dump(d, fh)

def mutant(app, p):
    d = os.path.join(T, f"mut{n[0]}"); n[0] += 1; os.makedirs(d); b = os.path.join(d, "SysCaps.app"); shutil.copytree(app, b, symlinks=True); return b

for p in PLAT:
    app = build(p); f = judge(app, p, entitlements(p))
    if p == "watchos": f = [k for k in f if "app-groups" not in k]  # nothing to remove: watchOS carries the same keys
    if f: sys.exit(f"FAIL good bundle {p}: {f}")
    print(f"ok bundle {p}")

bad_ents = lambda p, **kw: {**entitlements(p), **kw}
for p in ("iphoneos", "macosx"):
    app = build(p, "m"); L = "Contents/" if p == "macosx" else ""; aps = "com.apple.developer.aps-environment" if p == "macosx" else "aps-environment"
    b = mutant(app, p); plist_edit(f"{b}/{L}Info.plist", lambda d: d.pop("NSLocationWhenInUseUsageDescription")); expect(f"{p}: missing usage string", b, p, "NSLocationWhenInUseUsageDescription")
    b = mutant(app, p); plist_edit(f"{b}/{L}Info.plist", lambda d: d.update(NSLocationWhenInUseUsageDescription="  ")); expect(f"{p}: blank usage string", b, p, "NSLocationWhenInUseUsageDescription")
    expect(f"{p}: entitlement not in the capability map", app, p, "com.apple.developer.bogus is in the capability map", bad_ents(p, **{"com.apple.developer.bogus": True}))
    e = bad_ents(p); e.pop(aps); expect(f"{p}: push without aps entitlement", app, p, "push: aps entitlement", e)
    e = bad_ents(p); e[aps] = "staging"; expect(f"{p}: aps value outside development and production", app, p, "push: aps entitlement", e)
    if p == "macosx":
        e = bad_ents(p); e["aps-environment"] = e.pop(aps); expect("macosx: iOS aps key on macOS", app, p, "push: aps entitlement", e)
    e = bad_ents(p); e.pop("com.apple.security.application-groups"); expect(f"{p}: app group used but not entitled", app, p, "app-groups: every group literal", e)
    e = bad_ents(p); e["com.apple.developer.icloud-services"] = []; expect(f"{p}: CloudKit without icloud-services", app, p, "icloud-services contains CloudKit", e)
    e = bad_ents(p); e["com.apple.developer.icloud-container-identifiers"] = ["iCloud.other"]; expect(f"{p}: container literal not entitled", app, p, "iCloud container literal", e)
    e = bad_ents(p); e.pop("com.apple.developer.associated-domains"); expect(f"{p}: URL scheme without associated domains", app, p, "associated-domains has an applinks entry", e)
    e = bad_ents(p); e["com.apple.developer.associated-domains"] = ["applinks:other.example"]; expect(f"{p}: applinks host not used by the executable", app, p, "applinks host is a literal", e)
    b = mutant(app, p); open(f"{b}/{L}{'Resources/' if L else ''}PrivacyInfo.xcprivacy", "wb").write(plistlib.dumps({"NSPrivacyTracking": False, "NSPrivacyAccessedAPITypes": []}))
    expect(f"{p}: app group without a UserDefaults privacy entry", b, p, "UserDefaults is declared")
    b = mutant(app, p); os.remove(f"{b}/{L}{'Resources/' if L else ''}PrivacyInfo.xcprivacy"); expect(f"{p}: no privacy manifest", b, p, "privacy manifest is in the resources folder")
    b = mutant(app, p); fw = f"{b}/{L}Frameworks"; os.makedirs(fw); shutil.move(f"{b}/{L}PlugIns/Widget.appex", f"{fw}/Widget.appex"); expect(f"{p}: extension in Frameworks", b, p, "Widget.appex sits in")
    b = mutant(app, p); plist_edit(f"{b}/{L}PlugIns/Widget.appex/{L}Info.plist", lambda d: d["NSExtension"].update(NSExtensionPointIdentifier="com.apple.example.nonsense")); expect(f"{p}: unknown extension point", b, p, "known extension point")
    b = mutant(app, p); plist_edit(f"{b}/{L}PlugIns/NotificationService.appex/{L}Info.plist", lambda d: d["NSExtension"].pop("NSExtensionPrincipalClass")); expect(f"{p}: service extension without principal class", b, p, "NSExtensionPrincipalClass")
    x = {k: dict(v) for k, v in XE.items()}; x["Widget.appex"]["com.apple.security.application-groups"] = ["group.other"]; expect(f"{p}: extension app group not in host", app, p, "app groups are a subset", None, x)
    x = {k: dict(v) for k, v in XE.items()}; x["Widget.appex"]["com.apple.developer.healthkit2"] = True; expect(f"{p}: extension entitlement not in map", app, p, "healthkit2 is in the capability map", None, x)
iphone = build("iphoneos", "bg")
b = mutant(iphone, "iphoneos"); plist_edit(f"{b}/Info.plist", lambda d: d.pop("BGTaskSchedulerPermittedIdentifiers")); expect("iphoneos: BackgroundTasks without permitted identifiers", b, "iphoneos", "BGTaskSchedulerPermittedIdentifiers is a non-empty")
b = mutant(iphone, "iphoneos"); plist_edit(f"{b}/Info.plist", lambda d: d.update(BGTaskSchedulerPermittedIdentifiers=["x.unused"])); expect("iphoneos: permitted identifier the code never registers", b, "iphoneos", "literal in the executable")
b = mutant(iphone, "iphoneos"); plist_edit(f"{b}/Info.plist", lambda d: d.update(UIBackgroundModes=["fetch"])); expect("iphoneos: background mode processing missing", b, "iphoneos", "UIBackgroundModes lists fetch and processing")
b = mutant(iphone, "iphoneos"); plist_edit(f"{b}/Info.plist", lambda d: d.update(UIBackgroundModes=["fetch", "processing", "dancing"])); expect("iphoneos: unknown background mode", b, "iphoneos", "known values")
# Unavailable API on a platform: a macOS or watchOS executable that links BackgroundTasks.
for p in ("macosx", "watchos"):
    d = os.path.join(T, f"unav-{p}"); os.makedirs(d)
    sp = dict(kind="app", platform=p, name="SysCaps", bundle_id="uk.co.dynacom.inix.syscaps", executable=exe(p, ["BackgroundTasks"], []), min_os=f"{PLAT[p]}.0", sdk={"canonical": f"{p}27.0", "version": "27.0"},
              privacy=f"{ROOT}/examples/system-caps/config/PrivacyInfo.xcprivacy")
    expect(f"{p}: BackgroundTasks linked", assemble(sp, d), p, f"background is available on {p}", entitlements(p), {})
# An extension on a platform where it is not built here.
d = os.path.join(T, "ext-tv"); os.makedirs(d)
tv = dict(kind="app", platform="appletvos", name="SysCaps", bundle_id="uk.co.dynacom.inix.syscaps", executable=exe("appletvos", []), min_os="17.0", sdk={"canonical": "appletvos27.0", "version": "27.0"},
          privacy=f"{ROOT}/examples/system-caps/config/PrivacyInfo.xcprivacy",
          plugins=[dict(kind="appex", platform="appletvos", name="Widget", bundle_id="uk.co.dynacom.inix.syscaps.widget", executable=exe("appletvos", ["WidgetKit"], []), min_os="17.0", sdk={"canonical": "appletvos27.0", "version": "27.0"}, info=CFG["extensions"]["Widget"])])
expect("appletvos: widget extension", assemble(tv, d), "appletvos", "point com.apple.widgetkit-extension is built for appletvos", {}, {})
# AASA and StoreKit fixtures.
app = build("iphoneos", "fx"); bad = os.path.join(T, "aasa.json"); json.dump({"applinks": {"details": [{"appIDs": ["ABCDE12345.com.other.app"]}]}}, open(bad, "w"))
r = bundle_check.check(app); caps.check(app, "iphoneos", entitlements("iphoneos"), XE, bad, SK, INV, res=r); assert any("AASA" in k and not v for k, v in r.items()); print("  rejected: AASA appID for another bundle -> AASA appIDs")
sk = os.path.join(T, "p.storekit"); json.dump({"products": [{"productID": "other"}]}, open(sk, "w"))
r = bundle_check.check(app); caps.check(app, "iphoneos", entitlements("iphoneos"), XE, AASA, sk, INV, res=r); assert any("storekit:" in k and not v for k, v in r.items()); print("  rejected: StoreKit product id missing from the configuration -> storekit:")

# Capability map against INIX-039's signing map (once that is merged).
sg = f"{ROOT}/scripts/signing/signlib.py"
if os.path.exists(sg):
    sys.path.insert(0, os.path.dirname(sg)); import signlib
    for k, v in caps.ENTITLEMENT_MAP.items():
        if signlib.CAPABILITIES.get(k) != v: sys.exit(f"capability map disagrees with scripts/signing for {k}")
    print("ok capability map agrees with scripts/signing on", len(caps.ENTITLEMENT_MAP), "keys")
else: print("note: scripts/signing not present on this branch; capability map not cross-checked")

# Coverage manifest.
M = json.load(open(f"{ROOT}/examples/system-caps/coverage.json")); OWNER = "5.INIX-027"
def manifest_errors(m):
    e = []; owned = {i for i, r in INV.items() if OWNER in r["owning_row"]}; seen = {c["csv_id"] for c in m["capabilities"]}
    e += [f"inventory row {i} has no capability" for i in sorted(owned - seen)] + [f"csv_id {i} is not owned by {OWNER}" for i in sorted(seen - owned)]
    for c in m["capabilities"]:
        for s in c["symbols"]:
            path = os.path.normpath(os.path.join(ROOT, m["package"], "Sources/SysCaps", s["file"]))
            if not os.path.isfile(path) or not re.search(r"\b" + re.escape(s["name"]) + r"\b", open(path, encoding="utf-8").read()): e.append(f"{c['id']}: symbol {s['name']} not in {s['file']}")
        for plat, st in c["platforms"].items():
            want = "unavailable" if INV[c["csv_id"]][plat] == "unavailable" else "cross-compiled"
            if st != want: e.append(f"{c['id']}: {plat} is {st} but the inventory implies {want}")
        if "runtime" not in c["needs_apple"]: e.append(f"{c['id']}: runtime must be listed as needing Apple")
    return e
assert manifest_errors(M) == [], manifest_errors(M)
def mm(label, fn, want):
    x = copy.deepcopy(M); fn(x); errs = manifest_errors(x)
    if not any(want in z for z in errs): sys.exit(f"FAIL manifest {label}: {errs}")
    print(f"  rejected: manifest {label} -> {want}")
mm("uncovered inventory row", lambda x: x["capabilities"].pop(), "has no capability")
mm("missing symbol", lambda x: x["capabilities"][0]["symbols"].append({"name": "NoSuchProbe", "file": "Cloud.swift"}), "NoSuchProbe")
mm("claim on an unavailable platform", lambda x: x["capabilities"][1]["platforms"].update(macOS="cross-compiled"), "inventory implies unavailable")
mm("unavailable claimed where available", lambda x: x["capabilities"][0]["platforms"].update(tvOS="unavailable"), "inventory implies cross-compiled")
mm("runtime claimed without Apple", lambda x: x["capabilities"][0].update(needs_apple=["service"]), "runtime must be listed")
shutil.rmtree(T, ignore_errors=True); print("self-test passed")
