#!/usr/bin/env python3
"""Mach-O, Info.plist, dSYM and symbolication assertions for INIX-011.

  python3 -I macho.py image BIN --llvm-bin DIR --arch arm64 --kind exe|dylib --platform ios --minos 27.0 --sdk 27.0 \
      --fixups chained|dyldinfo [--install-name @rpath/X] [--rpath P] [--dylib SUBSTR]... [--plist P --plist-key K=V ...]
  python3 -I macho.py dsym BIN DSYM --llvm-bin DIR [--arch arm64] [--symbolize SYMBOL_SUBSTR=FILE:LINE]...
Exit 0 only if every assertion holds; every assertion is printed as "ok" or "FAIL".
"""
import argparse, plistlib, re, struct, subprocess, sys

def sh(argv): return subprocess.run(argv, capture_output=True, text=True, errors="replace")

def parse_headers(text):
    """Parse `llvm-objdump --macho --private-headers` output into (header dict, [load command dicts])."""
    m = re.search(r"^\s*magic cputype.*\n(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\d+)\s+(\d+)\s+(.*)$", text, re.M)
    hdr = dict(zip(("magic", "cputype", "cpusubtype", "caps", "filetype", "ncmds", "sizeofcmds"), m.groups()[:7])) if m else {}
    hdr["flags"] = m.group(8).split() if m else []
    cmds = []
    for blk in re.split(r"^Load command \d+\n", text, flags=re.M)[1:]:
        c = re.search(r"^\s*cmd (LC_\w+)", blk, re.M)
        d = {"cmd": c.group(1)}
        for k, pat in (("name", r"^\s*name (.+?) \(offset \d+\)"), ("path", r"^\s*path (.+?) \(offset \d+\)"), ("uuid", r"^\s*uuid (\S+)"), ("platform", r"^\s*platform (\S+)"),
                       ("sdk", r"^\s*sdk (\S+)"), ("minos", r"^\s*minos (\S+)"), ("dataoff", r"^\s*dataoff (\d+)"), ("datasize", r"^\s*datasize (\d+)"), ("segname", r"^\s*segname (\S+)")):
            g = re.search(pat, blk, re.M)
            if g: d[k] = g.group(1)
        if c.group(1) == "LC_SEGMENT_64": d["sections"] = re.findall(r"^\s*sectname (\S+)", blk, re.M)
        cmds.append(d)
    return hdr, cmds

def adhoc_signature(path, cmds):
    """Return (state, detail): 'absent', 'adhoc' (CodeDirectory flags & 2) or 'other'."""
    cs = next((c for c in cmds if c["cmd"] == "LC_CODE_SIGNATURE"), None)
    if not cs: return "absent", "no LC_CODE_SIGNATURE"
    with open(path, "rb") as f:
        f.seek(int(cs["dataoff"])); blob = f.read(int(cs["datasize"]))
    magic, length, count = struct.unpack(">III", blob[:12])
    if magic != 0xfade0cc0: return "other", f"superblob magic {magic:#x}"
    for i in range(count):
        typ, off = struct.unpack(">II", blob[12 + 8 * i:20 + 8 * i])
        if typ == 0:  # CSSLOT_CODEDIRECTORY
            cmagic, _, version, flags = struct.unpack(">IIII", blob[off:off + 16])
            if cmagic == 0xfade0c02: return ("adhoc" if flags & 2 else "other"), f"CodeDirectory version {version:#x} flags {flags:#x}"
    return "other", "no CodeDirectory"

def inspect(path, llvm):
    p = sh([f"{llvm}/llvm-objdump", "--macho", "--private-headers", path]); hdr, cmds = parse_headers(p.stdout)
    return {"header": hdr, "cmds": cmds, "ok": p.returncode == 0, "signature": adhoc_signature(path, cmds) if p.returncode == 0 else ("absent", "")}

ARCH = {"arm64": ("ARM64", "ALL"), "arm64e": ("ARM64", "E"), "x86_64": ("X86_64", "ALL")}

def check_image(m, a):
    h, cmds = m["header"], m["cmds"]; of = lambda n: [c for c in cmds if c["cmd"] == n]
    bv = (of("LC_BUILD_VERSION") or [{}])[0]; dylibs = [c["name"] for c in cmds if c["cmd"] in ("LC_LOAD_DYLIB", "LC_LOAD_WEAK_DYLIB", "LC_REEXPORT_DYLIB")]
    ct, st = ARCH[a.arch]; sig = m["signature"]
    c = {"objdump parses the file": m["ok"], f"cputype {ct} subtype {st}": (h.get("cputype"), h.get("cpusubtype")) == (ct, st),
         f"filetype {'EXECUTE' if a.kind == 'exe' else 'DYLIB'}": h.get("filetype") == ("EXECUTE" if a.kind == "exe" else "DYLIB"),
         "header flags NOUNDEFS DYLDLINK TWOLEVEL": {"NOUNDEFS", "DYLDLINK", "TWOLEVEL"} <= set(h.get("flags", [])),
         f"LC_BUILD_VERSION platform {a.platform}": bv.get("platform") == a.platform, f"LC_BUILD_VERSION minos {a.minos}": bv.get("minos") == a.minos,
         f"LC_BUILD_VERSION sdk {a.sdk}": bv.get("sdk") == a.sdk, "exactly one LC_UUID": len(of("LC_UUID")) == 1,
         "LC_FUNCTION_STARTS present": bool(of("LC_FUNCTION_STARTS")), "LC_SYMTAB present": bool(of("LC_SYMTAB")),
         "no LC_VERSION_MIN_* alongside LC_BUILD_VERSION": not any(c["cmd"].startswith("LC_VERSION_MIN") for c in cmds),
         "code signature absent or ad-hoc (CodeDirectory flag 0x2)": sig[0] in ("absent", "adhoc")}
    if a.fixups == "chained":
        c["LC_DYLD_CHAINED_FIXUPS present, no LC_DYLD_INFO"] = bool(of("LC_DYLD_CHAINED_FIXUPS")) and not any(x["cmd"].startswith("LC_DYLD_INFO") for x in cmds)
    else:
        c["LC_DYLD_INFO(_ONLY) present, no LC_DYLD_CHAINED_FIXUPS"] = any(x["cmd"].startswith("LC_DYLD_INFO") for x in cmds) and not of("LC_DYLD_CHAINED_FIXUPS")
    if a.kind == "exe": c["LC_MAIN present"] = bool(of("LC_MAIN"))
    else: c["LC_ID_DYLIB " + (a.install_name or "")] = any(x.get("name") == a.install_name for x in of("LC_ID_DYLIB"))
    if a.rpath: c[f"LC_RPATH {a.rpath}"] = any(x.get("path") == a.rpath for x in of("LC_RPATH"))
    for d in a.dylib: c[f"LC_LOAD_DYLIB contains {d}"] = any(d in x for x in dylibs)
    if a.plist:
        pl = plistlib.load(open(a.plist, "rb"))
        for kv in a.plist_key:
            k, v = kv.split("=", 1); got = pl.get(k)
            c[f"Info.plist {k} == {v}"] = (str(got) if not isinstance(got, list) else ",".join(map(str, got))) == v
    return c

def uuids(llvm, path):
    return re.findall(r"UUID: (\S+) \((\S+)\)", sh([f"{llvm}/llvm-dwarfdump", "--uuid", path]).stdout)

def check_dsym(a):
    dw = f"{a.dsym}/Contents/Resources/DWARF/{a.name or a.bin.rsplit('/', 1)[-1]}"
    ub, ud = dict((x[1], x[0]) for x in uuids(a.llvm_bin, a.bin)), dict((x[1], x[0]) for x in uuids(a.llvm_bin, dw))
    v = sh([f"{a.llvm_bin}/llvm-dwarfdump", "--verify", dw])
    c = {"dSYM DWARF file exists": bool(ud), "dSYM Info.plist exists": sh(["test", "-f", f"{a.dsym}/Contents/Info.plist"]).returncode == 0,
         f"UUID of binary equals UUID of dSYM ({a.arch})": a.arch in ub and ub.get(a.arch) == ud.get(a.arch), "llvm-dwarfdump --verify reports no errors": v.returncode == 0 and "No errors." in v.stdout + v.stderr}
    for spec in a.symbolize:  # SYMBOL_SUBSTR=FILE:LINE -> resolve the symbol's address like `atos -o DWARF -arch ARCH ADDR`
        sym, want = spec.split("=", 1); wfile, wline = want.rsplit(":", 1)
        nm = [l.split(None, 2) for l in sh([f"{a.llvm_bin}/llvm-nm", "-n", "--defined-only", a.bin]).stdout.splitlines()]
        addr = next((l[0] for l in nm if len(l) == 3 and sym in l[2]), None)
        out = sh([f"{a.llvm_bin}/llvm-symbolizer", f"--obj={dw}", f"--default-arch={a.arch}", f"0x{addr}"]).stdout.splitlines() if addr else []
        loc = out[1] if len(out) > 1 else "?"
        g = re.match(r"(.*):(\d+):\d+$", loc)
        c[f"symbolize {sym} -> {want}"] = bool(g) and g.group(1).endswith("/" + wfile) and g.group(2) == wline
        print(f"  {sym}: {addr} -> {loc}")
    return c

def report(c):
    for k, v in c.items(): print(("ok   " if v else "FAIL ") + k)
    return 0 if c and all(c.values()) else 1

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); sub = ap.add_subparsers(dest="mode", required=True)
    i = sub.add_parser("image"); i.add_argument("bin"); i.add_argument("--llvm-bin", required=True)
    for n in ("arch", "kind", "platform", "minos", "sdk", "fixups"): i.add_argument("--" + n, required=True)
    i.add_argument("--install-name"); i.add_argument("--rpath"); i.add_argument("--dylib", action="append", default=[]); i.add_argument("--plist"); i.add_argument("--plist-key", action="append", default=[])
    d = sub.add_parser("dsym"); d.add_argument("bin"); d.add_argument("dsym"); d.add_argument("--llvm-bin", required=True); d.add_argument("--arch", default="arm64")
    d.add_argument("--name"); d.add_argument("--symbolize", action="append", default=[])
    a = ap.parse_args()
    sys.exit(report(check_image(inspect(a.bin, a.llvm_bin), a) if a.mode == "image" else check_dsym(a)))
