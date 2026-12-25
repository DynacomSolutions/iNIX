#!/usr/bin/env python3
"""7.INIX-215/216 offline self-test (no SDK, no Swift): the probe table points at real sources and inventory rows, and assertions.py accepts a
synthetic watchOS and visionOS bundle and rejects each mutation of it.

  python3 -I scripts/watch-vision-probes/selftest.py
"""
import csv, os, plistlib, shutil, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import assertions, probes as P  # noqa: E402
sys.path.insert(0, os.path.join(P.REPO, "scripts", "bundle"))
import assemble, common  # noqa: E402

fail = 0


def expect(label, ok):
    global fail
    print(("ok   " if ok else "FAIL ") + label)
    fail += 0 if ok else 1


inv = {r["id"] for r in csv.DictReader(open(os.path.join(P.REPO, "docs/research/inix-003-api-inventory.csv"), encoding="utf-8"))}
ps = P.probes()
expect(f"{len(ps)} probes: 8 persist-net, 9 media-hw, 4 ui, 2 watch-only, 2 vision-only, 3 both-extra, 3 more vision-only", len(ps) == 31)
expect("the watch-only probes name watchOS and rows that exist", all(p["labels"] == ["watchOS"] for p in ps if p["group"] == "watch-extra") and [p["rows"][0] for p in ps if p["group"] == "watch-extra"] == ["system-stat", "uikit-nstexttable"])
expect("the vision-only probes name visionOS and rows that exist", all(p["labels"] == ["visionOS"] for p in ps if p["group"] == "vision-extra") and [p["rows"][0] for p in ps if p["group"] == "vision-extra"] == ["watchconnectivity", "storyboard", "healthkit", "system-stat", "uikit-nstexttable"])
expect("the both-extra probes name both platforms and the 7.INIX-290 rows", all(p["labels"] == ["watchOS", "visionOS"] for p in ps if p["group"] == "both-extra") and [p["rows"][0] for p in ps if p["group"] == "both-extra"] == ["app-groups", "universal-links", "storekit"])
expect("every probe source exists", all(os.path.isfile(s) for p in ps for s in p["srcs"]))
expect("every evidenced row is an inventory row", all(r in inv for p in ps for r in p["rows"]))
expect("probe ids are unique", len({p["id"] for p in ps}) == len(ps))

with tempfile.TemporaryDirectory() as d:
    for tid, t in P.TARGETS.items():
        exe = os.path.join(d, tid + ".bin")
        cpu = {0x0200000C: (0x0200000C, 1)}.get(t["cpu"][0], t["cpu"])
        open(exe, "wb").write(common.make_macho(t["plat"], deps=["/System/Library/Frameworks/Security.framework/Security"], minos=tuple(int(x) for x in t["minos"].split(".")), cpu=cpu))
        spec = {"kind": "app", "platform": t["plat"], "name": "Probe", "bundle_id": "uk.co.dynacom.test", "executable": exe, "min_os": t["minos"], "sdk": {"canonical": t["plat"] + "27.0", "version": "27.0"},
                "info": {"NSFaceIDUsageDescription": "x"}, "independent": t["label"] == "watchOS"}
        out = os.path.join(d, tid)
        os.makedirs(out)
        app = assemble.assemble(spec, out)
        good = assertions.assert_bundle(app, t, ["Foundation", "Security"], usage=["NSFaceIDUsageDescription"])
        expect(f"{tid}: synthetic bundle passes {len(good)} checks", all(good.values()))
        bad = lambda **kw: [k for k, v in assertions.assert_bundle(app, t, **kw).items() if not v]
        expect(f"{tid}: an unlinked framework is rejected", any("links CryptoKit" in k for k in bad(fw=["CryptoKit"])))
        expect(f"{tid}: a missing usage string is rejected", any("NSCameraUsageDescription" in k for k in bad(fw=[], usage=["NSCameraUsageDescription"])))
        expect(f"{tid}: a missing resource is rejected", any("Tiny.mlmodelc" in k for k in bad(fw=[], files=["Tiny.mlmodelc"])))
        expect(f"{tid}: a missing lproj set is rejected", any("lproj" in k for k in bad(fw=[], lproj=True)))
        wrong = dict(t, minos="99.0")
        expect(f"{tid}: a wrong minos is rejected", any("minos" in k for k in [k for k, v in assertions.assert_bundle(app, wrong, []).items() if not v]))
        wrong = dict(t, cpu=(0x01000007, 3))
        expect(f"{tid}: a wrong architecture is rejected", any("Mach-O cputype" in k for k in [k for k, v in assertions.assert_bundle(app, wrong, []).items() if not v]))
sys.exit(1 if fail else 0)
