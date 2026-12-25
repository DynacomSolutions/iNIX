#!/usr/bin/env python3 -I
"""Write a JSON-PIF workspace for one iOS app target plus the matching build-parameters file, for `swbuild build` (3.INIX-121).

  app_pif.py --main main.swift --resources DIR --sdk-manifest swift-sdk.json --triple arm64-apple-ios[-simulator] --out OUT [--identity -] [--setting KEY=VALUE ...]
  app_pif.py --self-test

SwiftPM sets CODE_SIGN_IDENTITY="" on every package target and only ad hoc signs macOS debug executables, so a package never gets a CodeSign
task for an iOS `.app`. Swift Build's own console (`swbuild build FILE.json`) builds a PIF directly, which is how the task is exercised here.
Writes OUT/pif.json and OUT/params.json. The SDK description is the in-memory Swift SDK SwiftPM would pass (paths resolved against the manifest).
"""
import argparse, json, os, sys, tempfile

FILETYPES = {".swift": "sourcecode.swift", ".xcassets": "folder.assetcatalog", ".xcstrings": "text.json.xcstrings", ".xib": "file.xib"}


def pif(main, resources, identity, sim, name="ResApp", extra=(), embed=(), sources=()):
    # 3.INIX-219: `sources` (more Swift files, after `main`) and a `resources` list of paths come from package_pif.py
    res = sorted(os.path.join(resources, r) for r in os.listdir(resources)) if isinstance(resources, str) else list(resources)
    files = [main, *sources, *res]
    refs, bfiles = [], []
    for i, p in enumerate(files):
        ext = os.path.splitext(p)[1]
        if ext not in FILETYPES: raise SystemExit(f"app_pif: no file type known for {p}")
        refs.append({"guid": f"F{i}", "type": "file", "sourceTree": "<absolute>", "path": os.path.abspath(p), "fileType": FILETYPES[ext]})
        bfiles.append({"guid": f"B{i}", "fileReference": f"F{i}"})
    # embed (3.INIX-229): prebuilt Mach-O files copied, signed on copy, into the app's Frameworks folder
    for i, p in enumerate(embed):
        refs.append({"guid": f"E{i}", "type": "file", "sourceTree": "<absolute>", "path": os.path.abspath(p), "fileType": "compiled.mach-o.dylib"})
    sdk = "iphonesimulator" if sim else "iphoneos"
    settings = {"PRODUCT_NAME": name, "PRODUCT_BUNDLE_IDENTIFIER": "org.inix.resapp", "GENERATE_INFOPLIST_FILE": "YES", "SWIFT_VERSION": "5.0",
                "SDKROOT": sdk, "SUPPORTED_PLATFORMS": "iphoneos iphonesimulator", "IPHONEOS_DEPLOYMENT_TARGET": "17.0", "TARGETED_DEVICE_FAMILY": "1,2",
                "ARCHS": "arm64", "ONLY_ACTIVE_ARCH": "YES", "ASSETCATALOG_COMPILER_APPICON_NAME": "AppIcon", "LOCALIZATION_PREFERS_STRING_CATALOGS": "YES",
                "CODE_SIGN_IDENTITY": identity, "CODE_SIGNING_ALLOWED": "YES", "CODE_SIGNING_REQUIRED": "YES", "ENTITLEMENTS_REQUIRED": "NO",
                "CODE_SIGN_STYLE": "Manual", "ENABLE_ON_DEMAND_RESOURCES": "NO", "STRING_CATALOG_GENERATE_SYMBOLS": "YES", "EXECUTABLE_NAME": name, "INFOPLIST_KEY_UILaunchScreen_Generation": "YES"}
    settings.update(kv.split("=", 1) for kv in extra)
    target = {"guid": "T1", "name": name, "type": "standard", "buildRules": [], "dependencies": [],
              "buildConfigurations": [{"guid": "TC1", "name": "Debug", "buildSettings": settings}],
              "buildPhases": [{"guid": "PH1", "type": "com.apple.buildphase.sources", "buildFiles": bfiles[:1 + len(sources)]},
                              {"guid": "PH2", "type": "com.apple.buildphase.resources", "buildFiles": bfiles[1 + len(sources):]}]
              + ([{"guid": "PH3", "type": "com.apple.buildphase.copy-files", "destinationSubfolder": "$(FRAMEWORKS_FOLDER_PATH)", "destinationSubpath": "",
                   "buildFiles": [{"guid": f"BE{i}", "fileReference": f"E{i}", "codeSignOnCopy": "false"} for i in range(len(embed))]}] if embed else []),
              "productTypeIdentifier": "com.apple.product-type.application", "productReference": {"guid": "PR1", "type": "product", "name": name + ".app"}}
    root = os.path.dirname(os.path.abspath(main))
    project = {"guid": "P1", "path": os.path.join(root, name + ".xcodeproj"), "targets": ["T1"], "defaultConfigurationName": "Debug",
               "groupTree": {"guid": "G1", "type": "group", "name": "Files", "sourceTree": "<absolute>", "path": root, "children": refs},
               "buildConfigurations": [{"guid": "PC1", "name": "Debug", "buildSettings": {}}], "developmentRegion": "en"}
    workspace = {"guid": "W1", "name": name, "path": os.path.join(root, name + ".xcworkspace", "contents.xcworkspacedata"), "projects": ["P1"]}
    return [{"type": "workspace", "signature": "W1", "contents": workspace}, {"type": "project", "signature": "P1", "contents": project},
            {"type": "target", "signature": "T1", "contents": target}]


def run_destination(manifest, triple):
    """The in-memory Swift SDK SwiftBuildSystem.makeRunDestination builds: every path of swift-sdk.json resolved against the bundle."""
    base = os.path.dirname(os.path.abspath(manifest)); props = json.load(open(manifest))["targetTriples"][triple]
    ab = lambda p: os.path.join(base, p)
    tp = {"sdkRootPath": ab(props["sdkRootPath"]), "swiftResourcesPath": ab(props["swiftResourcesPath"]),
          "swiftStaticResourcesPath": ab(props["swiftStaticResourcesPath"]), "includeSearchPaths": [ab(p) for p in props["includeSearchPaths"]],
          "librarySearchPaths": [ab(p) for p in props["librarySearchPaths"]], "toolsetPaths": [ab(p) for p in props["toolsetPaths"]]}
    return {"buildTarget": {"_internalBuildTarget": {"buildTarget": "inMemorySwiftSDK", "triple": triple,
                                             "swiftSDK": {"manifestPath": os.path.abspath(manifest), "targetTriples": {triple: tp}}}},
            "targetArchitecture": "arm64", "supportedArchitectures": [], "disableOnlyActiveArch": False}


def params(manifest, triple, host_swift_bin):
    # CC and SWIFT_EXEC as SwiftBuildSystem.makeBuildParameters sets them when the toolchain is not registered with Swift Build,
    # and the SDK's toolsets (the Darwin linker, ld64.lld) as "customToolsetPaths"
    tools = run_destination(manifest, triple)["buildTarget"]["_internalBuildTarget"]["swiftSDK"]["targetTriples"][triple]["toolsetPaths"]
    syn = {"SWIFT_SDK_TOOLSETS[__destination_platform=YES]": " ".join(["$(inherited)"] + tools), "CC": os.path.join(host_swift_bin, "clang"), "SWIFT_EXEC": os.path.join(host_swift_bin, "swiftc"), "STRIP_INSTALLED_PRODUCT": "NO", "LM_SKIP_METADATA_EXTRACTION": "YES"}
    return {"action": "build", "configurationName": "Debug", "activeRunDestination": run_destination(manifest, triple),
            "overrides": {"synthesized": {"table": syn}}}


def write(out, main, resources, manifest, triple, identity, host_swift_bin, extra=(), embed=()):
    os.makedirs(out, exist_ok=True)
    json.dump(pif(main, resources, identity, triple.endswith("-simulator"), extra=extra, embed=embed), open(os.path.join(out, "pif.json"), "w"), indent=1)
    json.dump(params(manifest, triple, host_swift_bin), open(os.path.join(out, "params.json"), "w"), indent=1)


def self_test():
    with tempfile.TemporaryDirectory() as t:
        res = os.path.join(t, "Res"); os.makedirs(os.path.join(res, "Assets.xcassets"))
        open(os.path.join(res, "Localizable.xcstrings"), "w").write("{}"); open(os.path.join(t, "main.swift"), "w").write("")
        man = os.path.join(t, "swift-sdk.json")
        json.dump({"targetTriples": {"arm64-apple-ios-simulator": {"sdkRootPath": "S", "swiftResourcesPath": "R", "swiftStaticResourcesPath": "RS",
                   "includeSearchPaths": ["I"], "librarySearchPaths": ["L"], "toolsetPaths": ["T.json"]}}}, open(man, "w"))
        write(os.path.join(t, "o"), os.path.join(t, "main.swift"), res, man, "arm64-apple-ios-simulator", "-", "/h/bin")
        p = json.load(open(os.path.join(t, "o/pif.json"))); q = json.load(open(os.path.join(t, "o/params.json")))
        tg = p[2]["contents"]; s = tg["buildConfigurations"][0]["buildSettings"]
        assert "LINKER_DRIVER" not in json.dumps(p)  # 3.INIX-571: Swift Build's default driver (clang), as in Xcode
        assert tg["productTypeIdentifier"] == "com.apple.product-type.application" and s["CODE_SIGN_IDENTITY"] == "-" and s["SDKROOT"] == "iphonesimulator"
        assert [f["fileType"] for f in p[1]["contents"]["groupTree"]["children"]] == ["sourcecode.swift", "folder.assetcatalog", "text.json.xcstrings"]
        assert [len(ph["buildFiles"]) for ph in tg["buildPhases"]] == [1, 2]
        sdk = q["activeRunDestination"]["buildTarget"]["_internalBuildTarget"]["swiftSDK"]["targetTriples"]["arm64-apple-ios-simulator"]
        assert sdk["sdkRootPath"] == os.path.join(t, "S") and q["overrides"]["synthesized"]["table"]["SWIFT_EXEC"] == "/h/bin/swiftc"
        write(os.path.join(t, "e"), os.path.join(t, "main.swift"), res, man, "arm64-apple-ios-simulator", "-", "/h/bin", embed=["/x/a.dylib", "/x/b.dylib"])
        e = json.load(open(os.path.join(t, "e/pif.json")))[2]["contents"]["buildPhases"][2]
        assert e["destinationSubfolder"] == "$(FRAMEWORKS_FOLDER_PATH)" and [b["fileReference"] for b in e["buildFiles"]] == ["E0", "E1"]
        assert len(json.load(open(os.path.join(t, "o/pif.json")))[2]["contents"]["buildPhases"]) == 2
        open(os.path.join(res, "x.png"), "w").close()
        try: pif(os.path.join(t, "main.swift"), res, "-", False); raise AssertionError("expected refusal")
        except SystemExit: pass
    print("self-test ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--self-test", action="store_true")
    for n in ("main", "resources", "sdk-manifest", "triple", "out", "host-swift-bin"): ap.add_argument("--" + n)
    ap.add_argument("--identity", default="-"); ap.add_argument("--setting", action="append", default=[], help="extra target build setting KEY=VALUE")
    ap.add_argument("--embed", action="append", default=[], help="prebuilt dylib copied into Frameworks (3.INIX-229)"); a = ap.parse_args()
    if a.self_test: self_test()
    else: write(a.out, a.main, a.resources, a.sdk_manifest, a.triple, a.identity, a.host_swift_bin, a.setting, a.embed)
