#!/usr/bin/env python3 -I
"""Assert a metallib built through the pipeline stand-ins (4.INIX-169): container, function list and types, per-function hash, target OS byte and version, AIR triple.

  pipeline_assert.py LIB --os macosx|ios|ios-simulator|tvos|xros --version 17.0 --functions name:type,name:type [--exact]
  pipeline_assert.py --self-test       (offline: uses the committed 4.INIX-168 outputs, no Wine)
Exit 0 when every check holds. The triple is read from the module's string table (no llvm-dis).
"""
import argparse, pathlib, re, sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.append(str(HERE))  # last: this folder has its own run.py and verify.py
import mtlb
OS_BYTE = {"macosx": 0x81, "ios": 0x82, "tvos": 0x83, "ios-simulator": 0x87, "xros": 0x8B}  # as verify.py; not imported, it puts scripts/appletools on sys.path

TRIPLE_OS = {"macosx": "macosx", "ios": "ios", "ios-simulator": "ios", "tvos": "tvos", "xros": "xros"}


def check(data, os_key, version, functions, exact=True):
    """{check name: bool}; functions is a list of (name, type)."""
    res = {}
    mods = {}
    try:
        m = mtlb.parse(data, mods)
    except (ValueError, KeyError, IndexError, __import__("struct").error) as e:
        return {f"valid MTLB container ({e})": False}
    res["valid MTLB container"] = True
    res[f"OS byte is {OS_BYTE[os_key]:#x} ({os_key})"] = m["os"] == OS_BYTE[os_key]
    res[f"OS version is {version.split('.')[0]}"] = m["os_version"] == int(version.split(".")[0])
    got = sorted((f["name"], f["type"]) for f in m["functions"])
    want = sorted(functions)
    res[f"function list {'equals' if exact else 'includes'} {want}" + ("" if (got == want if exact else set(want) <= set(got)) else f" (got {got})")] = got == want if exact else set(want) <= set(got)
    res["every function hash matches its module"] = bool(m["functions"]) and all(f["hash_ok"] for f in m["functions"])
    for name, mod in sorted(mods.items()):  # the triple string sits in the module's string table; no llvm-dis needed (it is not on every CI image)
        t = (re.findall(rb"air64(?:_v\d+)?-apple-[a-z]+[\d.]+(?:-simulator)?", mod) or [b""])[0].decode()
        ok = bool(re.fullmatch(rf"air64(_v\d+)?-apple-{TRIPLE_OS[os_key]}{re.escape(version.split('.')[0])}[\d.]*(-simulator)?", t)) and t.endswith("-simulator") == os_key.endswith("simulator")
        res[f"{name}: AIR triple {t} targets {os_key} {version}"] = ok
    return res


def self_test():
    out = HERE.parents[1] / "docs/research/artifacts/inix-168/out"
    ok = lambda n, c: c or sys.exit(f"self-test failed: {n}")
    d = (out / "compute-ios.metallib").read_bytes()
    fn = [("add_arrays", "kernel"), ("reduce_sum", "kernel")]
    ok("accepts the iOS library", all(check(d, "ios", "26.0", fn).values()))
    ok("accepts the simulator library", all(check((out / "compute-ios-simulator.metallib").read_bytes(), "ios-simulator", "26.0", fn).values()))
    ok("accepts the macOS library", all(check((out / "compute-macos-m40.metallib").read_bytes(), "macosx", "26.0", fn).values()))
    ok("accepts the visionOS library", all(check((out / "compute-visionos.metallib").read_bytes(), "xros", "26.0", fn).values()))
    ok("rejects the wrong OS", not all(check(d, "macosx", "26.0", fn).values()))
    ok("rejects the simulator for a device build", not all(check(d, "ios-simulator", "26.0", fn).values()))
    ok("rejects a wrong version", not all(check(d, "ios", "17.0", fn).values()))
    ok("rejects a missing function", not all(check(d, "ios", "26.0", fn + [("extra", "kernel")]).values()))
    ok("rejects an extra function", not all(check(d, "ios", "26.0", fn[:1]).values()))
    ok("rejects a wrong function type", not all(check(d, "ios", "26.0", [("add_arrays", "vertex"), fn[1]]).values()))
    ok("accepts a subset when not exact", all(check(d, "ios", "26.0", fn[:1], exact=False).values()))
    ok("rejects a truncated file", not all(check(d[:-1], "ios", "26.0", fn).values()))
    bad = bytearray(d); bad[-3] ^= 1
    ok("rejects a flipped bitcode byte", not all(check(bytes(bad), "ios", "26.0", fn).values()))
    ok("rejects text", not all(check(b"not a library", "ios", "26.0", fn).values()))
    print("self-test ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("lib", nargs="?"); ap.add_argument("--os", choices=sorted(OS_BYTE)); ap.add_argument("--version"); ap.add_argument("--functions")
    ap.add_argument("--exact", action="store_true"); ap.add_argument("--self-test", action="store_true"); a = ap.parse_args()
    if a.self_test: self_test(); sys.exit(0)
    if not (a.lib and a.os and a.version and a.functions): ap.error("need LIB --os --version --functions")
    r = check(pathlib.Path(a.lib).read_bytes(), a.os, a.version, [tuple(x.split(":")) for x in a.functions.split(",")], a.exact)
    for k, v in r.items(): print(("ok   " if v else "FAIL ") + k)
    sys.exit(0 if all(r.values()) else 1)
