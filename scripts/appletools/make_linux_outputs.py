#!/usr/bin/env python3
"""Build the Linux-made outputs that the apple-tools-oracle workflow loads with Apple's frameworks (4.INIX-127):
python3 -I scripts/appletools/make_linux_outputs.py <out dir>   (committed under examples/appletools-wide-fixtures/linux)
Metal: two libraries only. They are assembled by Apple's metal-as (INIX_WINE, INIX_METAL_CACHE, INIX_7Z); libraries from the host LLVM were rejected by the system compiler service (4.INIX-126, 4.INIX-246)."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import coredata, coreml, metal
W = os.path.join(HERE, "..", "..", "examples", "appletools-wide-fixtures")
ORACLE = os.path.join(HERE, "..", "..", "docs", "research", "artifacts", "inix-127", "oracle", "wide")


def put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f: f.write(data)


def main(out, writer="apple"):
    for k in ("sub_arrays", "scale_floats"):
        _, lib = metal.compile_msl(open(f"{W}/metal/{k}.metal").read(), "macosx", k + ".metal", writer)
        put(f"{out}/metal/{k}.metallib", lib)
    for m in sorted(d[:-len(".xcdatamodeld")] for d in os.listdir(W) if d.endswith(".xcdatamodeld")):
        # the runner's source path, so that VersionInfo.plist is what momc wrote there (it keys the file by source paths)
        coredata.compile_xcdatamodeld(f"{W}/{m}.xcdatamodeld", f"{out}/momc/{m}.momd", f"{os.environ.get('INIX_MAC_RUNNER_ROOT', '/Users/runner/work/iNIX/iNIX')}/examples/appletools-wide-fixtures/{m}.xcdatamodeld")
    # one model per Options attribute, so that a load problem can be traced to a feature (4.INIX-127)
    import re, tempfile
    src = open(f"{W}/Options.xcdatamodeld/Options.xcdatamodel/contents").read()
    for a in re.findall(r'<attribute name="(\w+)"', src):
        keep = re.sub(r'\n\s*<attribute name="(?!%s")[^\n]*' % a, "", src)
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            open(f"{t}/contents", "w").write(keep)
            put(f"{out}/bisect/Options-{a}.mom", coredata.compile_model(f"{t}/contents")[0])
    for n in ("MapBare", "MapEmpty"):  # the xcmapping.xml files are what the runner's genmap wrote; mapc itself compiled the Apple ones
        put(f"{out}/mapc/{n}.cdm", coredata.compile_mapping_model(f"{ORACLE}/mapping/{n}.xcmappingmodel/xcmapping.xml"))
    M392 = os.path.join(HERE, "..", "..", "docs", "research", "artifacts", "inix-392", "oracle")
    for n in ("XrOneAttr", "XrRel"):  # with property mappings (4.INIX-392)
        put(f"{out}/mapc/{n}.cdm", coredata.compile_mapping_model(f"{M392}/mapping/{n}.xcmappingmodel/xcmapping.xml"))
    put(f"{out}/mapc/Types.cdm", coredata.infer_mapping(f"{W}/Types.xcdatamodeld/Types.xcdatamodel/contents", f"{W}/Types.xcdatamodeld/Types 2.xcdatamodel/contents"))
    for n in sorted(f[:-len(".mlmodel")] for f in os.listdir(f"{W}/coreml") if f.endswith(".mlmodel")):
        try: files = coreml.compile_network(open(f"{W}/coreml/{n}.mlmodel", "rb").read(), n)
        except coreml.Unsupported: continue
        for rel, b in files.items(): put(f"{out}/coreml/{n}.mlmodelc/{rel}", b)
    for n in sorted(f[:-len(".mlpackage")] for f in os.listdir(f"{W}/coreml") if f.endswith(".mlpackage")):
        for rel, b in coreml.compile_package(f"{W}/coreml/{n}.mlpackage", n).items(): put(f"{out}/coreml/{n}.mlmodelc/{rel}", b)


if __name__ == "__main__":
    main(sys.argv[1], *sys.argv[2:])
