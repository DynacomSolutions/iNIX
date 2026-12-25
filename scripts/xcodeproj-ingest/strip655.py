#!/usr/bin/env python3
"""3.INIX-655: PbxCp's strip of the fixture's embedded Core.framework (PBXCP_STRIP_UNSIGNED_BINARIES at its default, YES) against Xcode 26 and 27.

  strip655.py record --oracle-log LOG --run ID --out ORACLE.json
      ORACLE.json (strip655-oracle-v1) from the job log of an xcodebuild-oracle run, suite strip655 (oracle655.sh): per SDK-CONFIG cell the
      build's exit status, Xcode's copy task line, and input/output pairs of Xcode's strip: Core.framework/Core before and after PbxCp's
      copy, and the App executable under `-D -S -no_atom_info`, `-S` and `-D -S`. Inputs gzip+base64, outputs sha256 and size.
  strip655.py linux --dir DIR --out LINUX.json
      LINUX.json (strip655-linux-v1) from the build_project.py work directories DIR/SDK-CONFIG (default PBXCP_STRIP_UNSIGNED_BINARIES): the
      copy task's -strip-tool, Core before and after the copy (sha256), and the structure of both (symbols, signature).
  strip655.py check [--evidence DIR]
      offline (CI), from docs/research/evidence/inix-655: (1) scripts/swiftbuild/standins/strip.py on every oracle input gives Xcode's output
      byte for byte; (2) each Linux build ran the stand-in (its -strip-tool is DEVELOPER_DIR/usr/bin/strip) and did not set
      PBXCP_STRIP_UNSIGNED_BINARIES=NO; (3) the Linux copy is the stand-in's output on the Linux input; (4) the Linux strip did what Xcode's
      did: only debugging (N_STAB) symbols removed, the same symbol names kept as Xcode's output where the inputs agree, the same signature
      kind. Exit 1 on any difference.
  strip655.py --self-test
      check on the committed evidence, plus mutants that must be rejected.
Stdlib only.
"""
import argparse, base64, copy, gzip, hashlib, json, os, re, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "swiftbuild", "standins"))
from bundle_compare import oracle_block  # noqa: E402
import strip  # noqa: E402

REPO = os.path.normpath(os.path.join(HERE, "..", ".."))
EVIDENCE = os.path.join(REPO, "docs", "research", "evidence", "inix-655")
CELLS = [f"{sdk}-{cfg}" for sdk in ("iphonesimulator", "iphoneos") for cfg in ("Debug", "Release")]
APP_FLAGS = ["-D -S -no_atom_info", "-S", "-D -S"]
sha = lambda b: hashlib.sha256(b).hexdigest()
gz = lambda b: base64.b64encode(gzip.compress(b, 9, mtime=0)).decode()


def macho(b):
    """Symbols (name, type, sect, desc) without N_STAB, the number of N_STAB entries and the signature kind of a thin Mach-O."""
    n = struct.unpack_from("<I", b, 16)[0]; o = 32; st = cs = None
    for _ in range(n):
        c, s = struct.unpack_from("<II", b, o)
        if c == 2: st = struct.unpack_from("<IIII", b, o + 8)
        if c == 0x1D: cs = struct.unpack_from("<II", b, o + 8)
        o += s
    symoff, nsyms, stroff, _ = st
    syms, stabs = [], 0
    for i in range(nsyms):
        x, t, sect, desc, _ = struct.unpack_from("<IBBhQ", b, symoff + 16 * i)
        if t & 0xE0: stabs += 1; continue
        syms.append([b[stroff + x:b.index(b"\0", stroff + x)].decode() if x else "", t, sect, desc])
    kind = "unsigned"
    if cs:
        f, linker = strip.signature_info(b, *cs)
        kind = "linker-signed" if linker else "signed"
    return {"symbols": syms, "stabs": stabs, "signature": kind, "size": len(b)}


def record(log, run):
    ver = (oracle_block(log, "xcodebuild-version.txt") or "").strip().splitlines()
    cells = {}
    for c in CELLS:
        blk = lambda f: oracle_block(log, f"{c}-{f}")
        raw = lambda f: base64.b64decode(blk(f + ".b64") or "")
        core_in, core_out, app_in = raw("core-in"), raw("core-out"), raw("app-in")
        pairs = [{"name": "core", "flags": "-D -S -no_atom_info", "output_name": "Core", "input_gz_b64": gz(core_in),
                  "output_sha256": sha(core_out), "output_size": len(core_out), "xcode_output": macho(core_out)}]
        for k, fl in enumerate(APP_FLAGS, 1):
            out = raw(f"app-{k}")
            pairs.append({"name": f"app-{k}", "flags": fl, "output_name": "a.out", "input_gz_b64": gz(app_in), "output_sha256": sha(out), "output_size": len(out)})
        task = blk("copy-task.txt") or ""
        cells[c] = {"rc": (blk("rc.txt") or "").strip(), "hand": (blk("hand.txt") or "").strip().splitlines()[-1:],
                    "copy_task": re.sub(r"/\S*/(build|obj)/", r"\1/", task.splitlines()[2].strip()) if len(task.splitlines()) > 2 else "",
                    "core_input": macho(core_in), "pairs": pairs}
    return {"schema": "strip655-oracle-v1", "xcodebuild": ver[0].strip() if ver else None, "build": re.sub(r"^Build version ", "", ver[1].strip()) if len(ver) > 1 else None,
            "run": run, "cells": cells}


def overrides(params):
    """Every build-setting override in a to_pif.py params.json (the --setting values), as KEY -> value."""
    out = {}
    def walk(v):
        if isinstance(v, dict):
            for k, x in v.items():
                if isinstance(x, str) and re.fullmatch(r"[A-Z][A-Z0-9_]*", k): out[k] = x
                else: walk(x)
        elif isinstance(v, list):
            for x in v: walk(x)
    walk(json.load(open(params)))
    return out


def linux(d):
    cells = {}
    for c in CELLS:
        sdk, cfg = c.split("-")
        w = os.path.join(d, c)
        res = json.load(open(os.path.join(d, c + ".json")))
        log = open(os.path.join(w, "build.log"), errors="replace").read()
        task = next((m for m in re.findall(r'builtin-copy [^"]*?App\.app/Frameworks', log) if "Core.framework" in m), "")
        tool = (re.search(r"(?<!\S)-strip-tool (\S+)", task) or [None, None])[1]
        prod = os.path.join(w, "dd", "Products", f"{cfg}-{sdk}")
        i, o = open(os.path.join(prod, "Core.framework", "Core"), "rb").read(), open(os.path.join(prod, "App.app", "Frameworks", "Core.framework", "Core"), "rb").read()
        cells[c] = {"status": res["status"], "stage": res.get("stage"), "xcode": res.get("xcode"), "settings": sorted(f"{k}={v}" for k, v in overrides(os.path.join(w, "p", "params.json")).items() if k.startswith(("PBXCP_STRIP", "COPY_PHASE_STRIP"))),
                    "strip_flags": "-strip-unsigned-binaries" in task, "strip_tool": os.path.relpath(tool, os.path.dirname(os.path.dirname(os.path.dirname(tool)))) if tool else None,
                    "input_gz_b64": gz(i), "output_sha256": sha(o), "input": macho(i), "output": macho(o)}
    return {"schema": "strip655-linux-v1", "cells": cells}


def check_one(oracle, lin):
    major = int(re.search(r"\d+", oracle["xcodebuild"] or "0")[0])
    bad, rows = [], {}
    for c, oc in oracle["cells"].items():
        row = {"pairs": {}, "linux": None}
        if oc["rc"] != "rc=0": bad.append(f"{c}: Xcode build {oc['rc']}")
        if "-strip-unsigned-binaries" not in oc["copy_task"]: bad.append(f"{c}: Xcode's copy did not strip")
        for p in oc["pairs"]:
            try: got = strip.strip_thin(gzip.decompress(base64.b64decode(p["input_gz_b64"])), p["output_name"])
            except strip.Refuse as e: bad.append(f"{c} {p['name']}: stand-in refused: {e}"); continue
            ok = sha(got) == p["output_sha256"]
            row["pairs"][p["name"]] = "equal" if ok else f"differs ({len(got)} bytes, Xcode {p['output_size']})"
            if not ok: bad.append(f"{c} {p['name']} ({p['flags']}): stand-in output differs from Xcode's")
        lc = lin["cells"].get(c)
        if not lc: bad.append(f"{c}: no Linux build"); rows[c] = row; continue
        if (lc.get("xcode") or {}).get("major") != major: bad.append(f"{c}: Linux lane {(lc.get('xcode') or {}).get('major')} is not Xcode {major}")
        if lc["settings"]: bad.append(f"{c}: Linux build sets {lc['settings']}")
        if not lc["strip_flags"]: bad.append(f"{c}: Linux copy did not pass -strip-unsigned-binaries")
        if lc["strip_tool"] != "usr/bin/strip": bad.append(f"{c}: Linux -strip-tool is {lc['strip_tool']}, not DEVELOPER_DIR/usr/bin/strip")
        li = gzip.decompress(base64.b64decode(lc["input_gz_b64"]))
        if sha(strip.strip_thin(li, "Core")) != lc["output_sha256"]: bad.append(f"{c}: Linux copy is not the stand-in's output on the Linux input")
        xo = next(p for p in oc["pairs"] if p["name"] == "core")["xcode_output"]
        lo, lin_in, xin = lc["output"], lc["input"], oc["core_input"]
        if lo["stabs"]: bad.append(f"{c}: Linux output keeps {lo['stabs']} debugging symbols")
        if lo["symbols"] != lin_in["symbols"]: bad.append(f"{c}: Linux strip removed or changed non-debugging symbols")
        if xo["symbols"] != xin["symbols"]: bad.append(f"{c}: Xcode strip removed or changed non-debugging symbols")
        # the same names kept as Xcode's output, apart from what the two linkers put in the input differently (dyld_stub_binder)
        names = lambda s: sorted(x[0] for x in s["symbols"])
        input_extra = sorted(set(names(lin_in)) ^ set(names(xin)))
        out_extra = sorted(set(names(lo)) ^ set(names(xo)))
        if out_extra != input_extra: bad.append(f"{c}: kept symbols differ from Xcode's beyond the inputs: {out_extra} vs {input_extra}")
        if (lo["signature"], lin_in["signature"]) != (xo["signature"], xin["signature"]): bad.append(f"{c}: signature {lin_in['signature']}->{lo['signature']}, Xcode {xin['signature']}->{xo['signature']}")
        row["linux"] = {"strip_tool": lc["strip_tool"], "stabs_removed": lin_in["stabs"], "xcode_stabs_removed": xin["stabs"], "signature": lo["signature"],
                        "input_symbol_difference": input_extra, "status": lc["status"], "stage": lc["stage"]}
        rows[c] = row
    return {"xcode": oracle["xcodebuild"], "build": oracle["build"], "run": oracle.get("run"), "cells": rows, "differences": bad}


def check(evidence):
    return {x: check_one(json.load(open(os.path.join(evidence, f"oracle-xcode{x}.json"))), json.load(open(os.path.join(evidence, f"linux-xcode{x}.json")))) for x in (26, 27)}


def self_test():
    res = check(EVIDENCE)
    for x, r in res.items():
        assert not r["differences"], (x, r["differences"][:5])
        assert all(v == "equal" for c in r["cells"].values() for v in c["pairs"].values()) and sum(len(c["pairs"]) for c in r["cells"].values()) == 16, x
    o = json.load(open(os.path.join(EVIDENCE, "oracle-xcode27.json")))
    l = json.load(open(os.path.join(EVIDENCE, "linux-xcode27.json")))
    def flip(h): return ("0" if h[0] != "0" else "1") + h[1:]
    for mutate, want in ((lambda o, l: o["cells"]["iphoneos-Release"]["pairs"][0].__setitem__("output_sha256", flip(o["cells"]["iphoneos-Release"]["pairs"][0]["output_sha256"])), "differs from Xcode's"),
                         (lambda o, l: l["cells"]["iphonesimulator-Debug"].__setitem__("strip_tool", "/usr/bin/strip"), "not DEVELOPER_DIR"),
                         (lambda o, l: l["cells"]["iphoneos-Debug"].__setitem__("settings", ["PBXCP_STRIP_UNSIGNED_BINARIES=NO"]), "Linux build sets"),
                         (lambda o, l: l["cells"]["iphonesimulator-Release"].__setitem__("output_sha256", flip(l["cells"]["iphonesimulator-Release"]["output_sha256"])), "not the stand-in's output"),
                         (lambda o, l: l["cells"]["iphoneos-Debug"]["output"].__setitem__("signature", "signed"), "signature")):
        mo, ml = copy.deepcopy(o), copy.deepcopy(l)
        mutate(mo, ml)
        assert any(want in d for d in check_one(mo, ml)["differences"]), want
    print("strip655 self-test: Xcode 26 and 27, %d cells each, 16 strip pairs each byte-equal, Linux builds strip with the stand-in; 5 mutants rejected" % len(CELLS))


def main():
    if sys.argv[1:] == ["--self-test"]: self_test(); return 0
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=("record", "linux", "check"))
    for n in ("oracle-log", "run", "out", "dir", "evidence"): ap.add_argument("--" + n)
    a = ap.parse_args()
    if a.cmd == "check":
        res = check(a.evidence or EVIDENCE)
        for x, r in res.items():
            for d in r["differences"]: print(f"Xcode {x}: {d}")
            print("strip655 check (%s %s): %d cells, %d differences" % (r["xcode"], r["build"], len(r["cells"]), len(r["differences"])))
        return 1 if any(r["differences"] for r in res.values()) else 0
    res = record(a.oracle_log, a.run) if a.cmd == "record" else linux(a.dir)
    text = json.dumps(res, indent=1, sort_keys=True) + "\n"
    open(a.out, "w").write(text) if a.out else sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
