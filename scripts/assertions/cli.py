#!/usr/bin/env python3
"""Assert the binaries, bundles and signatures of built lab outputs (10.INIX-052), through assertlib.py.

  python3 -I cli.py lab ROOT [--rcodesign BIN] [--expect JSON]   every .app/.appex/.framework/.ipa below ROOT (mutant folders named mut-* skipped): bundle checks; a bundle named in lab-expectations.json (10.INIX-260) is held to its declared platform,
                                                   privacy manifest, extension points and executable architectures; a bundle below a signed/ folder must be signed; and, with --rcodesign, the ad hoc signature of each .app that has a _CodeSignature. Exit 1 if nothing found or any check fails.
  python3 -I cli.py bundle PATH [--platform P] [--privacy] [--extension POINT]...
  python3 -I cli.py binary PATH [--platform P] [--arch A] [--minos V] [--sdk V] [--dep D]... [--no-dep D]...
"""
import argparse, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import assertlib


EXPECT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lab-expectations.json")


def declared(p, spec):
    """10.INIX-260: a lab's declared expectation: platform, privacy manifest, extension points (exact set) and per-executable platform and architectures."""
    res = assertlib.bundle(p, platform=spec.get("platform"), privacy=spec.get("privacy", False), extensions=spec.get("extensions", []))
    skip = tuple(f"{os.path.basename(p)}/{f}: " for f in spec.get("synthetic_frameworks", []))  # suite.py stage_framework copies the app executable and writes a four-key Info.plist
    res = {k: v for k, v in res.items() if not k.startswith(skip)}
    for exe, e in spec.get("executables", {}).items():
        for arch in e["archs"]: res.update(assertlib.binary(os.path.join(p, exe), platform=e["platform"], arch=arch))
        if not os.path.isfile(os.path.join(p, exe)): res[f"{exe}: declared executable exists"] = False
    return res


def lab(root, rcodesign, expect=None):
    expect = expect or {}; res = {}; found = 0
    for dp, dn, fn in os.walk(root):
        apps = sorted(d for d in dn if d.endswith(".app") and not os.path.islink(os.path.join(dp, d)))
        dn[:] = sorted(d for d in dn if not d.startswith("mut-") and d not in apps)  # a bundle is checked whole, its nested bundles with it
        for n in apps + sorted(f for f in fn if f.endswith(".ipa")):
            p = os.path.join(dp, n); rel = os.path.relpath(p, root); found += 1
            spec = expect.get(n)
            res.update({f"{rel}: {k}": v for k, v in (declared(p, spec) if spec else assertlib.bundle(p)).items()})
            signed = any(os.path.isfile(os.path.join(p, c, "_CodeSignature/CodeResources")) for c in ("", "Contents"))
            if "signed" in rel.split(os.sep)[:-1] and n.endswith(".app"): res[f"{rel}: lab output under signed/ carries a _CodeSignature"] = signed
            # adhoc.verify is ad hoc only; suite.py CMS-verifies the identity bundles
            if rcodesign and n.endswith(".app") and signed and "identity" not in rel.split(os.sep): res.update({f"{rel}: {k}": v for k, v in assertlib.signature(p, rcodesign).items()})
    res["at least one bundle found under the lab root"] = found > 0
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); sp = ap.add_subparsers(dest="cmd", required=True)
    l = sp.add_parser("lab"); l.add_argument("root"); l.add_argument("--rcodesign"); l.add_argument("--expect", default=EXPECT)
    b = sp.add_parser("bundle"); b.add_argument("path"); b.add_argument("--platform"); b.add_argument("--privacy", action="store_true"); b.add_argument("--extension", action="append")
    m = sp.add_parser("binary"); m.add_argument("path"); [m.add_argument("--" + k) for k in ("platform", "arch", "minos", "sdk")]; m.add_argument("--dep", action="append", default=[]); m.add_argument("--no-dep", action="append", default=[])
    a = ap.parse_args()
    r = (lab(a.root, a.rcodesign, json.load(open(a.expect))) if a.cmd == "lab" else assertlib.bundle(a.path, a.platform, a.privacy, a.extension) if a.cmd == "bundle"
         else assertlib.binary(a.path, a.platform, a.arch, a.minos, a.sdk, deps=a.dep, no_deps=a.no_dep))
    for k, v in r.items(): print(("ok   " if v else "FAIL ") + k)
    print(f"{sum(r.values())}/{len(r)} checks hold"); sys.exit(0 if r and all(r.values()) else 1)
