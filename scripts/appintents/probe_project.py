#!/usr/bin/env python3
"""Write the Xcode project for an INIX-251 entity probe: iOS app EntProbe from fixtures/entities/probes/NAME/App, plus the module EntLib from .../Lib when that directory exists: a framework, or with the file NAME/kind a static library (static) or a local Swift package (package). INIX-423: .../Lib2 is a second framework EntLib2; with the file NAME/chain EntLib links EntLib2 and the app only EntLib.

  python3 -I scripts/appintents/probe_project.py OUT_DIR NAME
Reuses scripts/bundle/xcode_projects.py. Standard library only.
"""
import os, shutil, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, f"{os.path.dirname(HERE)}/bundle")
from xcode_projects import project

out, name = sys.argv[1:3]; src = f"{HERE}/fixtures/entities/probes/{name}"; d = os.path.join(out, "EntProbe"); os.makedirs(f"{d}/EntProbe.xcodeproj", exist_ok=True)
kind = open(f"{src}/kind").read().strip() if os.path.exists(f"{src}/kind") else "framework"  # how Lib is built: framework (default), static library or local Swift package
mods = [m for m in ("App", "Lib", "Lib2") if os.path.isdir(f"{src}/{m}")]; files = {}
for m in mods:
    if m == "Lib" and kind == "package":
        shutil.copytree(f"{src}/Lib", f"{d}/Lib", dirs_exist_ok=True); continue
    os.makedirs(f"{d}/{m}", exist_ok=True); files[m] = []
    for f in sorted(os.listdir(f"{src}/{m}")):
        shutil.copy(f"{src}/{m}/{f}", f"{d}/{m}/{f}"); files[m].append(f"{m}/{f}")
plat = open(f"{src}/platform").read().strip() if os.path.exists(f"{src}/platform") else "ios"  # INIX-463: the app target's platform: ios (default), macosx or watchos
s = {"IPHONEOS_DEPLOYMENT_TARGET": "17.0", "TARGETED_DEVICE_FAMILY": "1,2", "SWIFT_VERSION": "6.0"}
app_t = {"ios": dict(sdkroot="iphoneos", platforms="iphoneos iphonesimulator", settings=s),
         "macosx": dict(sdkroot="macosx", platforms="macosx", settings={"MACOSX_DEPLOYMENT_TARGET": "14.0", "SWIFT_VERSION": "6.0"}),
         "watchos": dict(sdkroot="watchos", platforms="watchos watchsimulator", settings={"INFOPLIST_KEY_WKApplication": "YES", "INFOPLIST_KEY_WKWatchOnly": "YES", "WATCHOS_DEPLOYMENT_TARGET": "10.0", "SWIFT_VERSION": "6.0"})}[plat]
chain = os.path.exists(f"{src}/chain"); fws = ["EntLib"] + (["EntLib2"] if "Lib2" in mods else [])
link = {"framework": dict(deps=fws, link=[f for f in fws if not (chain and f == "EntLib2")], embed_fw=fws), "static": dict(deps=["EntLib"], link=["EntLib"]), "package": dict(pkgs=[("Lib", "EntLib")])}[kind] if "Lib" in mods else {}
targets = [dict(name="EntProbe", bundle_id="com.example.entprobe", sdkroot=app_t["sdkroot"], platforms=app_t["platforms"], files=files["App"], settings={**app_t["settings"], "INFOPLIST_KEY_CFBundleDisplayName": "Ent Probe"}, **link)]
if "Lib" in mods and kind != "package":
    targets.append(dict(name="EntLib", bundle_id="com.example.entlib", sdkroot="iphoneos", platforms="iphoneos iphonesimulator", files=files["Lib"], settings={**s, "DEFINES_MODULE": "YES"},
                        **({"fw": True} if kind == "framework" else {"static": True})))
if "Lib2" in mods:
    targets.append(dict(name="EntLib2", bundle_id="com.example.entlib2", sdkroot="iphoneos", platforms="iphoneos iphonesimulator", files=files["Lib2"], settings={**s, "DEFINES_MODULE": "YES"}, fw=True))
    if chain: targets[1].update(deps=["EntLib2"], link=["EntLib2"])
open(f"{d}/EntProbe.xcodeproj/project.pbxproj", "w").write(project(targets))
print("wrote", d)
