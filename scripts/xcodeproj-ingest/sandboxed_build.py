"""Shared steps of the sandboxed .xcodeproj build (3.INIX-537 corpus_build.py, 3.INIX-555 build_project.py, the `inix build` generic recipe).

On the host only ingest.py, to_pif.py and this module read the project (`python3 -I`, cwd /); remote package pins are fetched with `git` only.
Everything that evaluates or runs project code (SwiftPM manifests, Run Script phases, the compilers) runs in sandbox.sh: no network, unprivileged.
"""
import base64, json, os, re, shutil, subprocess

import binary_artifacts

HERE = os.path.dirname(os.path.abspath(__file__))
APPS = {"com.apple.product-type.application": "app", "com.apple.product-type.application.watchapp2": "watch app"}
SIM = {"iphoneos": "arm64-apple-ios-simulator", "appletvos": "arm64-apple-tvos-simulator", "watchos": "arm64-apple-watchos-simulator", "macosx": "arm64-apple-macosx"}
SKIP_PKG_DIRS = re.compile(r"/(\.build|\.git|Tests?|Carthage|checkouts|Pods|node_modules)(/|$)")


def run(argv, **kw): return subprocess.run(argv, capture_output=True, text=True, **kw)


def target_sdks(t):
    """The SDKs a target of an ingest plan can build for: its resolved SDKs, plus SUPPORTED_PLATFORMS when the run destination picks the platform (Xcode 14+)."""
    sdks = {s for c in t["resolved"].values() for s in c}
    dbg = next(iter(t["resolved"].get("Debug", {}).values()), {}).get("settings", {})
    if dbg.get("ALLOW_TARGET_PLATFORM_SPECIALIZATION") == "YES" or not dbg.get("SDKROOT"):
        sdks |= set(dbg.get("SUPPORTED_PLATFORMS", "").split())
    return sdks


def triple_for(sdks):
    for s in ("iphoneos", "macosx", "appletvos", "watchos"):  # an `auto` multi-platform target is built for iOS
        if s in sdks: return SIM[s]


def resolved_file(xcodeproj):
    """Package.resolved of the project, or of a workspace beside or above it that names the project."""
    cands = [os.path.join(xcodeproj, "project.xcworkspace/xcshareddata/swiftpm/Package.resolved")]
    d = os.path.dirname(xcodeproj)
    for up in (d, os.path.dirname(d)):
        cands += sorted(os.path.join(w, "xcshareddata/swiftpm/Package.resolved") for w in (os.path.join(up, e) for e in os.listdir(up)) if w.endswith(".xcworkspace"))
    return next((c for c in cands if os.path.isfile(c)), None)


def workspace_projects(xcodeproj):
    """3.INIX-570: the other projects of a workspace beside or above the project that names it (Kingfisher.xcworkspace: Kingfisher.xcodeproj and
    Demo/Kingfisher-Demo.xcodeproj), for Xcode's implicit dependencies on their products. `group:` and `container:` locations, nested groups too."""
    import xml.etree.ElementTree as ET
    me, d = os.path.abspath(xcodeproj), os.path.dirname(os.path.abspath(xcodeproj))
    for up in (d, os.path.dirname(d)):
        for w in sorted(e for e in os.listdir(up) if e.endswith(".xcworkspace")):
            f = os.path.join(up, w, "contents.xcworkspacedata")
            try: root = ET.parse(f).getroot()
            except (OSError, ET.ParseError): continue
            found = []
            def walk(node, base):
                for c in node:
                    kind, _, loc = c.get("location", "").partition(":")
                    here = os.path.normpath(os.path.join(base if kind == "group" else up, loc)) if kind in ("group", "container") else None
                    if c.tag == "Group": walk(c, here or base)
                    elif c.tag == "FileRef" and here and here.endswith(".xcodeproj"): found.append(here)
            walk(root, up)
            if me in found: return [x for x in found if x != me]
    return []


def resolved_pins(path):
    """Package.resolved pins as version 2 and 3 write them; version 1 (`object.pins`, `repositoryURL`) is converted, its identity being the URL's last component."""
    d = json.load(open(path))
    if "pins" in d: return d["pins"]
    return [{"identity": re.sub(r"\.git$", "", p["repositoryURL"].rstrip("/").rsplit("/", 1)[-1]).lower(), "location": p["repositoryURL"], "state": p["state"]}
            for p in d["object"]["pins"]]


def prefetch(pin, pkgs):
    """Clone one Package.resolved pin at its revision into PKGS/<revision>/<identity> with git only (no hooks, no submodules); tag the version so
    SwiftPM sees it. 4.INIX-574: one checkout per pinned revision, so two projects that pin the same package at different revisions never replace
    each other's checkout; the last path component stays the identity SwiftPM derives from a path dependency."""
    ident, url, st = pin["identity"], pin["location"], pin["state"]
    if not re.fullmatch(r"[0-9a-f]{40}", st.get("revision", "")): return None, f"{ident}: Package.resolved revision is not a commit hash: {st.get('revision')!r}"
    d = os.path.join(pkgs, st["revision"], ident)
    if os.path.isdir(os.path.join(d, ".git")) and run(["git", "-C", d, "rev-parse", "HEAD"]).stdout.strip() == st["revision"]: return d, None
    shutil.rmtree(d, ignore_errors=True); os.makedirs(d)
    g = lambda *x: run(["git", "-c", "core.hooksPath=/dev/null", "-C", d, *x], timeout=600)
    for step in (("init", "-q"), ("remote", "add", "origin", url), ("fetch", "-q", "--depth", "1", "--no-recurse-submodules", "origin", st["revision"]),
                 ("-c", "advice.detachedHead=false", "checkout", "-q", "FETCH_HEAD")):
        r = g(*step)
        if r.returncode: return None, f"git {step[0]} {url}: {r.stderr.strip()[-200:]}"
    if st.get("version"): g("tag", st["version"])
    return d, None


def package_pif(work, root, xcodeproj, triple, sdks, pkgs, ro, srcroot, arts=None):
    """SwiftPM's PIF of every package the project can use, written by the patched driver inside the sandbox; (path, None) or (None, reason).
    ROOT is searched for local packages (Package.swift, 3 levels); SRCROOT and RO are bound read only; env SWIFT_BUILD_BIN and HOSTBIN.
    4.INIX-554: SwiftPM binary targets are found in the manifest text (binary_artifacts.py), downloaded on the host into ARTS (default
    PKGS.artifacts) when their sha256 is the manifest checksum, and handed to the sandboxed SwiftPM as its binary artefact cache (WORK/pkg/cache).
    The build then needs WORK/pkg (SwiftPM's scratch, with the extracted artefacts) read only."""
    import ingest
    local = {}
    for dp, dns, fns in os.walk(root):
        dns[:] = [x for x in dns if not SKIP_PKG_DIRS.search("/" + x + "/")]
        if dp.count(os.sep) - root.count(os.sep) > 3: dns[:] = []
        if "Package.swift" in fns: local.setdefault(os.path.basename(dp).lower(), dp)
    # 10.INIX-754: the project's own local package references (XCLocalSwiftPackageReference, relativePath from the project's folder). XcodeGen
    # puts the project in a subfolder with the package beside it (e.g. apps/ios/generated/App.xcodeproj, package "..") , so the
    # walk down from ROOT does not find it. They are bound read only in the sandbox, as SRCROOT is.
    refs = []
    for ob in ingest.Project(xcodeproj, []).o.values():
        if ob.get("isa") == "XCLocalSwiftPackageReference" and ob.get("relativePath"):
            d = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(xcodeproj)), ob["relativePath"]))
            if os.path.isfile(os.path.join(d, "Package.swift")):
                local.setdefault(os.path.basename(d).lower(), d); refs.append(d)
    deps = dict(local)
    rf = resolved_file(xcodeproj)
    remote = any(ob.get("isa") == "XCRemoteSwiftPackageReference" for ob in ingest.Project(xcodeproj, []).o.values())
    if remote and not rf: return None, "remote packages and no Package.resolved: resolving versions would need the network"
    if rf:
        for pin in resolved_pins(rf):
            if pin["identity"] in local: continue
            d, err = prefetch(pin, pkgs)
            if err: return None, "pre-fetch failed: " + err
            deps[pin["identity"]] = d
    w = os.path.join(work, "pkg"); shutil.rmtree(w, ignore_errors=True); os.makedirs(os.path.join(w, "wrap", "S"))
    arts_dir, found = arts or pkgs.rstrip("/") + ".artifacts", []
    for d in sorted(deps.values()):
        ts, problems = binary_artifacts.scan(d)
        if problems: return None, "binary target not read statically: %s: %s" % (os.path.basename(d), problems[0])
        for t in ts:
            path, err = binary_artifacts.fetch(arts_dir, t)
            if err: return None, "binary target %s: %s" % (t["name"], err)
            found.append((t, path))
    binary_artifacts.stage(os.path.join(w, "cache"), found)
    open(os.path.join(w, "wrap", "S", "x.swift"), "w").close()
    open(os.path.join(w, "wrap", "Package.swift"), "w").write(
        "// swift-tools-version:5.9\nimport PackageDescription\nlet package = Package(name: %s, dependencies: [%s],\n  targets: [.target(name: %s, path: \"S\")])\n"
        % (json.dumps("INIXPackages"), ", ".join(".package(path: %s)" % json.dumps(p) for p in sorted(deps.values())), json.dumps("INIXPackages")))
    r = run([os.path.join(HERE, "sandbox.sh"), w, srcroot, *ro, *[d for d in refs if not d.startswith(srcroot.rstrip("/") + "/")], pkgs, "--", "env", "PATH=%s:/usr/bin" % os.environ["HOSTBIN"],
             # 10.INIX-742: dynamic variants of library products, as Xcode's PIF has them (swiftbuild patch 0020); Swift Build uses them when an app and its
             # hosted test bundle both link a product statically, and fails with "linked as a static library by ... duplication of library code" without
             "INIX_DYNAMIC_PRODUCT_VARIANTS=1", os.environ["SWIFT_BUILD_BIN"],
             "--package-path", os.path.join(w, "wrap"), "--scratch-path", os.path.join(w, "s"), "--swift-sdk", triple, "--swift-sdks-path", sdks,
             "--cache-path", os.path.join(w, "cache"), "--build-system", "swiftbuild", "-c", "debug",
             # 10.INIX-742: dynamic product variants as frameworks, as Xcode builds them (PackageFrameworks/NAME.framework, embedded by the app and its tests)
             "--experimental-build-dylibs-as-frameworks"], timeout=3600)
    open(os.path.join(w, "swiftpm.log"), "w").write(r.stdout + r.stderr)
    pif = os.path.join(w, "s", "manifest.pif")
    if not os.path.isfile(pif):  # the driver writes the PIF before it builds; the build itself (of the empty wrapper) is not needed
        errs = [l for l in (r.stdout + r.stderr).splitlines() if "error:" in l]
        # 9.INIX-585: with no error lines (a CI pod gave an empty reason), the last lines of the output and the exit status
        errs = errs or [l for l in (r.stdout + r.stderr).splitlines() if l.strip()][-4:] + [f"rc {r.returncode}"]
        return None, "SwiftPM did not write a PIF: " + " | ".join(dict.fromkeys(errs[:5]))
    return pif, None


def plugin_paths(pif, work, dd, binds):
    """10.INIX-754: SwiftPM runs a package's build tool plugins when it writes the PIF (SwiftProtobufPlugin: protoc with protoc-gen-swift),
    and names the paths of its own build: the plugin's tool in SCRATCH/out/Products and the generated files in SCRATCH/plugins/outputs. The
    project is built with another derived data folder DD, so nothing builds the tool at that path, and SCRATCH (WORK/pkg/s) is read only in
    the sandbox. Writes PIF.dd.pif with both under DD (where Swift Build builds the tool target, and may write) and returns it, with the folders
    of the plugin commands' other inputs outside BINDS (protoc of PROTOC_PATH, the local package's sources): they are bound read only."""
    s = os.path.join(work, "pkg", "s")
    t = open(pif).read()
    t = t.replace(os.path.join(s, "out") + "/", dd.rstrip("/") + "/").replace(os.path.join(s, "plugins", "outputs") + "/", os.path.join(dd, "plugin-outputs") + "/")
    out = pif[:-4] + ".dd.pif"
    open(out, "w").write(t)
    extra = []
    def walk(o):
        if isinstance(o, dict):
            for ct in o.get("customTasks", []) or []:
                for f in list(ct.get("inputFilePaths", [])) + [ct.get("workingDirectory") or ""]:
                    d = f if os.path.isdir(f) else os.path.dirname(f) if os.path.isfile(f) else None
                    if d and not d.startswith(dd.rstrip("/") + "/") and not any(d == b or d.startswith(b.rstrip("/") + "/") for b in binds + extra):
                        extra.append(d)
            for v in o.values(): walk(v)
        elif isinstance(o, list):
            for v in o: walk(v)
    walk(json.loads(t))
    return out, extra


def errors(log):
    """Error diagnostics, then the output of failed tasks (a tool's own `error:` lines reach the log only as base64 task output)."""
    ms = []
    for l in open(log, errors="replace"):
        try: m = json.loads(l)
        except ValueError: continue
        if isinstance(m, dict): ms.append(m)
    failed = {m["id"] for m in ms if m.get("kind") == "taskComplete" and m.get("result") == "failed"}
    out = [m["message"] for m in ms if m.get("kind") == "error"]
    for m in ms:
        if m.get("kind") == "output" and m.get("locationContext", {}).get("taskID") in failed:
            t = base64.b64decode(m["data"]).decode(errors="replace").splitlines()
            out += [x for x in t if "error" in x] or t[-3:]  # a script's own failure need not say "error" (stats: PlistBuddy not found)
    return list(dict.fromkeys(x for x in out if x.strip() and not x.startswith("error: build failed") and "linker command failed" not in x))


def product_name(pif_dir, target):
    """The product file name (MultiApp.app) of TARGET in a to_pif.py output."""
    prod = json.load(open(os.path.join(pif_dir, "pif.json")))
    return next(o["contents"]["productReference"]["name"] for o in prod if o["type"] == "target" and o["contents"]["name"] == target)


# 10.INIX-797: the extension of $(FULL_PRODUCT_NAME) per product type (Xcode's WRAPPER_EXTENSION; a tool has none)
PRODUCT_EXT = {"com.apple.product-type.application": ".app", "com.apple.product-type.application.watchapp2": ".app",
               "com.apple.product-type.application.watchapp2-container": ".app", "com.apple.product-type.app-extension": ".appex",
               "com.apple.product-type.extensionkit-extension": ".appex", "com.apple.product-type.watchkit2-extension": ".appex",
               "com.apple.product-type.framework": ".framework", "com.apple.product-type.bundle": ".bundle",
               "com.apple.product-type.bundle.unit-test": ".xctest", "com.apple.product-type.bundle.ui-testing": ".xctest"}


def product_names(settings, overrides, target, ptype, pif_dir=None):
    """10.INIX-797: the product file names to look for, Xcode's first. Xcode names the product $(FULL_PRODUCT_NAME): $(WRAPPER_NAME) for a bundle,
    $(PRODUCT_NAME) plus the product type's extension, PRODUCT_NAME defaulting to $(TARGET_NAME); a command-line KEY=VALUE (OVERRIDES) wins over the
    target's resolved SETTINGS. The pbxproj file reference of the product (the PIF productReference, PIF_DIR) can differ (a Tauri iOS project has
    tauri-ios-probe_iOS.app for PRODUCT_NAME TauriIosProbe) and is kept only as the last fallback."""
    lit = lambda d, k: d.get(k) if isinstance(d.get(k), str) and d.get(k) and "$" not in d.get(k) else None
    ext = PRODUCT_EXT.get(ptype, "")
    names = []
    for d in (overrides, settings):
        for k in ("FULL_PRODUCT_NAME", "WRAPPER_NAME"):
            if lit(d, k): names.append(lit(d, k))
        if lit(d, "PRODUCT_NAME"): names.append(lit(d, "PRODUCT_NAME") + ext)
    names.append(target + ext)
    if pif_dir:
        try: names.append(product_name(pif_dir, target))
        except (OSError, StopIteration, KeyError, ValueError): pass
    return list(dict.fromkeys(n for n in names if n and "$" not in n))


def find_products(dd, pname, root=None):
    """Directories named PNAME (or the first of the names PNAME lists that is found) under ROOT, default DD/Products."""
    root = root or os.path.join(dd, "Products")
    for n in ([pname] if isinstance(pname, str) else pname):
        hit = [p for p in (os.path.join(dp, n) for dp, _, _ in os.walk(root)) if os.path.isdir(p)]
        if hit: return hit
    return []
