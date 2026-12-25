#!/usr/bin/env python3
"""7.INIX-206: decode the arm64e chained fixups of Mach-O images and compare two linkers' output for the same objects.

  python3 -I scripts/lld-arm64e/pac_compare.py dump IMAGE            one line per fixup, plus the section list
  python3 -I scripts/lld-arm64e/pac_compare.py compare LLD_DIR APPLE_DIR [--auth]   every NAME.exe/NAME.dylib present in both; exit 1 on a difference that is not layout; --auth keeps signed fixups only (sections are still compared)
  python3 -I scripts/lld-arm64e/pac_compare.py crosscheck IMAGE DYLD_INFO_TEXT   decoder against Apple's `dyld_info -fixups` output (a section of the Mac log)
  python3 -I scripts/lld-arm64e/pac_compare.py --self-test

A fixup is (section, offset in section, kind, key, diversity, address diversity, target). Targets: bind = symbol and addend, rebase = section and offset inside it. Only
DYLD_CHAINED_PTR_ARM64E_USERLAND24 (pointer_format 12) is decoded; any other format is an error. Layout (addresses, import order) is not compared.
"""
import os, struct, sys

KEYS = ["IA", "IB", "DA", "DB"]
LC_SEGMENT_64, LC_DYLD_CHAINED_FIXUPS = 0x19, 0x80000034


def parse(b):
    """Segments (name, vmaddr, [sections]), the chained fixups blob and the header (cputype, cpusubtype, filetype, load command ids)."""
    magic, cpu, sub, ftype, ncmds = struct.unpack_from("<IIIII", b, 0)
    if magic != 0xFEEDFACF: raise ValueError(f"not a thin 64-bit Mach-O (magic {magic:#x})")
    off, segs, cf, cmds = 32, [], None, []
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<II", b, off); cmds.append(cmd)
        if cmd == LC_SEGMENT_64:
            name = b[off + 8:off + 24].rstrip(b"\0").decode(); vmaddr, _, fileoff, _, _, _, nsects, _ = struct.unpack_from("<QQQQiiII", b, off + 24)
            secs = []
            for i in range(nsects):
                o = off + 72 + i * 80; sn = b[o:o + 16].rstrip(b"\0").decode(); addr, ssize, soff = struct.unpack_from("<QQI", b, o + 32); secs.append((sn, addr, ssize, soff))
            segs.append((name, vmaddr, fileoff, secs))
        elif cmd == LC_DYLD_CHAINED_FIXUPS:
            cf = struct.unpack_from("<II", b, off + 8)
        off += size
    return (cpu, sub, ftype, cmds), segs, cf


def fixups(b):
    """Decode all chains: list of dicts. Raises ValueError on a format other than 12."""
    hdr, segs, cf = parse(b)
    if cf is None: raise ValueError("no LC_DYLD_CHAINED_FIXUPS")
    base = next(s[1] for s in segs if s[0] == "__TEXT"); blob = b[cf[0]:cf[0] + cf[1]]
    _v, starts_off, imports_off, syms_off, nimp, ifmt, _sf = struct.unpack_from("<IIIIIII", blob, 0)
    if ifmt != 1: raise ValueError(f"imports_format {ifmt}")
    imports = []
    for i in range(nimp):
        w = struct.unpack_from("<I", blob, imports_off + 4 * i)[0]; no = w >> 9
        imports.append((blob[syms_off + no:blob.index(b"\0", syms_off + no)].decode(), w & 0xFF))
    def where(addr):
        for _, _, _, secs in segs:
            for sn, sa, ss, _ in secs:
                if sa <= addr < sa + ss: return sn, addr - sa
        return "?", addr
    out = []
    segcount = struct.unpack_from("<I", blob, starts_off)[0]
    for si in range(segcount):
        so = struct.unpack_from("<I", blob, starts_off + 4 + 4 * si)[0]
        if not so: continue
        _sz, psz, fmt, segoff, _mv, pcount = struct.unpack_from("<IHHQIH", blob, starts_off + so)
        if fmt != 12: raise ValueError(f"pointer_format {fmt}")
        for pi in range(pcount):
            ps = struct.unpack_from("<H", blob, starts_off + so + 22 + 2 * pi)[0]
            if ps == 0xFFFF: continue
            addr = base + segoff + pi * psz + ps
            while True:
                # file offset of addr: the section that holds it (all chain locations are in sections)
                sec = where(addr); soff = next(s[3] for g in segs for s in g[3] if s[0] == sec[0] and s[1] <= addr < s[1] + s[2])
                w = struct.unpack_from("<Q", b, soff + sec[1])[0]
                auth, bind, nxt = w >> 63, (w >> 62) & 1, (w >> 51) & 0x7FF
                f = {"at": sec}
                if auth and bind: f.update(kind="auth-bind", key=KEYS[(w >> 49) & 3], div=(w >> 32) & 0xFFFF, addr=(w >> 48) & 1, target=imports[w & 0xFFFFFF][0], lib=imports[w & 0xFFFFFF][1])
                elif auth: f.update(kind="auth-rebase", key=KEYS[(w >> 49) & 3], div=(w >> 32) & 0xFFFF, addr=(w >> 48) & 1, target=where(base + (w & 0xFFFFFFFF)))
                elif bind: f.update(kind="bind", key="", div=0, addr=0, target=imports[w & 0xFFFFFF][0], lib=imports[w & 0xFFFFFF][1], addend=(w >> 32) & 0x7FFFF)
                else: f.update(kind="rebase", key="", div=0, addr=0, target=where(base + (w & 0x7FFFFFFFFFF)))
                out.append(f)
                if not nxt: break
                addr += nxt * 8
    return out


def line(f):
    t = f["target"]; t = f"{t[0]}+{t[1]:#x}" if isinstance(t, tuple) else t + (f"+{f['addend']}" if f.get("addend") else "")
    return f"{f['at'][0]}+{f['at'][1]:#x} {f['kind']} key={f['key'] or '-'} div={f['div']:#06x} addr={f['addr']} -> {t}"


def sections(b):
    _, segs, _ = parse(b)
    return [f"{s[0]},{sn}" for s in segs for sn, *_ in s[3]]


def summary(b, auth_only=False):
    """Layout-free view: header, sorted section names and the sorted multiset of fixups with rebase targets reduced to their section. auth_only keeps the signed fixups only."""
    hdr, _, _ = parse(b)
    fx = sorted(f"{f['at'][0]} {f['kind']} {f['key']} {f['div']:#x} {f['addr']} {f['target'][0] if isinstance(f['target'], tuple) else f['target']}" for f in fixups(b) if f["kind"].startswith("auth") or not auth_only)
    return {"sub": hdr[1], "type": hdr[2], "sections": sorted(sections(b)), "fixups": fx}


def diff(a, b):
    """Differences between two summaries as text lines; [] when equal."""
    out = [f"{k}: {a[k]} != {b[k]}" for k in ("sub", "type") if a[k] != b[k]]
    out += [f"section only in lld: {s}" for s in sorted(set(a["sections"]) - set(b["sections"]))] + [f"section only in apple: {s}" for s in sorted(set(b["sections"]) - set(a["sections"]))]
    from collections import Counter
    ca, cb = Counter(a["fixups"]), Counter(b["fixups"])
    out += [f"fixup only in lld x{n}: {k}" for k, n in sorted((ca - cb).items())] + [f"fixup only in apple x{n}: {k}" for k, n in sorted((cb - ca).items())]
    return out


def crosscheck(img, text):
    """Does the decoder agree with Apple's `dyld_info -fixups` text for the same image? Fixup count and the multiset of (key, diversity, address diversity) of signed fixups. Returns problems."""
    import re
    fx = fixups(img); sec = text[text.index("dyld_info -fixups"):]; sec = sec[:sec.index("rc=")]
    lines = [l for l in sec.splitlines() if re.search(r"\b(rebase|bind|auth-rebase|auth-bind)\b", l)]
    a1 = sorted((f["key"], f["div"], f["addr"]) for f in fx if f["kind"].startswith("auth"))
    a2 = sorted((re.search(r"key=(\w+)", l).group(1), int(re.search(r"div=0x([0-9A-Fa-f]+)", l).group(1), 16), int(re.search(r"ad=(\d)", l).group(1))) for l in lines if "auth-" in l)
    return ([f"count {len(fx)} != dyld_info {len(lines)}"] if len(fx) != len(lines) else []) + (["signed fixups differ from dyld_info"] if a1 != a2 else [])


def compare(ld, ad, auth_only=False):
    bad = 0
    for n in sorted(os.listdir(ld)):
        if not os.path.exists(f"{ad}/{n}"): print(f"skip {n}: no Apple-linked image"); continue
        d = diff(summary(open(f"{ld}/{n}", "rb").read(), auth_only), summary(open(f"{ad}/{n}", "rb").read(), auth_only))
        print(f"{'DIFF' if d else 'same'} {n}"); [print("   ", x) for x in d]; bad += bool(d)
    return 1 if bad else 0


def self_test():
    def img(word):
        """Minimal image: __TEXT, a __DATA_CONST,__const section with one chain word, chained fixups with one import."""
        seg = struct.pack("<IHHQIH", 24, 0x4000, 12, 0x4000, 0, 1) + struct.pack("<H", 0)
        starts = struct.pack("<I", 3) + struct.pack("<III", 0, 16, 0) + seg                     # segment 1 (__DATA_CONST) has the chain
        imports_off = 32 + len(starts); blob = struct.pack("<IIIIIII", 0, 32, imports_off, imports_off + 4, 1, 1, 0).ljust(32, b"\0") + starts
        blob += struct.pack("<I", 1 << 9) + b"\0_foo\0"                                      # one import: lib ordinal 0, name at offset 1 (word >> 9)
        def segcmd(name, vm, fo, sec):
            s = b"".join(struct.pack("<16s16sQQIIIIIIII", sn.encode(), name.encode(), a, z, o, 0, 0, 0, 0, 0, 0, 0) for sn, a, z, o in sec)
            return struct.pack("<II16sQQQQiiII", 0x19, 72 + len(s), name.encode(), vm, 0x4000, fo, 0x4000, 3, 3, len(sec), 0) + s
        text = segcmd("__TEXT", 0, 0, [("__text", 0x100, 8, 0x100)])
        data = segcmd("__DATA_CONST", 0x4000, 0x4000, [("__const", 0x4000, 8, 0x4000)])
        lc = struct.pack("<IIII", 0x80000034, 16, 0x8000, len(blob))
        cmds = text + data + lc
        body = struct.pack("<IIIIIIII", 0xFEEDFACF, 0x0100000C, 0x80000002, 2, 3, len(cmds), 0, 0) + cmds
        b = bytearray(body.ljust(0x8000 + len(blob), b"\0")); struct.pack_into("<Q", b, 0x4000, word); b[0x8000:0x8000 + len(blob)] = blob
        return bytes(b)
    auth_bind = (1 << 63) | (1 << 62) | (1 << 49) | (1 << 48) | (0x1234 << 32) | 0   # IB key (1), addrDiv, div 0x1234, import 0
    f = fixups(img(auth_bind))
    assert len(f) == 1 and f[0]["kind"] == "auth-bind" and f[0]["key"] == "IB" and f[0]["div"] == 0x1234 and f[0]["addr"] == 1 and f[0]["target"] == "_foo", f
    r = fixups(img((1 << 63) | (2 << 49) | (0x55 << 32) | 0x4000))
    assert r[0]["kind"] == "auth-rebase" and r[0]["key"] == "DA" and r[0]["target"][0] == "__const", r
    assert fixups(img(0x4000))[0]["kind"] == "rebase"
    a, c = summary(img(auth_bind)), summary(img(auth_bind & ~(1 << 48)))
    assert diff(a, a) == [] and len(diff(a, c)) == 2, diff(a, c)
    assert summary(img(0x4000), True)["fixups"] == [] and len(summary(img(auth_bind), True)["fixups"]) == 1
    t = "--- xcrun dyld_info -fixups x\n  __DATA __data 0x8000 auth-rebase 0x4000 (div=0x1234 ad=1 key=IB)\nrc=0\n"
    assert crosscheck(img(auth_bind), t) == [] and crosscheck(img(auth_bind), t.replace("0x1234", "0x1235")) == ["signed fixups differ from dyld_info"]
    print("pac_compare selftest: ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test()
    elif sys.argv[1:2] == ["dump"]:
        b = open(sys.argv[2], "rb").read(); print("sections:", " ".join(sections(b))); [print(line(f)) for f in fixups(b)]
    elif sys.argv[1:2] == ["crosscheck"]:
        p = crosscheck(open(sys.argv[2], "rb").read(), open(sys.argv[3], errors="replace").read()); print("agrees with dyld_info" if not p else p); sys.exit(1 if p else 0)
    elif sys.argv[1:2] == ["compare"]: sys.exit(compare(sys.argv[2], sys.argv[3], "--auth" in sys.argv))
    else: sys.exit(__doc__)
