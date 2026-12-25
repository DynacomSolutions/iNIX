#!/usr/bin/env python3
"""4.INIX-574: build examples/strings-fixtures on Linux and compare the bundle's .strings files with what Xcode's builtin-copyStrings writes.

  strings574.py build --work WORK --sdks SDKS [--ro DIR ...] [--cells C,...]
  strings574.py compare --linux WORK --oracle 26=LOG --oracle 27=LOG --out JSON
  strings574.py --self-test

build: per cell (oracle574.sh's cells: macosx with STRINGS_FILE_OUTPUT_ENCODING unset, UTF-16, UTF-8, binary and UTF-32, and iphonesimulator unset)
to_pif.py writes the PIF (host, parse only) and swbuild_sandboxed.sh runs `swbuild build` in sandbox.sh, with its documented environment (SWBUILD,
DEV, HOSTBIN, ...). Writes WORK/<cell>.txt in the oracle's format (`rc=`, then `# files` and one `PATH BASE64` line per .strings file).
compare: reads the =====BEGIN <cell>.txt===== blocks of oracle574.sh job logs (xcodebuild-oracle, suite strings574) and wants, per cell and lane,
the same rc and the same bytes for every .strings file. Any difference is a failure; nothing is excused.
"""
import argparse, base64, json, os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
FX = os.path.join(REPO, "examples", "strings-fixtures")
CELLS = {"macosx-unset": "arm64-apple-macosx", "macosx-UTF-16": "arm64-apple-macosx", "macosx-UTF-8": "arm64-apple-macosx",
         "macosx-binary": "arm64-apple-macosx", "macosx-UTF-32": "arm64-apple-macosx", "iphonesimulator-unset": "arm64-apple-ios-simulator"}


def strings_files(bundle):
    out = []
    for dp, _, fns in os.walk(bundle):
        for f in fns:
            if f.endswith(".strings"):
                p = os.path.join(dp, f)
                out.append(("./" + os.path.relpath(p, bundle), base64.b64encode(open(p, "rb").read()).decode()))
    return sorted(out)


def build(a):
    env = os.environ
    for k in ("SWBUILD", "DEV", "HOSTBIN", "INIX_RCODESIGN", "INIX_BITCODE_STRIP", "INIX_VIRAPTOR_ACTOOL", "XCODE_VERSION_PLIST"):
        if not env.get(k): sys.exit(f"strings574: {k} is not set (see swbuild_sandboxed.sh)")
    for c in (a.cells.split(",") if a.cells else list(CELLS)):
        w = os.path.join(a.work, c); os.makedirs(w, exist_ok=True)
        enc = c.split("-", 1)[1]
        extra = [] if enc == "unset" else ["--setting", "STRINGS_FILE_OUTPUT_ENCODING=" + enc]
        r = subprocess.run(["python3", "-I", os.path.join(HERE, "to_pif.py"), "--project", os.path.join(FX, "Strings.xcodeproj"), "--target", "Strings", "--config", "Debug",
                            "--sdk-manifest", os.path.join(a.sdks, "darwin.artifactbundle", "swift-sdk.json"), "--triple", CELLS[c], "--host-swift-bin", env["HOSTBIN"],
                            "--out", os.path.join(w, "p"), "--identity", "", *extra], cwd="/", capture_output=True, text=True)
        if r.returncode:
            open(os.path.join(a.work, c + ".txt"), "w").write("rc=refused\n# to_pif\n" + r.stderr[-600:]); print(c, "refused", flush=True); continue
        log = os.path.join(w, "build.log")
        r = subprocess.run([os.path.join(HERE, "swbuild_sandboxed.sh"), os.path.join(w, "p"), "Strings", os.path.join(w, "dd"), log, FX, a.sdks, *a.ro], capture_output=True, text=True)
        b = [os.path.join(dp, "Strings.bundle") for dp, dns, _ in os.walk(os.path.join(w, "dd", "Products")) if "Strings.bundle" in dns]
        lines = ["rc=%d" % (0 if r.returncode == 0 and b else 65), "# files"] + ["%s %s" % x for x in (strings_files(b[0]) if b else [])]
        open(os.path.join(a.work, c + ".txt"), "w").write("\n".join(lines) + "\n")
        print(c, lines[0], len(lines) - 2, "files", flush=True)


def blocks(text):
    return {m.group(1): m.group(2) for m in re.finditer(r"=====BEGIN (\S+)=====\n(.*?)\n=====END \1=====", text, re.S)}


def parse(txt):
    rc = re.search(r"^rc=(\S+)", txt, re.M)
    files = {}
    sect = txt.split("# files", 1)[1] if "# files" in txt else ""
    for l in sect.strip().splitlines():
        p, _, v = l.partition(" ")
        if p.endswith(".strings"): files[p] = v
    return (rc.group(1) if rc else None), files


def compare_cell(lin, mac):
    (rl, fl), (rm, fm) = parse(lin), parse(mac)
    diffs = []
    if (rl == "0") != (rm == "0"): diffs.append("rc linux=%s xcode=%s" % (rl, rm))
    for p in sorted(set(fl) | set(fm)):
        if p not in fl: diffs.append("missing on Linux: " + p)
        elif p not in fm: diffs.append("not written by Xcode: " + p)
        elif fl[p] != fm[p]: diffs.append("bytes differ: %s linux=%s xcode=%s" % (p, base64.b64decode(fl[p])[:24].hex(), base64.b64decode(fm[p])[:24].hex()))
    return {"rc": {"linux": rl, "xcode": rm}, "files": len(fm), "equal": not diffs, "diffs": diffs}


def compare(a):
    rep = {"cells": {}, "lanes": {}}
    for spec in a.oracle:
        lane, path = spec.split("=", 1)
        bl = blocks(open(path, errors="replace").read())
        rep["lanes"][lane] = bl.get("xcodebuild-version.txt", "").strip().splitlines()
        for c in CELLS:
            lp = os.path.join(a.linux, c + ".txt")
            if c + ".txt" not in bl or not os.path.exists(lp): rep["cells"].setdefault(c, {})[lane] = {"equal": False, "diffs": ["no capture"]}; continue
            rep["cells"].setdefault(c, {})[lane] = compare_cell(open(lp).read(), bl[c + ".txt"])
    n = sum(1 for c in rep["cells"].values() for v in c.values()); ok = sum(1 for c in rep["cells"].values() for v in c.values() if v["equal"])
    rep["summary"] = "%d of %d cells equal" % (ok, n)
    json.dump(rep, open(a.out, "w"), indent=1); print(rep["summary"])
    for c, v in rep["cells"].items():
        for lane, r in v.items():
            for d in r["diffs"]: print(c, lane, d)
    return 0 if ok == n else 1


def self_test():
    mac = "rc=0\nSTRINGS_FILE_OUTPUT_ENCODING = UTF-16\n# copy commands\n# notes\n# files\n./Contents/Resources/en.lproj/A.strings //4iAA==\n./Contents/Info.plist sha256=00\n"
    assert compare_cell("rc=0\n# files\n./Contents/Resources/en.lproj/A.strings //4iAA==\n", mac)["equal"]
    r = compare_cell("rc=0\n# files\n./Contents/Resources/en.lproj/A.strings IgA=\n", mac)
    assert not r["equal"] and "bytes differ" in r["diffs"][0], r
    assert "missing on Linux" in compare_cell("rc=65\n# files\n", mac)["diffs"][1]
    assert blocks("=====BEGIN a.txt=====\nx\n=====END a.txt=====\n") == {"a.txt": "x"}
    # the committed evidence: the Linux capture (swbuild with patch 0017) against both Mac captures
    art = os.path.join(REPO, "docs", "research", "artifacts")
    for lane in ("26", "27"):
        bl = blocks(open(os.path.join(art, "inix-574-strings-oracle-xcode%s.txt" % lane)).read())
        for c in CELLS:
            r = compare_cell(open(os.path.join(art, "inix-574-strings-linux", c + ".txt")).read(), bl[c + ".txt"])
            assert r["equal"] and r["files"] == 10, (lane, c, r)
    print("strings574 self-test: ok (12 committed cells equal)")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test(); sys.exit(0)
    ap = argparse.ArgumentParser(); sp = ap.add_subparsers(dest="cmd", required=True)
    b = sp.add_parser("build"); b.add_argument("--work", required=True); b.add_argument("--sdks", required=True); b.add_argument("--ro", action="append", default=[]); b.add_argument("--cells")
    c = sp.add_parser("compare"); c.add_argument("--linux", required=True); c.add_argument("--oracle", action="append", required=True); c.add_argument("--out", required=True)
    a = ap.parse_args()
    sys.exit(build(a) if a.cmd == "build" else compare(a))
