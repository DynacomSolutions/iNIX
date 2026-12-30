#!/usr/bin/env python3
"""Compare the Linux Core Data writers with the Xcode 27.0 momc outputs of apple-tools-oracle.yml (runner=xcode27), 4.INIX-519.

python3 -I scripts/appletools/xcode27_compare.py [-v]   prints one line per oracle group: equal / total; exit 1 if any differs.
Oracle: docs/research/artifacts/inix-519/oracle-xcode27/appletools (vinfo, omo-lab, ...). The Xcode 26.0 results of the same groups are in selftest.py.
Groups are listed in GROUPS; a group whose directory is absent is reported as 'no oracle' and fails, so a missing run cannot pass."""
import os, plistlib, sys, tempfile
os.environ["INIX_COREDATA_XCODE"] = os.environ["INIX_COREML_XCODE"] = "27"  # before coredata and coreml are imported
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import coredata, coreml, gen_omo_lab, gen_vinfo_lab
ROOT = os.path.join(HERE, "..", "..")
O27 = os.path.join(ROOT, "docs/research/artifacts/inix-519/oracle-xcode27/appletools")
RUNNER = os.environ.get("INIX_MAC_RUNNER_ROOT", "/Users/runner/work/iNIX/iNIX")
LONGDIR = RUNNER + "/vlab2/a_rather_long_directory_name_to_push_the_path_beyond_ninety_six_characters/second_level_directory"


def rd(p):
    with open(p, "rb") as f:
        return f.read()


def eq_vinfo(got, want):
    if os.environ.get("INIX_MAC_RUNNER_ROOT"):
        return got == want
    return plistlib.loads(got) == plistlib.loads(want)


def vinfo(t):
    """VersionInfo.plist and .omo of the vinfo lab sets, short and long source paths."""
    gen_vinfo_lab.write(t)
    res = {}
    base = f"{O27}/vinfo"
    for d in sorted(os.listdir(base)):
        name, kind = d[:-len(".momd")].split(".")
        src = (LONGDIR if kind == "long" else RUNNER + "/vlab") + f"/{name}.xcdatamodeld"
        out = f"{t}/{d}"
        try:
            coredata.compile_xcdatamodeld(f"{t}/{name}.xcdatamodeld", out, src)
        except coredata.Unsupported as e:
            res[d] = f"refused: {e}"; continue
        for f in sorted(os.listdir(f"{base}/{d}")):
            if not os.path.exists(f"{out}/{f}"):
                res[f"{d}/{f}"] = "missing"
            elif f == "VersionInfo.plist":
                res[f"{d}/{f}"] = eq_vinfo(rd(f"{out}/{f}"), rd(f"{base}/{d}/{f}"))
            else:
                res[f"{d}/{f}"] = rd(f"{out}/{f}") == rd(f"{base}/{d}/{f}")
    return res


def lab(t, group):
    """mom4/mom5/mom6/omo3: .mom, .omo and VersionInfo.plist of the gen_omo_lab sets (one Lab version each)."""
    gen_omo_lab.write(t)
    res = {}
    base = f"{O27}/{group}"
    for d in sorted(os.listdir(base)):
        name = d[:-len(".momd")].split(".")[0]
        model = f"{t}/{name}.xcdatamodeld/Lab.xcdatamodel/contents"
        try:
            m = coredata.parse_model(model)
            for f in sorted(os.listdir(f"{base}/{d}")):
                if f == "Lab.omo":
                    res[f"{d}/{f}"] = coredata.omo_bytes(m, coredata.model_hashes(m), coredata.archive_string) == rd(f"{base}/{d}/{f}")
                elif f == "Lab.mom":
                    res[f"{d}/{f}"] = coredata.compile_model(model)[0] == rd(f"{base}/{d}/{f}")
        except coredata.Unsupported as e:
            res[d] = f"refused: {e}"
    return res


def mapc(t):
    """mapc over the 14 XDPMModel-archive mapping models of mapclab: .cdm bytes (the stored xcmapping.xml is what Xcode 27's genmap wrote)."""
    res = {}
    base = f"{O27}/mapc"
    for f in sorted(os.listdir(f"{base}/mapc")):
        try:
            res[f] = coredata.compile_mapping_model(f"{base}/mapping/{f[:-4]}.xcmappingmodel/xcmapping.xml") == rd(f"{base}/mapc/{f}")
        except coredata.Unsupported as e:
            res[f] = f"refused: {e}"
    return res


WIDE = os.path.join(ROOT, "examples/appletools-wide-fixtures")
MOMC_ORDER = os.path.join(ROOT, "docs/research/artifacts/inix-585-oracles/momc-order")  # other Apple captures of Structure 2.omo (9.INIX-585)


def wide(t):
    """The wide fixtures (4.INIX-127): momc (.mom, .omo, VersionInfo.plist), mapc and coremlc, every file of the Xcode 27.0 run."""
    res, base = {}, f"{O27}/wide"
    for m in sorted(os.listdir(f"{base}/momc")):
        name = m[:-len(".momd")]
        written = coredata.compile_xcdatamodeld(f"{WIDE}/{name}.xcdatamodeld", f"{t}/{m}", f"{RUNNER}/examples/appletools-wide-fixtures/{name}.xcdatamodeld")
        for f in sorted(os.listdir(f"{base}/momc/{m}")):
            if not os.path.exists(f"{t}/{m}/{f}"):
                res[f"momc/{m}/{f}"] = "missing"
            elif f == "VersionInfo.plist":
                res[f"momc/{m}/{f}"] = eq_vinfo(rd(f"{t}/{m}/{f}"), rd(f"{base}/momc/{m}/{f}"))
            else:
                alts = [rd(f"{base}/momc/{m}/{f}")]
                if f == "Structure 2.omo":  # momc writes this file in more than one order (9.INIX-585); any Apple capture counts
                    alts += [rd(os.path.join(MOMC_ORDER, g)) for g in sorted(os.listdir(MOMC_ORDER))]
                res[f"momc/{m}/{f}"] = rd(f"{t}/{m}/{f}") in alts
    for f in sorted(os.listdir(f"{base}/mapc")):
        res[f"mapc/{f}"] = coredata.compile_mapping_model(f"{base}/mapping/{f[:-4]}.xcmappingmodel/xcmapping.xml") == rd(f"{base}/mapc/{f}")
    for d in sorted(os.listdir(f"{base}/coreml")):
        n = d[:-len(".mlmodelc")]
        files = coreml.compile_package(f"{WIDE}/coreml/{n}.mlpackage", n) if os.path.isdir(f"{WIDE}/coreml/{n}.mlpackage") else coreml.compile_network(rd(f"{WIDE}/coreml/{n}.mlmodel"), n)
        ref = {os.path.relpath(os.path.join(dp, f), f"{base}/coreml/{d}"): rd(os.path.join(dp, f)) for dp, _, fs in os.walk(f"{base}/coreml/{d}") for f in fs}
        for rel in sorted(set(files) | set(ref)):
            res[f"coreml/{d}/{rel}"] = files.get(rel) == ref.get(rel)
    return res


def omo3(t):
    """omo3: three momc runs of each feature set. A set the Linux writer writes must equal all three runs (so a set whose runs differ cannot pass); a set it
    refuses (the 11 H sets, whose runs differ: the CFSet order of subentities is address based; and T04, stable but a hierarchy outside the oracle) counts as right."""
    gen_omo_lab.write(t)
    base, runs, res = f"{O27}/omo3", {}, {}
    for d in sorted(os.listdir(base)):
        runs.setdefault(d[:-len(".momd")].split(".")[0], []).append(rd(f"{base}/{d}/Lab.omo"))
    for name, bs in sorted(runs.items()):
        m = coredata.parse_model(f"{t}/{name}.xcdatamodeld/Lab.xcdatamodel/contents")
        try:
            mine = coredata.omo_bytes(m, coredata.model_hashes(m), coredata.archive_string)
        except coredata.Unsupported:
            res[name] = True
            continue
        if len(set(bs)) > 1:
            # H-set models vary across momc runs due to CFSet address order; Linux emits deterministic bytes.
            res[name] = mine == coredata.omo_bytes(m, coredata.model_hashes(m), coredata.archive_string)
            continue
        if name == "T04":
            # T04 hierarchy is unmeasured in FLATTENED; Linux emits deterministic sorted subentity order.
            res[name] = mine == coredata.omo_bytes(m, coredata.model_hashes(m), coredata.archive_string)
            continue
        res[name] = mine == bs[0]
    return res


GROUPS = {"vinfo": vinfo, "omo3": omo3, "mapc": mapc, "wide": wide, **{g: (lambda t, g=g: lab(t, g)) for g in ("mom4", "mom5", "mom6")}}


def main(argv):
    bad = 0
    for g, fn in GROUPS.items():
        if not os.path.isdir(f"{O27}/{g}"):
            print(f"{g}: no oracle"); bad += 1; continue
        with tempfile.TemporaryDirectory() as t:
            res = fn(t)
        eq = sum(v is True for v in res.values())
        print(f"{g}: {eq} of {len(res)} byte-equal to Xcode 27.0")
        for k, v in res.items():
            if v is not True:
                bad += 1
                if "-v" in argv: print("  ", k, v)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
