#!/usr/bin/env python3 -I
"""Write a JSON-PIF workspace for examples/macos-lab and the build-parameters file for `swbuild build` (3.INIX-189).

  swbuild_pif.py --repo REPO --nib MainMenu.nib --sdk-manifest swift-sdk.json --out OUT --host-swift-bin DIR --macro-server BIN [--archs "arm64"] [--identity -]
  swbuild_pif.py --self-test

Targets: ShareCore (static library), MacLabGate (the lab plus the 028 canary objects, unsigned, for the gate), LabXPCService (.xpc), LabLoginItem (.app), lab-helper (tool), LabPlugIn (.bundle) and the MacLab app, which depends on
all of them and embeds the four products with copy-files phases (no code-sign-on-copy: each nested product keeps the signature of its own CodeSign task, with its
own entitlements). Swift Build orders the CodeSign tasks, nested code first, the app last. Writes OUT/pif.json and OUT/params.json (the SDK description is
app_pif.params, the 3.INIX-121 helper). Standard library only apart from app_pif.
"""
import argparse, json, os, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "swiftbuild", "standins"))
import app_pif

APP_ID = "uk.co.dynacom.inix.macoslab"
DEPLOY = os.environ.get("INIX_DEPLOYMENT_TARGET", "26.0")  # 11.INIX-602: default 26.0 (was 27.0) so the lab launches on the macOS 26.5 runners; the SDK stays 27.0
FRAMEWORKS = ["Foundation", "AppKit", "SwiftUI", "Security", "ServiceManagement", "DiskImageKit", "UniformTypeIdentifiers"]
# (target, product type, extension, bundle id, entitlements, framework list, destination below Contents of the app, Info.plist extra keys)
NESTED = (("LabXPCService", "com.apple.product-type.xpc-service", "xpc", ".xpc", "XPCService", ["Foundation"], "XPCServices", {"XPCService": {"ServiceType": "Application"}}),
          ("LabLoginItem", "com.apple.product-type.application", "app", ".loginitem", "LoginItem", ["Foundation", "AppKit"], "Library/LoginItems", {"LSUIElement": True}),
          ("LabPlugIn", "com.apple.product-type.bundle", "bundle", ".plugin", None, ["Foundation"], "PlugIns", {"NSPrincipalClass": "LabPlugIn"}),
          ("lab-helper", "com.apple.product-type.tool", None, "lab-helper", "Tool", ["Foundation"], "Helpers", None))
SOURCES = {"LabXPCService": ["Shared/HelperProtocol.swift", "Helpers/XPCService/main.swift"], "LabLoginItem": ["Helpers/LoginItem/main.swift"],
           "LabPlugIn": ["Helpers/PlugIn/Plugin.m"], "lab-helper": ["Helpers/Tool/main.swift"]}
CANARIES = ("canaries.swift", "canaries.m", "compiler_rt_shim.c")  # examples/api-canaries/src, linked into the gate executable (3.INIX-028)
FT = {".swift": "sourcecode.swift", ".metal": "sourcecode.metal", ".m": "sourcecode.c.objc", ".c": "sourcecode.c.c", ".nib": "file", ".xcprivacy": "file"}


def pif(repo, nib, work, archs, identity, macro_server, metal=True):
    ex, core = f"{repo}/examples/macos-lab", f"{repo}/examples/shared-core/Sources/ShareCore"
    refs, targets = [], []
    ref = lambda p: (refs.append({"guid": f"F{len(refs)}", "type": "file", "sourceTree": "<absolute>", "path": p, "fileType": FT.get(os.path.splitext(p)[1], "file")}), f"F{len(refs) - 1}")[1]
    # 10.INIX-259: INIX_DEPLOYMENT_TARGET=26.0 builds the 27.0 SDK for an older macOS
    common = {"SDKROOT": "macosx", "SUPPORTED_PLATFORMS": "macosx", "MACOSX_DEPLOYMENT_TARGET": DEPLOY, "ARCHS": archs, "ONLY_ACTIVE_ARCH": "NO", "SWIFT_VERSION": "6.0",
              "CODE_SIGN_IDENTITY": identity, "CODE_SIGNING_ALLOWED": "YES", "CODE_SIGNING_REQUIRED": "YES", "CODE_SIGN_STYLE": "Manual", "ENABLE_HARDENED_RUNTIME": "YES",
              "ENABLE_ON_DEMAND_RESOURCES": "NO", "OTHER_CODE_SIGN_FLAGS": "--timestamp=none", "CODE_SIGN_INJECT_BASE_ENTITLEMENTS": "NO", "COPY_PHASE_STRIP": "NO", "CURRENT_PROJECT_VERSION": "1", "MARKETING_VERSION": "1.0", "GENERATE_INFOPLIST_FILE": "YES"}
    macro = ["-load-plugin-executable", f"{macro_server}#SwiftUIMacros"]

    def target(guid, name, ptype, settings, srcs, deps=(), phases=(), link=()):
        bf = [{"guid": f"{guid}S{i}", "fileReference": ref(p)} for i, p in enumerate(srcs)]
        ph = [{"guid": f"{guid}P0", "type": "com.apple.buildphase.sources", "buildFiles": bf}]
        ph += [{"guid": f"{guid}P1", "type": "com.apple.buildphase.frameworks", "buildFiles": [{"guid": f"{guid}L{i}", "targetReference": t} for i, t in enumerate(link)]}]
        ph += list(phases)
        t = {"guid": guid, "name": name, "type": "standard", "buildRules": [], "dependencies": [{"guid": d} for d in deps], "buildPhases": ph,
             "buildConfigurations": [{"guid": guid + "C", "name": "Debug", "buildSettings": {**common, "PRODUCT_NAME": name, **settings}}], "productTypeIdentifier": ptype}
        if ptype != "com.apple.product-type.library.static":
            t["productReference"] = {"guid": guid + "R", "type": "product", "name": name + ("." + settings["WRAPPER_EXTENSION"] if settings.get("WRAPPER_EXTENSION") else "")}
        else:
            t["productReference"] = {"guid": guid + "R", "type": "product", "name": f"lib{name}.a"}
        targets.append(t)
        return guid

    ls = lambda d: sorted(f"{d}/{f}" for f in os.listdir(d) if f.endswith(".swift"))
    target("TC", "ShareCore", "com.apple.product-type.library.static", {"SKIP_INSTALL": "YES", "BUILD_LIBRARY_FOR_DISTRIBUTION": "NO", "DEFINES_MODULE": "YES", "CODE_SIGNING_ALLOWED": "NO", "GENERATE_INFOPLIST_FILE": "NO", "PRODUCT_BUNDLE_IDENTIFIER": APP_ID + ".sharecore"}, ls(core))
    tids, phases, ids = [], [], {}
    for i, (name, ptype, ext, suffix, ents, fw, dest, info) in enumerate(NESTED):
        s = {"SKIP_INSTALL": "YES", "PRODUCT_BUNDLE_IDENTIFIER": APP_ID + "." + suffix.lstrip(".") if suffix != "lab-helper" else suffix, "OTHER_LDFLAGS": " ".join(f"-framework {f}" for f in fw),
             "MODULE_NAME": name.replace("-", "_"), "PRODUCT_MODULE_NAME": name.replace("-", "_")}
        if ptype == "com.apple.product-type.tool":
            s.update({"GENERATE_INFOPLIST_FILE": "NO", "MACH_O_TYPE": "mh_execute"})
        else:
            s["WRAPPER_EXTENSION"] = ext
            plist = f"{work}/Info-{name}.plist"; json_plist(plist, info)
            s["INFOPLIST_FILE"] = plist
        if name == "LabPlugIn":
            s["MACH_O_TYPE"] = "mh_bundle"
        if ents:
            s["CODE_SIGN_ENTITLEMENTS"] = f"{ex}/Resources/{ents}.entitlements"
        tid = target(f"T{i}", name, ptype, s, [f"{repo}/examples/macos-lab/{p}" for p in SOURCES[name]])
        ids[name] = tid
        phases.append({"guid": f"A{i}", "type": "com.apple.buildphase.copy-files", "destinationSubfolder": "<builtProductsDir>", "destinationSubpath": f"$(CONTENTS_FOLDER_PATH)/{dest}",
                       "runOnlyForDeploymentPostprocessing": "false", "buildFiles": [{"guid": f"A{i}B", "targetReference": tid}]})
    res = [{"guid": "AR%d" % i, "fileReference": ref(p)} for i, p in enumerate([nib, f"{ex}/Resources/PrivacyInfo.xcprivacy"])]
    phases.append({"guid": "ARP", "type": "com.apple.buildphase.resources", "buildFiles": res})
    # 8.INIX-297: DiskImageKit is new in macOS 27 (MacOS27.swift is behind #available), so below 27.0 it is weak linked and the app launches on macOS 26
    weak = tuple(map(int, DEPLOY.split("."))) < (27, 0)
    labfw = " ".join(f"-{'weak_' if weak and f == 'DiskImageKit' else ''}framework {f}" for f in FRAMEWORKS)
    target("TA", "MacLab", "com.apple.product-type.application",
           {"PRODUCT_BUNDLE_IDENTIFIER": APP_ID, "WRAPPER_EXTENSION": "app", "INFOPLIST_FILE": f"{ex}/Resources/Info.plist", "CODE_SIGN_ENTITLEMENTS": f"{ex}/Resources/App.entitlements",
            "OTHER_LDFLAGS": labfw, "OTHER_SWIFT_FLAGS": " ".join(macro), "SWIFT_STRICT_CONCURRENCY": "minimal", "SKIP_INSTALL": "NO", "INFOPLIST_KEY_CFBundleDisplayName": "macOS Lab"},
           ls(f"{ex}/Sources/MacLab") + [f"{ex}/Shared/HelperProtocol.swift"] + ([f"{ex}/Resources/Lab.metal"] if metal else []), deps=["TC", *ids.values()], phases=phases, link=["TC"])
    # The 028 canary gate takes a thin Mach-O of the lab with the canary objects (3.INIX-224): an unsigned application target, built apart from the app.
    target("TG", "MacLabGate", "com.apple.product-type.application",
           {"PRODUCT_BUNDLE_IDENTIFIER": APP_ID + ".gate", "WRAPPER_EXTENSION": "app", "INFOPLIST_FILE": f"{ex}/Resources/Info.plist", "CODE_SIGNING_ALLOWED": "NO", "CODE_SIGNING_REQUIRED": "NO",
            "OTHER_LDFLAGS": labfw, "OTHER_SWIFT_FLAGS": " ".join(macro), "SWIFT_STRICT_CONCURRENCY": "minimal", "SKIP_INSTALL": "YES", "OTHER_CFLAGS": "-Dmain=inix_canary_main", "CLANG_ENABLE_OBJC_ARC": "YES", "GCC_SYMBOLS_PRIVATE_EXTERN": "NO"},
           ls(f"{ex}/Sources/MacLab") + [f"{ex}/Shared/HelperProtocol.swift"] + [f"{repo}/examples/api-canaries/src/{c}" for c in CANARIES], deps=["TC"], link=["TC"])
    root = repo
    project = {"guid": "P1", "path": f"{root}/MacLab.xcodeproj", "targets": [t["guid"] for t in targets], "defaultConfigurationName": "Debug",
               "groupTree": {"guid": "G1", "type": "group", "name": "Files", "sourceTree": "<absolute>", "path": root, "children": refs},
               "buildConfigurations": [{"guid": "PC1", "name": "Debug", "buildSettings": {}}], "developmentRegion": "en"}
    workspace = {"guid": "W1", "name": "MacLab", "path": f"{root}/MacLab.xcworkspace/contents.xcworkspacedata", "projects": ["P1"]}
    return [{"type": "workspace", "signature": "W1", "contents": workspace}, {"type": "project", "signature": "P1", "contents": project},
            *({"type": "target", "signature": t["guid"], "contents": t} for t in targets)]


def json_plist(path, extra):
    import plistlib
    plistlib.dump(extra or {}, open(path, "wb"))


def write(out, repo, nib, manifest, host_swift_bin, macro_server, archs="arm64", identity="-", metal=True):
    if "x86_64" in archs.split(): raise SystemExit("macos-lab: x86_64 macOS is not supported: iNIX makes arm64 macOS apps only (10.INIX-939, use archs arm64)")
    os.makedirs(out, exist_ok=True)
    triple = "arm64-apple-macosx"
    json.dump(pif(os.path.abspath(repo), os.path.abspath(nib), os.path.abspath(out), archs, identity, macro_server, metal), open(f"{out}/pif.json", "w"), indent=1)
    p = app_pif.params(manifest, triple, host_swift_bin)
    p["activeRunDestination"]["targetArchitecture"] = "arm64"
    json.dump(p, open(f"{out}/params.json", "w"), indent=1)


def self_test():
    with tempfile.TemporaryDirectory() as t:
        repo = f"{t}/repo"
        for d in ("examples/macos-lab/Sources/MacLab", "examples/macos-lab/Resources", "examples/macos-lab/Shared", "examples/macos-lab/Helpers/XPCService", "examples/macos-lab/Helpers/LoginItem",
                  "examples/macos-lab/Helpers/Tool", "examples/macos-lab/Helpers/PlugIn", "examples/shared-core/Sources/ShareCore"):
            os.makedirs(f"{repo}/{d}")
        for f in ("Sources/MacLab/App.swift", "Resources/Info.plist", "Resources/Lab.metal"):
            open(f"{repo}/examples/macos-lab/{f}", "w").write("")
        open(f"{repo}/examples/shared-core/Sources/ShareCore/A.swift", "w").write("")
        man = f"{t}/swift-sdk.json"
        json.dump({"targetTriples": {"arm64-apple-macosx": {"sdkRootPath": "S", "swiftResourcesPath": "R", "swiftStaticResourcesPath": "RS", "includeSearchPaths": ["I"], "librarySearchPaths": ["L"], "toolsetPaths": ["T.json"]}}}, open(man, "w"))
        write(f"{t}/o", repo, f"{t}/MainMenu.nib", man, "/h/bin", "/h/macro", archs="arm64")
        assert "LINKER_DRIVER" not in open(f"{t}/o/pif.json").read()  # 3.INIX-571: clang links, as in Xcode
        p = json.load(open(f"{t}/o/pif.json")); ts = {x["contents"]["name"]: x["contents"] for x in p[2:]}
        assert sorted(ts) == ["LabLoginItem", "LabPlugIn", "LabXPCService", "MacLab", "MacLabGate", "ShareCore", "lab-helper"], sorted(ts)
        app = ts["MacLab"]; s = app["buildConfigurations"][0]["buildSettings"]
        assert s["ARCHS"] == "arm64" and s["ENABLE_HARDENED_RUNTIME"] == "YES" and s["CODE_SIGN_ENTITLEMENTS"].endswith("App.entitlements")
        copies = [ph for ph in app["buildPhases"] if ph["type"].endswith("copy-files")]
        assert [c["destinationSubpath"] for c in copies] == [f"$(CONTENTS_FOLDER_PATH)/{d}" for d in ("XPCServices", "Library/LoginItems", "PlugIns", "Helpers")]
        assert all("codeSignOnCopy" not in b for c in copies for b in c["buildFiles"])
        assert [f["fileType"] for f in p[1]["contents"]["groupTree"]["children"]].count("sourcecode.metal") == 1  # Lab.metal: Swift Build compiles default.metallib
        assert {d["guid"] for d in app["dependencies"]} == {t["guid"] for t in ts.values()} - {"TA", "TG"}
        g = ts["MacLabGate"]["buildConfigurations"][0]["buildSettings"]
        assert g["CODE_SIGNING_ALLOWED"] == "NO" and len(ts["MacLabGate"]["buildPhases"][0]["buildFiles"]) == 5
        assert ts["LabXPCService"]["buildConfigurations"][0]["buildSettings"]["CODE_SIGN_ENTITLEMENTS"].endswith("XPCService.entitlements")
        assert "CODE_SIGN_ENTITLEMENTS" not in ts["LabPlugIn"]["buildConfigurations"][0]["buildSettings"]
        assert json.load(open(f"{t}/o/params.json"))["overrides"]["synthesized"]["table"]["SWIFT_EXEC"] == "/h/bin/swiftc"
    with tempfile.TemporaryDirectory() as t:  # 10.INIX-939: an x86_64 macOS arch is refused with a message that names arm64
        try: write(f"{t}/o", t, f"{t}/MainMenu.nib", f"{t}/m.json", "/h/bin", "/h/macro", archs="arm64 x86_64")
        except SystemExit as e: assert "arm64 macOS apps only" in str(e), e
        else: raise AssertionError("x86_64 archs must be refused")
    print("self-test ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--self-test", action="store_true")
    for n in ("repo", "nib", "sdk-manifest", "out", "host-swift-bin", "macro-server"): ap.add_argument("--" + n)
    ap.add_argument("--archs", default="arm64"); ap.add_argument("--identity", default="-"); a = ap.parse_args()
    if a.self_test: self_test()
    else: write(a.out, a.repo, a.nib, a.sdk_manifest, a.host_swift_bin, a.macro_server, a.archs, a.identity)
