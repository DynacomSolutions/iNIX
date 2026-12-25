#!/usr/bin/env python3
"""9.INIX-585: the corpus settings comparison of 3.INIX-520 / 4.INIX-538 / 4.INIX-550 / 4.INIX-561 as a CI cell, with no Mac.

  ci_corpus.py WORK [--lanes 26,27] [--src DIR]

Apple's side is committed: examples/xcodeproj-corpus/oracle-xcode<lane>.tar.xz holds the `xcodebuild -showBuildSettings -json` captures of
corpus_oracle.py (xcodebuild-oracle, suite corpus, one run per Xcode; the runs are named in examples/xcodeproj-corpus/README.md), and
examples/xcodeproj-corpus/sdkdata/<lane> holds the SDKSettings.json and platform Info.plist files of that Xcode (all that ingest.py reads of an Xcode).
The Linux side is made here: every pin of pins.json is fetched at its commit with git only (no hooks, only the submodules a pin lists, through corpus_clone.py; nothing of the project runs),
corpus.py ingests it per lane, then corpus_compare.py and builtins_compare.py compare. Fails when any setting differs or is missing without a stated
refusal, or when a destination choice or refusal disagrees with xcodebuild. Stdlib only; needs git, and network for a pin not already cloned.
9.INIX-687: in CI the clones come from the corpus-inputs registry artefact (scripts/ci/corpus-inputs.sh): --src defaults to $INIX_CORPUS_SRC when set,
and a clone there at its pin is kept, so nothing is fetched. Without it (a local run) each pin is fetched by corpus_clone.py, with its bounded retry.
"""
import json, os, subprocess, sys, tarfile
import importlib.util

# `python3 -I` leaves the script's directory off sys.path, so corpus_clone is loaded by its path (as corpus_oracle.py does).
_spec = importlib.util.spec_from_file_location("corpus_clone", os.path.join(os.path.dirname(os.path.abspath(__file__)), "corpus_clone.py"))
corpus_clone = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(corpus_clone)

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
CORPUS = os.path.join(REPO, "examples", "xcodeproj-corpus")
PLAT = {"macosx": "MacOSX", "iphoneos": "iPhoneOS", "iphonesimulator": "iPhoneSimulator", "appletvos": "AppleTVOS", "appletvsimulator": "AppleTVSimulator",
        "watchos": "WatchOS", "watchsimulator": "WatchSimulator", "xros": "XROS", "xrsimulator": "XRSimulator", "driverkit": "DriverKit"}
# The targets whose built-in settings are compared (4.INIX-550, 4.INIX-561, 4.INIX-575), as in their runs.
BUILTINS = ["Alamofire iOS", "Alamofire macOS", "Alamofire tvOS", "Alamofire watchOS", "Alamofire visionOS", "Nuke", "Kingfisher-Demo", "SwiftLint",
            "ReactiveSwift-iOS", "ReactiveSwift-macOS", "ReactiveSwift-tvOS", "ReactiveSwift-watchOS", "ReactiveSwift-xrOS"]


def fetch(src):
    """Every pin at its commit, with the submodules its pin entry lists (4.INIX-575: corpus_clone.py, by hash, --depth 1, https only, no recursion, no hooks).
    A clone already at the commit is kept when each listed submodule is checked out too."""
    for p in json.load(open(os.path.join(CORPUS, "pins.json")))["projects"]:
        d = os.path.join(src, p["name"])
        head = lambda r: subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-C", r, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        if os.path.isdir(os.path.join(d, ".git")) and head(d) == p["commit"] \
                and all(os.path.exists(os.path.join(d, s["path"], ".git")) and head(os.path.join(d, s["path"])) == s["commit"] for s in p.get("submodules", [])): continue
        corpus_clone.clone(p, src)
        print("fetched", p["name"], p["commit"][:12], f"and {len(p['submodules'])} submodules" if p.get("submodules") else "", flush=True)


def lane(v, src, work):
    sd = os.path.join(CORPUS, "sdkdata", v); out = os.path.join(work, "out" + v); oracle = os.path.join(work, "oracle" + v)
    args = []
    for b, n in PLAT.items():
        p = os.path.join(sd, n + ".platform")
        if os.path.isfile(os.path.join(p, "Developer", "SDKs", n + ".sdk", "SDKSettings.json")): args += ["--sdk-data", f"{b}={p}/Developer/SDKs/{n}.sdk"]
        if os.path.isfile(os.path.join(p, "Info.plist")): args += ["--platform-data", f"{b}={p}"]
    for t in BUILTINS: args += ["--builtins", t]
    subprocess.run(["rm", "-rf", out, oracle], check=True)
    with tarfile.open(os.path.join(CORPUS, f"oracle-xcode{v}.tar.xz")) as t: t.extractall(oracle, filter="data")
    if len(os.listdir(oracle)) == 1 and os.path.isdir(os.path.join(oracle, os.listdir(oracle)[0])): oracle = os.path.join(oracle, os.listdir(oracle)[0])
    py = lambda *a, **kw: subprocess.run([sys.executable, "-I", *a], check=True, **kw)
    py(os.path.join(HERE, "corpus.py"), os.path.join(CORPUS, "pins.json"), src, out, *args, "--xcode-version", v + ".0", stdout=subprocess.DEVNULL)
    py(os.path.join(HERE, "corpus_compare.py"), os.path.join(out, "plans"), oracle, os.path.join(work, f"cmp{v}.json"), stdout=open(os.path.join(work, f"cmp{v}.log"), "w"))
    py(os.path.join(HERE, "builtins_compare.py"), os.path.join(out, "plans"), oracle, os.path.join(work, f"bcmp{v}.json"), "--summary", stdout=open(os.path.join(work, f"bcmp{v}.log"), "w"))
    bad = []
    cmp = json.load(open(os.path.join(work, f"cmp{v}.json")))
    if not cmp: bad.append("no corpus cell compared")
    for s, r in cmp.items():
        if r["diff_keys"]: bad.append(f"{s}: settings differ {r['diff_keys']}")
        for k in ("destination_choice", "destination_refusals"):
            if r[k]["disagree"]: bad.append(f"{s}: {k} disagrees {r[k]['disagree'][:3]}")
        if r["destination_choice"].get("not_planned"): bad.append(f"{s}: choices of unplanned targets {r['destination_choice']['not_planned'][:3]}")
    bt = json.load(open(os.path.join(work, f"bcmp{v}.json")))["totals"]
    if bt["differs"] or bt["missing"] or not bt["cells"]: bad.append(f"built-in settings: {bt['differs']} differ, {bt['missing']} missing, {bt['cells']} cells")
    for f in (f"cmp{v}.log", f"bcmp{v}.log"): print(f"Xcode {v}", open(os.path.join(work, f)).read().strip().splitlines()[-1])
    return bad


def main(a):
    work = os.path.abspath(a[0]); kw = dict(zip(a[1::2], a[2::2])); os.makedirs(work, exist_ok=True)
    src = os.path.abspath(kw.get("--src") or os.environ.get("INIX_CORPUS_SRC") or os.path.join(work, "src")); fetch(src)
    bad = []
    for v in kw.get("--lanes", "26,27").split(","): bad += [f"Xcode {v}: {b}" for b in lane(v, src, work)]
    print("\n".join(bad) or "corpus: every compared setting matches xcodebuild or is refused with a reason, on every lane")
    return 1 if bad else 0


if __name__ == "__main__": sys.exit(main(sys.argv[1:]) if len(sys.argv) > 1 else __doc__)
