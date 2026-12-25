#!/usr/bin/env python3
"""4.INIX-532: compare the text msl.py writes with metal-opt's text of Xcode's .air, in canonical form (metadata resolved to trees, source path ignored).

  python3 -I scripts/appletools/cmp532.py ORACLE_LL_DIR XCODE(26|27) [SOURCE...]     ORACLE_LL_DIR holds <source>-<platform>.ll
"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import metal, msl

ROOT = os.path.join(HERE, "..", "..")
SOURCES = {"lab": "examples/macos-lab/Resources/Lab.metal", "labios": "examples/ios-ipados-lab/Resources/Lab.metal", "pipeline": "examples/metal-pipeline/Shaders.metal",
           "probe": "examples/media-hw-probes/probes/metal/Probe.metal", "shader": "examples/appletools-fixtures/Shader.metal", "compute": "examples/metal-wine-corpus/compute.metal",
           "render": "examples/metal-wine-corpus/render.metal", "argbuf": "examples/metal-wine-corpus/argbuf.metal", "fconst": "examples/metal-wine-corpus/fconst.metal",
           "mesh": "examples/metal-wine-corpus/mesh.metal", "object": "examples/metal-wine-corpus/object.metal"}
PLATFORMS = ("macosx", "iphoneos", "appletvos", "xros", "iphonesimulator", "appletvsimulator", "xrsimulator")


def norm(ll):
    ll = "\n".join(l for l in ll.splitlines() if l.strip())
    body, nm = metal.canon_ll(ll)
    body = [l for l in body if not l.startswith(("source_filename", "; ModuleID"))]
    if "llvm.module.flags" in nm: nm["llvm.module.flags"] = [x for x in nm["llvm.module.flags"] if "SDK Version" not in x]
    return body, nm


def compare(lldir, xv, only=(), plats=PLATFORMS):
    res = {}
    for name, path in SOURCES.items():
        if only and name not in only: continue
        for p in plats:
            f = os.path.join(lldir, f"{name}-{p}.ll")
            if not os.path.exists(f): continue
            key = p + ("27" if xv == "27" else "")
            try:
                with open(os.path.join(ROOT, path)) as fh: mine = msl.to_text(fh.read(), key, os.path.basename(path))
            except (msl.Unsupported, msl.mslparse.ParseError) as e: res[f"{name}-{p}"] = f"unsupported: {e}"; continue
            with open(f) as fh: a, b = norm(mine), norm(fh.read())
            if a == b: res[f"{name}-{p}"] = "equal"; continue
            d = [(x, y) for x, y in zip(a[0], b[0]) if x != y]
            dn = [k for k in b[1] if a[1].get(k) != b[1][k]]
            res[f"{name}-{p}"] = f"DIFFERENT lines {len(a[0])}/{len(b[0])} first {d[:2]} named {dn}"
    return res


if __name__ == "__main__":
    for k, v in compare(sys.argv[1], sys.argv[2], sys.argv[3:]).items(): print(k, str(v)[:1500])
