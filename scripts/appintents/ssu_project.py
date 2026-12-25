#!/usr/bin/env python3
"""Write the Xcode project for the INIX-203 App Shortcuts oracle (iOS app SSUProbe, display name "SSU Probe", development region en by default).

  python3 -I scripts/appintents/ssu_project.py OUT_DIR [REGION [loc|part|reg|neg] [src=NAME]]
src=NAME (INIX-342) builds fixtures/ssu/src/NAME.swift (a phrase-construct probe) instead of Probe.swift. REGION is the development region (INIX-341); the last argument adds fixtures/ssu/<it>/*.xcstrings (AppShortcuts, Localizable, InfoPlist): loc translates everything into en, de, fr, ja; part leaves gaps; neg (INIX-342) has only AppShortcuts, with gaps in the negative phrases; reg uses region-qualified locales (pt-BR, zh-Hans, en-GB, fr-CA).
Reuses scripts/bundle/xcode_projects.py; the single source file is fixtures/ssu/src/Probe.swift.
"""
import glob, os, shutil, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, f"{os.path.dirname(HERE)}/bundle")
from xcode_projects import project

region = sys.argv[2] if len(sys.argv) > 2 else "en"; rest = sys.argv[3:]
src = next((a[4:] for a in rest if a.startswith("src=")), "Probe"); cat = next((a for a in rest if not a.startswith("src=")), "")
d = os.path.join(sys.argv[1], "SSUProbe"); os.makedirs(f"{d}/SSUProbe.xcodeproj", exist_ok=True)
shutil.copy(f"{HERE}/fixtures/ssu/src/{src}.swift", f"{d}/Probe.swift")
res = sorted(os.path.basename(f) for f in glob.glob(f"{HERE}/fixtures/ssu/{cat}/*.xcstrings")) if cat else []
for r in res: shutil.copy(f"{HERE}/fixtures/ssu/{cat}/{r}", f"{d}/{r}")
open(f"{d}/SSUProbe.xcodeproj/project.pbxproj", "w").write(project([dict(
    name="SSUProbe", bundle_id="com.example.ssuprobe", sdkroot="iphoneos", platforms="iphoneos iphonesimulator", resources=res,
    settings={"IPHONEOS_DEPLOYMENT_TARGET": "17.0", "TARGETED_DEVICE_FAMILY": "1,2", "INFOPLIST_KEY_CFBundleDisplayName": "SSU Probe", "SWIFT_VERSION": "6.0"})],
    region=region, regions={"loc": ("en", "de", "fr", "ja"), "part": ("en", "de", "fr", "ja"), "reg": ("pt-BR", "zh-Hans", "en-GB", "fr-CA"), "neg": ("en", "de", "fr", "ja")}[cat] if cat else ()))
print("wrote", d)
