#!/usr/bin/env python3 -I
"""Turn an .xcodeproj into a JSON-PIF workspace plus build parameters for `swbuild build` (3.INIX-151; multi-target 3.INIX-537).

  to_pif.py --project X.xcodeproj --target NAME --config Debug --sdk-manifest swift-sdk.json --triple TRIPLE
            --host-swift-bin DIR --out OUT [--identity -] [--setting KEY=VALUE ...] [--action build|install] [--packages PIF.json] [--workspace W.xcworkspace]
            [--workspace-project X.xcodeproj ...] [--xcode-major 26|27]
  to_pif.py --self-test

The PIF is a transcription of the pbxproj, as Xcode's own PIF generator writes it: every target of the project and of the projects it
references (`projectReferences`), the group tree, the raw build settings and xcconfig references (Swift Build resolves them itself),
every build phase (sources, frameworks, headers, resources, copy files, shell script), target dependencies, and Xcode 16 synchronized
folders enumerated from disk. A build file whose file is the product of a target (in this project or a referenced one) becomes a
target reference plus a target dependency, which is what Xcode's implicit dependencies do. Package products (XCSwiftPackageProductDependency)
need --packages, the PIF SwiftPM wrote for those packages (`.build/manifest.pif`, see corpus_build.py); its projects join the workspace.
With --workspace (3.INIX-567), the other projects of that .xcworkspace join too, and a build file whose file is a BUILT_PRODUCTS_DIR reference
named like the product of exactly one target of the workspace links that target: Xcode's implicit dependency of a workspace scheme build
(Kingfisher-Demo links Kingfisher.framework of the sibling Kingfisher.xcodeproj that way).
TRIPLE picks the platform (arm64-apple-ios, arm64-apple-ios-simulator, arm64-apple-macosx, arm64-apple-tvos[-simulator],
arm64_32-apple-watchos, arm64-apple-watchos-simulator); SDKROOT, ARCHS and signing are build parameter overrides for every target.
Shell script phases are kept and run when Swift Build runs them, so build only in the sandbox (corpus_build.py). It refuses, with the reason:
a missing target, legacy and aggregate targets it does not model, build rules, package products without --packages.
"""
import argparse, fnmatch, plistlib, glob, json, os, shutil, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "swiftbuild", "standins"))
import ingest, app_pif  # noqa: E402

TRIPLE_SDK = {"arm64-apple-ios": "iphoneos", "arm64-apple-ios-simulator": "iphonesimulator", "arm64-apple-macosx": "macosx",
              "arm64-apple-tvos": "appletvos", "arm64-apple-tvos-simulator": "appletvsimulator", "arm64_32-apple-watchos": "watchos",
              "arm64-apple-watchos-simulator": "watchsimulator", "arm64-apple-xros": "xros", "arm64-apple-xros-simulator": "xrsimulator"}
# file types for files that carry none (synchronized folders): extension -> PIF file type
EXT_TYPE = {".swift": "sourcecode.swift", ".m": "sourcecode.c.objc", ".mm": "sourcecode.cpp.objcpp", ".c": "sourcecode.c.c", ".cpp": "sourcecode.cpp.cpp",
            ".cc": "sourcecode.cpp.cpp", ".h": "sourcecode.c.h", ".metal": "sourcecode.metal", ".xcassets": "folder.assetcatalog",
            ".storyboard": "file.storyboard", ".xib": "file.xib", ".strings": "text.plist.strings", ".stringsdict": "text.plist.stringsdict",
            ".xcstrings": "text.json.xcstrings", ".plist": "text.plist.xml", ".json": "text.json", ".png": "image.png", ".jpg": "image.jpeg",
            ".jpeg": "image.jpeg", ".gif": "image.gif", ".pdf": "image.pdf", ".entitlements": "text.plist.entitlements", ".xcconfig": "text.xcconfig",
            ".xcdatamodeld": "wrapper.xcdatamodeld", ".xcdatamodel": "wrapper.xcdatamodel", ".framework": "wrapper.framework",
            ".bundle": "wrapper.plug-in", ".txt": "text", ".md": "net.daringfireball.markdown", ".html": "text.html", ".css": "text.css",
            ".js": "sourcecode.javascript", ".docc": "folder.documentationcatalog", ".intentdefinition": "file.intentdefinition"}
LEAF_DIRS = {".xcassets", ".xcdatamodeld", ".bundle", ".framework", ".docc", ".app", ".appex", ".xcframework"}
SOURCE_EXT = {".swift", ".m", ".mm", ".c", ".cpp", ".cc", ".metal", ".intentdefinition", ".xcdatamodeld"}
NOT_MEMBER_EXT = {".h", ".entitlements", ".xcconfig", ".md", ".docc", ".modulemap"}  # a synchronized folder never makes these resources
PHASE = {"PBXSourcesBuildPhase": "com.apple.buildphase.sources", "PBXFrameworksBuildPhase": "com.apple.buildphase.frameworks",
         "PBXHeadersBuildPhase": "com.apple.buildphase.headers", "PBXResourcesBuildPhase": "com.apple.buildphase.resources",
         "PBXCopyFilesBuildPhase": "com.apple.buildphase.copy-files", "PBXShellScriptBuildPhase": "com.apple.buildphase.shell-script"}
# PBXCopyFilesBuildPhase dstSubfolderSpec (or the dstSubfolder name, ingest.copy_spec) -> PIF destinationSubfolder (SWBProjectModel CopyFilesBuildPhase.DestinationSubfolder)
SUBFOLDER = {"0": "<absolute>", "1": "$(WRAPPER_NAME)", "6": "$(EXECUTABLE_FOLDER_PATH)", "7": "$(UNLOCALIZED_RESOURCES_FOLDER_PATH)",
             "10": "$(FRAMEWORKS_FOLDER_PATH)", "11": "$(SHARED_FRAMEWORKS_FOLDER_PATH)", "12": "$(SHARED_SUPPORT_FOLDER_PATH)",
             "13": "$(PLUGINS_FOLDER_PATH)", "15": "$(JAVA_FOLDER_PATH)", "16": "<builtProductsDir>"}
DEFAULTS = {"ONLY_ACTIVE_ARCH": "YES", "ENTITLEMENTS_REQUIRED": "NO", "ENABLE_ON_DEMAND_RESOURCES": "NO",
            "CODE_SIGN_STYLE": "Manual", "DEVELOPMENT_TEAM": "", "PROVISIONING_PROFILE_SPECIFIER": "",
            "PROVISIONING_PROFILE": "", "COMPILER_INDEX_STORE_ENABLE": "NO",
            "EAGER_LINKING": "NO", "GENERATE_INTERMEDIATE_TEXT_BASED_STUBS": "NO",  # both need tapi, which the Linux toolchain lacks; they only shorten the build
            "COMPRESS_PNG_FILES": "NO",  # Apple's copypng (CgBI) has no Linux stand-in; the PNGs are copied unchanged. This also removes actool's --compress-pngs, so build_pif sets ASSETCATALOG_COMPILER_COMPRESS_PNGS from the project (10.INIX-799: the actool stand-in writes CgBI icons)
            # 3.INIX-567: Swift Build's default is the external `modules-verifier` tool, which Xcode ships and Linux lacks; the builtin verifier runs
            # the same module checks through clang (the Swift toolchain's clang has Wsystem-headers-in-module). It writes nothing into the product.
            "MODULE_VERIFIER_KIND": "builtin",
            "ENABLE_USER_SCRIPT_SANDBOXING": "NO"}  # Xcode wraps Run Script phases in macOS sandbox-exec; here the whole build already runs in sandbox.sh
# 3.INIX-557: no LINKER_DRIVER override. Apple clang links as in Xcode; make_developer_dir.py puts the Swift compatibility libraries on its search
# path (SWIFT_LIBRARY_PATH), so OTHER_LDFLAGS, `-w` and CLANG_CXX_LIBRARY = libc++ reach clang unchanged.


def refuse(msg): raise SystemExit("to_pif: refused: " + msg)


def strs(v):
    """A pbxproj value as PIF takes it: a string. A list becomes the one string Xcode treats it as (ingest.flat), so Swift Build splits it
    like a typed value and drops quoting inside items (stats: OTHER_LDFLAGS item "\"$(SRCROOT)/x.plist\"")."""
    return v if isinstance(v, str) else ingest.flat([x for x in v if isinstance(x, str)]) if isinstance(v, list) else None


class Proj:
    def __init__(self, ws, xcodeproj):
        self.ws, self.path = ws, os.path.abspath(xcodeproj)
        self.p = ingest.Project(self.path, [])
        self.o, self.root, self.key = self.p.o, self.p.proj, "P%d" % len(ws.projects)
        self.extra_refs = []  # synthetic file references (xcconfig inside a synchronized folder, synchronized folder files)
        ws.projects[self.path] = self
        self.orphan_refs = {}  # file reference id -> synthetic reference of base_ref
        self.refs = {}  # PBXReferenceProxy / product file id -> (project, target id)
        for tid in self.root["targets"]:
            if "productReference" in self.o[tid]: self.refs[self.o[tid]["productReference"]] = (self, tid)
        for pr in self.root.get("projectReferences", []):
            sub = os.path.normpath(os.path.join(self.p.dir, self.p.path_of(pr["ProjectRef"])))
            if not os.path.isfile(os.path.join(sub, "project.pbxproj")): refuse(f"referenced project {sub} is not there")
            other = ws.projects.get(sub) or Proj(ws, sub)
            for c in self.o[pr["ProductGroup"]].get("children", []):
                rr = self.o[self.o[c]["remoteRef"]]
                hit = other.refs.get(rr["remoteGlobalIDString"])
                if hit: self.refs[c] = hit

    def g(self, oid): return f"{self.key}:{oid}"

    def workspace_product(self, fid, tname):
        """3.INIX-570: Xcode's implicit dependencies in a workspace. A file reference in BUILT_PRODUCTS_DIR that no target of this project or of its
        referenced projects builds is the product of the target of another workspace project (--workspace-project) with that product file name.
        Two such targets are refused (Xcode's choice between them was not measured); none leaves the file reference as it is."""
        ob = self.o.get(fid, {})
        if ob.get("isa") != "PBXFileReference" or ob.get("sourceTree") != "BUILT_PRODUCTS_DIR": return None
        name = os.path.basename(ob.get("path", ""))
        hits = [(pr, tid) for pr in self.ws.projects.values() if pr is not self and pr.path in getattr(self.ws, "siblings", ())
                for tid in pr.root["targets"] if "productReference" in pr.o[tid] and os.path.basename(pr.o[pr.o[tid]["productReference"]].get("path", "")) == name]
        if len(hits) > 1: refuse(f"target {tname} links {name}, which {len(hits)} targets of the workspace build")
        return hits[0][0].g(hits[0][1]) if hits else None

    def proxy_target(self, dep):
        """PBXTargetDependency -> (project, target id); a proxy into another project goes through its containerPortal."""
        d = self.o[dep]
        if "target" in d: return self, d["target"]
        px = self.o[d["targetProxy"]]
        sub = os.path.normpath(os.path.join(self.p.dir, self.p.path_of(px["containerPortal"])))
        if sub == self.path: return self, px["remoteGlobalIDString"]
        if sub not in self.ws.projects: refuse(f"dependency {px.get('remoteInfo')} is in {sub}, which the project does not reference")
        return self.ws.projects[sub], px["remoteGlobalIDString"]

    def ref(self, oid):
        ob, isa = self.o[oid], self.o[oid]["isa"]
        base = {"guid": self.g(oid), "sourceTree": ob.get("sourceTree", "<group>"), "path": ob.get("path", "")}
        if isa in ("PBXGroup", "PBXVariantGroup"):
            kids = [self.ref(c) for c in ob.get("children", []) if self.o[c]["isa"] != "PBXReferenceProxy" and c not in self.refs]
            if isa == "PBXVariantGroup":
                for k, c in zip(kids, ob.get("children", [])):
                    k["regionVariantName"] = self.o[c].get("name") or os.path.basename(os.path.dirname(self.o[c].get("path", "")))[:-6]
            return {**base, "type": "variantGroup" if isa == "PBXVariantGroup" else "group", "name": ob.get("name") or ob.get("path") or "Group", "children": kids}
        if isa == "XCVersionGroup":
            return {**base, "type": "versionGroup", "children": [self.ref(c) for c in ob.get("children", [])]}
        if isa == "PBXFileSystemSynchronizedRootGroup":
            return {**base, "type": "group", "name": ob.get("name") or ob.get("path"), "children": []}
        ft = ob.get("explicitFileType") or ob.get("lastKnownFileType") or EXT_TYPE.get(os.path.splitext(ob.get("path", ""))[1], "file")
        return {**base, "type": "file", "fileType": ft, **({"name": ob["name"]} if "name" in ob else {})}

    def absref(self, path, kind="F"):
        guid = f"{self.key}:{kind}{len(self.extra_refs)}"
        ext = os.path.splitext(path)[1]
        self.extra_refs.append({"guid": guid, "type": "file", "sourceTree": "<absolute>", "path": path, "fileType": EXT_TYPE.get(ext, "file")})
        return guid

    def base_ref(self, oid):
        """10.830 (orphan xcconfig): a base configuration file reference that no group lists (a hand-written project file). Its
        sourceTree <group> has no parent group, SOURCE_ROOT and SRCROOT name the project folder, and an absolute path needs none, so each
        resolves as ingest.Project.path_of does, to the file itself, which must exist. Any other source tree has no fixed place: it stays out and the group tree check refuses it."""
        ob = self.o.get(oid, {})
        if ob.get("isa") != "PBXFileReference" or oid in self.p.parent or ob.get("sourceTree") not in ("<group>", "SOURCE_ROOT", "SRCROOT", "<absolute>") or "path" not in ob:
            return self.g(oid)
        path = ob["path"] if ob["sourceTree"] == "<absolute>" else os.path.join(self.p.dir, ob["path"])
        if not os.path.isfile(path): refuse(f"xcconfig reference {self.g(oid)} names {ob['path']}, which is not there")
        if oid not in self.orphan_refs: self.orphan_refs[oid] = self.absref(os.path.normpath(path))
        return self.orphan_refs[oid]

    def configs(self, list_id):
        out = []
        for c in self.o[list_id]["buildConfigurations"]:
            cfg = self.o[c]
            bs = {k: strs(v) for k, v in cfg["buildSettings"].items() if strs(v) is not None}
            d = {"guid": self.g(c), "name": cfg["name"], "buildSettings": bs}
            if "baseConfigurationReference" in cfg: d["baseConfigurationFileReference"] = self.base_ref(cfg["baseConfigurationReference"])
            elif "baseConfigurationReferenceAnchor" in cfg:  # Xcode 16: an xcconfig inside a synchronized folder
                d["baseConfigurationFileReference"] = self.absref(os.path.join(self.p.dir, self.p.path_of(cfg["baseConfigurationReferenceAnchor"]), cfg["baseConfigurationReferenceRelativePath"]))
            out.append(d)
        return out

    def synced_files(self, tid, gid):
        """The files of a synchronized folder that are members of target tid, as (relative path, absolute path)."""
        g = self.o[gid]; root = os.path.join(self.p.dir, self.p.path_of(gid))
        member = gid in self.o[tid].get("fileSystemSynchronizedGroups", [])
        exc = set()
        for e in g.get("exceptions", []):
            ex = self.o[e]
            if ex["isa"] == "PBXFileSystemSynchronizedBuildFileExceptionSet" and ex.get("target") == tid: exc |= set(ex.get("membershipExceptions", []))
        out = []
        for dp, dns, fns in os.walk(root):
            leaf = [d for d in dns if os.path.splitext(d)[1] in LEAF_DIRS]
            dns[:] = sorted(d for d in dns if d not in leaf and not d.startswith("."))
            for f in sorted(fns + leaf):
                if f.startswith("."): continue
                rel = os.path.relpath(os.path.join(dp, f), root)
                if (rel in exc) == member: continue  # a member folder lists exclusions, any other folder lists additions
                out.append((rel, os.path.join(dp, f)))
        return out

    def target(self, tid, packages):
        t = self.o[tid]
        if t["isa"] == "PBXAggregateTarget":
            pt = {"guid": self.g(tid), "name": t["name"], "type": "aggregate", "buildConfigurations": self.configs(t["buildConfigurationList"]), "buildRules": []}
        elif t["isa"] != "PBXNativeTarget": refuse(f"target {t['name']} is a {t['isa']}")
        else: pt = {"guid": self.g(tid), "name": t["name"], "type": "standard", "buildRules": [], "productTypeIdentifier": t["productType"],
                    "buildConfigurations": self.configs(t["buildConfigurationList"]),
                    "productReference": {"guid": self.g(t.get("productReference", tid + "-product")), "type": "product",
                                         "name": os.path.basename(self.o[t["productReference"]]["path"]) if "productReference" in t else t["name"]}}
        if t.get("buildRules"): refuse(f"target {t['name']} has custom build rules")
        deps, phases = [], []
        for d in t.get("dependencies", []):
            pr, dt = self.proxy_target(d)
            deps.append(pr.g(dt))
        for pid in t.get("buildPhases", []):
            ph = self.o[pid]; kind = PHASE.get(ph["isa"])
            if not kind: refuse(f"target {t['name']}: phase {ph['isa']} is not modelled")
            d = {"guid": self.g(pid), "type": kind, "buildFiles": []}
            for bf in ph.get("files", []):
                b = self.o[bf]; s = b.get("settings", {}); attrs = s.get("ATTRIBUTES", [])
                f = {"guid": self.g(bf), "codeSignOnCopy": "true" if "CodeSignOnCopy" in attrs else "false",
                     "removeHeadersOnCopy": "true" if "RemoveHeadersOnCopy" in attrs else "false", "shouldLinkWeakly": "true" if "Weak" in attrs else "false"}
                if "Public" in attrs or "Private" in attrs: f["headerVisibility"] = "public" if "Public" in attrs else "private"
                if s.get("COMPILER_FLAGS"): f["additionalCompilerOptions"] = s["COMPILER_FLAGS"]
                if "productRef" in b:
                    name = self.o[b["productRef"]]["productName"]
                    if name not in packages: refuse(f"target {t['name']} uses package product {name}, and no --packages PIF provides it")
                    f["targetReference"] = packages[name]; deps.append(packages[name])
                elif b.get("fileRef") in self.refs:
                    pr, ptid = self.refs[b["fileRef"]]
                    f["targetReference"] = pr.g(ptid); deps.append(pr.g(ptid))
                elif "fileRef" in b and (hit := self.workspace_product(b["fileRef"], t["name"])):  # 3.INIX-570: a product of another project of the workspace
                    f["targetReference"] = hit; deps.append(hit)
                elif "fileRef" in b: f["fileReference"] = self.g(b["fileRef"])
                else: continue
                d["buildFiles"].append(f)
            if ph["isa"] == "PBXCopyFilesBuildPhase":
                d.update(destinationSubfolder=SUBFOLDER.get(ingest.copy_spec(ph), "<absolute>"), destinationSubpath=ph.get("dstPath", ""))
            if ph["isa"] == "PBXShellScriptBuildPhase":
                d.update(name=ph.get("name", "Run Script"), shellPath=ph.get("shellPath", "/bin/sh"), scriptContents=ph.get("shellScript", ""),
                         inputFilePaths=ph.get("inputPaths", []), outputFilePaths=ph.get("outputPaths", []), inputFileListPaths=ph.get("inputFileListPaths", []),
                         outputFileListPaths=ph.get("outputFileListPaths", []), emitEnvironment="true" if ph.get("showEnvVarsInLog", "1") == "1" else "false",
                         alwaysOutOfDate="true" if ph.get("alwaysOutOfDate") == "1" else "false", originalObjectID=pid)
            d["runOnlyForDeploymentPostprocessing"] = "true" if ph.get("runOnlyForDeploymentPostprocessing") == "1" else "false"
            phases.append(d)
        for name in (self.o[p]["productName"] for p in t.get("packageProductDependencies", [])):  # a package product with no build file still builds first
            if name not in packages: refuse(f"target {t['name']} uses package product {name}, and no --packages PIF provides it")
            deps.append(packages[name])
        synced = t.get("fileSystemSynchronizedGroups", []) + [g for g, ob in self.o.items() if ob["isa"] == "PBXFileSystemSynchronizedRootGroup"
                                                                and g not in t.get("fileSystemSynchronizedGroups", [])
                                                                and any(self.o[e].get("target") == tid for e in ob.get("exceptions", []))]
        if synced:
            add = {"com.apple.buildphase.sources": [], "com.apple.buildphase.resources": []}
            for gid in synced:
                for rel, p in self.synced_files(tid, gid):
                    ext = os.path.splitext(p)[1]
                    if ext in NOT_MEMBER_EXT or os.path.basename(p) == "Info.plist": continue
                    add["com.apple.buildphase.sources" if ext in SOURCE_EXT else "com.apple.buildphase.resources"].append(self.absref(p))
            for kind, refs in add.items():
                ph = next((x for x in phases if x["type"] == kind), None)
                if ph is None and refs:
                    ph = {"guid": self.g(tid) + ":" + kind, "type": kind, "buildFiles": [], "runOnlyForDeploymentPostprocessing": "false"}; phases.append(ph)
                for r in refs: ph["buildFiles"].append({"guid": r + ":B", "fileReference": r})
        pt["buildPhases"] = phases
        pt["dependencies"] = [{"guid": x} for x in dict.fromkeys(deps)]
        return pt

    def pif(self, packages, failed):
        targets = []
        for t in self.root["targets"]:
            try: targets.append(self.target(t, packages))
            except SystemExit as e: failed[self.g(t)] = str(e)  # only an error when the built target needs it (build_pif)
        configs = self.configs(self.root["buildConfigurationList"])  # before extra_refs is read: a project xcconfig in a synchronized folder is one (4.INIX-554, NetNewsWire)
        tree = self.ref(self.root["mainGroup"])
        tree.update(sourceTree="<absolute>", path=os.path.join(self.p.dir, self.root.get("projectDirPath", "")))
        tree["children"] = tree["children"] + self.extra_refs
        proj = {"guid": self.key, "path": self.path, "targets": [t["guid"] for t in targets], "groupTree": tree,
                "buildConfigurations": configs, "developmentRegion": self.root.get("developmentRegion", "en"),
                "defaultConfigurationName": self.o[self.root["buildConfigurationList"]].get("defaultConfigurationName", "Release"),
                "knownRegions": self.root.get("knownRegions", [])}
        return [{"type": "project", "signature": self.key, "contents": proj}] + [{"type": "target", "signature": t["guid"], "contents": t} for t in targets]


WRAPPER = "INIXPackages"  # the root package corpus_build.py writes so that SwiftPM resolves the project's packages; it is not built


XCODE_PACKAGE_DEVICE_FAMILY = "1,2,3,4,6,7"


def package_objects(pif_objects):
    """The projects and targets of a SwiftPM-written PIF (`manifest.pif`) without the wrapper root package and SwiftPM's aggregate project,
    and name -> guid of each `packageProduct` target (SwiftPM names it `<product>-product`), the target Xcode links a package product through.
    A `.dynamic` library product is a `standard` target of product type library.dynamic with the same name (4.INIX-554, NetNewsWire's modules)."""
    keep = [o for o in pif_objects if o["type"] == "project" and o["contents"].get("projectName") != WRAPPER and o["contents"]["guid"] != "AGGREGATE"]
    # 10.INIX-754: Xcode's own package PIF (Mac oracle 43668282953, PIFCache project/PACKAGE@v12_*) sets TARGETED_DEVICE_FAMILY "1,2,3,4,6,7"
    # on every package project; SwiftPM's sets it to "". A package's resource bundle on iOS then had no UIDeviceFamily (Xcode: [1, 2])
    for o in keep:
        for c in o["contents"].get("buildConfigurations", []):
            bs = c.setdefault("buildSettings", {})
            if not bs.get("TARGETED_DEVICE_FAMILY"): bs["TARGETED_DEVICE_FAMILY"] = XCODE_PACKAGE_DEVICE_FAMILY
    sigs = {t for o in keep for t in o["contents"]["targets"]}
    objs = keep + [o for o in pif_objects if o["type"] == "target" and o["signature"] in sigs]
    return objs, {o["contents"]["name"][:-len("-product")]: o["contents"]["guid"] for o in objs
                  if o["type"] == "target" and o["contents"]["name"].endswith("-product") and (o["contents"].get("type") == "packageProduct" or
                      o["contents"].get("productTypeIdentifier") in ("com.apple.product-type.library.dynamic", "com.apple.product-type.framework"))}


def workspace_projects(xcworkspace):
    """The .xcodeproj paths a workspace lists (FileRef locations group:, container: and absolute:, inside nested Groups)."""
    import xml.etree.ElementTree as ET
    base = os.path.dirname(os.path.abspath(xcworkspace)); out = []
    def walk(el, d):
        for c in el:
            kind, _, rel = c.get("location", "").partition(":")
            p = rel if kind == "absolute" else os.path.join(d if kind == "group" else base, rel)
            if c.tag == "Group": walk(c, p)
            elif c.tag == "FileRef" and rel.endswith(".xcodeproj"): out.append(os.path.normpath(p))
    walk(ET.parse(os.path.join(xcworkspace, "contents.xcworkspacedata")).getroot(), base)
    return out


def implicit_products(ws, sdk=None):
    """Xcode's implicit dependencies in a workspace: a BUILT_PRODUCTS_DIR file reference with no explicit producer resolves to the one
    target of the workspace whose product has that file name. With two or more, only the targets that build for SDK count (Alamofire's
    iOS, macOS, tvOS, watchOS and visionOS framework targets all make Alamofire.framework); still two or more: left alone."""
    sdks = {}
    def builds_for(pr, tid):
        if pr.path not in sdks: sdks[pr.path] = {t["name"]: {x for c in t["resolved"].values() for x in c} for t in pr.p.targets()}
        return sdk in sdks[pr.path].get(pr.o[tid]["name"], ())
    by_name = {}
    for pr in ws.projects.values():
        for tid in pr.root["targets"]:
            ref = pr.o[tid].get("productReference")
            if ref: by_name.setdefault(os.path.basename(pr.o[ref].get("path", "")), []).append((pr, tid))
    for pr in ws.projects.values():
        for oid, ob in pr.o.items():
            if ob.get("isa") == "PBXFileReference" and ob.get("sourceTree") == "BUILT_PRODUCTS_DIR" and oid not in pr.refs:
                hits = by_name.get(os.path.basename(ob.get("path", "")), [])
                if len(hits) > 1 and sdk: hits = [h for h in hits if builds_for(*h)]
                if len(hits) == 1: pr.refs[oid] = hits[0]


# 3.INIX-567: Xcode 26 and 27 refuse an ad hoc (CODE_SIGN_IDENTITY=-) watchOS device build of every app and app extension, Debug and Release, with
# or without CODE_SIGN_INJECT_BASE_ENTITLEMENTS (oracle567.sh section B, runs 41010549765 and 41010552789). The message follows the target's own
# CODE_SIGN_STYLE: Automatic (the default) asks for a development certificate, Manual for a provisioning profile. Linux refuses the same builds.
# iOS, tvOS and visionOS device builds are refused by Xcode too (DevFam cells) but stay ad hoc signed here: that change is not in this row.
SIGNED_PRODUCTS = ("com.apple.product-type.application", "com.apple.product-type.app-extension", "com.apple.product-type.watchkit2-extension",
                   "com.apple.product-type.application.watchapp2", "com.apple.product-type.application.watchapp2-container", "com.apple.product-type.extensionkit-extension")
ADHOC_MSG = {"Automatic": '"{}" has entitlements that require signing with a development certificate. Enable development signing in the Signing & Capabilities editor.',
             "Manual": '"{}" requires a provisioning profile. Enable development signing and select a provisioning profile in the Signing & Capabilities editor.'}


def adhoc_device_refusal(objs, need, sdk, identity, over, config="Debug"):
    if sdk != "watchos" or identity != "-" or over.get("CODE_SIGNING_ALLOWED", "YES") == "NO": return
    proj_style = {}
    for o in objs:
        if o["type"] == "project":
            for c in o["contents"].get("buildConfigurations", []):
                if c["name"] == config:
                    for tg in o["contents"].get("targets", []): proj_style[tg] = c["buildSettings"].get("CODE_SIGN_STYLE")
    msgs = []
    for o in objs:
        t = o["contents"]
        if o["type"] != "target" or t["guid"] not in need or t.get("productTypeIdentifier") not in SIGNED_PRODUCTS: continue
        own = next((c["buildSettings"].get("CODE_SIGN_STYLE") for c in t.get("buildConfigurations", []) if c["name"] == config), None)
        style = own or proj_style.get(o["signature"]) or "Automatic"
        msgs.append(ADHOC_MSG.get(style, ADHOC_MSG["Automatic"]).format(t["name"]))
    if msgs: refuse("an ad hoc watchOS device build, as Xcode refuses it: " + " | ".join(sorted(msgs)))


_xcworkspace_projects = workspace_projects  # build_pif's workspace_projects argument (3.INIX-570) shadows the name


def workspace_projects(xcworkspace):
    """The .xcodeproj paths a workspace lists (FileRef locations group:, container: and absolute:, inside nested Groups)."""
    import xml.etree.ElementTree as ET
    base = os.path.dirname(os.path.abspath(xcworkspace)); out = []
    def walk(el, d):
        for c in el:
            kind, _, rel = c.get("location", "").partition(":")
            p = rel if kind == "absolute" else os.path.join(d if kind == "group" else base, rel)
            if c.tag == "Group": walk(c, p)
            elif c.tag == "FileRef" and rel.endswith(".xcodeproj"): out.append(os.path.normpath(p))
    walk(ET.parse(os.path.join(xcworkspace, "contents.xcworkspacedata")).getroot(), base)
    return out


def implicit_products(ws, sdk=None):
    """Xcode's implicit dependencies in a workspace: a BUILT_PRODUCTS_DIR file reference with no explicit producer resolves to the one
    target of the workspace whose product has that file name. With two or more, only the targets that build for SDK count (Alamofire's
    iOS, macOS, tvOS, watchOS and visionOS framework targets all make Alamofire.framework); still two or more: left alone."""
    sdks = {}
    def builds_for(pr, tid):
        if pr.path not in sdks: sdks[pr.path] = {t["name"]: {x for c in t["resolved"].values() for x in c} for t in pr.p.targets()}
        return sdk in sdks[pr.path].get(pr.o[tid]["name"], ())
    by_name = {}
    for pr in ws.projects.values():
        for tid in pr.root["targets"]:
            ref = pr.o[tid].get("productReference")
            if ref: by_name.setdefault(os.path.basename(pr.o[ref].get("path", "")), []).append((pr, tid))
    for pr in ws.projects.values():
        for oid, ob in pr.o.items():
            if ob.get("isa") == "PBXFileReference" and ob.get("sourceTree") == "BUILT_PRODUCTS_DIR" and oid not in pr.refs:
                hits = by_name.get(os.path.basename(ob.get("path", "")), [])
                if len(hits) > 1 and sdk: hits = [h for h in hits if builds_for(*h)]
                if len(hits) == 1: pr.refs[oid] = hits[0]


# 3.INIX-567: Xcode 26 and 27 refuse an ad hoc (CODE_SIGN_IDENTITY=-) watchOS device build of every app and app extension, Debug and Release, with
# or without CODE_SIGN_INJECT_BASE_ENTITLEMENTS (oracle567.sh section B, runs 41010549765 and 41010552789). The message follows the target's own
# CODE_SIGN_STYLE: Automatic (the default) asks for a development certificate, Manual for a provisioning profile. Linux refuses the same builds.
# iOS, tvOS and visionOS device builds are refused by Xcode too (DevFam cells) but stay ad hoc signed here: that change is not in this row.
SIGNED_PRODUCTS = ("com.apple.product-type.application", "com.apple.product-type.app-extension", "com.apple.product-type.watchkit2-extension",
                   "com.apple.product-type.application.watchapp2", "com.apple.product-type.application.watchapp2-container", "com.apple.product-type.extensionkit-extension")
ADHOC_MSG = {"Automatic": '"{}" has entitlements that require signing with a development certificate. Enable development signing in the Signing & Capabilities editor.',
             "Manual": '"{}" requires a provisioning profile. Enable development signing and select a provisioning profile in the Signing & Capabilities editor.'}


def adhoc_device_refusal(objs, need, sdk, identity, over, config="Debug"):
    if sdk != "watchos" or identity != "-" or over.get("CODE_SIGNING_ALLOWED", "YES") == "NO": return
    proj_style = {}
    for o in objs:
        if o["type"] == "project":
            for c in o["contents"].get("buildConfigurations", []):
                if c["name"] == config:
                    for tg in o["contents"].get("targets", []): proj_style[tg] = c["buildSettings"].get("CODE_SIGN_STYLE")
    msgs = []
    for o in objs:
        t = o["contents"]
        if o["type"] != "target" or t["guid"] not in need or t.get("productTypeIdentifier") not in SIGNED_PRODUCTS: continue
        own = next((c["buildSettings"].get("CODE_SIGN_STYLE") for c in t.get("buildConfigurations", []) if c["name"] == config), None)
        style = own or proj_style.get(o["signature"]) or "Automatic"
        msgs.append(ADHOC_MSG.get(style, ADHOC_MSG["Automatic"]).format(t["name"]))
    if msgs: refuse("an ad hoc watchOS device build, as Xcode refuses it: " + " | ".join(sorted(msgs)))


_xcworkspace_projects = workspace_projects  # build_pif's workspace_projects argument (3.INIX-570) shadows the name


def xcode26_launch_screen(ws, objs, config, sdk, gen_dir):
    """3.INIX-568, the Xcode 26 lane: Xcode 26.0 (17A324) writes INFOPLIST_KEY_UILaunchScreen_Generation = YES as the nested dictionary
    `UILaunchScreen = {UILaunchScreen = {}}` (oracle runs 40974299627 and the 3.INIX-568 run); the Swift Build of this toolchain (Xcode 27 line) writes
    `UILaunchScreen = {}`, as Xcode 27.0 does. For every target that generates its Info.plist with that key, generation of the key is turned off and
    INFOPLIST_FILE points at GEN_DIR/<target>-<config>.plist: the target's own Info.plist file (if any) plus the nested key. Swift Build merges the
    other generated keys into it as before. Returns notes, one per target changed or left as it was (with the reason)."""
    import plistlib
    notes, by_guid = [], {o["contents"]["guid"]: o["contents"] for o in objs if o["type"] == "target"}
    for pr in ws.projects.values():
        for tg in pr.p.targets():
            pt = by_guid.get(pr.g(tg["id"])); r = tg["resolved"].get(config, {})
            st = (r.get(sdk) or next(iter(r.values()), {"settings": {}}))["settings"]
            if pt is None or st.get("GENERATE_INFOPLIST_FILE") != "YES" or st.get("INFOPLIST_KEY_UILaunchScreen_Generation") != "YES": continue
            src = st.get("INFOPLIST_FILE", "")
            if "$" in src: notes.append(f"{tg['name']}: INFOPLIST_FILE {src!r} has a setting reference; UILaunchScreen left as Xcode 27 writes it"); continue
            base = plistlib.load(open(os.path.join(pr.p.dir, src), "rb")) if src else {}
            if "UILaunchScreen" in base: notes.append(f"{tg['name']}: its Info.plist file sets UILaunchScreen; left as it is"); continue
            os.makedirs(gen_dir, exist_ok=True); out = os.path.join(gen_dir, f"{tg['name']}-{config}.plist")
            plistlib.dump(dict(base, UILaunchScreen={"UILaunchScreen": {}}), open(out, "wb"))
            for c in pt["buildConfigurations"]:
                if c["name"] == config: c["buildSettings"].update(INFOPLIST_KEY_UILaunchScreen_Generation="NO", INFOPLIST_FILE=out)
            notes.append(f"{tg['name']}: UILaunchScreen nested as Xcode 26.0 writes it")
    return notes


def unsigned_where_empty(objs, sdk):
    """10.INIX-794: Xcode does not sign a target whose CODE_SIGN_IDENTITY is empty (CocoaPods pod targets set CODE_SIGN_IDENTITY[sdk=iphoneos*] = ""), but
    build_pif's global CODE_SIGN_IDENTITY override would sign it. Each target configuration that sets the identity to an empty value, plain or with
    conditions that this build matches (sdk patterns against `sdk`, any arch pattern that matches arm64 or arm64_32), gets a plain
    CODE_SIGNING_ALLOWED = NO, unless it sets that key itself. A plain key, because Swift Build signed a pod target with
    CODE_SIGNING_ALLOWED[sdk=iphoneos*] = NO. Other conditions (config, variant) are not matched here: the target is left as it was. Device builds
    only: a simulator build is left as it was (Xcode's choice there was not measured). Only the target's own settings are read, not its xcconfig.
    Returns the target names changed."""
    if sdk.endswith("simulator"): return []
    def matches(conds):  # "[sdk=iphoneos*][arch=*]" -> True when every condition holds for this build
        parts = conds[1:-1].split("][") if conds else []
        for p in parts:
            key, _, pat = p.partition("=")
            if key == "sdk" and fnmatch.fnmatchcase(sdk, pat): continue
            if key == "arch" and any(fnmatch.fnmatchcase(a, pat) for a in ("arm64", "arm64_32")): continue
            return False
        return True
    out = set()
    for o in objs:
        if o["type"] != "target": continue
        for c in o["contents"].get("buildConfigurations", []):
            bs = c.get("buildSettings", {})
            for k, v in list(bs.items()):
                if (k == "CODE_SIGN_IDENTITY" or k.startswith("CODE_SIGN_IDENTITY[")) and isinstance(v, str) and not v.strip() \
                        and matches(k[len("CODE_SIGN_IDENTITY"):]) and "CODE_SIGNING_ALLOWED" not in bs:
                    bs["CODE_SIGNING_ALLOWED"] = "NO"; out.add(o["contents"]["name"])
    return sorted(out)


def build_pif(xcodeproj, target, sdk, identity, extra=(), packages_pif=None, xcode_major=None, config="Debug", gen_dir=None, workspace_projects=(), workspace=None):
    ws = type("Ws", (), {})(); ws.projects = {}
    main = Proj(ws, xcodeproj)
    ws.siblings = set()
    for sib in workspace_projects:  # 3.INIX-570: the other projects of the workspace, for implicit dependencies
        sib = os.path.abspath(sib)
        if sib == main.path: continue
        if not os.path.isfile(os.path.join(sib, "project.pbxproj")): refuse(f"workspace project {sib} is not there")
        ws.siblings.add(sib)
        if sib not in ws.projects: Proj(ws, sib)
    if workspace:  # 3.INIX-567: the projects an .xcworkspace lists, and Xcode's implicit dependencies between them
        listed = _xcworkspace_projects(workspace)
        if main.path not in [os.path.abspath(x) for x in listed]: refuse(f"{xcodeproj} is not in workspace {workspace}")
        for x in listed:
            x = os.path.abspath(x)
            if x not in ws.projects:
                if not os.path.isfile(os.path.join(x, "project.pbxproj")): refuse(f"workspace project {x} is not there")
                Proj(ws, x)
        implicit_products(ws, sdk)
    t = next((tid for tid in main.root["targets"] if main.o[tid]["name"] == target), None)
    if t is None: refuse(f"no target {target} in {xcodeproj}")
    pkg, prods = package_objects(json.load(open(packages_pif))) if packages_pif else ([], {})
    objs, failed = [], {}
    for pr in list(ws.projects.values()): objs += pr.pif(prods, failed)
    deps = {o["contents"]["guid"]: [d["guid"] for d in o["contents"].get("dependencies", [])] for o in objs if o["type"] == "target"}
    need, todo = set(), [main.g(t)]
    while todo:
        g = todo.pop()
        if g in failed: raise SystemExit(failed[g])
        if g not in need: need.add(g); todo += deps.get(g, [])
    pkg_projects = [o["signature"] for o in pkg if o["type"] == "project"]
    objs += pkg
    # package targets run their tools in the workspace's folder, so it must exist: the project's own folder
    ws_obj = {"guid": "W1", "name": target, "path": os.path.join(main.p.dir, "contents.xcworkspacedata"),
              "projects": [p.key for p in ws.projects.values()] + pkg_projects}
    # what Xcode's identity would have been, for the record (ingest.py resolves the project's own value)
    plan = ingest.Project(main.path, []); tg = next(x for x in plan.targets() if x["name"] == target)
    cfg = tg["resolved"].get("Debug", {}).get(sdk) or next(iter(tg["resolved"].get("Debug", {}).values()), {"settings": {}})
    note = f"CODE_SIGN_IDENTITY {cfg['settings'].get('CODE_SIGN_IDENTITY')!r} replaced by {identity!r}; {len(ws.projects)} project(s), {sum(o['type'] == 'target' for o in objs)} target(s)"
    if xcode_major == 26: note += "; Xcode 26 lane: " + ("; ".join(xcode26_launch_screen(ws, objs, config, sdk, gen_dir)) or "no generated UILaunchScreen")
    elif xcode_major not in (None, 27): refuse(f"no Xcode {xcode_major} lane (lanes: 26, 27)")
    over = dict(DEFAULTS, SDKROOT=sdk, CODE_SIGN_IDENTITY=identity, ARCHS="arm64_32" if sdk == "watchos" else "arm64")
    # 10.INIX-799: actool's --compress-pngs follows the project's own value (ASSETCATALOG_COMPILER_COMPRESS_PNGS, else COMPRESS_PNG_FILES, else YES as in CopyPNGFile.xcspec), not the NO above
    cp = cfg["settings"].get("ASSETCATALOG_COMPILER_COMPRESS_PNGS") or cfg["settings"].get("COMPRESS_PNG_FILES") or "YES"
    over["ASSETCATALOG_COMPILER_COMPRESS_PNGS"] = "NO" if str(cp).strip().upper() == "NO" else "YES"
    over.update(kv.split("=", 1) for kv in extra)
    adhoc_device_refusal(objs, need, sdk, identity, over, config)
    if (us := unsigned_where_empty(objs, sdk)): note += f"; not signed (empty CODE_SIGN_IDENTITY, as Xcode): {', '.join(us)}"
    known = set()
    def guids(n):
        if isinstance(n, dict): known.add(n.get("guid")); [guids(x) for x in n.get("children", [])]
    for o in objs:
        if o["type"] == "project": guids(o["contents"].get("groupTree"))
    for o in objs:  # 4.INIX-554: a base configuration that names no file reference is silently ignored by Swift Build
        for c in (o["contents"].get("buildConfigurations", []) if o["type"] in ("project", "target") else []):
            ref = c.get("baseConfigurationFileReference")
            if ref and not ref.startswith("PACKAGE") and ref not in known: refuse(f"xcconfig reference {ref} of {o['contents'].get('name') or o['contents']['guid']} is not in the group tree (a file reference that no group lists in its children; Xcode and Swift Build cannot resolve it, so add it to the project's main group)")
    return [{"type": "workspace", "signature": "W1", "contents": ws_obj}] + objs, note, over, main.g(t)


def xcode_version(plist):
    """3.INIX-567: XCODE_VERSION_MAJOR, _MINOR, _ACTUAL and XCODE_PRODUCT_BUILD_VERSION of the Xcode whose SDKs the build uses, as Swift Build computes them
    from Xcode's version.plist. Swift Build on Linux has no Xcode developer path and takes 99.99.99 (9900), so a project setting such as Alamofire's
    $(WATCHOS_DEPLOYMENT_TARGET_XCODE_$(XCODE_VERSION_MAJOR)) came out empty and the SDK version (26.0) was used. Set from $XCODE_VERSION_PLIST."""
    v = plistlib.load(open(plist, "rb"))
    maj, mnr, pat = (list(map(int, v["CFBundleShortVersionString"].split("."))) + [0, 0])[:3]
    return {"XCODE_VERSION_MAJOR": f"{maj * 100:04d}", "XCODE_VERSION_MINOR": f"{maj * 100 + mnr * 10:04d}", "XCODE_VERSION_ACTUAL": f"{maj * 100 + mnr * 10 + pat:04d}",
            "XCODE_PRODUCT_BUILD_VERSION": v["ProductBuildVersion"],
            # Xcode 26.0 only warns about a deployment target below the SDK's range and builds; Xcode 27.0 stops on it (oracle567.sh section F, runs
            # 41019774109 and 41019778898; 3.INIX-537 section 5). Swift Build's own default is the error.
            **({"__DIAGNOSE_INVALID_DEPLOYMENT_TARGET_AS_ERROR": "NO"} if maj < 27 else {})}


def appkit_driver(pif, guid, out):
    """Give only the UI test bundle a Swift driver. Do not change the app or its project."""
    target = next(o["contents"] for o in pif if o["type"] == "target" and o["contents"]["guid"] == guid)
    if target.get("productTypeIdentifier") != "com.apple.product-type.bundle.ui-testing":
        return
    project = next(o["contents"] for o in pif if o["type"] == "project" and guid in o["contents"]["targets"])
    sources = next((p for p in target["buildPhases"] if p["type"] == "com.apple.buildphase.sources"), None)
    if not sources or not sources["buildFiles"]:
        refuse("expected sources in macOS UI test target " + target["name"])
    # The generated PIF directory is visible to Swift Build inside the sandbox.
    path = os.path.abspath(os.path.join(out, "InixAppKitDriver.swift"))
    shutil.copyfile(os.path.join(HERE, "..", "darwinuser", "macui", "AppKitDriver.swift"), path)
    ref = guid + ":AppKitDriver"
    project["groupTree"]["children"].append({"guid": ref, "type": "file", "fileType": EXT_TYPE[".swift"],
                                              "sourceTree": "<absolute>", "path": path})
    sources["buildFiles"].append({"guid": ref + ":B", "fileReference": ref})


def write(out, a):
    sdk = TRIPLE_SDK.get(a.triple) or refuse(f"no platform for triple {a.triple}")
    os.makedirs(out, exist_ok=True)
    pif, note, over, guid = build_pif(a.project, a.target, sdk, a.identity, a.setting, a.packages, int(a.xcode_major) if a.xcode_major else None, a.config,
                                      os.path.join(out, "xcode26-infoplist"), a.workspace_project, a.workspace)
    if sdk == "macosx" and over.get("USES_XCTRUNNER") == "NO":
        appkit_driver(pif, guid, out)
    json.dump(pif, open(os.path.join(out, "pif.json"), "w"), indent=1)
    p = app_pif.params(a.sdk_manifest, a.triple, a.host_swift_bin)
    p["configurationName"] = a.config
    if a.action == "install":
        # 10.INIX-743: `xcodebuild archive` is Swift Build's install action; Xcode strips the installed product there (STRIP_INSTALLED_PRODUCT's default, YES)
        p["action"] = "install"; p["overrides"]["synthesized"]["table"].pop("STRIP_INSTALLED_PRODUCT", None)
    p["activeRunDestination"]["targetArchitecture"] = over["ARCHS"]
    # 10.INIX-754: ARCHS for the build's own SDK only. A package's build tool plugin tool (SwiftProtobuf's protoc-gen-swift) is a host target
    # (linux); with ARCHS=arm64 for every target Swift Build set it up as Debug-linux-multiple_archs and did not build it for the host, as
    # Xcode does (a host tool of a plugin is built for the Mac). The run destination keeps the architecture.
    if "ARCHS" in over and "[" not in "".join(over): over = {("ARCHS[sdk=%s*]" % sdk if k == "ARCHS" else k): v for k, v in over.items()}
    if os.environ.get("XCODE_VERSION_PLIST"): over = {**xcode_version(os.environ["XCODE_VERSION_PLIST"]), **over}
    p["overrides"]["synthesized"]["table"].update(over)
    json.dump(p, open(os.path.join(out, "params.json"), "w"), indent=1)
    print("to_pif: " + note)


def self_test():
    assert not {"LINKER_DRIVER", "CLANG_CXX_LIBRARY"} & set(DEFAULTS), "3.INIX-557: Apple clang is the linker driver, as in Xcode"
    fx = os.path.join(HERE, "..", "..", "examples", "xcodeproj-ios-app", "App.xcodeproj")
    for sdk in ("iphoneos", "iphonesimulator"):
        pif, note, over, tguid = build_pif(fx, "ResApp", sdk, "-")
        t = next(o["contents"] for o in pif if o["type"] == "target")
        assert over["ASSETCATALOG_COMPILER_COMPRESS_PNGS"] == "YES" and over["COMPRESS_PNG_FILES"] == "NO", over  # 10.INIX-799
        assert "LINKER_DRIVER" not in over and over["SDKROOT"] == sdk and over["CODE_SIGN_IDENTITY"] == "-" and ("'iPhone Developer'" in note) == (sdk == "iphoneos"), note
        assert [c["name"] for c in t["buildConfigurations"]] == ["Debug", "Release"] and t["guid"] == tguid
        proj = next(o["contents"] for o in pif if o["type"] == "project")
        assert proj["buildConfigurations"][0]["buildSettings"]["SDKROOT"] == "iphoneos" and t["buildConfigurations"][0]["baseConfigurationFileReference"]
        assert [p["type"].rsplit(".", 1)[1] for p in t["buildPhases"]] == ["sources", "frameworks", "resources"] and [len(p["buildFiles"]) for p in t["buildPhases"]] == [1, 0, 3]
    wx = os.path.join(HERE, "..", "..", "examples", "xcodeproj-watch", "Watch.xcodeproj")  # 3.INIX-567: Xcode's ad hoc watchOS device refusal
    try: build_pif(wx, "WatchApp", "watchos", "-"); raise AssertionError("expected refusal")
    except SystemExit as e: assert str(e).count("has entitlements that require signing with a development certificate") == 2 and '"WatchExt"' in str(e), e
    build_pif(wx, "WatchApp", "watchos", "-", ["CODE_SIGNING_ALLOWED=NO"]); build_pif(wx, "WatchApp", "watchsimulator", "-")
    try: build_pif(os.path.join(HERE, "..", "..", "examples", "xcodeproj-devfam", "DevFam.xcodeproj"), "DevFam", "watchos", "-"); raise AssertionError("expected refusal")
    except SystemExit as e: assert '"DevFam" requires a provisioning profile.' in str(e), e
    try: build_pif(fx, "Missing", "iphoneos", "-"); raise AssertionError("expected refusal")
    except SystemExit as e: assert "no target" in str(e)
    mx = os.path.join(HERE, "..", "..", "examples", "xcodeproj-multi", "Multi.xcodeproj")  # app + framework + extension + synchronized folder + Run Script
    pif, note, over, tguid = build_pif(mx, "MultiApp", "iphonesimulator", "-")
    ts = {o["contents"]["name"]: o["contents"] for o in pif if o["type"] == "target"}
    app = ts["MultiApp"]
    assert sorted(ts) == ["MultiApp", "MultiExt", "MultiKit"] and {d["guid"] for d in app["dependencies"]} == {ts["MultiKit"]["guid"], ts["MultiExt"]["guid"]}
    kinds = {p["type"].rsplit(".", 1)[1]: p for p in app["buildPhases"] if p["type"] != "com.apple.buildphase.copy-files"}
    embeds = [p for p in app["buildPhases"] if p["type"] == "com.apple.buildphase.copy-files"]
    assert sorted(p["destinationSubfolder"] for p in embeds) == ["$(FRAMEWORKS_FOLDER_PATH)", "$(PLUGINS_FOLDER_PATH)"]
    assert [[(b["targetReference"], b["codeSignOnCopy"]) for b in p["buildFiles"]] for p in embeds] == [[(ts["MultiKit"]["guid"], "true")], [(ts["MultiExt"]["guid"], "false")]]
    assert kinds["frameworks"]["buildFiles"][0]["targetReference"] == ts["MultiKit"]["guid"] and "Run Script" == kinds["shell-script"]["name"]
    files = {r["guid"]: r["path"] for o in pif if o["type"] == "project" for r in o["contents"]["groupTree"]["children"] if r.get("sourceTree") == "<absolute>"}
    kit_srcs = sorted(os.path.basename(files[b["fileReference"]]) for p in ts["MultiKit"]["buildPhases"] if p["type"].endswith("sources") for b in p["buildFiles"])
    assert kit_srcs == ["Greeting.swift"], kit_srcs  # Excluded.swift is a membership exception, README.md is never a member
    try: build_pif(os.path.join(HERE, "..", "..", "examples", "xcodeproj-multi", "Multi.xcodeproj"), "MultiPkgApp", "iphonesimulator", "-"); raise AssertionError("expected refusal")
    except SystemExit as e: assert "no --packages PIF" in str(e), e
    with tempfile.TemporaryDirectory() as tmp:
        pk = os.path.join(tmp, "pkg.json")
        json.dump([{"type": "project", "signature": "s1", "contents": {"guid": "PACKAGE:X", "projectName": "X", "targets": ["s2"]}},
                   {"type": "target", "signature": "s2", "contents": {"guid": "PACKAGE-PRODUCT:Greeter", "name": "Greeter-product", "type": "packageProduct"}},
                   {"type": "project", "signature": "s3", "contents": {"guid": "PACKAGE:w", "projectName": WRAPPER, "targets": ["s4"]}},
                   {"type": "target", "signature": "s4", "contents": {"guid": "PACKAGE-TARGET:W", "name": WRAPPER, "type": "standard"}}], open(pk, "w"))
        pif, *_ = build_pif(mx, "MultiPkgApp", "iphonesimulator", "-", packages_pif=pk)
        t = next(o["contents"] for o in pif if o["type"] == "target" and o["contents"]["name"] == "MultiPkgApp")
        assert {"guid": "PACKAGE-PRODUCT:Greeter"} in t["dependencies"] and pif[0]["contents"]["projects"][-1] == "s1" and not any(o["signature"] in ("s3", "s4") for o in pif)
    with tempfile.TemporaryDirectory() as tmp:  # 3.INIX-567: Xcode version settings as Swift Build derives them
        vp = os.path.join(tmp, "version.plist"); plistlib.dump({"CFBundleShortVersionString": "26.1.1", "ProductBuildVersion": "17B200"}, open(vp, "wb"))
        assert xcode_version(vp) == {"XCODE_VERSION_MAJOR": "2600", "XCODE_VERSION_MINOR": "2610", "XCODE_VERSION_ACTUAL": "2611", "XCODE_PRODUCT_BUILD_VERSION": "17B200",
                                     "__DIAGNOSE_INVALID_DEPLOYMENT_TARGET_AS_ERROR": "NO"}
        plistlib.dump({"CFBundleShortVersionString": "27.0", "ProductBuildVersion": "27A266a"}, open(vp, "wb"))
        assert "__DIAGNOSE_INVALID_DEPLOYMENT_TARGET_AS_ERROR" not in xcode_version(vp)
    # 4.INIX-554: a .dynamic library product is a standard target named <product>-product; a plain package target is not a product
    _, prods = package_objects([{"type": "project", "signature": "p", "contents": {"guid": "PACKAGE:R", "projectName": "R", "targets": ["a", "b", "c"]}},
                                {"type": "target", "signature": "a", "contents": {"guid": "PACKAGE-PRODUCT:R", "name": "RSParser-product", "type": "standard",
                                                                                 "productTypeIdentifier": "com.apple.product-type.library.dynamic"}},
                                {"type": "target", "signature": "b", "contents": {"guid": "PACKAGE-TARGET:R", "name": "RSParser", "type": "standard",
                                                                                 "productTypeIdentifier": "com.apple.product-type.objfile"}},
                                {"type": "target", "signature": "c", "contents": {"guid": "PACKAGE-PRODUCT:T", "name": "RTests-product", "type": "aggregate"}}])
    assert prods == {"RSParser": "PACKAGE-PRODUCT:R"}, prods
    # 10.INIX-794: a target whose own configuration sets CODE_SIGN_IDENTITY (or a [sdk=...] form of it) to "" is not signed, as Xcode does not sign it
    # (CocoaPods pod targets: CODE_SIGN_IDENTITY[sdk=iphoneos*] = ""); the global CODE_SIGN_IDENTITY=- override would sign it; simulator builds unchanged.
    # The condition is matched here against the build's SDK and the key written is plain CODE_SIGNING_ALLOWED: Swift Build signed a pod target that had
    # CODE_SIGNING_ALLOWED[sdk=iphoneos*] = NO (10.INIX-794 pod probe), and did not sign the app target that had a plain CODE_SIGNING_ALLOWED = NO
    objs = [{"type": "target", "contents": {"name": "Pod", "buildConfigurations": [{"name": "Debug", "buildSettings": {"CODE_SIGN_IDENTITY[sdk=iphoneos*]": "", "CODE_SIGN_IDENTITY[sdk=macosx*]": "-"}}]}},
            {"type": "target", "contents": {"name": "Plain", "buildConfigurations": [{"name": "Debug", "buildSettings": {"CODE_SIGN_IDENTITY": " "}}]}},
            {"type": "target", "contents": {"name": "App", "buildConfigurations": [{"name": "Debug", "buildSettings": {"CODE_SIGN_IDENTITY": "Apple Development", "CODE_SIGNING_ALLOWED": "YES"}}]}},
            {"type": "target", "contents": {"name": "Own", "buildConfigurations": [{"name": "Debug", "buildSettings": {"CODE_SIGN_IDENTITY[sdk=iphoneos*]": "", "CODE_SIGNING_ALLOWED": "YES"}}]}},
            {"type": "target", "contents": {"name": "Watch", "buildConfigurations": [{"name": "Debug", "buildSettings": {"CODE_SIGN_IDENTITY[sdk=watchos*]": ""}}]}},
            {"type": "target", "contents": {"name": "Arch", "buildConfigurations": [{"name": "Debug", "buildSettings": {"CODE_SIGN_IDENTITY[sdk=iphoneos*][arch=*]": ""}}]}},
            {"type": "target", "contents": {"name": "Cfg", "buildConfigurations": [{"name": "Debug", "buildSettings": {"CODE_SIGN_IDENTITY[config=Debug]": ""}}]}},
            {"type": "project", "contents": {"buildConfigurations": [{"name": "Debug", "buildSettings": {"CODE_SIGN_IDENTITY": ""}}]}}]
    sim = json.loads(json.dumps(objs)); assert unsigned_where_empty(sim, "iphoneos" + "simulator") == [] and sim == objs
    assert unsigned_where_empty(objs, "iphoneos") == ["Arch", "Plain", "Pod"]
    tb = {o["contents"]["name"]: o["contents"]["buildConfigurations"][0]["buildSettings"] for o in objs if o["type"] == "target"}
    assert tb["Pod"] == {"CODE_SIGN_IDENTITY[sdk=iphoneos*]": "", "CODE_SIGN_IDENTITY[sdk=macosx*]": "-", "CODE_SIGNING_ALLOWED": "NO"}, tb["Pod"]
    assert tb["Plain"]["CODE_SIGNING_ALLOWED"] == "NO" and tb["App"]["CODE_SIGNING_ALLOWED"] == "YES" and "CODE_SIGNING_ALLOWED" not in objs[-1]["contents"]["buildConfigurations"][0]["buildSettings"]
    assert tb["Own"]["CODE_SIGNING_ALLOWED"] == "YES" and tb["Arch"]["CODE_SIGNING_ALLOWED"] == "NO" and "CODE_SIGNING_ALLOWED" not in tb["Watch"] and "CODE_SIGNING_ALLOWED" not in tb["Cfg"]
    assert unsigned_where_empty(json.loads(json.dumps(objs[4:5])), "watchos") == ["Watch"]
    # 10.830 (orphan xcconfig): an xcconfig file reference that no group lists resolves from the project folder; a missing file is still refused.
    ox = os.path.join(HERE, "..", "..", "examples", "xcodeproj-orphan-xcconfig")
    def orphan(tmp, edit=lambda t: t, drop_file=False):
        shutil.copytree(ox, os.path.join(tmp, "o")); pb = os.path.join(tmp, "o", "Orphan.xcodeproj", "project.pbxproj")
        txt = open(pb).read(); open(pb, "w").write(edit(txt))
        if drop_file: os.remove(os.path.join(tmp, "o", "Orphan.xcconfig"))
        return build_pif(os.path.join(tmp, "o", "Orphan.xcodeproj"), "Orphan", "iphonesimulator", "-")[0]
    def bases(pif): return [c["baseConfigurationFileReference"] for o in pif if o["type"] == "target" for c in o["contents"]["buildConfigurations"]]
    with tempfile.TemporaryDirectory() as tmp:
        pif = orphan(tmp); b = bases(pif); assert len(b) == 2 and b[0] == b[1] and b[0].startswith("P0:F"), b
        ref = next(r for o in pif if o["type"] == "project" for r in o["contents"]["groupTree"]["children"] if r["guid"] == b[0])
        assert ref["sourceTree"] == "<absolute>" and ref["path"].endswith("/o/Orphan.xcconfig") and ref["fileType"] == "text.xcconfig", ref
    with tempfile.TemporaryDirectory() as tmp:
        pif = orphan(tmp, lambda t: t.replace('path = Orphan.xcconfig; sourceTree = "<group>"', 'path = Orphan.xcconfig; sourceTree = SOURCE_ROOT')); assert bases(pif)[0].startswith("P0:F")
    with tempfile.TemporaryDirectory() as tmp:
        try: orphan(tmp, drop_file=True); raise AssertionError("expected refusal")
        except SystemExit as e: assert "Orphan.xcconfig, which is not there" in str(e), e
    # 3.INIX-568: the Xcode 26 lane nests UILaunchScreen for a target that generates it (MultiApp) and leaves the others alone
    with tempfile.TemporaryDirectory() as tmp:
        pif, note, *_ = build_pif(mx, "MultiApp", "iphonesimulator", "-", xcode_major=26, config="Debug", gen_dir=tmp)
        bs = {o["contents"]["name"]: next(c["buildSettings"] for c in o["contents"]["buildConfigurations"] if c["name"] == "Debug") for o in pif if o["type"] == "target"}
        assert bs["MultiApp"]["INFOPLIST_KEY_UILaunchScreen_Generation"] == "NO" and "MultiApp: UILaunchScreen nested" in note, note
        assert plistlib.load(open(bs["MultiApp"]["INFOPLIST_FILE"], "rb")) == {"UILaunchScreen": {"UILaunchScreen": {}}}
        assert "INFOPLIST_FILE" not in bs["MultiKit"] and build_pif(mx, "MultiApp", "iphonesimulator", "-", xcode_major=27)[1] == build_pif(mx, "MultiApp", "iphonesimulator", "-")[1]
        try: build_pif(mx, "MultiApp", "iphonesimulator", "-", xcode_major=25); raise AssertionError("expected refusal")
        except SystemExit as e: assert "no Xcode 25 lane" in str(e)
    print("self-test ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--self-test", action="store_true")
    for n in ("project", "target", "sdk-manifest", "triple", "out", "host-swift-bin", "packages", "workspace", "xcode-major"): ap.add_argument("--" + n)
    ap.add_argument("--workspace-project", action="append", default=[])  # 3.INIX-570
    ap.add_argument("--action", default="build", choices=("build", "install"))  # 10.INIX-743
    ap.add_argument("--config", default="Debug"); ap.add_argument("--identity", default="-"); ap.add_argument("--setting", action="append", default=[])
    a = ap.parse_args()
    if a.self_test: self_test()
    else: write(a.out, a)
