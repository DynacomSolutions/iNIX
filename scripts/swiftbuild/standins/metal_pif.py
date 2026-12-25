#!/usr/bin/env python3 -I
"""Write a JSON-PIF app target with .metal sources plus the build-parameters file, for `swbuild build` (4.INIX-169).

  metal_pif.py --main main.swift --metal A.metal [--metal B.metal ...] --platform ios|iossimulator|macos|tvos|visionos --deployment 17.0
               --sdk-manifest swift-sdk.json --out OUT --host-swift-bin DIR [--setting K=V ...] [--texture A.png ...] [--texture-flags "--normal_map"]
  metal_pif.py --self-test

The Metal files sit in the Compile Sources phase like in an Xcode project: Swift Build's CompileMetalFile runs `metal -c` per file and MetalLink runs `metal`
on the .air files into default.metallib in the bundle's resources directory. Reuses app_pif.params (the in-memory Swift SDK and toolsets).

Textures (4.INIX-409): Swift Build has no texture task, so each `--texture` source goes through a "Run Script" build phase that calls `TextureConverter` from PATH (the DEVELOPER_DIR stand-in; Swift Build sets its own DEVELOPER_DIR build setting) and writes
NAME.ktx2 into the bundle's resources directory. The format comes from the build setting TEXTURE_FORMAT (default BC7) and extra options from TEXTURE_FLAGS, so an Xcode project can carry the
same phase (TEXTURE_PHASE_SCRIPT). Swift Build skips the phase when the inputs and the script are unchanged and runs it again when a source changes.
"""
import argparse, json, os, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import app_pif

PLAT = {"ios": ("iphoneos", "IPHONEOS_DEPLOYMENT_TARGET", "arm64-apple-ios", "iphoneos"), "iossimulator": ("iphonesimulator", "IPHONEOS_DEPLOYMENT_TARGET", "arm64-apple-ios-simulator", "iphoneos iphonesimulator"),
        "macos": ("macosx", "MACOSX_DEPLOYMENT_TARGET", "arm64-apple-macosx", "macosx"), "tvos": ("appletvos", "TVOS_DEPLOYMENT_TARGET", "arm64-apple-tvos", "appletvos"),
        "visionos": ("xros", "XROS_DEPLOYMENT_TARGET", "arm64-apple-xros", "xros")}  # tvos and visionos: 4.INIX-199


# Same text in an Xcode project's "Run Script" phase. SCRIPT_INPUT_FILE_n and SCRIPT_OUTPUT_FILE_n are the phase's input and output file lists (Xcode and Swift Build both set them).
TEXTURE_PHASE_SCRIPT = r"""set -e
i=0
while [ "$i" -lt "$SCRIPT_INPUT_FILE_COUNT" ]; do
  eval "in=\"\$SCRIPT_INPUT_FILE_$i\" out=\"\$SCRIPT_OUTPUT_FILE_$i\""
  mkdir -p "$(dirname "$out")"
  TextureConverter --compression_format="${TEXTURE_FORMAT:-BC7}" $TEXTURE_FLAGS --output="$out" "$in" || { rm -f "$out"; exit 1; }  # a crash can leave an empty file that would look built
  i=$((i + 1))
done
"""


def pif(main, metals, platform, deployment, extra=(), name="MetalApp", textures=()):
    sdk, dep_key, _, supported = PLAT[platform]
    files = [main, *metals]
    refs = [{"guid": f"F{i}", "type": "file", "sourceTree": "<absolute>", "path": os.path.abspath(p),
             "fileType": "sourcecode.swift" if p.endswith(".swift") else "sourcecode.metal" if p.endswith(".metal") else sys.exit(f"metal_pif: unknown file type {p}")} for i, p in enumerate(files)]
    settings = {"PRODUCT_NAME": name, "PRODUCT_BUNDLE_IDENTIFIER": "org.inix.metalapp", "GENERATE_INFOPLIST_FILE": "YES", "SWIFT_VERSION": "5.0", "SDKROOT": sdk,
                "SUPPORTED_PLATFORMS": supported, dep_key: deployment, "ARCHS": "arm64", "ONLY_ACTIVE_ARCH": "YES", "CODE_SIGNING_ALLOWED": "NO", "CODE_SIGNING_REQUIRED": "NO",
                "DONT_RUN_SWIFT_STDLIB_TOOL": "YES", "EXECUTABLE_NAME": name, "ENABLE_ON_DEMAND_RESOURCES": "NO"}
    settings.update(dict(kv.split("=", 1) for kv in extra))
    target = {"guid": "T1", "name": name, "type": "standard", "buildRules": [], "dependencies": [],
              "buildConfigurations": [{"guid": "TC1", "name": "Debug", "buildSettings": settings}],
              "buildPhases": [{"guid": "PH1", "type": "com.apple.buildphase.sources", "buildFiles": [{"guid": f"B{i}", "fileReference": f"F{i}"} for i in range(len(files))]}],
              "productTypeIdentifier": "com.apple.product-type.application", "productReference": {"guid": "PR1", "type": "product", "name": name + ".app"}}
    if textures:  # after the sources phase; the outputs sit in the bundle's resources directory, so nothing else needs to copy them
        target["buildPhases"].append({"guid": "PH2", "type": "com.apple.buildphase.shell-script", "name": "Convert textures", "shellPath": "/bin/sh", "scriptContents": TEXTURE_PHASE_SCRIPT,
                                      "originalObjectID": "PH2", "emitEnvironment": "true", "inputFilePaths": [os.path.abspath(t) for t in textures],
                                      "outputFilePaths": [f"$(TARGET_BUILD_DIR)/$(UNLOCALIZED_RESOURCES_FOLDER_PATH)/{os.path.splitext(os.path.basename(t))[0]}.ktx2" for t in textures]})
    root = os.path.dirname(os.path.abspath(main))
    project = {"guid": "P1", "path": os.path.join(root, name + ".xcodeproj"), "targets": ["T1"], "defaultConfigurationName": "Debug",
               "groupTree": {"guid": "G1", "type": "group", "name": "Files", "sourceTree": "<absolute>", "path": root, "children": refs},
               "buildConfigurations": [{"guid": "PC1", "name": "Debug", "buildSettings": {}}], "developmentRegion": "en"}
    workspace = {"guid": "W1", "name": name, "path": os.path.join(root, name + ".xcworkspace", "contents.xcworkspacedata"), "projects": ["P1"]}
    return [{"type": "workspace", "signature": "W1", "contents": workspace}, {"type": "project", "signature": "P1", "contents": project}, {"type": "target", "signature": "T1", "contents": target}]


def write(out, main, metals, platform, deployment, manifest, host_swift_bin, extra=(), textures=()):
    os.makedirs(out, exist_ok=True)
    json.dump(pif(main, metals, platform, deployment, extra, textures=textures), open(os.path.join(out, "pif.json"), "w"), indent=1)
    json.dump(app_pif.params(manifest, PLAT[platform][2], host_swift_bin), open(os.path.join(out, "params.json"), "w"), indent=1)


def self_test():
    with tempfile.TemporaryDirectory() as t:
        open(os.path.join(t, "main.swift"), "w").close(); open(os.path.join(t, "a.metal"), "w").close()
        man = os.path.join(t, "swift-sdk.json")
        json.dump({"targetTriples": {"arm64-apple-macosx": {"sdkRootPath": "S", "swiftResourcesPath": "R", "swiftStaticResourcesPath": "RS", "includeSearchPaths": ["I"],
                   "librarySearchPaths": ["L"], "toolsetPaths": ["T.json"]}}}, open(man, "w"))
        write(os.path.join(t, "o"), os.path.join(t, "main.swift"), [os.path.join(t, "a.metal")], "macos", "14.0", man, "/h/bin", ["MTL_ENABLE_DEBUG_INFO=YES"])
        s = json.load(open(os.path.join(t, "o/pif.json")))
        st = s[2]["contents"]["buildConfigurations"][0]["buildSettings"]
        assert "LINKER_DRIVER" not in json.dumps(s)  # 3.INIX-571: clang links, as in Xcode
        assert [f["fileType"] for f in s[1]["contents"]["groupTree"]["children"]] == ["sourcecode.swift", "sourcecode.metal"]
        assert st["SDKROOT"] == "macosx" and st["MACOSX_DEPLOYMENT_TARGET"] == "14.0" and st["MTL_ENABLE_DEBUG_INFO"] == "YES"
        assert json.load(open(os.path.join(t, "o/params.json")))["activeRunDestination"]["buildTarget"]["_internalBuildTarget"]["triple"] == "arm64-apple-macosx"
        write(os.path.join(t, "o2"), os.path.join(t, "main.swift"), [], "macos", "14.0", man, "/h/bin", (), [os.path.join(t, "wall.png")])
        ph = json.load(open(os.path.join(t, "o2/pif.json")))[2]["contents"]["buildPhases"][1]
        assert ph["type"] == "com.apple.buildphase.shell-script" and ph["inputFilePaths"] == [os.path.join(t, "wall.png")] and ph["outputFilePaths"][0].endswith("/wall.ktx2"), ph
        assert subprocess.run(["sh", "-n"], input=ph["scriptContents"], text=True).returncode == 0
        try: pif(os.path.join(t, "main.swift"), [os.path.join(t, "x.png")], "ios", "17.0"); raise AssertionError("expected refusal")
        except SystemExit: pass
    print("self-test ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--self-test", action="store_true"); ap.add_argument("--metal", action="append", default=[]); ap.add_argument("--setting", action="append", default=[]); ap.add_argument("--texture", action="append", default=[]); ap.add_argument("--texture_flags", "--texture-flags")
    for n in ("main", "platform", "deployment", "sdk-manifest", "out", "host-swift-bin"): ap.add_argument("--" + n)
    a = ap.parse_args()
    if a.self_test: self_test()
    else: write(a.out, a.main, a.metal, a.platform, a.deployment, a.sdk_manifest, a.host_swift_bin, a.setting + ([f"TEXTURE_FLAGS={a.texture_flags}"] if a.texture_flags else []), a.texture)
