#!/usr/bin/env python3
"""3.INIX-609: compare a Linux products folder of examples/xcodeproj-multi with Xcode's (oracle609.sh captures TAG-files.txt, TAG-info.txt, TAG-loadcmds.txt).

  products609.py --xcode DIR --tag TAG --linux PRODUCTS_DIR --llvm-bin DIR [--map OLD=NEW ...] [--ignore-info-key KEY ...] [--out FILE.json]
  products609.py --self-test

Three checks, each over the products that both sides built (a product folder the Linux build did not make at all is listed as not built):
  files     the relative paths of every file outside .dSYM, without _CodeSignature/ and embedded.mobileprovision (signing output; listed apart);
  info      every Info.plist as a dictionary, key by key (--map rewrites Xcode's strings, e.g. org.inix.multi.app=dev.inix.throwaway, for a
            build that used other bundle IDs; --ignore-info-key KEY moves a key's difference to "ignored", e.g. BuildMachineOSBuild,
            which only a macOS host writes, or DTXcode when the two sides are different Xcode releases);
  loadcmds  the load commands oracle609.sh prints (LC_BUILD_VERSION, LC_*DYLIB, LC_RPATH, LC_ENCRYPTION_INFO_64, LC_DYLD_CHAINED_FIXUPS, LC_MAIN)
            from llvm-otool -hl, without LC_CODE_SIGNATURE (the unsigned Xcode build has none); as a set per command kind, so the
            order of the commands and of the dylibs is reported apart (order_only) and does not count.
Exit 0 when all three are equal. The products are ours (the fixture); nothing is run from them.
"""
import argparse, json, os, plistlib, re, subprocess, sys

KEEP = re.compile(r"LC_(BUILD_VERSION|LOAD_DYLIB|LOAD_WEAK_DYLIB|RPATH|ID_DYLIB|ENCRYPTION_INFO_64|DYLD_CHAINED_FIXUPS|MAIN)$")
FIELDS = {"name", "path", "platform", "minos", "sdk", "ntools", "cryptid", "cryptsize"}


def blocks(text):
    return {b.partition("\n")[0].strip().lstrip("./"): b.partition("\n")[2] for b in re.split(r"(?m)^## ", text)[1:]}


def loadcmds(otool_text):
    """oracle609.sh's awk filter, on `otool -hl` text."""
    out, c = [], None
    for l in otool_text.splitlines():
        if l.startswith("Load command"): c = None; continue
        m = re.match(r"\s+cmd (LC_\S+)$", l)
        if m:
            c = m.group(1) if KEEP.match(m.group(1)) else None
            if c: out.append(c)
            continue
        m = re.match(r"\s+(\S+) (\S+)", l)
        if c and m and m.group(1) in FIELDS: out.append(f"  {m.group(1)} {m.group(2)}")
    return out


def by_kind(lines):
    """{command: sorted [fields, ...]}: which commands there are and what they say. Their order (a linker choice: ld-prime and ld64.lld order
    the commands, and the dylibs, which sets the bind ordinals, differently) is reported apart and does not count."""
    k, cur = {}, None
    for l in lines:
        if l.startswith("LC_"): cur = []; k.setdefault(l, []).append(cur)
        else: cur.append(l.strip())
    return {c: sorted(tuple(sorted(f)) for f in v) for c, v in k.items()}


def mapped(v, maps):
    if isinstance(v, str):
        for o, n in sorted(maps, key=lambda x: -len(x[0])):
            if v == o or v.startswith(o + "."): return n + v[len(o):]
        return v
    if isinstance(v, list): return [mapped(x, maps) for x in v]
    if isinstance(v, dict): return {k: mapped(x, maps) for k, x in v.items()}
    return v


def compare(xdir, tag, linux, llvm, maps, ignore=()):
    built = {p for p in os.listdir(linux)}
    top = lambda p: p.split("/")[0]
    res = {}
    # files
    xf = {l.split(" ", 2)[2].strip().lstrip("./") for l in open(os.path.join(xdir, f"{tag}-files.txt")) if l.strip()}
    lf = set()
    for d, _, fs in os.walk(linux):
        if ".dSYM" in d: continue
        lf |= {os.path.relpath(os.path.join(d, f), linux) for f in fs}
    sig = lambda p: "/_CodeSignature/" in "/" + p or p.endswith("embedded.mobileprovision")
    nb = sorted({top(p) for p in xf if top(p) not in built})
    xs, ls_ = {p for p in xf if top(p) in built and not sig(p)}, {p for p in lf if not sig(p)}
    res["files"] = {"equal": xs == ls_, "only_xcode": sorted(xs - ls_), "only_linux": sorted(ls_ - xs), "not_built": nb,
                    "signing_files": {"xcode": sorted(p for p in xf if sig(p) and top(p) in built), "linux": sorted(p for p in lf if sig(p))}}
    # info
    di, dig = {}, {}
    for p, body in blocks(open(os.path.join(xdir, f"{tag}-info.txt")).read()).items():
        if top(p) not in built: continue
        b = body.strip(); b = b if b.startswith(("<?xml", "<plist")) else '<plist version="1.0">' + b + "</plist>"  # oracle609.sh prints the bare <dict>
        x = mapped(plistlib.loads(b.encode()), maps)
        lp = os.path.join(linux, p)
        if not os.path.exists(lp): di[p] = {"only": "xcode"}; continue
        l = plistlib.load(open(lp, "rb"))
        d = {k: {"xcode": x.get(k), "linux": l.get(k)} for k in sorted(set(x) | set(l)) if x.get(k) != l.get(k)}
        ig = {k: d.pop(k) for k in list(d) if k in ignore}
        if ig: dig[p] = ig
        if d: di[p] = d
    res["info"] = {"equal": not di, "diff": di, "ignored": dig}
    # loadcmds
    dl, order = {}, {}
    for p, body in blocks(open(os.path.join(xdir, f"{tag}-loadcmds.txt")).read()).items():
        if top(p) not in built: continue
        x = [mapped(l, maps) for l in body.splitlines() if l.strip() and l.strip() != "LC_CODE_SIGNATURE"]  # oracle609.sh prints it for a signed product
        lp = os.path.join(linux, p)
        if not os.path.exists(lp): dl[p] = {"only": "xcode"}; continue
        r = subprocess.run([os.path.join(llvm, "llvm-otool"), "-hl", lp], capture_output=True, text=True)
        l = loadcmds(r.stdout)
        if by_kind(x) != by_kind(l): dl[p] = {"xcode": x, "linux": l}
        elif x != l: order[p] = {"xcode": x, "linux": l}
    res["loadcmds"] = {"equal": not dl, "diff": dl, "order_only": order}
    res["equal"] = all(res[k]["equal"] for k in ("files", "info", "loadcmds"))
    return res


def self_test():
    t = """Load command 0
      cmd LC_SEGMENT_64
  cmdsize 72
  segname __PAGEZERO
Load command 1
      cmd LC_BUILD_VERSION
  cmdsize 32
 platform 2
    minos 17.0
      sdk 27.0
   ntools 1
Load command 2
          cmd LC_LOAD_DYLIB
      cmdsize 56
         name @rpath/K.framework/K (offset 24)
Load command 3
      cmd LC_CODE_SIGNATURE
  cmdsize 16
  dataoff 1
"""
    assert loadcmds(t) == ["LC_BUILD_VERSION", "  platform 2", "  minos 17.0", "  sdk 27.0", "  ntools 1", "LC_LOAD_DYLIB", "  name @rpath/K.framework/K"], loadcmds(t)
    m = [("org.inix.multi.app", "dev.inix.throwaway"), ("org.inix.multi.app.ext", "dev.inix.throwaway.widget")]
    assert mapped({"a": "org.inix.multi.app.ext", "b": ["org.inix.multi.app"], "c": "org.inix.multi.apple"}, m) == {"a": "dev.inix.throwaway.widget", "b": ["dev.inix.throwaway"], "c": "org.inix.multi.apple"}
    print("products609 self-test ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test(); sys.exit(0)
    ap = argparse.ArgumentParser(); ap.add_argument("--xcode", required=True); ap.add_argument("--tag", required=True); ap.add_argument("--linux", required=True)
    ap.add_argument("--llvm-bin", required=True); ap.add_argument("--map", action="append", default=[]); ap.add_argument("--out")
    ap.add_argument("--ignore-info-key", action="append", default=[])
    a = ap.parse_args()
    res = compare(a.xcode, a.tag, a.linux, a.llvm_bin, [tuple(m.split("=", 1)) for m in a.map], set(a.ignore_info_key))
    s = json.dumps(res, indent=1, sort_keys=True, default=str); print(s)
    if a.out: open(a.out, "w").write(s + "\n")
    sys.exit(0 if res["equal"] else 1)
