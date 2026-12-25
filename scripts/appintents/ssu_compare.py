#!/usr/bin/env python3
"""Compare the stand-in's App Shortcuts training with Xcode's on a macOS runner (INIX-203).

  python3 -I ssu_compare.py RESOURCES XCODE_METADATA_APPINTENTS CONST_VALUES INFO_PLIST [STRING_CATALOGS_DIR]
Runs appintentsmeta.py on the same const values and resources and requires root.ssu.yaml, nlu/<md5>.version and nlu/nlu.lzfse byte-identical to Xcode's, and for a
localised app (INIX-341) the same for <locale>.lproj/nlu.appintents next to Metadata.appintents.
The archive timestamp is read from Xcode's decoded archive (compression_tool, macOS only); archives with different timestamps are compared in separate runs.
"""
import base64, glob, os, shutil, struct, subprocess, sys, tempfile
res, xmd, cv, info = sys.argv[1:5]; HERE = os.path.dirname(os.path.abspath(__file__))
t = tempfile.mkdtemp(); app = os.path.dirname(os.path.abspath(xmd)); cats = sys.argv[5:6]
def field(buf, table, fid):
    """Absolute position of FlatBuffer field fid of the table at `table`; the field must be present."""
    vt = table - struct.unpack_from("<i", buf, table)[0]
    off = struct.unpack_from("<H", buf, vt + 4 + 2 * fid)[0]
    assert off, f"field {fid} absent"
    return table + off
def decode(src, dst):
    if os.path.isfile(src + ".raw"): return open(src + ".raw", "rb").read()  # 9.INIX-585: a committed fixture carries Xcode's archive as compression_tool decoded it
    if not shutil.which("compression_tool"): return None  # Linux: our archive is compared by its compressed bytes only
    subprocess.run(["compression_tool", "-decode", "-a", "lzfse", "-i", src, "-o", dst], check=True)
    return open(dst, "rb").read()
def timestamp(g):
    root = struct.unpack_from("<I", g, 0)[0]  # uoffset to the root table
    mpos = field(g, root, 1); meta = mpos + struct.unpack_from("<I", g, mpos)[0]  # root.metadata
    tpos = field(g, meta, 1); return struct.unpack_from("<q", g, tpos)[0], tpos  # metadata.timestamp
# Xcode's NLU archives: Metadata.appintents/nlu (development region) and <locale>.lproj/nlu.appintents
archives = {}
for rel in sorted(glob.glob(f"{xmd}/nlu/nlu.lzfse") + glob.glob(f"{app}/*.lproj/nlu.appintents/nlu.lzfse")):
    archives[os.path.relpath(rel, app)] = decode(rel, f"{t}/x{len(archives)}.raw")
stamps = {}
for rel, g in archives.items():
    ts, tpos = timestamp(g); stamps.setdefault(ts, []).append(rel); print("timestamp from Xcode's archive", rel, ":", ts, "at offset", tpos)
os.makedirs(f"{t}/info"); open(f"{t}/info/Info.plist", "wb").write(open(info, "rb").read())
# Xcode orders the parameter variables and the locales by Swift hash, which differs from run to run: take both from its root.ssu.yaml.
order = []; locales = []; lines = open(f"{xmd}/root.ssu.yaml").read().splitlines()
intents = 0
for i, l in enumerate(lines):
    if l.startswith("- name: ") and lines[i + 1] == "  type: ssu/parameter": order.append(l[8:])
    intents += l.startswith("    - metadata:")
    if intents == 1 and l.startswith("        - locale: "): locales.append(l[18:].strip("'"))  # the first intent's corpuses
print("parameter variable order in Xcode's root.ssu.yaml:", order, "| locale order:", locales)
bid = os.environ.get("BUNDLE_ID", "com.example.ssuprobe")
bad = 0
def same(ours, rel):
    global bad
    ok = os.path.isfile(f"{ours}/{rel}") and open(f"{ours}/{rel}", "rb").read() == open(f"{app}/{rel}", "rb").read()
    print("SAME" if ok else "DIFFERENT", rel); bad += not ok
    if not ok and os.path.isfile(f"{app}/{rel}") and rel.endswith("nlu.lzfse"):  # for debugging the LZVN encoder offline
        print(f"=====BEGIN xcode {rel}.b64====="); print(base64.b64encode(open(f"{app}/{rel}", "rb").read()).decode()); print("=====END=====")
for n, (ts, rels) in enumerate(sorted(stamps.items()) or [(None, [])]):
    out = f"{t}/out{n}"; os.makedirs(out); open(f"{out}/Info.plist", "wb").write(open(info, "rb").read())
    cmd = [sys.executable, "-I", f"{HERE}/appintentsmeta.py", "--module-name", os.environ.get("MODULE", "SSUProbe"), "--bundle-identifier", bid, "--output", out,
           "--ssu-resources", res, "--ssu-variable-order", ",".join(order), "--ssu-locale-order", ",".join(locales), "--const-values", cv]
    if ts is not None: cmd += ["--timestamp", str(ts)]
    if cats: cmd += ["--string-catalogs", cats[0]]
    subprocess.run(cmd, check=True)
    for rel in rels:
        o = decode(f"{out}/{rel}", f"{t}/ours{n}.raw"); g = archives[rel]
        if o is None: o = g if open(f"{out}/{rel}", "rb").read() == open(f"{app}/{rel}", "rb").read() else b""
        d = next((i for i in range(min(len(o), len(g))) if o[i] != g[i]), None)
        print(rel, "decoded archive sizes: xcode", len(g), "ours", len(o), "| first differing offset:", d if d is not None else ("none" if len(o) == len(g) else "length only"))
        print("compressed sizes: xcode", os.path.getsize(f"{app}/{rel}"), "ours", os.path.getsize(f"{out}/{rel}"))
    if n == 0:
        same(out, "Metadata.appintents/root.ssu.yaml")
    for rel in rels:
        same(out, rel)
        for v in glob.glob(f"{app}/{os.path.dirname(rel)}/*.version"):
            same(out, os.path.relpath(v, app))
sys.exit(1 if bad else 0)
