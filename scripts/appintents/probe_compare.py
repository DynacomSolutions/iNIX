#!/usr/bin/env python3
"""Compare the stand-in with Xcode for an INIX-251 entity probe.

  python3 -I scripts/appintents/probe_compare.py NAME EntProbe.app     (on the macOS runner, called by appshortcuts-ssu-oracle.yml)
Runs appintentsmeta.py on fixtures/entities/probes/NAME/<module>.swiftconstvalues (Swift 6.4.1 on Linux) for the app module EntProbe and, when the probe has one, the framework EntLib
(Frameworks/EntLib.framework/Metadata.appintents; the app's run gets the framework's extract.actionsdata, as Xcode's DependencyMetadataFileList does). Requires every file of Metadata.appintents
(extract.actionsdata, version.json as JSON, extract.packagedata) to equal Xcode's, apart from the paths that differ between Xcode 26.0 (what the runner has) and 27.0 (what the stand-in follows).
selftest.py imports it and does the same against the committed Xcode 26.0 output (fixtures/entities/xcode/NAME).
"""
import json, os, re, shutil, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from mac_oracle import diff

PROBES = f"{HERE}/fixtures/entities/probes"; XCODE = os.environ.get("INIX_XCODE_BUILD") or "17A324"  # Xcode 26.0; INIX_XCODE_BUILD (5.INIX-340) is the build of an Xcode 27 runner and drops the 26.0 against 27.0 differences
BUNDLES = {"EntProbe": "com.example.entprobe", "EntLib": "com.example.entlib", "EntLib2": "com.example.entlib2"}
# Xcode 26.0 against 27.0, as in fixtures/ext/known-diffs.json (INIX-252): only the paths that differ, not their values.
KNOWN = [] if os.environ.get("INIX_XCODE_BUILD") else [r"^/queries/[^/]+/capabilities: (2 != 66|6 != 70|3 != 67|7 != 71|10 != 74|14 != 78|11 != 75)$", r"^/entities/[^/]+/(entitySyncMetadata|typeSpecificMetadata): only in second$", r"^/enums\[\d+\]/systemProtocolMetadata: only in second$"]


def kind(name):
    """How the probe's Lib is built: framework, static or package (fixtures/entities/probes/NAME/kind)."""
    p = f"{PROBES}/{name}/kind"
    return open(p).read().strip() if os.path.exists(p) else "framework"


def build_of(name):
    """Xcode build the committed output of probe `name` came from: the file probes/NAME/xcode (5.INIX-340: 27A266a), else XCODE (17A324 or INIX_XCODE_BUILD)."""
    p = f"{PROBES}/{name}/xcode"
    return open(p).read().strip() if os.path.exists(p) else XCODE


def stand_in(name, out):
    """{module: Metadata.appintents directory} the stand-in writes for probe `name`, the framework first, as if Xcode 26.0 had."""
    done = {}
    for mod in ("EntLib2", "EntLib", "EntProbe"):
        cv = f"{PROBES}/{name}/{mod}.swiftconstvalues"
        if not os.path.isfile(cv): continue
        flag = "--static-dependency-metadata" if kind(name) in ("static", "package") else "--dependency-metadata"
        dep = [x for m, d in done.items() for x in (flag, f"{d}/extract.actionsdata")]
        r = subprocess.run([sys.executable, "-I", f"{HERE}/appintentsmeta.py", "--module-name", mod, "--bundle-identifier", BUNDLES[mod], "--platform-family", "none", "--xcode-version", build_of(name),
                            "--output", f"{out}/{mod}", *dep, "--const-values", cv], capture_output=True, text=True)
        if r.returncode: raise RuntimeError(f"{mod}: {r.stderr.strip()[-600:]}")
        done[mod] = f"{out}/{mod}/Metadata.appintents"
    return done


def pairs_sorted(x):
    """Xcode writes the key-value pairs of a typeSpecificMetadata list in a different order from build to build (measurement: UnitType first in run 39921990295, AdjustsForLocale first in 39923064312): sort them."""
    if isinstance(x, dict): return {k: pairs_sorted(v) if k != "typeSpecificMetadata" else sort_tsm(v) for k, v in x.items()}
    if isinstance(x, list): return [pairs_sorted(v) for v in x]
    return x


def sort_tsm(v):
    if isinstance(v, list) and len(v) % 2 == 0 and all(isinstance(v[i], str) for i in range(0, len(v), 2)):
        return [y for k, val in sorted(zip(v[::2], v[1::2]), key=lambda kv: kv[0]) for y in (k, pairs_sorted(val))]
    return pairs_sorted(v)


def ordered(d):
    """extract.actionsdata with `enums` sorted by identifier: Xcode lists them in an order that changes between builds of the same sources (INIX-251: static library against package)."""
    return pairs_sorted({**d, "enums": sorted(d.get("enums", []), key=lambda e: e["identifier"])})


def unexplained(xcode, ours, strict=False):
    """Differences between two extract.actionsdata that are not the known 26.0 against 27.0 ones (strict: all of them, for Xcode 27 output)."""
    return [d for d in diff(ordered(xcode), ordered(ours)) if strict or not any(re.search(k, d) for k in KNOWN)]


def compare(xcode_md, ours_md, label, strict=False):
    """Print SAME or DIFFERENT for every file of one Metadata.appintents folder; return the number of differences."""
    bad = 0
    d = unexplained(json.load(open(f"{xcode_md}/extract.actionsdata")), json.load(open(f"{ours_md}/extract.actionsdata")), strict)
    print("SAME" if not d else "DIFFERENT", label, "extract.actionsdata (apart from the Xcode 26.0 against 27.0 differences)")
    if d: print("\n".join(d))
    bad += bool(d)
    same = json.load(open(f"{xcode_md}/version.json")) == json.load(open(f"{ours_md}/version.json"))  # Xcode writes the keys in hash order
    print("SAME" if same else "DIFFERENT", label, "version.json"); bad += not same
    for f in sorted((set(os.listdir(xcode_md)) | set(os.listdir(ours_md))) - {"extract.actionsdata", "version.json"}):
        if f in ("root.ssu.yaml", "nlu"): continue  # App Shortcuts training: ssu_compare.py, which the workflow runs for a framework with a provider (INIX-423)
        # extract.packagedata is JSON whose key order Xcode varies from run to run (version.json too)
        ok = os.path.isfile(f"{xcode_md}/{f}") and os.path.isfile(f"{ours_md}/{f}") and json.load(open(f"{xcode_md}/{f}")) == json.load(open(f"{ours_md}/{f}"))
        print("SAME" if ok else "DIFFERENT", label, f); bad += not ok
    return bad


def xcode_folders(name, app):
    """Where Xcode leaves each module's folder: a framework inside the app, a static library or package beside it as EntLib.appintents."""
    lib = f"{app}/Frameworks/EntLib.framework/Metadata.appintents" if kind(name) == "framework" else f"{os.path.dirname(app)}/EntLib.appintents/Metadata.appintents"
    return {"EntProbe": f"{app}/Metadata.appintents" if os.path.isdir(f"{app}/Metadata.appintents") else f"{app}/Contents/Resources/Metadata.appintents",  # a macOS app keeps it in Contents/Resources (INIX-463)
            "EntLib": lib, "EntLib2": f"{app}/Frameworks/EntLib2.framework/Metadata.appintents"}


def against_golden(name):
    """Stand-in against the committed Xcode 26.0 output of probe `name` (fixtures/entities/xcode/NAME/<module>); the number of differences."""
    t = tempfile.mkdtemp(prefix="inix251-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
    try:
        ours = stand_in(name, t)
        return sum(compare(f"{HERE}/fixtures/entities/xcode/{name}/{m}", d, f"{name}/{m}", build_of(name) >= "27") for m, d in ours.items())
    finally:
        shutil.rmtree(t, ignore_errors=True)


def main(name, app):
    t = tempfile.mkdtemp(prefix="inix251-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
    try:
        try:
            ours = stand_in(name, t)
        except RuntimeError as e:
            print(f"DIFFERENT {name}: the stand-in rejects it: {e}"); return 1
        if not ours: print(f"NO FIXTURE {name}: no committed .swiftconstvalues for the stand-in (5.INIX-340: the workflow prints Xcode's)"); return 0
        return 1 if sum(compare(x, ours[m], f"{name}/{m}") for m, x in xcode_folders(name, app).items() if m in ours) else 0
    finally:
        shutil.rmtree(t, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
