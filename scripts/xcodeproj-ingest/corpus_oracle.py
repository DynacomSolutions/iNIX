#!/usr/bin/env python3
"""3.INIX-520, 4.INIX-538 Mac oracle (run by the xcodebuild-oracle workflow, suite `corpus`): clone one pinned corpus project and capture
`xcodebuild -list -json`, `-showBuildSettings -alltargets -json` per configuration and -sdk, and `-showBuildSettings -scheme -json` per scheme,
configuration and -destination. Nothing else of the project runs: no build, no scripts (the project is untrusted data).

  corpus_oracle.py PINS.json NAME OUTDIR WORKDIR
A pin's "resolved" maps an .xcodeproj to a Package.resolved committed at the pin; it is copied to the place xcodebuild reads
(<xcodeproj>/project.xcworkspace/xcshareddata/swiftpm/) as data. No manifest is evaluated by this script; xcodebuild loads the pinned
dependencies itself, as for every project with a committed resolved file. Package resolution stays disabled, so nothing beyond the pins is chosen.
Each capture is also printed gzip+base64 between markers, because the runner's artifact service registers no artifacts.
"""
import base64, concurrent.futures, gzip, json, os, re, shutil, subprocess, sys

pins, name, out, work = sys.argv[1:5]
pin = next(p for p in json.load(open(pins))["projects"] if p["name"] == name)
src = os.path.join(work, name)
os.makedirs(src); os.makedirs(out, exist_ok=True)
# 4.INIX-575: the pin and the submodules its entry lists, with git only (corpus_clone.py: by hash, --depth 1, https only, no recursion, no hooks).
# `python3 -I` leaves the script's directory off sys.path, so corpus_clone is loaded by its path.
import importlib.util
_spec = importlib.util.spec_from_file_location("corpus_clone", os.path.join(os.path.dirname(os.path.abspath(__file__)), "corpus_clone.py"))
corpus_clone = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(corpus_clone)
os.rmdir(src); corpus_clone.clone(pin, work)
for s in pin.get("submodules", []): print("submodule: %s @ %s" % (s["path"], s["commit"]), flush=True)
for rel, resolved in pin.get("resolved", {}).items():
    dst = os.path.join(src, rel, "project.xcworkspace", "xcshareddata", "swiftpm")
    os.makedirs(dst, exist_ok=True)
    shutil.copyfile(os.path.join(src, resolved), os.path.join(dst, "Package.resolved"))
    print("resolved: %s <- %s" % (rel, resolved), flush=True)
# Packages and DerivedData stay under WORKDIR (the Xcode 27 runner is not an ephemeral VM).
SAFE = ["-disableAutomaticPackageResolution", "-skipPackageUpdates", "-skipMacroValidation", "-skipPackagePluginValidation",
        "-clonedSourcePackagesDirPath", os.path.join(work, "SourcePackages")]
SDKS = [None, "iphoneos", "iphonesimulator", "macosx", "appletvos", "appletvsimulator", "watchos", "watchsimulator", "xros", "xrsimulator"]
# generic destinations per SDK, and the concrete host destination (the one that binds ONLY_ACTIVE_ARCH to the machine's arch)
DESTS = [("iphoneos", "generic/platform=iOS"), ("iphonesimulator", "generic/platform=iOS Simulator"), ("macosx", "generic/platform=macOS"),
         ("appletvos", "generic/platform=tvOS"), ("appletvsimulator", "generic/platform=tvOS Simulator"), ("watchos", "generic/platform=watchOS"),
         ("watchsimulator", "generic/platform=watchOS Simulator"), ("xros", "generic/platform=visionOS"), ("xrsimulator", "generic/platform=visionOS Simulator"),
         ("macosx", "platform=macOS")]

def run(args, base):
    try:
        r = subprocess.run(["xcodebuild"] + args, capture_output=True, text=True, timeout=600, cwd=work)
        rc, o, e = r.returncode, r.stdout, r.stderr
    except subprocess.TimeoutExpired:
        rc, o, e = 124, "", "timeout"
    open(os.path.join(out, base + ".json"), "w").write(o if rc == 0 else "")
    open(os.path.join(out, base + ".err"), "w").write("rc=%d\n%s" % (rc, e[-4000:]))
    print("%s rc=%d" % (base, rc), flush=True)
    return o if rc == 0 else ""

for rel in pin["projects"]:
    proj, slug = os.path.join(src, rel), (name + "__" + rel).replace("/", "_").replace(" ", "_")
    try: lst = json.loads(run(["-list", "-json", "-project", proj] + SAFE, slug + "__list") or "{}").get("project", {})
    except ValueError: lst = {}
    # the project's own schemes: shared ones and the ones Xcode creates per target (not the package products' schemes -list also shows)
    shared = os.path.join(proj, "xcshareddata", "xcschemes")
    schemes = [s for s in lst.get("schemes", []) if s in lst.get("targets", []) or os.path.exists(os.path.join(shared, s + ".xcscheme"))]
    jobs = []
    for config in ("Debug", "Release"):
        for sdk in SDKS:
            jobs.append((["-project", proj, "-alltargets", "-configuration", config] + (["-sdk", sdk] if sdk else []) + SAFE + ["-showBuildSettings", "-json"],
                         "%s__%s__%s" % (slug, config, sdk or "default")))
        for scheme in schemes:
            for sdk, dest in DESTS:
                jobs.append((["-project", proj, "-scheme", scheme, "-configuration", config, "-destination", dest, "-derivedDataPath", os.path.join(work, "DerivedData")]
                             + SAFE + ["-showBuildSettings", "-json"],
                             "%s__%s__dest_%s__%s%s" % (slug, config, sdk, "host__" if dest.startswith("platform=") else "", re.sub(r'\W', '_', scheme))))
    print("%s: %d schemes, %d xcodebuild calls" % (rel, len(schemes), len(jobs)), flush=True)
    # the first -alltargets and the first scheme call alone, so the pinned packages are fetched once before calls run side by side
    warm = [jobs[0]] + [j for j in jobs if "-scheme" in j[0]][:1]
    for j in warm: run(*j)
    with concurrent.futures.ThreadPoolExecutor(4) as ex:
        list(ex.map(lambda j: run(*j), [j for j in jobs if j not in warm]))
for f in sorted(os.listdir(out)):
    d = open(os.path.join(out, f), "rb").read()
    if d: print("=====BEGIN %s=====\n%s\n=====END %s=====" % (f, base64.b64encode(gzip.compress(d, 9)).decode(), f))
