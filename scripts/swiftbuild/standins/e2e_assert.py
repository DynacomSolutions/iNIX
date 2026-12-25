#!/usr/bin/env python3 -I
"""Assert the 3.INIX-078 end-to-end result for one build cell of examples/swiftpm-resources.

  e2e_assert.py --log BUILD.log --bundle PRODUCTS/swiftpm-resources_ResApp.bundle --dev DEVELOPER_DIR --work DIR [--json OUT]

The build log (swift build -v) holds the exact command line Swift Build ran for each tool. Each one is replayed into --work with the same stand-in, and the
bundle's file must equal that standalone output (Assets.car, nib), or the standalone l10n.py output after Swift Build's own binary conversion (.strings,
.stringsdict). Exits 1 on the first mismatch.
"""
import argparse, glob, json, os, plistlib, re, subprocess, sys

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.realpath(os.path.join(HERE, "../../.."))
sys.path.insert(0, os.path.join(REPO, "scripts/assets"))
import car


def fail(msg):
    print("FAIL:", msg); sys.exit(1)


def cmdlines(log, tool, must=None):
    out = []
    for line in open(log, errors="replace"):
        line = re.split(r"-?/\*", line)[0].strip()  # parallel tasks can glue a tool's own `/* ... */` output onto the command line
        m = re.match(r"^(\S+/usr/bin/%s) (.*)$" % tool, line)
        if m and (must is None or must in line): out.append([m.group(1)] + m.group(2).split(" "))
    return out


def replace(cmd, **kv):
    """Swap the value after each named option; options not present are left alone."""
    cmd = list(cmd)
    for k, v in kv.items():
        if k in cmd: cmd[cmd.index(k) + 1] = v
    return cmd


def main():
    ap = argparse.ArgumentParser()
    for n in ("log", "bundle", "dev", "work"): ap.add_argument("--" + n, required=True)
    ap.add_argument("--json"); a = ap.parse_args()
    os.makedirs(a.work, exist_ok=True)
    res = {"bundle_files": sorted(os.path.relpath(os.path.join(d, f), a.bundle) for d, _, fs in os.walk(a.bundle) for f in fs)}
    env = dict(os.environ, INIX_VIRAPTOR_ACTOOL=os.environ["INIX_VIRAPTOR_ACTOOL"])

    # actool: the "thinned" compile (the one Swift Build copies into the bundle)
    thin = [c for c in cmdlines(a.log, "actool", "assetcatalog_output/thinned")]
    if not thin: fail("no thinned actool command line in the log")
    c = replace(thin[0], **{"--compile": a.work + "/actool", "--export-dependency-info": a.work + "/actool.dep", "--output-partial-info-plist": a.work + "/actool.plist"})
    r = subprocess.run([sys.executable, "-I", os.path.join(a.dev, "usr/libexec/inix/scripts/swiftbuild/standins/actool.py")] + c[1:], capture_output=True, env=env, text=True)
    if r.returncode: fail("standalone actool: " + r.stderr)
    built = open(a.bundle + "/Assets.car", "rb").read() if os.path.exists(a.bundle + "/Assets.car") else fail("bundle has no Assets.car")
    if built != open(a.work + "/actool/Assets.car", "rb").read(): fail("Assets.car differs from the standalone actool output")
    names = sorted({x["facet"] or x["name"] for x in car.parse(built)["renditions"]})
    if not {"Brand", "Logo"} <= set(names): fail(f"Assets.car lacks expected assets: {names}")
    res["assets_car"] = {"bytes": len(built), "renditions": len(car.parse(built)["renditions"]), "facets": names, "equals_standalone": True}

    # xcstringstool: replay compile, then convert like Swift Build (binary) via l10n.py, and compare with the bundle
    comp = [c for c in cmdlines(a.log, "xcstringstool") if c[1] == "compile" and "--dry-run" not in c]
    if not comp: fail("no xcstringstool compile in the log")
    c = replace(comp[0], **{"--output-directory": a.work + "/xcs"})
    r = subprocess.run([sys.executable, "-I", os.path.join(a.dev, "usr/libexec/inix/scripts/swiftbuild/standins/xcstringstool.py")] + c[1:], capture_output=True, text=True)
    if r.returncode: fail("standalone xcstringstool: " + r.stderr)
    src = c[-1]
    subprocess.run([sys.executable, "-I", os.path.join(REPO, "scripts/l10n/l10n.py"), "xcstrings", src, a.work + "/l10n-binary", "--encoding", "binary"], check=True, capture_output=True)
    files = sorted(os.path.relpath(p, a.work + "/l10n-binary") for p in glob.glob(a.work + "/l10n-binary/*/*"))
    if not files: fail("l10n.py wrote nothing")
    for f in files:
        got = a.bundle + "/" + f
        if not os.path.exists(got): fail(f"bundle lacks {f}")
        raw = open(got, "rb").read()
        if not raw.startswith(b"bplist00"): fail(f"{f} is not a binary plist")
        # Content, not bytes: Swift Build's builtin-copyStrings writes dictionary keys in a per-process hash order, so the same input gives different bytes per run.
        if plistlib.loads(raw) != plistlib.loads(open(a.work + "/l10n-binary/" + f, "rb").read()): fail(f"{f} differs from the standalone l10n.py output")
        if not os.path.exists(a.work + "/xcs/" + f): fail(f"standalone xcstringstool did not write {f}")
    res["strings"] = {"files": files, "equal_standalone_content": True, "byte_equal": "not claimed: Swift Build writes dictionary keys in per-process order"}

    # ibtool
    ib = cmdlines(a.log, "ibtool")
    if not ib: fail("no ibtool command line in the log")
    c = replace(ib[0], **{"--compile": a.work + "/B.nib", "--output-partial-info-plist": a.work + "/ib.plist"})
    r = subprocess.run([sys.executable, "-I", os.path.join(a.dev, "usr/libexec/inix/scripts/swiftbuild/standins/ibtool.py")] + c[1:], capture_output=True, text=True)
    if r.returncode: fail("standalone ibtool: " + r.stderr)
    nibs = glob.glob(a.bundle + "/*.nib")
    if len(nibs) != 1: fail(f"expected one .nib in the bundle, found {nibs}")
    subprocess.run([sys.executable, "-I", os.path.join(REPO, "scripts/ib/xib2nib.py"), c[-1], a.work + "/direct.nib"], check=True, env={**os.environ, "INIX_IB_XCODE": "27"})  # the stand-in's version
    b = open(nibs[0], "rb").read()
    if not (b == open(a.work + "/B.nib", "rb").read() == open(a.work + "/direct.nib", "rb").read()): fail(".nib differs from the standalone output")
    if not b.startswith(b"NIBArchive"): fail(".nib is not a NIBArchive")
    res["nib"] = {"file": os.path.basename(nibs[0]), "bytes": len(b), "equals_standalone": True}
    print(json.dumps(res, indent=1))
    if a.json: json.dump(res, open(a.json, "w"), indent=1)


if __name__ == "__main__":
    main()
