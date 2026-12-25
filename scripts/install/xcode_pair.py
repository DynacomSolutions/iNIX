#!/usr/bin/env python3
"""Build the examples/watch-companion pair with Xcode, as a control for the Linux-built pair (7.INIX-178). Run only on a macOS host (workflow codesign-verify-inix-178.yml).
Standard library, Python 3.9 compatible.

  xcode_pair.py OUT_IPA [--work DIR]
  xcode_pair.py --self-test

The same sources as the Linux build (ShareCore, CompanionLink, the phone app and the watch app) go into one generated project of two targets: an iOS app that embeds the watch app
under Watch/ ("Embed Watch Content"), and a watchOS app that names the iPhone app as its companion. The project is generated here (no .xcodeproj in the repository) and built with
`xcodebuild` for the iOS Simulator, ad hoc signed as Xcode signs any simulator build. The result is an IPA that scripts/install/sim_pair.py takes like any other.
Each target is one Swift module, so `import ShareCore` and `import CompanionLink` lines are removed from the staged copies.
"""
import argparse, glob, os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
PHONE, WATCH, BID = "CompanionPhone", "CompanionWatch", "dev.inix.throwaway"
IMPORT = re.compile(r"^import (ShareCore|CompanionLink)\s*$\n?", re.M)


def stage(work, repo=REPO):
    """Copy the sources into work/{Shared,Phone,Watch}; return {dir: [file names]}."""
    out = {"Shared": [], "Phone": [], "Watch": []}
    for d, srcs in (("Shared", glob.glob(f"{repo}/examples/shared-core/Sources/ShareCore/*.swift") + [f"{repo}/examples/watch-companion/Sources/CompanionLink/SessionLink.swift"]),
                    ("Phone", [f"{repo}/examples/watch-companion/Sources/CompanionPhone/PhoneApp.swift"]), ("Watch", [f"{repo}/examples/watch-companion/Sources/CompanionWatch/WatchApp.swift"])):
        os.makedirs(f"{work}/{d}", exist_ok=True)
        for s in srcs:
            open(f"{work}/{d}/{os.path.basename(s)}", "w").write(IMPORT.sub("", open(s).read())); out[d].append(os.path.basename(s))
    return out


def pbxproj(files):
    """The project file text. Object IDs are 24-digit counters; every object a target needs is listed once."""
    n = [0]
    def new(): n[0] += 1; return "%024X" % n[0]
    q = lambda s: '"%s"' % s
    objs = []   # (id, text)
    def add(i, body): objs.append((i, body))
    ref, bf = {}, {}
    for d in ("Shared", "Phone", "Watch"):
        for f in files[d]:
            ref[d, f] = new(); bf[d, f] = new()
            add(ref[d, f], f"isa = PBXFileReference; lastKnownFileType = sourcecode.swift; path = {q(d + '/' + f)}; sourceTree = SOURCE_ROOT;")
            add(bf[d, f], f"isa = PBXBuildFile; fileRef = {ref[d, f]};")
    prod = {PHONE: new(), WATCH: new()}
    for t, p in prod.items(): add(p, f"isa = PBXFileReference; explicitFileType = wrapper.application; includeInIndex = 0; path = {t}.app; sourceTree = BUILT_PRODUCTS_DIR;")
    embed_bf = new(); add(embed_bf, f"isa = PBXBuildFile; fileRef = {prod[WATCH]}; settings = {{ATTRIBUTES = (RemoveHeadersOnCopy, ); }};")
    tg, cfgs = {}, {}
    common = {"SWIFT_VERSION": "5.0", "GENERATE_INFOPLIST_FILE": "YES", "CODE_SIGN_STYLE": "Manual", "CODE_SIGN_IDENTITY": q("-"), "DEVELOPMENT_TEAM": q(""),
              "MARKETING_VERSION": "1.0", "CURRENT_PROJECT_VERSION": "1", "ENABLE_DEBUG_DYLIB": "NO", "ENABLE_PREVIEWS": "NO", "ONLY_ACTIVE_ARCH": "YES"}
    settings = {
        PHONE: dict(common, SDKROOT="iphoneos", SUPPORTED_PLATFORMS=q("iphoneos iphonesimulator"), IPHONEOS_DEPLOYMENT_TARGET="17.0", TARGETED_DEVICE_FAMILY=q("1"),
                    PRODUCT_BUNDLE_IDENTIFIER=BID, PRODUCT_NAME=PHONE, INFOPLIST_KEY_UILaunchScreen_Generation="YES", INFOPLIST_KEY_UIApplicationSceneManifest_Generation="YES",
                    INFOPLIST_KEY_CFBundleDisplayName=PHONE),
        WATCH: dict(common, SDKROOT="watchos", SUPPORTED_PLATFORMS=q("watchos watchsimulator"), WATCHOS_DEPLOYMENT_TARGET="10.0", TARGETED_DEVICE_FAMILY=q("4"),
                    PRODUCT_BUNDLE_IDENTIFIER=BID + ".watchkitapp", PRODUCT_NAME=WATCH, INFOPLIST_KEY_WKApplication="YES", INFOPLIST_KEY_WKCompanionAppBundleIdentifier=BID,
                    INFOPLIST_KEY_CFBundleDisplayName=WATCH),
    }
    for t in (PHONE, WATCH):
        cfgs[t] = (new(), new(), new())   # debug, release, list
        for c, name in zip(cfgs[t][:2], ("Debug", "Release")):
            add(c, "isa = XCBuildConfiguration; buildSettings = {" + " ".join(f"{k} = {v};" for k, v in sorted(settings[t].items())) + f" }}; name = {name};")
        add(cfgs[t][2], f"isa = XCConfigurationList; buildConfigurations = ({cfgs[t][0]}, {cfgs[t][1]}, ); defaultConfigurationIsVisible = 0; defaultConfigurationName = Release;")
    pcfg = (new(), new(), new())
    for c, name in zip(pcfg[:2], ("Debug", "Release")): add(c, f"isa = XCBuildConfiguration; buildSettings = {{ }}; name = {name};")
    add(pcfg[2], f"isa = XCConfigurationList; buildConfigurations = ({pcfg[0]}, {pcfg[1]}, ); defaultConfigurationIsVisible = 0; defaultConfigurationName = Release;")
    src_ids = {PHONE: [bf["Shared", f] for f in files["Shared"]] + [bf["Phone", f] for f in files["Phone"]], WATCH: [bf["Shared", f] for f in files["Shared"]] + [bf["Watch", f] for f in files["Watch"]]}
    phases = {}
    for t in (PHONE, WATCH):
        s, fw, res = new(), new(), new()
        add(s, "isa = PBXSourcesBuildPhase; buildActionMask = 2147483647; files = (" + ", ".join(src_ids[t]) + ", ); runOnlyForDeploymentPostprocessing = 0;")
        add(fw, "isa = PBXFrameworksBuildPhase; buildActionMask = 2147483647; files = ( ); runOnlyForDeploymentPostprocessing = 0;")
        add(res, "isa = PBXResourcesBuildPhase; buildActionMask = 2147483647; files = ( ); runOnlyForDeploymentPostprocessing = 0;")
        phases[t] = [s, fw, res]
    emb = new(); add(emb, f"isa = PBXCopyFilesBuildPhase; buildActionMask = 2147483647; dstPath = {q('$(CONTENTS_FOLDER_PATH)/Watch')}; dstSubfolderSpec = 16; files = ({embed_bf}, ); name = {q('Embed Watch Content')}; runOnlyForDeploymentPostprocessing = 0;")
    phases[PHONE].append(emb)
    for t in (PHONE, WATCH): tg[t] = new()
    proj = new(); proxy = new(); dep = new(); grp = new(); pgrp = new()
    add(proxy, f"isa = PBXContainerItemProxy; containerPortal = {proj}; proxyType = 1; remoteGlobalIDString = {tg[WATCH]}; remoteInfo = {WATCH};")
    add(dep, f"isa = PBXTargetDependency; target = {tg[WATCH]}; targetProxy = {proxy};")
    for t in (PHONE, WATCH):
        add(tg[t], f"isa = PBXNativeTarget; buildConfigurationList = {cfgs[t][2]}; buildPhases = ({', '.join(phases[t])}, ); buildRules = ( ); dependencies = ({dep + ', ' if t == PHONE else ' '}); "
                   f"name = {t}; productName = {t}; productReference = {prod[t]}; productType = {q('com.apple.product-type.application')};")
    add(pgrp, f"isa = PBXGroup; children = ({prod[PHONE]}, {prod[WATCH]}, ); name = Products; sourceTree = {q('<group>')};")
    add(grp, "isa = PBXGroup; children = (" + ", ".join(ref[k] for k in sorted(ref)) + f", {pgrp}, ); sourceTree = {q('<group>')};")
    add(proj, f"isa = PBXProject; attributes = {{BuildIndependentTargetsInParallel = 1; }}; buildConfigurationList = {pcfg[2]}; compatibilityVersion = {q('Xcode 14.0')}; developmentRegion = en; "
              f"hasScannedForEncodings = 0; knownRegions = (en, Base, ); mainGroup = {grp}; productRefGroup = {pgrp}; projectDirPath = {q('')}; projectRoot = {q('')}; targets = ({tg[PHONE]}, {tg[WATCH]}, );")
    body = "".join(f"\t\t{i} = {{{t}}};\n" for i, t in objs)
    return f"// !$*UTF8*$!\n{{\n\tarchiveVersion = 1;\n\tclasses = {{\n\t}};\n\tobjectVersion = 56;\n\tobjects = {{\n{body}\t}};\n\trootObject = {proj};\n}}\n"


def sh(*a, **k):
    print("+", " ".join(a[:8]), flush=True); p = subprocess.run(a, capture_output=True, text=True, **k)
    print("  rc", p.returncode, (p.stderr or p.stdout).strip()[-300:].replace("\n", " "), flush=True); return p


def build(out_ipa, work):
    files = stage(work); os.makedirs(f"{work}/Pair.xcodeproj", exist_ok=True); open(f"{work}/Pair.xcodeproj/project.pbxproj", "w").write(pbxproj(files))
    dd = f"{work}/dd"
    p = sh("xcodebuild", "-project", f"{work}/Pair.xcodeproj", "-scheme", PHONE, "-sdk", "iphonesimulator", "-configuration", "Release", "-derivedDataPath", dd, "CODE_SIGN_IDENTITY=-", "build")
    print(p.stdout[-3000:]); print(p.stderr[-3000:])
    if p.returncode: return p.returncode
    app = f"{dd}/Build/Products/Release-iphonesimulator/{PHONE}.app"
    if not os.path.isdir(f"{app}/Watch/{WATCH}.app"): print("no Watch/%s.app in the built app" % WATCH); return 1
    pl = f"{work}/ipa/Payload"; shutil.rmtree(f"{work}/ipa", ignore_errors=True); os.makedirs(pl)
    sh("ditto", app, f"{pl}/{PHONE}.app"); sh("ditto", "-c", "-k", "--keepParent", f"{work}/ipa/Payload", os.path.abspath(out_ipa))
    return 0


def self_test():
    d = tempfile.mkdtemp(prefix="xcpair-")
    try:
        files = stage(d); assert "SessionLink.swift" in files["Shared"] and "CompanionMessage.swift" in files["Shared"] and files["Phone"] == ["PhoneApp.swift"]
        assert not any(IMPORT.search(open(f"{d}/{k}/{f}").read()) for k, v in files.items() for f in v), "an import of a sibling module is left"
        t = pbxproj(files)
        assert t.count("PBXNativeTarget") == 2 and "dstSubfolderSpec = 16" in t and f"WKCompanionAppBundleIdentifier = {BID};" in t and t.count("{") == t.count("}") and t.count("(") == t.count(")")
        ids = re.findall(r"^\t\t([0-9A-F]{24}) = ", t, re.M); assert len(ids) == len(set(ids)), "duplicate object id"
        assert all(x in ids for x in re.findall(r"(?:fileRef|target|targetProxy|productReference|mainGroup) = ([0-9A-F]{24})", t)), "reference to a missing object"
        assert IMPORT.sub("", "import SwiftUI\nimport ShareCore\nimport CompanionLink\nx") == "import SwiftUI\nx"
    finally: shutil.rmtree(d, ignore_errors=True)
    print("self-test xcode_pair: staging strips sibling imports, the project has two targets, the embed phase, the companion key, unique and resolvable object ids")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test(); sys.exit(0)
    ap = argparse.ArgumentParser(); ap.add_argument("out_ipa"); ap.add_argument("--work", default=None); a = ap.parse_args()
    w = a.work or tempfile.mkdtemp(prefix="xcpair-"); os.makedirs(w, exist_ok=True); sys.exit(build(a.out_ipa, w))
