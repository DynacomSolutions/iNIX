#!/usr/bin/env python3 -I
"""10.INIX-526: write the Xcode oracle project for the Catalyst lab. Same sources and resources as the Linux build; Xcode builds it for Mac Catalyst.

  make_xcodeproj.py --repo REPO --out DIR [--deploy 27.0] [--family 1,2]

DIR/Lab.xcodeproj has two targets: ShareCore (static framework, examples/shared-core) and IOSLab (application, examples/ios-ipados-lab, SUPPORTS_MACCATALYST).
Sources, resources and the generated icon PNGs are copied to DIR first, so the project is self-contained. Run it on the Mac VM; it needs nothing but Python.
"""
import argparse, hashlib, os, shutil, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import labfiles

oid = lambda *k: hashlib.sha1("/".join(k).encode()).hexdigest()[:24].upper()
SETTINGS = {"SDKROOT": "iphoneos", "SUPPORTED_PLATFORMS": '"iphoneos iphonesimulator"', "SUPPORTS_MACCATALYST": "YES", "DERIVE_MACCATALYST_PRODUCT_BUNDLE_IDENTIFIER": "NO",
            "SWIFT_VERSION": "6.0", "CODE_SIGN_IDENTITY": '"-"', "ENABLE_HARDENED_RUNTIME": "YES", "CODE_SIGN_STYLE": "Manual", "DEVELOPMENT_TEAM": '""'}


def build(a):
    out = os.path.abspath(a.out); shutil.rmtree(out, ignore_errors=True); os.makedirs(out)
    shutil.copytree(f"{a.repo}/examples/ios-ipados-lab", f"{out}/lab"); shutil.copytree(f"{a.repo}/examples/shared-core/Sources/ShareCore", f"{out}/core")
    labfiles.fill_images(f"{out}/lab/Resources/Assets.xcassets")
    fr, grp, bf = [], [], {"core": [], "lab": [], "res": [], "fw": []}  # file refs, group children
    def ref(path, kind, name=None):
        i = oid("ref", path); fr.append(f'\t\t{i} = {{isa = PBXFileReference; lastKnownFileType = {kind}; name = "{name or os.path.basename(path)}"; path = "{path}"; sourceTree = SOURCE_ROOT; }};')
        grp.append(i); return i
    def bfile(phase, path, kind):
        r = ref(path, kind); i = oid("bf", phase, path); bf[phase].append(i); return f"\t\t{i} = {{isa = PBXBuildFile; fileRef = {r}; }};"
    pbf = []
    for f in sorted(os.listdir(f"{out}/core")): pbf.append(bfile("core", f"core/{f}", "sourcecode.swift"))
    for f in sorted(os.listdir(f"{out}/lab/Sources/IOSLab")): pbf.append(bfile("lab", f"lab/Sources/IOSLab/{f}", "sourcecode.swift"))
    if a.metal: pbf.append(bfile("lab", "lab/Resources/Lab.metal", "sourcecode.metal"))  # 10.INIX-544: needs the Metal Toolchain component (vm_oracle.sh downloads it); without it Xcode stops with "missing Metal Toolchain"
    for p, k in (("Assets.xcassets", "folder.assetcatalog"), ("BadgeView.xib", "file.xib"), ("Localizable.xcstrings", "text.json.xcstrings"), ("PrivacyInfo.xcprivacy", "text.xml")): pbf.append(bfile("res", f"lab/Resources/{p}", k))
    ref("lab/Resources/Info.plist", "text.plist.xml"); ref("lab/Resources/Catalyst.entitlements", "text.plist.entitlements")
    lib, app = oid("prod", "core"), oid("prod", "app")
    fr.append(f'\t\t{lib} = {{isa = PBXFileReference; explicitFileType = wrapper.framework.static; includeInIndex = 0; path = ShareCore.framework; sourceTree = BUILT_PRODUCTS_DIR; }};')
    fr.append(f'\t\t{app} = {{isa = PBXFileReference; explicitFileType = wrapper.application; includeInIndex = 0; path = IOSLab.app; sourceTree = BUILT_PRODUCTS_DIR; }};')
    link = oid("bf", "fw"); pbf.append(f"\t\t{link} = {{isa = PBXBuildFile; fileRef = {lib}; }};")
    lst = lambda xs: "".join(f"\t\t\t\t{x},\n" for x in xs)
    phase = lambda kind, name, files: f"\t\t{oid(name)} = {{\n\t\t\tisa = {kind};\n\t\t\tbuildActionMask = 2147483647;\n\t\t\tfiles = (\n{lst(files)}\t\t\t);\n\t\t\trunOnlyForDeploymentPostprocessing = 0;\n\t\t}};"
    cfg = lambda name, s: f"\t\t{oid('cfg', name)} = {{\n\t\t\tisa = XCBuildConfiguration;\n\t\t\tbuildSettings = {{\n" + "".join(f"\t\t\t\t{k} = {v};\n" for k, v in sorted(s.items())) + f"\t\t\t}};\n\t\t\tname = Release;\n\t\t}};"
    core_s = dict(SETTINGS, PRODUCT_NAME="ShareCore", DEFINES_MODULE="YES", SKIP_INSTALL="YES", MACH_O_TYPE="staticlib", GENERATE_INFOPLIST_FILE="YES", PRODUCT_BUNDLE_IDENTIFIER="uk.co.dynacom.inix.sharecore")
    app_s = dict(SETTINGS, PRODUCT_NAME="IOSLab", PRODUCT_BUNDLE_IDENTIFIER="uk.co.dynacom.inix.ioslab", INFOPLIST_FILE='"lab/Resources/Info.plist"', GENERATE_INFOPLIST_FILE="YES",
                 CODE_SIGN_ENTITLEMENTS='"lab/Resources/Catalyst.entitlements"', ASSETCATALOG_COMPILER_APPICON_NAME="AppIcon", TARGETED_DEVICE_FAMILY=f'"{a.family}"',
                 LOCALIZATION_PREFERS_STRING_CATALOGS="YES", MARKETING_VERSION="1.0", CURRENT_PROJECT_VERSION="1", ASSETCATALOG_COMPILER_GENERATE_ASSET_SYMBOLS="NO", STRING_CATALOG_GENERATE_SYMBOLS="NO", LD_RUNPATH_SEARCH_PATHS='"@executable_path/../Frameworks"')
    proj_s = {"IPHONEOS_DEPLOYMENT_TARGET": a.deploy, "ONLY_ACTIVE_ARCH": "NO"}
    tgt = lambda name, key, prod, ptype, phases, deps: (f"\t\t{oid('t', key)} = {{\n\t\t\tisa = PBXNativeTarget;\n\t\t\tbuildConfigurationList = {oid('cl', key)};\n\t\t\tbuildPhases = (\n{lst(phases)}\t\t\t);\n"
        f"\t\t\tbuildRules = (\n\t\t\t);\n\t\t\tdependencies = (\n{lst(deps)}\t\t\t);\n\t\t\tname = {name};\n\t\t\tproductName = {name};\n\t\t\tproductReference = {prod};\n\t\t\tproductType = \"{ptype}\";\n\t\t}};")
    clist = lambda key, n: f"\t\t{oid('cl', key)} = {{\n\t\t\tisa = XCConfigurationList;\n\t\t\tbuildConfigurations = (\n\t\t\t\t{oid('cfg', n)},\n\t\t\t);\n\t\t\tdefaultConfigurationIsVisible = 0;\n\t\t\tdefaultConfigurationName = Release;\n\t\t}};"
    dep = (f"\t\t{oid('prox')} = {{\n\t\t\tisa = PBXContainerItemProxy;\n\t\t\tcontainerPortal = {oid('project')};\n\t\t\tproxyType = 1;\n\t\t\tremoteGlobalIDString = {oid('t', 'core')};\n\t\t\tremoteInfo = ShareCore;\n\t\t}};",
           f"\t\t{oid('tdep')} = {{\n\t\t\tisa = PBXTargetDependency;\n\t\t\ttarget = {oid('t', 'core')};\n\t\t\ttargetProxy = {oid('prox')};\n\t\t}};")
    src_core, src_lab = phase("PBXSourcesBuildPhase", "src-core", bf["core"]), phase("PBXSourcesBuildPhase", "src-lab", bf["lab"])
    fw_lab, res_lab = phase("PBXFrameworksBuildPhase", "fw-lab", [link]), phase("PBXResourcesBuildPhase", "res-lab", bf["res"])
    fw_core = phase("PBXFrameworksBuildPhase", "fw-core", [])
    sec = lambda n, body: f"/* Begin {n} section */\n" + "\n".join(body) + f"\n/* End {n} section */\n\n"
    text = ("// !$*UTF8*$!\n{\n\tarchiveVersion = 1;\n\tclasses = {\n\t};\n\tobjectVersion = 56;\n\tobjects = {\n\n" + sec("PBXBuildFile", pbf) + sec("PBXContainerItemProxy", [dep[0]]) + sec("PBXFileReference", fr)
        + sec("PBXFrameworksBuildPhase", [fw_core, fw_lab])
        + sec("PBXGroup", [f"\t\t{oid('main')} = {{\n\t\t\tisa = PBXGroup;\n\t\t\tchildren = (\n{lst(grp + [lib, app])}\t\t\t);\n\t\t\tsourceTree = \"<group>\";\n\t\t}};"])
        + sec("PBXNativeTarget", [tgt("ShareCore", "core", lib, "com.apple.product-type.framework.static", [oid("src-core"), oid("fw-core")], []),
                                  tgt("IOSLab", "app", app, "com.apple.product-type.application", [oid("src-lab"), oid("fw-lab"), oid("res-lab")], [oid("tdep")])])
        + sec("PBXProject", [f"\t\t{oid('project')} = {{\n\t\t\tisa = PBXProject;\n\t\t\tbuildConfigurationList = {oid('cl', 'proj')};\n\t\t\tcompatibilityVersion = \"Xcode 14.0\";\n\t\t\tdevelopmentRegion = en;\n"
                             f"\t\t\thasScannedForEncodings = 0;\n\t\t\tknownRegions = (\n\t\t\t\ten,\n\t\t\t\tBase,\n\t\t\t);\n\t\t\tmainGroup = {oid('main')};\n\t\t\tprojectDirPath = \"\";\n\t\t\tprojectRoot = \"\";\n"
                             f"\t\t\ttargets = (\n\t\t\t\t{oid('t', 'core')},\n\t\t\t\t{oid('t', 'app')},\n\t\t\t);\n\t\t}};"])
        + sec("PBXResourcesBuildPhase", [res_lab]) + sec("PBXSourcesBuildPhase", [src_core, src_lab]) + sec("PBXTargetDependency", [dep[1]])
        + sec("XCBuildConfiguration", [cfg("proj", proj_s), cfg("core", core_s), cfg("app", app_s)])
        + sec("XCConfigurationList", [clist("proj", "proj"), clist("core", "core"), clist("app", "app")])
        + f"\t}};\n\trootObject = {oid('project')};\n}}\n")
    os.makedirs(f"{out}/Lab.xcodeproj"); open(f"{out}/Lab.xcodeproj/project.pbxproj", "w").write(text)
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True); ap.add_argument("--out", required=True); ap.add_argument("--deploy", default="27.0"); ap.add_argument("--family", default="1,2"); ap.add_argument("--no-metal", dest="metal", action="store_false")
    print(build(ap.parse_args()))
