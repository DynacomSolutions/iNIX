#!/usr/bin/env python3
"""Write minimal Xcode projects (tvOS, visionOS, independent and watch-only watchOS, iOS app with companion watch app, iOS app with a widget extension) for the Xcode oracle (INIX-123, INIX-247).

  python3 xcode_projects.py OUT_DIR
Each project gets SwiftUI sources and a generated Info.plist; the workflow builds them unsigned (Release and Debug) and exports one IPA. Standard library only.
"""
import os, plistlib, sys

SRC = 'import SwiftUI\n@main struct Probe: App { var body: some Scene { WindowGroup { Text("probe") } } }\n'

WIDGET = ('import WidgetKit\nimport SwiftUI\nstruct E: TimelineEntry { let date: Date }\n'
          'struct P: TimelineProvider {\n  func placeholder(in c: Context) -> E { E(date: .now) }\n  func getSnapshot(in c: Context, completion: @escaping (E) -> Void) { completion(E(date: .now)) }\n'
          '  func getTimeline(in c: Context, completion: @escaping (Timeline<E>) -> Void) { completion(Timeline(entries: [E(date: .now)], policy: .never)) }\n}\n'
          '@main struct W: Widget { var body: some WidgetConfiguration { StaticConfiguration(kind: "w", provider: P()) { _ in Text("w") } } }\n')
# NSExtension is a dictionary, which INFOPLIST_KEY_* cannot express; GENERATE_INFOPLIST_FILE merges this file.
EXT_PLIST = plistlib.dumps({"NSExtension": {"NSExtensionPointIdentifier": "com.apple.widgetkit-extension"}}).decode()

def q(s): return '"' + str(s).replace('"', '\\"') + '"'

def project(targets, region="en", regions=()):
    """targets: list of dicts name, bundle_id, sdkroot, platforms, settings, deps (names), embed_watch (name or None), resources (file names, e.g. .xcstrings, next to the source).
    region/regions: development region and knownRegions of the project (INIX-341)."""
    o = {}; ids = {}
    def i(k): return ids.setdefault(k, "%024X" % (len(ids) + 1))
    o[i("src")] = f'isa = PBXFileReference; lastKnownFileType = sourcecode.swift; path = Probe.swift; sourceTree = "<group>";'
    o[i("wsrc")] = f'isa = PBXFileReference; lastKnownFileType = sourcecode.swift; path = Widget.swift; sourceTree = "<group>";'
    o[i("eplist")] = f'isa = PBXFileReference; lastKnownFileType = text.plist.xml; path = Extension.plist; sourceTree = "<group>";'
    prods = []; extra = []; pkgdeps = []
    for t in targets:
        n = t["name"]
        ext = t.get("appex"); fw = t.get("fw"); st = t.get("static"); src = i("wsrc" if ext else "src")
        o[i("prod" + n)] = f'isa = PBXFileReference; explicitFileType = {"wrapper.framework" if fw else "archive.ar" if st else "wrapper.app-extension" if ext else "wrapper.application"}; includeInIndex = 0; path = {q(f"lib{n}.a" if st else n + (".framework" if fw else ".appex" if ext else ".app"))}; sourceTree = BUILT_PRODUCTS_DIR;'
        if t.get("files"):  # several source files (paths relative to the project directory), as examples/system-caps
            bfs = []
            for f in t["files"]:
                o[i("fr" + n + f)] = f'isa = PBXFileReference; lastKnownFileType = sourcecode.swift; path = {q(f)}; sourceTree = "<group>";'
                o[i("bf" + n + f)] = f'isa = PBXBuildFile; fileRef = {i("fr" + n + f)};'; bfs.append(i("bf" + n + f)); extra.append(i("fr" + n + f))
        else:
            o[i("bf" + n)] = f'isa = PBXBuildFile; fileRef = {src};'; bfs = [i("bf" + n)]
        o[i("sp" + n)] = f'isa = PBXSourcesBuildPhase; buildActionMask = 2147483647; files = ({", ".join(bfs)}); runOnlyForDeploymentPostprocessing = 0;'
        phases = [i("sp" + n)]; deps = []
        res = t.get("resources", [])
        for r in res:
            o[i("fr" + r)] = f'isa = PBXFileReference; lastKnownFileType = {"text.json.xcstrings" if r.endswith(".xcstrings") else "text"}; path = {q(r)}; sourceTree = "<group>";'
            o[i("rb" + n + r)] = f'isa = PBXBuildFile; fileRef = {i("fr" + r)};'
        if res:
            o[i("rp" + n)] = f'isa = PBXResourcesBuildPhase; buildActionMask = 2147483647; files = ({", ".join(i("rb" + n + r) for r in res)}); runOnlyForDeploymentPostprocessing = 0;'
            phases.append(i("rp" + n))
        for d in t.get("deps", []):
            o[i("px" + n + d)] = f'isa = PBXContainerItemProxy; containerPortal = {i("proj")}; proxyType = 1; remoteGlobalIDString = {i("tg" + d)}; remoteInfo = {q(d)};'
            o[i("td" + n + d)] = f'isa = PBXTargetDependency; target = {i("tg" + d)}; targetProxy = {i("px" + n + d)};'
            deps.append(i("td" + n + d))
        w = t.get("embed_watch")
        if w:
            o[i("cf" + n)] = f'isa = PBXBuildFile; fileRef = {i("prod" + w)}; settings = {{ATTRIBUTES = (RemoveHeadersOnCopy, );}};'
            o[i("cp" + n)] = f'isa = PBXCopyFilesBuildPhase; buildActionMask = 2147483647; dstPath = "$(CONTENTS_FOLDER_PATH)/Watch"; dstSubfolderSpec = 16; files = ({i("cf" + n)}); name = "Embed Watch Content"; runOnlyForDeploymentPostprocessing = 0;'
            phases.append(i("cp" + n))
        for l in t.get("link", []):  # frameworks of this project linked into the target (INIX-251)
            o[i("lf" + n + l)] = f'isa = PBXBuildFile; fileRef = {i("prod" + l)};'
        if t.get("link"):
            o[i("fp" + n)] = f'isa = PBXFrameworksBuildPhase; buildActionMask = 2147483647; files = ({", ".join(i("lf" + n + l) for l in t["link"])}); runOnlyForDeploymentPostprocessing = 0;'
            phases.append(i("fp" + n))
        for rel, pr in t.get("pkgs", []):  # local Swift package products linked into the target (INIX-251)
            o[i("pr" + rel)] = f'isa = XCLocalSwiftPackageReference; relativePath = {q(rel)};'
            o[i("pd" + n + pr)] = f'isa = XCSwiftPackageProductDependency; productName = {q(pr)};'
            o[i("lf" + n + pr)] = f'isa = PBXBuildFile; productRef = {i("pd" + n + pr)};'
        if t.get("pkgs"):
            o[i("fp" + n)] = f'isa = PBXFrameworksBuildPhase; buildActionMask = 2147483647; files = ({", ".join(i("lf" + n + pr) for _, pr in t["pkgs"])}); runOnlyForDeploymentPostprocessing = 0;'
            phases.append(i("fp" + n)); pkgdeps += [(rel, pr) for rel, pr in t["pkgs"]]
        for e in t.get("embed_fw", []):
            o[i("cf" + n + e)] = f'isa = PBXBuildFile; fileRef = {i("prod" + e)}; settings = {{ATTRIBUTES = (RemoveHeadersOnCopy, );}};'
            o[i("cp" + n + e)] = f'isa = PBXCopyFilesBuildPhase; buildActionMask = 2147483647; dstPath = ""; dstSubfolderSpec = 10; files = ({i("cf" + n + e)}); name = "Embed Frameworks"; runOnlyForDeploymentPostprocessing = 0;'
            phases.append(i("cp" + n + e))
        for e in t.get("embed_appex", []):
            o[i("cf" + n + e)] = f'isa = PBXBuildFile; fileRef = {i("prod" + e)}; settings = {{ATTRIBUTES = (RemoveHeadersOnCopy, );}};'
            o[i("cp" + n + e)] = f'isa = PBXCopyFilesBuildPhase; buildActionMask = 2147483647; dstPath = ""; dstSubfolderSpec = 13; files = ({i("cf" + n + e)}); name = "Embed Foundation Extensions"; runOnlyForDeploymentPostprocessing = 0;'
            phases.append(i("cp" + n + e))
        base = {"PRODUCT_NAME": n, "PRODUCT_BUNDLE_IDENTIFIER": t["bundle_id"], "SDKROOT": t["sdkroot"], "SUPPORTED_PLATFORMS": t["platforms"],
                "GENERATE_INFOPLIST_FILE": "YES", "SWIFT_VERSION": "5.0", "CODE_SIGNING_ALLOWED": "NO", "CODE_SIGNING_REQUIRED": "NO", "CURRENT_PROJECT_VERSION": "1",
                "MARKETING_VERSION": "1.0", "SKIP_INSTALL": "NO", "ONLY_ACTIVE_ARCH": "NO", **({"INFOPLIST_FILE": "Extension.plist"} if ext else {}), **t["settings"]}
        for c in ("Debug", "Release"):
            o[i(c + n)] = f'isa = XCBuildConfiguration; buildSettings = {{{" ".join(f"{k} = {q(v)};" for k, v in sorted({**base, **({"ENABLE_DEBUG_DYLIB": "YES"} if c == "Debug" else {})}.items()))}}}; name = {c};'
        o[i("cl" + n)] = f'isa = XCConfigurationList; buildConfigurations = ({i("Debug" + n)}, {i("Release" + n)}); defaultConfigurationIsVisible = 0; defaultConfigurationName = Release;'
        pkgprods = 'packageProductDependencies = (%s); ' % ", ".join(i("pd" + n + pr) for _, pr in t["pkgs"]) if t.get("pkgs") else ""  # no nested f-string: the runner's Python is 3.9
        o[i("tg" + n)] = f'isa = PBXNativeTarget; buildConfigurationList = {i("cl" + n)}; buildPhases = ({", ".join(phases)}); buildRules = (); dependencies = ({", ".join(deps)}); name = {q(n)}; productName = {q(n)}; productReference = {i("prod" + n)}; {pkgprods}productType = "{"com.apple.product-type.framework" if fw else "com.apple.product-type.library.static" if st else "com.apple.product-type.app-extension" if ext else "com.apple.product-type.application"}";'
        prods.append(i("prod" + n))
    o[i("grp")] = f'isa = PBXGroup; children = ({", ".join([i("src"), i("wsrc"), i("eplist"), *extra, *(i("fr" + r) for t in targets for r in t.get("resources", [])), i("prods")])}); sourceTree = "<group>";'
    o[i("prods")] = f'isa = PBXGroup; children = ({", ".join(prods)}); name = Products; sourceTree = "<group>";'
    for c in ("Debug", "Release"): o[i("pc" + c)] = f'isa = XCBuildConfiguration; buildSettings = {{}}; name = {c};'
    o[i("pcl")] = f'isa = XCConfigurationList; buildConfigurations = ({i("pcDebug")}, {i("pcRelease")}); defaultConfigurationIsVisible = 0; defaultConfigurationName = Release;'
    # default project (region en, none listed) stays exactly as before
    regs = f'developmentRegion = {q(region)}; knownRegions = ({", ".join(q(r) for r in dict.fromkeys([region, *regions, "Base"]))}); ' if region != "en" or regions else ""
    pkgrefs = 'packageReferences = (%s); ' % ", ".join(dict.fromkeys(i("pr" + rel) for rel, _ in pkgdeps)) if pkgdeps else ""
    o[i("proj")] = f'isa = PBXProject; buildConfigurationList = {i("pcl")}; compatibilityVersion = "Xcode 14.0"; {regs}{pkgrefs}mainGroup = {i("grp")}; productRefGroup = {i("prods")}; projectDirPath = ""; projectRoot = ""; targets = ({", ".join(i("tg" + t["name"]) for t in targets)});'
    body = "\n".join(f"\t\t{k} = {{{v}}};" for k, v in o.items())
    return f"// !$*UTF8*$!\n{{\n\tarchiveVersion = 1;\n\tclasses = {{\n\t}};\n\tobjectVersion = 56;\n\tobjects = {{\n{body}\n\t}};\n\trootObject = {i('proj')};\n}}\n"

WATCH = {"INFOPLIST_KEY_WKApplication": "YES", "WATCHOS_DEPLOYMENT_TARGET": "10.0"}
IOS = {"IPHONEOS_DEPLOYMENT_TARGET": "17.0", "TARGETED_DEVICE_FAMILY": "1,2"}
PROJECTS = {
    "ExtensionHost": [
        dict(name="ExtensionHost", bundle_id="com.example.exthost", sdkroot="iphoneos", platforms="iphoneos iphonesimulator", settings=IOS, deps=["HostWidget"], embed_appex=["HostWidget"]),
        dict(name="HostWidget", bundle_id="com.example.exthost.widget", sdkroot="iphoneos", platforms="iphoneos iphonesimulator", settings=IOS, appex=True)],
    "Throwaway": [dict(name="Throwaway", bundle_id="dev.inix.throwaway", sdkroot="iphoneos", platforms="iphoneos iphonesimulator", settings=IOS)],  # 4.INIX-344: archive and export with the Dynacom App Store profile
    "MacProbe": [dict(name="MacProbe", bundle_id="com.example.macprobe", sdkroot="macosx", platforms="macosx", settings={"MACOSX_DEPLOYMENT_TARGET": "14.0"})],  # 3.INIX-390: DT keys oracle for macOS
    "TvProbe": [dict(name="TvProbe", bundle_id="com.example.tvprobe", sdkroot="appletvos", platforms="appletvos appletvsimulator", settings={"TVOS_DEPLOYMENT_TARGET": "17.0"})],
    "VisionProbe": [dict(name="VisionProbe", bundle_id="com.example.visionprobe", sdkroot="xros", platforms="xros xrsimulator", settings={"XROS_DEPLOYMENT_TARGET": "1.0"})],
    "WatchIndependent": [dict(name="WatchIndependent", bundle_id="com.example.watchindependent", sdkroot="watchos", platforms="watchos watchsimulator",
                              settings={**WATCH, "INFOPLIST_KEY_WKRunsIndependentlyOfCompanionApp": "YES"})],
    "WatchOnly": [dict(name="WatchOnly", bundle_id="com.example.watchonly", sdkroot="watchos", platforms="watchos watchsimulator", settings={**WATCH, "INFOPLIST_KEY_WKWatchOnly": "YES"})],  # 8.INIX-268: the watch-only form
    "WatchCompanion": [
        dict(name="WatchCompanion", bundle_id="com.example.companion", sdkroot="iphoneos", platforms="iphoneos iphonesimulator", settings={"IPHONEOS_DEPLOYMENT_TARGET": "17.0", "TARGETED_DEVICE_FAMILY": "1,2"},
             deps=["CompanionWatch"], embed_watch="CompanionWatch"),
        dict(name="CompanionWatch", bundle_id="com.example.companion.watchkitapp", sdkroot="watchos", platforms="watchos watchsimulator",
             settings={**WATCH, "INFOPLIST_KEY_WKCompanionAppBundleIdentifier": "com.example.companion"})],
}

if __name__ == "__main__":
    out = sys.argv[1]
    for name, targets in PROJECTS.items():
        d = os.path.join(out, name); os.makedirs(os.path.join(d, f"{name}.xcodeproj"), exist_ok=True)
        open(os.path.join(d, "Probe.swift"), "w").write(SRC); open(os.path.join(d, "Widget.swift"), "w").write(WIDGET); open(os.path.join(d, "Extension.plist"), "w").write(EXT_PLIST)
        open(os.path.join(d, f"{name}.xcodeproj", "project.pbxproj"), "w").write(project(targets))
        print("wrote", d)
