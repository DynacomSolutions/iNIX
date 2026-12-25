#!/usr/bin/env python3
"""4.INIX-554: PlistBuddy cases, run against real /usr/libexec/PlistBuddy on the Mac (oracle) and against the Linux stand-in, then compared.

  plistbuddy_oracle.py run TOOL OUT.json        TOOL is /usr/libexec/PlistBuddy, or `stand-in` for plistbuddy.py next to this file
  plistbuddy_oracle.py compare ORACLE.json OTHER.json

Every case copies one fixture (examples/plistbuddy-fixtures, or the pbxproj of examples/xcodeproj-multi) into an empty folder as `f.plist`
(or `missing.plist`, never created), runs TOOL with the case's arguments and the file name, with TZ=UTC and cwd that folder, and records
rc, stdout, stderr and the file's bytes afterwards. The cases are the commands the corpus Run Scripts use (stats `Stats`: Print of a
nested pbxproj key, Set of an Info.plist key) plus the types, errors and file formats around them. Only our own fixtures are used.
`compare` wants every field equal; a whole-file Print of a dictionary with more than one key is also accepted when only the line order
differs (CFDictionary order is a hash order), and that is reported.
"""
import base64, json, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.realpath(os.path.join(HERE, "../../.."))
FIX = {"info": "examples/plistbuddy-fixtures/Info.plist", "types": "examples/plistbuddy-fixtures/types.plist",
       "bin": "examples/plistbuddy-fixtures/types.bplist", "pbx": "examples/xcodeproj-multi/Multi.xcodeproj/project.pbxproj", "none": None}
C = lambda *cmds: [x for c in cmds for x in ("-c", c)]
CASES = [
    # stats `Stats` Run Script, as it is written there
    ("stats-print-pbx", "pbx", C("print :objects:AB0025C00000000000000000:buildSettings:MARKETING_VERSION"), False),
    ("stats-set-short", "info", C("Set :CFBundleShortVersionString 1.0"), False),
    ("stats-print-nocolon", "info", C("Print CFBundleVersion"), False),
    ("stats-set-version", "info", C("Set :CFBundleVersion 851"), False),
    # Print
    ("print-str", "info", C("Print :CFBundleShortVersionString"), False),
    ("print-nested", "info", C("Print :NSExtension:NSExtensionPointIdentifier"), False),
    ("print-utf8", "info", C("Print :NSHumanReadableCopyright"), False),
    ("print-missing", "info", C("Print :Missing"), False),
    ("print-missing-nested", "info", C("Print :NSExtension:Missing:Deeper"), False),
    ("print-all-info", "info", C("Print"), True),
    ("print-all-types", "types", C("Print"), True),
    ("print-types", "types", C("Print :Int", "Print :Real", "Print :Bool", "Print :Date", "Print :Data", "Print :Str"), False),
    ("print-arr", "types", C("Print :Arr"), False),
    ("print-arr-index", "types", C("Print :Arr:1", "Print :Arr:2:k"), False),
    ("print-arr-oob", "types", C("Print :Arr:7"), False),
    ("print-dict", "types", C("Print :Dict"), False),
    ("print-dict-nocolon", "types", C("Print Dict:Inner"), False),
    ("print-x-dict", "types", ["-x"] + C("Print :Dict"), False),
    ("print-x-str", "types", ["-x"] + C("Print :Str"), False),
    ("print-x-all", "types", ["-x"] + C("Print"), False),
    ("print-pbx-version", "pbx", C("Print :objectVersion"), False),
    ("print-bin", "bin", C("Print :Str", "Print :Int"), False),
    # Set
    ("set-spaces", "types", C("Set :Str a b  c"), False),
    ("set-escape", "types", C("Set :Str a&b<c>"), False),
    ("set-int", "types", C("Set :Int 7"), False),
    ("set-int-bad", "types", C("Set :Int abc"), False),
    ("set-real", "types", C("Set :Real 2.25"), False),
    ("set-bool-false", "types", C("Set :Bool false"), False),
    ("set-bool-no", "types", C("Set :Bool NO"), False),
    ("set-arr-item", "types", C("Set :Arr:0 z"), False),
    ("set-arr-oob", "types", C("Set :Arr:9 x"), False),
    ("set-container", "types", C("Set :Dict v"), False),
    ("set-missing", "types", C("Set :Missing 1"), False),
    ("set-then-print", "info", C("Set :CFBundleVersion 42", "Print :CFBundleVersion"), False),
    ("set-bin", "bin", C("Set :Str changed"), False),
    ("set-pbx", "pbx", C("Set :objectVersion 70"), False),
    ("set-save", "info", C("Set :CFBundleVersion 9", "Save"), False),
    # Add and Delete
    ("add-string", "types", C("Add :New string hello world"), False),
    ("add-types", "types", C("Add :NewI integer 3", "Add :NewB bool true", "Add :NewR real 0.5", "Add :NewA array", "Add :NewA:0 string x",
                             "Add :NewD dict", "Add :NewD:k string v"), False),
    ("add-arr-append", "types", C("Add :Arr:3 string d", "Print :Arr"), False),
    ("add-exists", "types", C("Add :Int integer 1"), False),
    ("delete", "types", C("Delete :Str"), False),
    ("delete-arr", "types", C("Delete :Arr:0"), False),
    ("delete-missing", "types", C("Delete :Missing"), False),
    # files
    ("missing-print", "none", C("Print :X"), False),
    ("missing-add", "none", C("Add :X string y"), False),
    ("unknown-command", "info", C("Frob :X"), False),
    # round 2: what an error does to the commands after it and to the save, and value parsing
    ("error-continue", "info", C("Set :CFBundleVersion 7", "Print :Missing", "Print :CFBundleVersion"), False),
    ("error-first", "info", C("Print :Missing", "Set :CFBundleVersion 7"), False),
    ("unknown-then-set", "info", C("Frob", "Set :CFBundleVersion 8"), False),
    ("badint-then-set", "types", C("Set :Int x", "Set :Str after"), False),
    ("set-int-partial", "types", C("Set :Int 12abc"), False),
    ("set-int-plus", "types", C("Set :Int +4"), False),
    ("set-real-bad", "types", C("Set :Real abc"), False),
    ("set-real-int", "types", C("Set :Real 3"), False),
    ("set-bool-bad", "types", C("Set :Bool maybe"), False),
    ("set-bool-yes", "types", C("Set :Bool false", "Set :Bool YES"), False),
    ("set-bool-one", "types", C("Set :Bool false", "Set :Bool 1"), False),
    ("set-str-number", "types", C("Set :Str 123"), False),
    ("set-str-empty", "types", C("Set :Str"), False),
    ("set-date", "types", C("Set :Date Sat Feb 03 04:05:06 UTC 2024"), False),
    ("set-data", "types", C("Set :Data abc"), False),
    ("add-int-bad", "types", C("Add :N integer x"), False),
    ("add-noval", "types", C("Add :E string"), False),
    ("add-notype", "types", C("Add :E"), False),
    ("add-badtype", "types", C("Add :E frob 1"), False),
    ("add-nested-missing", "types", C("Add :No:Such string 1"), False),
    ("print-root-colon", "types", C("Print :"), True),
    ("print-case", "info", C("PRINT :CFBundleVersion", "pRiNt :CFBundleVersion"), False),
    ("exit-before-save", "info", C("Set :CFBundleVersion 3", "Exit"), False),
    ("save-twice", "info", C("Set :CFBundleVersion 4", "Save", "Set :CFBundleVersion 5"), False),
    ("x-set", "info", ["-x"] + C("Set :CFBundleVersion 6", "Print :CFBundleVersion"), False),
    ("pbx-print-dict", "pbx", C("Print :objects:AB0025C00000000000000000:buildSettings:APPLICATION_EXTENSION_API_ONLY"), False),
]


def run_case(tool, fixture, args, d):
    name = "missing.plist" if fixture is None else "f.plist"
    if fixture: shutil.copyfile(os.path.join(REPO, fixture), os.path.join(d, name))
    argv = [sys.executable, "-I", os.path.join(HERE, "plistbuddy.py")] if tool == "stand-in" else [tool]
    r = subprocess.run(argv + args + [name], cwd=d, capture_output=True, env=dict(os.environ, TZ="UTC", LC_ALL="en_US.UTF-8"), timeout=60)
    p = os.path.join(d, name)
    after = open(p, "rb").read() if os.path.exists(p) else None
    before = open(os.path.join(REPO, fixture), "rb").read() if fixture else None
    b64 = lambda b: None if b is None else base64.b64encode(b).decode()
    return {"rc": r.returncode, "stdout": b64(r.stdout), "stderr": b64(r.stderr), "file": "unchanged" if after == before else b64(after)}


def run(tool, out):
    res = {}
    for cid, fx, args, _ in CASES:
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as d:
            res[cid] = dict(run_case(tool, FIX[fx], args, d), args=args, fixture=fx)
    json.dump({"schema": "plistbuddy-oracle-v1", "tool": tool, "cases": res}, open(out, "w"), indent=1, sort_keys=True)
    print(len(res), "cases ->", out)


def compare(a_path, b_path):
    a, b = json.load(open(a_path))["cases"], json.load(open(b_path))["cases"]
    unordered = {cid for cid, _, _, u in CASES if u}
    bad, loose = [], []
    for cid in sorted(set(a) | set(b)):
        x, y = a.get(cid), b.get(cid)
        if x is None or y is None: bad.append((cid, "missing on one side")); continue
        diff = [k for k in ("rc", "stdout", "stderr", "file") if x[k] != y[k]]
        if diff == ["stdout"] and cid in unordered:
            sx, sy = (sorted(base64.b64decode(v[k]).decode().splitlines()) for v, k in ((x, "stdout"), (y, "stdout")))
            if sx == sy: loose.append(cid); continue
        if diff: bad.append((cid, diff))
    for cid, why in bad:
        print("DIFF", cid, why)
        for k in (why if isinstance(why, list) else []):
            dec = lambda v: v if v in (None, "unchanged") or k == "rc" else base64.b64decode(v).decode(errors="replace")
            print("  oracle  %s: %r" % (k, dec(a[cid][k]))); print("  other   %s: %r" % (k, dec(b[cid][k])))
    print("%d cases: %d equal, %d equal up to line order (%s), %d differ" % (len(a), len(a) - len(bad) - len(loose), len(loose), ", ".join(loose) or "-", len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["run"] and len(a) == 3: run(a[1], a[2])
    elif a[:1] == ["compare"] and len(a) == 3: sys.exit(compare(a[1], a[2]))
    else: sys.exit(__doc__)
