#!/usr/bin/env python3 -I
"""10.INIX-526: compare the Linux-built Catalyst .app with the one Xcode built from the same sources (scripts/catalyst-lab/vm_oracle.sh).

  compare.py LINUX.app XCODE.app [--json OUT]
Prints and returns the differences in: bundle tree, Info.plist keys (and values, ignoring the build-machine and SDK-build keys), load-command kinds per slice (LC_BUILD_VERSION platform, linked dylibs,
rpaths), Assets.car facets and CodeResources file lists. Exit 0 always; the differences are the result, written to the research note. Standard library plus scripts/bundle and scripts/assets.
"""
import argparse, json, os, plistlib, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__))
for d in ("bundle", "assets"):
    sys.path.insert(0, os.path.join(HERE, "..", d))
from common import macho, slices
import car

LC = {0x1: "SEGMENT", 0x2: "SYMTAB", 0xB: "DYSYMTAB", 0xC: "LOAD_DYLIB", 0xE: "LOAD_DYLINKER", 0x1B: "UUID", 0x1D: "CODE_SIGNATURE", 0x26: "FUNCTION_STARTS", 0x29: "DATA_IN_CODE", 0x32: "BUILD_VERSION",
      0x19: "SEGMENT_64", 0x80000018: "LOAD_WEAK_DYLIB", 0x8000001C: "RPATH", 0x80000022: "DYLD_INFO_ONLY", 0x80000028: "MAIN", 0x8000001D: "CODE_SIGNATURE?", 0x80000033: "DYLD_EXPORTS_TRIE", 0x80000034: "DYLD_CHAINED_FIXUPS", 0x2B: "DYLIB_CODE_SIGN_DRS", 0x2A: "SOURCE_VERSION"}
IGNORE = {"BuildMachineOSBuild", "DTPlatformBuild", "DTSDKBuild", "DTXcode", "DTXcodeBuild", "DTPlatformVersion", "DTSDKName", "LSMinimumSystemVersion"}  # differ because Xcode 26 and 27 differ


def tree(app):
    return sorted(os.path.relpath(os.path.join(r, n), app) for r, ds, fs in os.walk(app) for n in ds + fs)


def commands(path):
    """{arch: [load command names in order]} of a fat or thin Mach-O."""
    d = open(path, "rb").read(); out = {}
    parts = []
    if d[:4] == b"\xca\xfe\xba\xbe":
        for i in range(struct.unpack(">I", d[4:8])[0]):
            cpu, _, off, size, _ = struct.unpack(">5I", d[8 + 20 * i:28 + 20 * i]); parts.append((cpu, d[off:off + size]))
    else:
        parts.append((struct.unpack("<I", d[4:8])[0], d))
    for cpu, m in parts:
        n, _ = struct.unpack("<2I", m[16:24]); p = 32; names = []
        for _ in range(n):
            cmd, size = struct.unpack("<2I", m[p:p + 8]); names.append(LC.get(cmd, hex(cmd))); p += size
        out[{0x100000C: "arm64", 0x1000007: "x86_64"}.get(cpu, hex(cpu))] = names
    return out


def thin(path, arch):
    d = open(path, "rb").read()
    if d[:4] != b"\xca\xfe\xba\xbe":
        return path
    for i in range(struct.unpack(">I", d[4:8])[0]):
        cpu, _, off, size, _ = struct.unpack(">5I", d[8 + 20 * i:28 + 20 * i])
        if {0x100000C: "arm64", 0x1000007: "x86_64"}.get(cpu) == arch:
            import tempfile
            f = tempfile.NamedTemporaryFile(delete=False); f.write(d[off:off + size]); f.close(); return f.name


def compare(a, b):
    r = {}
    ta, tb = tree(a), tree(b)
    r["tree_only_linux"], r["tree_only_xcode"] = sorted(set(ta) - set(tb)), sorted(set(tb) - set(ta))
    ia, ib = (plistlib.load(open(x + "/Contents/Info.plist", "rb")) for x in (a, b))
    r["plist_keys_only_linux"], r["plist_keys_only_xcode"] = sorted(set(ia) - set(ib)), sorted(set(ib) - set(ia))
    r["plist_values_differ"] = {k: [ia[k], ib[k]] for k in sorted(set(ia) & set(ib)) if ia[k] != ib[k] and k not in IGNORE}
    ea, eb = (x + "/Contents/MacOS/" + ia["CFBundleExecutable"] for x in (a, b))
    r["slices"] = [[s[0] for s in slices(ea)], [s[0] for s in slices(eb)]]
    ca, cb = commands(ea), commands(eb)
    r["load_command_kinds_only_linux"] = {k: sorted(set(ca[k]) - set(cb.get(k, []))) for k in ca}
    r["load_command_kinds_only_xcode"] = {k: sorted(set(cb.get(k, [])) - set(ca[k])) for k in ca}
    ma, mb = (macho(thin(e, "arm64")) for e in (ea, eb))
    r["arm64"] = {"platform": [ma["platform"], mb["platform"]], "linux_deps_only": sorted(set(ma["deps"]) - set(mb["deps"])), "xcode_deps_only": sorted(set(mb["deps"]) - set(ma["deps"])), "rpaths": [ma["rpaths"], mb["rpaths"]]}
    fa, fb = (sorted({str(x["facet"]) for x in car.parse(open(y + "/Contents/Resources/Assets.car", "rb").read())["renditions"]}) for y in (a, b))
    r["car_facets"] = [fa, fb]
    sa, sb = (set(plistlib.load(open(x + "/Contents/_CodeSignature/CodeResources", "rb"))["files2"]) for x in (a, b))
    r["code_resources_only_linux"], r["code_resources_only_xcode"] = sorted(sa - sb), sorted(sb - sa)
    return r


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("linux"); ap.add_argument("xcode"); ap.add_argument("--json"); a = ap.parse_args()
    r = compare(a.linux, a.xcode)
    print(json.dumps(r, indent=1, default=str))
    if a.json:
        json.dump(r, open(a.json, "w"), indent=1, default=str)
