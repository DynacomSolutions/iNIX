#!/usr/bin/env python3
"""Compare the driver libraries (`metal -o`, Swift Build's default.metallib) the native writer produces with Xcode's, byte for byte (4.INIX-547).

  python3 -I scripts/appletools/bytes_547.py [--json OUT] [--xcode 26|27] [FILTER ...]

Two comparisons over docs/research/artifacts/inix-547/oracle-xcode26 and -xcode27 (driver libraries `metal -o` wrote on the Mac VM, scripts/metal-wine/oracle547.sh):
  corpus      the 70 libraries of the 532 corpus (10 sources, 7 platforms) compiled from the MSL source by msl.compile_library_native(driver=...): the whole chain, no Apple tool;
  reflection  every library (corpus, the shapes of examples/metal-reflection-probes, the 54 wide kernels on Xcode 27): the AIRR FlatBuffer of each function written from the metadata of the
              library's own bitcode (llvm-dis) must equal Apple's, and the container written around them must equal the whole file. A function the writer refuses (reflect.Unsupported) is
              counted as refused, never as equal.
The library UUID is computed (metal.library_uuid), not taken from the oracle.
"""
import json, os, struct, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import cmp532, metal, msl, reflect

ROOT = cmp532.ROOT
PLAT = {0x81: "macosx", 0x82: "iphoneos", 0x83: "appletvos", 0x8b: "xros", 0x87: "iphonesimulator", 0x88: "appletvsimulator", 0x8c: "xrsimulator"}


def oracle_dir(xv): return os.path.join(ROOT, f"docs/research/artifacts/inix-547/oracle-xcode{xv}")


def uuid_of(b): i = b.index(b"UUID"); return b[i + 6:i + 22]


def corpus(xv, only=()):
    out = {}
    cases = json.load(open(os.path.join(ROOT, f"examples/metal-wine-corpus/cases-532-x{xv}.json")))["cases"]
    for c in cases:
        if only and not any(o in c["id"] for o in only): continue
        name = c["id"] + "-driver.metallib"; path = os.path.join(oracle_dir(xv), name)
        if not os.path.exists(path): continue
        want = open(path, "rb").read(); plat = c["id"].rsplit("-", 1)[1] + ("27" if xv == "27" else "")
        try: air, lib = msl.compile_library_native(open(os.path.join(ROOT, c["src"])).read(), plat, os.path.basename(c["src"]), driver=(name, None))
        except metal.Unsupported as e: out[c["id"]] = f"refused: {e}"; continue
        out[c["id"]] = lib == want
    return out


def reflection(xv, only=()):
    """id -> list of per function results (True, 'refused: ...', False) and the whole-file result."""
    out = {}
    for f in sorted(os.listdir(oracle_dir(xv))):
        if not f.endswith("-driver.metallib") or (only and not any(o in f for o in only)): continue
        want = open(os.path.join(oracle_dir(xv), f), "rb").read(); p = metal.parse(want); fs = p.get("functions") or [p]
        plat = PLAT[p["os"]] + ("27" if p["os_version"] == 27 else "")
        got, res, consts = [], [], []
        blobs = split_reflection(want)
        for fn, w in zip(fs, blobs):
            text = metal.disasm(fn["bitcode"])
            try: r = reflect.reflect_function(text, fn["name"])
            except reflect.Unsupported as e: res.append(f"refused: {e}"); got = None; continue
            res.append(r == w)
            if got is not None: got.append(r)
        whole = None
        if got is not None:
            funcs = []
            for fn in fs:
                rows, named = reflect.parse_md(metal.disasm(fn["bitcode"]))
                cs = [(rows[c][2][1], rows[c][1][1], rows[c][3][1], int(bool(rows[c][4][1]))) for c in named.get("air.function_constants", [])]
                funcs.append(dict(name=fn["name"], type=fn["type"], bitcode=fn["bitcode"], air=fn["air"], lang=fn["lang"], consts=cs or None, stage_in=reflect.stage_in(metal.disasm(fn["bitcode"]), fn["name"]), layer=reflect.layer_type(metal.disasm(fn["bitcode"]), fn["name"])))
            whole = metal.pack_multi(funcs, plat, driver=(f, got, None)) == want
        out[f[:-len("-driver.metallib")]] = {"functions": res, "file": whole}
    return out


def split_reflection(b):
    """The AIRR FlatBuffer of every function of a driver library, in function order."""
    total, fo, fsz, po, psz, vo, vsz, bo, bsz = struct.unpack_from("<9Q", b, 16)
    tail = b[bo + bsz:]; i = tail.index(b"ENDT") + 4; n, = struct.unpack_from("<I", tail, i); p = i + 4; out = []
    for _ in range(n):
        ln, = struct.unpack_from("<I", tail, p); blob = tail[p:p + ln]; j = blob.index(b"AIRR") - 4; out.append(blob[j:len(blob) - 4]); p += ln
    return out


if __name__ == "__main__":
    a = sys.argv[1:]; js = None; xvs = ("26", "27")
    if "--json" in a: i = a.index("--json"); js = a[i + 1]; del a[i:i + 2]
    if "--xcode" in a: i = a.index("--xcode"); xvs = (a[i + 1],); del a[i:i + 2]
    report = {}; bad = 0
    for xv in xvs:
        if not os.path.isdir(oracle_dir(xv)): continue
        c = corpus(xv, a); r = reflection(xv, a)
        eq = sum(v is True for v in c.values()); nfun = sum(len(v["functions"]) for v in r.values()); fe = sum(x is True for v in r.values() for x in v["functions"])
        ref = [(k, x) for k, v in r.items() for x in v["functions"] if isinstance(x, str)]; diff = [(k, i) for k, v in r.items() for i, x in enumerate(v["functions"]) if x is False]
        print(f"Xcode {xv}: corpus {eq} of {len(c)} libraries byte-equal; reflection {fe} of {nfun} functions equal, {len(ref)} refused, {len(diff)} different; whole files {sum(v['file'] is True for v in r.values())} of {len(r)}")
        for k, v in c.items():
            if v is not True: print("  corpus", k, v)
        for k, x in ref: print("  refused", k, x)
        for k, i in diff: print("  DIFFERENT", k, i)
        report[xv] = {"corpus": c, "reflection": r}; bad += len(diff) + sum(v is False for v in c.values())
    if js: json.dump(report, open(js, "w"), indent=1)
    sys.exit(1 if bad else 0)
