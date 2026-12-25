#!/usr/bin/env python3 -I
"""4.INIX-569: run the actool stand-in's GeneratedAssetSymbols.swift writer over every asset symbol probe Xcode answered and compare byte for byte.

  compare_symbols_569.py [--xcode 26|27] [-v] [NAME...]

Xcode 27.0: examples/asset-oracle-xcode27/symbols/sym (the `symbols` and `symbols122b` scopes of .github/workflows/actool-oracle.yml).
Xcode 26.0: examples/symbols-oracle/oracle26 (the same probes on Xcode 26.0, run by 4.INIX-569).
Each case is equal, refused (the stand-in exits 1 with `error: unsupported ...` and writes no file) or WRONG (any other outcome). Exit 1 on any WRONG.
"""
import glob, json, os, shutil, subprocess, sys, tempfile
ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "../.."))
ACTOOL = os.path.join(ROOT, "scripts/swiftbuild/standins/actool.py")
SO, FX, PR = (os.path.join(ROOT, p) for p in ("examples/symbols-oracle", "examples/asset-fixtures", "examples/symbols-oracle/probe2"))
REF = {"27": os.path.join(ROOT, "examples/asset-oracle-xcode27/symbols/sym"), "26": os.path.join(ROOT, "examples/symbols-oracle/oracle26")}
MDT = ("iphoneos:iphone:15.0 iphoneos:iphone:16.0 iphoneos:iphone:16.4 iphoneos:iphone:16.99 iphoneos:iphone:17.0 iphoneos:iphone:17.1 iphoneos:iphone:18.0 iphonesimulator:iphone:16.0 "
       "macosx:mac:10.13 macosx:mac:11.0 macosx:mac:12.0 macosx:mac:13.0 macosx:mac:13.5 macosx:mac:13.99 macosx:mac:14.0 macosx:mac:15.0 appletvos:tv:15.0 appletvos:tv:16.0 appletvos:tv:17.0 "
       "watchos:watch:8.0 watchos:watch:9.0 watchos:watch:9.9 watchos:watch:10.0 xros:vision:1.0 xros:vision:2.0").split()


def cases(work):
    """name -> (platform, devices, mdt, extra options, catalogues), as the workflow's `sym` calls."""
    E = lambda v: ["--generate-swift-asset-symbol-extensions", v]
    so = lambda n: os.path.join(SO, n)
    c = {"names-ios17": ("iphoneos", ["iphone"], "17.0", [], [so("names.xcassets")]), "names-ios17-ipad": ("iphoneos", ["ipad"], "17.0", [], [so("names.xcassets")]),
         "names-ios15": ("iphoneos", ["iphone"], "15.0", [], [so("names.xcassets")]),
         "names-ios17-ext": ("iphoneos", ["iphone"], "17.0", E("YES"), [so("names.xcassets")]), "names-ios17-extno": ("iphoneos", ["iphone"], "17.0", E("NO"), [so("names.xcassets")]),
         "names-ios17-fw": ("iphoneos", ["iphone"], "17.0", ["--generate-asset-symbol-framework-support", "YES"], [so("names.xcassets")]),
         "names-ios17-fwno": ("iphoneos", ["iphone"], "17.0", ["--generate-asset-symbol-framework-support", "NO"], [so("names.xcassets")]),
         "names-ios17-bd": ("iphoneos", ["iphone"], "17.0", ["--generate-asset-symbol-backwards-deployment-support", "YES"], [so("names.xcassets")]),
         "names-ios17-bdno": ("iphoneos", ["iphone"], "17.0", ["--generate-asset-symbol-backwards-deployment-support", "NO"], [so("names.xcassets")]),
         "names-ios17-sim": ("iphonesimulator", ["iphone"], "17.0", [], [so("names.xcassets")]),
         "names-mac13": ("macosx", ["mac"], "13.0", [], [so("names.xcassets")]), "names-mac14": ("macosx", ["mac"], "14.0", [], [so("names.xcassets")]),
         "names-mac14-ext": ("macosx", ["mac"], "14.0", E("YES"), [so("names.xcassets")]),
         "names-tvos17": ("appletvos", ["tv"], "17.0", [], [so("names.xcassets")]), "names-watchos10": ("watchos", ["watch"], "10.0", [], [so("names.xcassets")]),
         "names-xros1": ("xros", ["vision"], "1.0", [], [so("names.xcassets")]),
         "collide-ios17": ("iphoneos", ["iphone"], "17.0", [], [so("collide.xcassets")]), "kinds-ios17": ("iphoneos", ["iphone"], "17.0", [], [so("kinds.xcassets")]),
         "merged-ios17": ("iphoneos", ["iphone"], "17.0", [], [so("names.xcassets"), so("kinds.xcassets")]),
         "empty-ios17": ("iphoneos", ["iphone"], "17.0", [], [os.path.join(FX, "macos.xcassets")]),
         "fx-ios": ("iphoneos", ["iphone", "ipad"], "18.0", ["--app-icon", "AppIcon-Legacy"], [os.path.join(FX, "ios.xcassets")]),
         "fx-ios-single": ("iphoneos", ["iphone", "ipad"], "18.0", ["--app-icon", "AppIcon-Single"], [os.path.join(FX, "ios.xcassets")]),
         "fx-macos": ("macosx", ["mac"], "14.0", ["--app-icon", "AppIcon"], [os.path.join(FX, "macos.xcassets")]),
         "fx-tvos": ("appletvos", ["tv"], "17.0", ["--app-icon", "App Icon & Top Shelf Image"], [os.path.join(FX, "tvos.xcassets")]),
         "fx-watchos": ("watchos", ["watch"], "10.0", ["--app-icon", "AppIcon"], [os.path.join(FX, "watchos.xcassets")]),
         "fx-visionos": ("xros", ["vision"], "1.0", ["--app-icon", "AppIcon"], [os.path.join(FX, "visionos.xcassets")])}
    for a in sorted(glob.glob(os.path.join(FX, "ios.xcassets/*/"))):
        base = os.path.basename(a.rstrip("/")); t = os.path.join(work, "each", base + ".xcassets")
        os.makedirs(t, exist_ok=True); shutil.copy(os.path.join(FX, "ios.xcassets/Contents.json"), t); shutil.copytree(a, os.path.join(t, base), dirs_exist_ok=True)
        c["each-" + base] = ("iphoneos", ["iphone", "ipad"], "18.0", [], [t])
    for p in sorted(glob.glob(os.path.join(PR, "*.xcassets"))):
        b = os.path.basename(p)[:-len(".xcassets")]
        if b == "mdt": continue
        c[b + "-extno"] = ("iphoneos", ["iphone"], "17.0", E("NO"), [p]); c[b + "-ext"] = ("iphoneos", ["iphone"], "17.0", E("YES"), [p])
    for n, cat in (("namespaces", "namespaces"), ("conflict-colours", "conflict-colours"), ("conflict-images", "conflict-images")):
        c[n + "-mac-ext"] = ("macosx", ["mac"], "14.0", E("YES"), [os.path.join(PR, cat + ".xcassets")])
    c["conflict-colours-tv-ext"] = ("appletvos", ["tv"], "17.0", E("YES"), [os.path.join(PR, "conflict-colours.xcassets")])
    c["conflict-images-watch-ext"] = ("watchos", ["watch"], "10.0", E("YES"), [os.path.join(PR, "conflict-images.xcassets")])
    for pm in MDT:
        plat, dev, mdt = pm.split(":")
        for suf, v in (("-extno", "NO"), ("-ext", "YES")): c[f"mdt-{plat}-{mdt}{suf}"] = (plat, [dev], mdt, E(v), [os.path.join(PR, "mdt.xcassets")])
    c["noflag"] = ("iphoneos", ["iphone"], "17.0", [], [os.path.join(PR, "mdt.xcassets")])
    return c


def macfs(src, dst):
    """Copy a catalogue as a case-insensitive Mac checkout sees it: of names that differ only in case, git creates the first in byte order and the
    others write into it (probe2/sort and keywords hold a1/A1, ab/aB/Ab/AB, under/Under, z/Z; Xcode lists A1, AB, Under, Z)."""
    os.makedirs(dst, exist_ok=True); seen = {}
    for n in sorted(os.listdir(src)):
        s, k = os.path.join(src, n), n.casefold()
        d = os.path.join(dst, seen.setdefault(k, n))
        if os.path.isdir(s): macfs(s, d)
        else: shutil.copy(s, d)


def blocks(path):
    """The paragraphs of a symbol file without their order."""
    return sorted(p.strip("\n") for p in open(path, encoding="utf-8").read().split("\n\n"))


def main(argv):
    xcode, verbose, only = "27", False, []
    while argv:
        a = argv.pop(0)
        if a == "--xcode": xcode = argv.pop(0)
        elif a == "-v": verbose = True
        else: only.append(a)
    ref = REF[xcode]
    work = tempfile.mkdtemp(prefix="sym569-"); res = {}
    try:
        for name, (plat, devs, mdt, extra, cats) in sorted(cases(work).items()):
            if only and name not in only: continue
            want = os.path.join(ref, name, "GeneratedAssetSymbols.swift")
            if not os.path.exists(want): continue  # not answered by this Xcode (a failed actool run writes no file)
            out = os.path.join(work, "o", name); os.makedirs(out)
            cats = [macfs(c, os.path.join(work, "mac", name, str(i), os.path.basename(c))) or os.path.join(work, "mac", name, str(i), os.path.basename(c)) for i, c in enumerate(cats)]
            cmd = [sys.executable, "-I", ACTOOL, "--output-format", "human-readable-text", "--notices", "--warnings", "--errors", "--platform", plat]
            for d in devs: cmd += ["--target-device", d]
            cmd += ["--minimum-deployment-target", mdt, "--bundle-identifier", "com.example.symbols", "--compile", os.path.join(out, "car"),
                    "--generate-swift-asset-symbols", os.path.join(out, "G.swift"), *extra, *cats]
            r = subprocess.run(cmd, capture_output=True, text=True, env=dict(os.environ, INIX_ACTOOL_XCODE=xcode))
            got = os.path.join(out, "G.swift")
            if r.returncode:
                last = (r.stderr.strip().splitlines() or ["?"])[-1]
                res[name] = ("refused" if ": error: unsupported" in last and not os.path.exists(got) else "WRONG", last)
            elif open(got, "rb").read() == open(want, "rb").read(): res[name] = ("equal", "")
            elif xcode == "26" and blocks(got) == blocks(want): res[name] = ("equal-order", "the same symbols; Xcode 26.0 leaves the order of equal leaf names in different folders to chance (mo-u65lcr)")
            else:
                a, b = open(got, encoding="utf-8").read().splitlines(), open(want, encoding="utf-8").read().splitlines()
                i = next((k for k in range(min(len(a), len(b))) if a[k] != b[k]), min(len(a), len(b)))
                res[name] = ("WRONG", f"line {i + 1}: {a[i] if i < len(a) else None!r} != {b[i] if i < len(b) else None!r}")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    for n, (st, why) in sorted(res.items()):
        if verbose or st != "equal": print(f"{n:34} {st:8} {why[:220]}")
    counts = {k: sum(1 for v in res.values() if v[0] == k) for k in ("equal", "equal-order", "refused", "WRONG")}
    print(f"compare_symbols_569 xcode {xcode}:", ", ".join(f"{v} {k}" for k, v in counts.items()))
    return 1 if counts["WRONG"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
