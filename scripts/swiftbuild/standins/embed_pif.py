#!/usr/bin/env python3 -I
"""Write a JSON-PIF workspace for an iOS app that embeds a Swift framework and an app extension, plus the build-parameters file, for `swbuild build` (3.INIX-190).

  embed_pif.py --src DIR --sdk-manifest swift-sdk.json --triple arm64-apple-ios[-simulator] --out OUT --host-swift-bin DIR [--async app,fw,ext] [--setting KEY=VALUE ...]
  embed_pif.py --self-test

DIR holds main.swift (app), Fw.swift (framework `Fw`), Ext.swift and Ext-Info.plist (app extension `Ext`), see examples/swiftbuild-embed. The app depends on both,
links Fw and copies Fw.framework into Frameworks and Ext.appex into PlugIns with codeSignOnCopy. --async lists the targets built with -DASYNC (they use Swift concurrency, so link libswift_Concurrency.dylib); --setting applies to the app target only.
Writes OUT/pif.json and OUT/params.json (the parameters file is the one of app_pif.py).
"""
import argparse, json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import app_pif

APP, FW, EXT = "EmbedApp", "Fw", "Ext"


def settings(name, bundle_id, sim, identity):
    return {"PRODUCT_NAME": name, "PRODUCT_BUNDLE_IDENTIFIER": bundle_id, "GENERATE_INFOPLIST_FILE": "YES", "SWIFT_VERSION": "5.0",
            "SDKROOT": "iphonesimulator" if sim else "iphoneos", "SUPPORTED_PLATFORMS": "iphoneos iphonesimulator", "IPHONEOS_DEPLOYMENT_TARGET": "17.0",
            "TARGETED_DEVICE_FAMILY": "1,2", "ARCHS": "arm64", "ONLY_ACTIVE_ARCH": "YES", "CODE_SIGN_IDENTITY": identity, "CODE_SIGNING_ALLOWED": "YES",
            "CODE_SIGNING_REQUIRED": "YES", "ENTITLEMENTS_REQUIRED": "NO", "CODE_SIGN_STYLE": "Manual", "ENABLE_ON_DEMAND_RESOURCES": "NO",
            "EXECUTABLE_NAME": name, "SKIP_INSTALL": "YES", "CURRENT_PROJECT_VERSION": "1", "MARKETING_VERSION": "1.0"}


def pif(src, identity, sim, extra=(), uses_async=()):
    refs = {f: {"guid": f"F-{f}", "type": "file", "sourceTree": "<absolute>", "path": os.path.abspath(os.path.join(src, f)),
                "fileType": "sourcecode.swift" if f.endswith(".swift") else "text.plist.xml"} for f in ("main.swift", "Fw.swift", "Ext.swift", "Ext-Info.plist")}
    sources = lambda guid, f: {"guid": f"PH-{guid}-src", "type": "com.apple.buildphase.sources", "buildFiles": [{"guid": f"B-{guid}-{f}", "fileReference": refs[f]["guid"]}]}
    link = lambda guid, files=(): {"guid": f"PH-{guid}-link", "type": "com.apple.buildphase.frameworks", "buildFiles": list(files)}
    prod = lambda guid, n: {"guid": f"PR-{guid}", "type": "product", "name": n}
    fw = settings(FW, "org.inix.embed.fw", sim, identity)
    # the simulator platform makes the framework build an intermediate interface stub (GenerateTAPI), which runs Apple's `tapi`; the Linux DEVELOPER_DIR does not have it
    if sim: fw["GENERATE_INTERMEDIATE_TEXT_BASED_STUBS"] = "NO"
    fw.update({"MACH_O_TYPE": "mh_dylib", "DEFINES_MODULE": "YES", "LD_DYLIB_INSTALL_NAME": "@rpath/Fw.framework/Fw", "DYLIB_INSTALL_NAME_BASE": "@rpath"})
    ext = settings(EXT, "org.inix.embed.app.ext", sim, identity)
    ext.update({"INFOPLIST_FILE": os.path.abspath(os.path.join(src, "Ext-Info.plist")),
                # clang links it with -fapplication-extension, as in Xcode (3.INIX-571)
                "APPLICATION_EXTENSION_API_ONLY": "YES",
                "LD_RUNPATH_SEARCH_PATHS": "@executable_path/Frameworks @executable_path/../../Frameworks"})
    app = settings(APP, "org.inix.embed.app", sim, identity)
    app.update({"LD_RUNPATH_SEARCH_PATHS": "@executable_path/Frameworks", "COPY_PHASE_STRIP": "NO",
                # patch 0010: the copy phase finds bitcode_strip on the executable search path
                "INFOPLIST_KEY_UILaunchScreen_Generation": "YES"})
    app.update(kv.split("=", 1) for kv in extra)
    for tgt, st in (("app", app), ("fw", fw), ("ext", ext)):
        if tgt in uses_async: st["OTHER_SWIFT_FLAGS"] = (st.get("OTHER_SWIFT_FLAGS", "") + " -DASYNC").strip()
    copy = lambda guid, sub, tguid: {"guid": f"PH-{guid}-copy", "type": "com.apple.buildphase.copy-files", "destinationSubfolder": sub, "destinationSubpath": "",
                                     "buildFiles": [{"guid": f"B-copy-{tguid}", "targetReference": tguid, "codeSignOnCopy": "true", "removeHeadersOnCopy": "true"}]}
    cfg = lambda guid, s: [{"guid": f"TC-{guid}", "name": "Debug", "buildSettings": s}]
    targets = [
        {"guid": "T-FW", "name": FW, "type": "standard", "buildRules": [], "dependencies": [], "buildConfigurations": cfg("FW", fw),
         "buildPhases": [sources("FW", "Fw.swift"), link("FW")], "productTypeIdentifier": "com.apple.product-type.framework", "productReference": prod("FW", "Fw.framework")},
        {"guid": "T-EXT", "name": EXT, "type": "standard", "buildRules": [], "dependencies": [], "buildConfigurations": cfg("EXT", ext),
         "buildPhases": [sources("EXT", "Ext.swift"), link("EXT")], "productTypeIdentifier": "com.apple.product-type.app-extension", "productReference": prod("EXT", "Ext.appex")},
        {"guid": "T-APP", "name": APP, "type": "standard", "buildRules": [], "dependencies": [{"guid": "T-FW"}, {"guid": "T-EXT"}], "buildConfigurations": cfg("APP", app),
         "buildPhases": [sources("APP", "main.swift"), link("APP", [{"guid": "B-link-FW", "targetReference": "T-FW"}]),
                         copy("APP-fw", "$(FRAMEWORKS_FOLDER_PATH)", "T-FW"), copy("APP-ext", "$(PLUGINS_FOLDER_PATH)", "T-EXT")],
         "productTypeIdentifier": "com.apple.product-type.application", "productReference": prod("APP", APP + ".app")}]
    root = os.path.abspath(src)
    project = {"guid": "P1", "path": os.path.join(root, APP + ".xcodeproj"), "targets": [t["guid"] for t in targets], "defaultConfigurationName": "Debug",
               "groupTree": {"guid": "G1", "type": "group", "name": "Files", "sourceTree": "<absolute>", "path": root, "children": list(refs.values())},
               "buildConfigurations": [{"guid": "PC1", "name": "Debug", "buildSettings": {}}], "developmentRegion": "en"}
    workspace = {"guid": "W1", "name": APP, "path": os.path.join(root, APP + ".xcworkspace", "contents.xcworkspacedata"), "projects": ["P1"]}
    return [{"type": "workspace", "signature": "W1", "contents": workspace}, {"type": "project", "signature": "P1", "contents": project}] + \
           [{"type": "target", "signature": t["guid"], "contents": t} for t in targets]


def write(out, src, manifest, triple, identity, host_swift_bin, extra=(), uses_async=()):
    os.makedirs(out, exist_ok=True)
    json.dump(pif(src, identity, triple.endswith("-simulator"), extra, uses_async), open(os.path.join(out, "pif.json"), "w"), indent=1)
    json.dump(app_pif.params(manifest, triple, host_swift_bin), open(os.path.join(out, "params.json"), "w"), indent=1)


def self_test():
    with tempfile.TemporaryDirectory() as t:
        p = pif(t, "-", True, ["FOO=bar"], ["fw"]); tg = {x["contents"]["name"]: x["contents"] for x in p[2:]}
        assert "LINKER_DRIVER" not in json.dumps(p)  # 3.INIX-571: clang links, as in Xcode
        assert [("-DASYNC" in x["contents"]["buildConfigurations"][0]["buildSettings"].get("OTHER_SWIFT_FLAGS", "")) for x in p[2:]] == [True, False, False]
        assert set(tg) == {APP, FW, EXT} and p[1]["contents"]["targets"] == ["T-FW", "T-EXT", "T-APP"]
        app = tg[APP]; s = app["buildConfigurations"][0]["buildSettings"]
        assert s["FOO"] == "bar" and s["SDKROOT"] == "iphonesimulator" and "FOO" not in tg[FW]["buildConfigurations"][0]["buildSettings"]
        assert [d["guid"] for d in app["dependencies"]] == ["T-FW", "T-EXT"]
        cp = {ph["destinationSubfolder"]: ph["buildFiles"][0] for ph in app["buildPhases"] if ph["type"].endswith("copy-files")}
        assert cp == {"$(FRAMEWORKS_FOLDER_PATH)": {"guid": "B-copy-T-FW", "targetReference": "T-FW", "codeSignOnCopy": "true", "removeHeadersOnCopy": "true"},
                      "$(PLUGINS_FOLDER_PATH)": {"guid": "B-copy-T-EXT", "targetReference": "T-EXT", "codeSignOnCopy": "true", "removeHeadersOnCopy": "true"}}, cp
        for t in tg.values():  # patches 0009 and 0010 replaced these workarounds
            assert not {"SWIFT_ENABLE_APP_EXTENSION", "STRIP_BITCODE_FROM_COPIED_FILES"} & set(t["buildConfigurations"][0]["buildSettings"])
        assert "-application-extension" not in tg[EXT]["buildConfigurations"][0]["buildSettings"].get("OTHER_SWIFT_FLAGS", "")
        assert tg[EXT]["productTypeIdentifier"].endswith("app-extension") and tg[FW]["buildConfigurations"][0]["buildSettings"]["MACH_O_TYPE"] == "mh_dylib"
        guids = [g for x in p for g in [x["signature"]]]; assert len(set(guids)) == len(guids)
    print("self-test ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--self-test", action="store_true")
    for n in ("src", "sdk-manifest", "triple", "out", "host-swift-bin"): ap.add_argument("--" + n)
    ap.add_argument("--identity", default="-"); ap.add_argument("--setting", action="append", default=[]); ap.add_argument("--async", dest="uses_async", default="", help="comma list of app,fw,ext built with -DASYNC"); a = ap.parse_args()
    if a.self_test: self_test()
    else: write(a.out, a.src, a.sdk_manifest, a.triple, a.identity, a.host_swift_bin, a.setting, a.uses_async.split(","))
