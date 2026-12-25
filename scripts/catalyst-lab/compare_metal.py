#!/usr/bin/env python3 -I
"""10.INIX-544: compare the Linux metallibs of examples/ios-ipados-lab/Resources/Lab.metal for Mac Catalyst with the ones Xcode's Metal Toolchain writes (examples/asset-oracle-catalyst/metal-xcode26, -xcode27).

  compare_metal.py [--json OUT]
Rows: the native, Wine-free writer (scripts/appletools/msl.py, platforms maccatalyst, maccatalyst27, maccatalyst27d27) against `metal -c` plus `metallib` (the *-tool.metallib files), and against the `metal -o`
driver link that Swift Build runs (the files without -tool, which an Xcode build copies into the app as default.metallib): the driver output is the tool output plus a reflection section, with the same bitcode.
"""
import argparse, json, os, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path[:0] = [os.path.join(REPO, "scripts", "appletools")]
import msl
O = os.path.join(REPO, "examples", "asset-oracle-catalyst")
CASES = (("26.0", "maccatalyst", "metal-xcode26", "lab-26.0", "26.0"), ("27 at 26.0", "maccatalyst27", "metal-xcode27", "lab-26.0", "26.0"), ("27 at 27.0", "maccatalyst27d27", "metal-xcode27", "lab-27.0", "27.0"))
sec = lambda d: (lambda h: d[h[7]:h[7] + h[8]])(struct.unpack("<9Q", d[16:88]))
rd = lambda *p: open(os.path.join(O, *p), "rb").read()


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--json"); a = ap.parse_args()
    src = open(os.path.join(REPO, "examples/ios-ipados-lab/Resources/Lab.metal")).read(); rows = []
    for label, plat, d, f, ver in CASES:
        tool, drv = rd(d, f + "-tool.metallib"), rd(d, f + ".metallib"); _, nat = msl.compile_library_native(src, plat, "Lab.metal")
        r = {"case": label, "native": len(nat), "xcode_tool": len(tool), "native_equals_tool": nat == tool, "xcode_driver": len(drv), "driver_bitcode_equals_tool": sec(drv) == sec(tool), "native_bitcode_equals_driver": sec(nat) == sec(drv)}
        rows.append(r)
    for r in rows: print(r)
    if a.json: json.dump(rows, open(a.json, "w"), indent=1)
    sys.exit(0 if all(r["native_equals_tool"] and r["driver_bitcode_equals_tool"] for r in rows) else 1)


main()
