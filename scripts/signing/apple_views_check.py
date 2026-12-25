#!/usr/bin/env python3
"""9.INIX-585: offline comparers for three Mac oracles whose Apple side is committed, so they need no Mac.

  python3 -I scripts/signing/apple_views_check.py [--self-test]

- 8.INIX-218 (codesign-verify, scope repro-inix-218, run 39715531475, Xcode 26.0): compare.py's verdict on Apple's own two builds
  (docs/research/artifacts/inix-218-repro.json, passes natural and pinned): every difference classified and the pinned control holds.
- 7.INIX-235 (scope arm64e-x1-inix-235, run 39778795705, Xcode 26.0 tools): Apple's lipo, otool -hv, vtool -show and codesign -dv over the two
  Linux-built images docs/research/artifacts/inix-235/IOSLab-arm64e{,-x1}.app.zip (docs/research/artifacts/inix-235/mac-vm-results.txt).
- 7.INIX-419 (scope x1-inix-419, run 40652091839, Xcode 27.0 27A266a tools): the same reading of the arm64e.x1 image, section `linux slice (7.INIX-235)`
  of docs/research/artifacts/inix-419/xcode27-results.txt.gz, plus dyld_info -segments section sizes.
For the images, every fact Apple's tools printed is read here from the committed bytes with the standard library and must be equal.
Exit 1 on any difference. (The Xcode 27 code of 7.INIX-419's own objects is compared by runner cell x1-addpt-compare, 7.INIX-510.)
"""
import gzip, hashlib, io, json, os, re, struct, sys, tempfile, zipfile

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
ART = os.path.join(REPO, "docs", "research", "artifacts")
sys.path.insert(0, os.path.join(REPO, "scripts", "repro-signed"))
ARCH = {(0x100000C, 2): "arm64e", (0x100000C, 12): "arm64e.x1", (0x100000C, 0): "arm64"}
SUBNAME = {2: "E", 12: "E.X1", 0: "ALL"}
PLATFORM = {1: "MACOS", 2: "IOS", 3: "TVOS", 4: "WATCHOS", 7: "IOSSIMULATOR", 11: "VISIONOS"}
FLAGS = [(0x1, "NOUNDEFS"), (0x4, "DYLDLINK"), (0x80, "TWOLEVEL"), (0x8000, "WEAK_DEFINES"), (0x10000, "BINDS_TO_WEAK"), (0x200000, "PIE")]


def ver(v): return f"{v >> 16}.{(v >> 8) & 255}" + (f".{v & 255}" if v & 255 else "")


def read_image(data, info_plist_entries, xcode=27):
    """The facts lipo, otool -hv, vtool -show, codesign -dv and dyld_info -segments print, read from a thin 64-bit Mach-O, spelled as that Xcode's
    tools spell them: Xcode 26's lipo and otool have no name for the arm64e.x1 subtype (12) and print the numbers and the raw caps byte instead."""
    magic, cpu, sub, ftype, ncmds, sizeofcmds, flags = struct.unpack("<7I", data[:28])
    subtype = sub & 0xFFFFFF
    known = xcode >= 27 or subtype != 12
    arch = ARCH[(cpu, subtype)] if known else f"cputype {cpu} cpusubtype {subtype}"
    sub_caps = f"{SUBNAME[subtype]} USR00" if known else f"{subtype} 0x{sub >> 24:02x}"
    f = {"header": f"{magic:08x} {cpu:08x} {sub:08x}", "arch": arch,
         "otool": f"MH_MAGIC_64 ARM64 {sub_caps} {'EXECUTE' if ftype == 2 else ftype} {ncmds} {sizeofcmds} " + " ".join(n for b, n in FLAGS if flags & b),
         "sections": {}}
    p = 32
    for i in range(ncmds):
        cmd, size = struct.unpack("<2I", data[p:p + 8])
        if cmd == 0x32:
            plat, minos, sdk, ntools = struct.unpack("<4I", data[p + 8:p + 24]); tool, tv = struct.unpack("<2I", data[p + 24:p + 32])
            f["vtool"] = {"load_command": i, "platform": PLATFORM[plat], "minos": ver(minos), "sdk": ver(sdk), "ntools": ntools, "tool": tool, "version": ver(tv)}
        elif cmd == 0x19:
            nsects = struct.unpack("<I", data[p + 64:p + 68])[0]
            for s in range(nsects):
                q = p + 72 + 80 * s; name = data[q:q + 16].split(b"\0")[0].decode(); seg = data[q + 16:q + 32].split(b"\0")[0].decode()
                f["sections"][(seg, name)] = struct.unpack("<Q", data[q + 40:q + 48])[0]
        elif cmd == 0x1D:
            off, sz = struct.unpack("<2I", data[p + 8:p + 16]); f["codesign"] = codesign(data[off:off + sz], info_plist_entries)
        p += size
    return f


def codesign(sb, entries):
    """codesign -dv: Identifier and the CodeDirectory line, from the embedded SuperBlob."""
    count = struct.unpack(">I", sb[8:12])[0]
    for i in range(count):
        typ, off = struct.unpack(">2I", sb[12 + 8 * i:20 + 8 * i])
        if typ != 0: continue
        cd = sb[off:]; magic, length, version, flags, hashoff, identoff, nspecial, ncode = struct.unpack(">8I", cd[:32])
        ident = cd[identoff:cd.index(b"\0", identoff)].decode()
        kind = {0x2: "adhoc"}.get(flags, hex(flags))
        return {"Identifier": ident, "CodeDirectory": f"v={version:x} size={length} flags=0x{flags:x}({kind}) hashes={ncode}+{nspecial} location=embedded",
                "Info.plist entries": str(entries)}


def unzip_app(path):
    z = zipfile.ZipFile(path); exe = z.read("IOSLab.app/IOSLab")
    import plistlib
    info = plistlib.loads(z.read("IOSLab.app/Info.plist"))
    return exe, len(info)


def apple_235(text, variant):
    """Facts printed by the Xcode 26.0 tools for one variant of mac-vm-results.txt."""
    sec = text.split(f"=== {variant}\n", 1)[1].split("\n=== ", 1)[0]
    return apple_facts(sec)


def apple_facts(sec):
    g = lambda rx: (re.search(rx, sec, re.M) or [None, None])[1]
    out = {"header": g(r"header words \(magic cputype cpusubtype\): (\S+ \S+ \S+)") or g(r"^00000000: (\S+ \S+ \S+)"),
           "arch": g(r"is architecture: (.+)$"),
           "otool": " ".join(g(r"^(MH_MAGIC_64 .+)$").split()) if g(r"^(MH_MAGIC_64 .+)$") else None}
    vs = sec.split("--- vtool -show", 1)[1].split("\n--- ", 1)[0] if "--- vtool -show" in sec else ""
    v = re.search(r"Load command (\d+)\n\s+cmd LC_BUILD_VERSION\n.*?\n\s+platform (\S+)\n\s+minos (\S+)\n\s+sdk (\S+)\n\s+ntools (\d+)\n\s+tool (\d+)\n\s+version (\S+)", vs, re.S)
    if v: out["vtool"] = {"load_command": int(v[1]), "platform": v[2], "minos": v[3], "sdk": v[4], "ntools": int(v[5]), "tool": int(v[6]), "version": v[7]}
    if "Identifier=" in sec: out["codesign"] = {"Identifier": g(r"^Identifier=(.+)$"), "CodeDirectory": g(r"^CodeDirectory (.+)$"), "Info.plist entries": g(r"^Info\.plist entries=(\d+)$")}
    segs, seg = [], None
    for l in sec.split("--- dyld_info -segments", 1)[1].splitlines() if "--- dyld_info -segments" in sec else []:
        m = re.match(r"^\s+0x[0-9A-F]+\s+(__\w+)\s+\d+[KMG]?B\s", l)
        if m: seg = m[1]; continue
        m = re.match(r"^\s+0x[0-9A-F]+\s+(__\w+)\s+(\d+)$", l)
        if m: segs.append((seg, m[1], int(m[2])))
    if segs: out["sections"] = segs
    return out


def compare(name, apple, linux):
    bad = []
    for k, v in apple.items():
        if v is None: continue
        if k == "sections":
            bad += [f"{name}: section {g},{s} size {linux['sections'].get((g, s))} vs Apple {n}" for g, s, n in v if linux["sections"].get((g, s)) != n]
        elif linux.get(k) != v: bad.append(f"{name}: {k}: {linux.get(k)} vs Apple {v}")
    print(f"{name}: {sum(1 for v in apple.values() if v is not None)} facts compared, {'equal' if not bad else 'DIFFERENT'}")
    return bad


def check218():
    import compare as C
    d = json.load(open(os.path.join(ART, "inix-218-repro.json")))["passes"]; t = tempfile.mkdtemp()
    for n in ("natural", "pinned"): json.dump(d[n], open(os.path.join(t, n + ".json"), "w"))
    return [] if C.verdict_apple(t) else ["8.INIX-218: Apple's reproducibility verdict does not hold"]


def main():
    bad = check218()
    text235 = open(os.path.join(ART, "inix-235", "mac-vm-results.txt")).read()
    text419 = gzip.open(os.path.join(ART, "inix-419", "xcode27-results.txt.gz"), "rt").read()
    for variant, zipname in (("arm64e", "IOSLab-arm64e.app.zip"), ("arm64e-x1", "IOSLab-arm64e-x1.app.zip")):
        exe, entries = unzip_app(os.path.join(ART, "inix-235", zipname))
        bad += compare(f"7.INIX-235 Xcode 26.0 tools, {variant}", apple_235(text235, variant), read_image(exe, entries, 26))
        if variant == "arm64e-x1":
            lin = read_image(exe, entries, 27)
            sec = text419.split("=== linux slice (7.INIX-235)\n", 1)[1].split("=====INIX-419-RESULTS-END", 1)[0]
            bad += compare("7.INIX-419 Xcode 27.0 tools, arm64e.x1 image", apple_facts(sec), lin)
    print("\n".join(bad) or "apple views: 218 verdict holds; 235 and 419 Apple tool output equals the committed images")
    return 1 if bad else 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        exe, n = unzip_app(os.path.join(ART, "inix-235", "IOSLab-arm64e-x1.app.zip")); lin = read_image(exe, n, 26)
        ap = apple_235(open(os.path.join(ART, "inix-235", "mac-vm-results.txt")).read(), "arm64e-x1")
        assert not compare("self-test", ap, lin)
        lin["vtool"] = dict(lin["vtool"], minos="26.0"); assert compare("self-test mutant", ap, lin), "a changed minos must differ"
        print("apple_views_check self-test ok"); sys.exit(0)
    sys.exit(main())
