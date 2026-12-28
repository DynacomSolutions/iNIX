"""INIX-593: read what dyld, the kernel and AMFI look at in a Mach-O file, without running it. Standard library only, Python 3.9 compatible.

slices(data) -> [(offset, size)]; parse(data, off, size) -> dict with the header, the platform, the dylibs, rpaths, imports (from chained fixups or the bind opcodes),
the export trie and the embedded code signature (CodeDirectory fields, special slot and page hash checks, entitlements as XML and as DER, CMS presence).
Nothing here decides whether a file launches; check.py applies the rules.
"""
import hashlib, plistlib, struct

CPU = {0x01000007: "x86_64", 0x0100000C: "arm64", 0x0200000C: "arm64_32", 7: "i386", 12: "arm"}
FILETYPE = {1: "object", 2: "execute", 6: "dylib", 7: "dylinker", 8: "bundle", 9: "dylib_stub", 10: "dsym", 11: "kext_bundle"}
PLATFORM = {1: "macos", 2: "ios", 3: "tvos", 4: "watchos", 5: "bridgeos", 6: "maccatalyst", 7: "ios-simulator", 8: "tvos-simulator", 9: "watchos-simulator",
            10: "driverkit", 11: "xros", 12: "xros-simulator"}
VERSION_MIN = {0x24: "macos", 0x25: "ios", 0x2F: "tvos", 0x30: "watchos"}
LC_SEGMENT, LC_ENCRYPTION_INFO = 0x1, 0x21
LC_SEGMENT_64, LC_SYMTAB, LC_DYSYMTAB, LC_LOAD_DYLIB, LC_ID_DYLIB, LC_CODE_SIGNATURE = 0x19, 0x2, 0xB, 0xC, 0xD, 0x1D
LC_LOAD_WEAK_DYLIB, LC_RPATH, LC_REEXPORT_DYLIB, LC_LAZY_LOAD_DYLIB, LC_LOAD_UPWARD_DYLIB = 0x80000018, 0x8000001C, 0x8000001F, 0x20, 0x80000023
LC_DYLD_INFO, LC_DYLD_INFO_ONLY, LC_MAIN, LC_BUILD_VERSION = 0x22, 0x80000022, 0x80000028, 0x32
LC_DYLD_EXPORTS_TRIE, LC_DYLD_CHAINED_FIXUPS, LC_ENCRYPTION_INFO_64 = 0x80000033, 0x80000034, 0x2C
DYLIB_KIND = {LC_LOAD_DYLIB: "load", LC_LOAD_WEAK_DYLIB: "weak", LC_REEXPORT_DYLIB: "reexport", LC_LAZY_LOAD_DYLIB: "lazy", LC_LOAD_UPWARD_DYLIB: "upward"}
CS_ADHOC, CS_RUNTIME, CS_LINKER_SIGNED = 0x2, 0x10000, 0x20000
HASHES = {1: hashlib.sha1, 2: hashlib.sha256, 3: lambda b=b"": _trunc(b), 4: hashlib.sha384}


class _trunc:  # CS_HASHTYPE_SHA256_TRUNCATED: the first 20 bytes of SHA-256
    def __init__(self, b=b""): self.h = hashlib.sha256(b)
    def update(self, b): self.h.update(b)
    def digest(self): return self.h.digest()[:20]


def is_macho(head):
    return head[:4] in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf")


def slices(d):
    """(offset, size) of every architecture: one for a thin file, n for a fat (or fat64) file."""
    if d[:4] == b"\xca\xfe\xba\xbe":
        n, = struct.unpack(">I", d[4:8])
        return [struct.unpack(">5I", d[8 + 20 * i:28 + 20 * i])[2:4] for i in range(n)]
    if d[:4] == b"\xca\xfe\xba\xbf":
        n, = struct.unpack(">I", d[4:8])
        return [struct.unpack(">IIQQII", d[8 + 32 * i:40 + 32 * i])[2:4] for i in range(n)]
    return [(0, len(d))]


def uleb(b, i):
    r = s = 0
    while True:
        x = b[i]; i += 1; r |= (x & 0x7F) << s; s += 7
        if x < 0x80: return r, i


def sleb(b, i):
    r = s = 0
    while True:
        x = b[i]; i += 1; r |= (x & 0x7F) << s; s += 7
        if x < 0x80:
            if x & 0x40: r -= 1 << s
            return r, i


def cstr(b, i):
    j = b.index(b"\0", i)
    return b[i:j].decode("utf-8", "replace"), j + 1


def version(x):
    a, b, c = x >> 16, (x >> 8) & 0xFF, x & 0xFF
    return f"{a}.{b}" + (f".{c}" if c else "")


def arch_name(cputype, sub):
    a = CPU.get(cputype, hex(cputype))
    if a == "arm64" and (sub & 0xFF) == 2: return "arm64e"
    return a


def ptrauth_version(cputype, sub):
    """arm64e ptrauth ABI version (CPU_SUBTYPE_PTRAUTH_ABI set: bits 24-27), else None. 0x80000002 is version 0, 0x81000002 version 1 (7.INIX-429)."""
    if CPU.get(cputype) == "arm64" and (sub & 0xFF) == 2 and sub & 0x80000000: return (sub >> 24) & 0xF
    return None


def chained_imports(b):
    """[(ordinal, name, weak)] of a dyld_chained_fixups_header blob; ordinal is signed (0 self, -1 main, -2 flat, -3 weak lookup)."""
    _, _, imports_off, symbols_off, count, fmt, sfmt = struct.unpack_from("<7I", b, 0)
    if sfmt != 0: raise ValueError("compressed chained-fixup symbol table")
    out = []
    for i in range(count):
        if fmt in (1, 2):
            v, = struct.unpack_from("<I", b, imports_off + i * (4 if fmt == 1 else 8))
            o, weak, name = v & 0xFF, (v >> 8) & 1, v >> 9
            o = o - 256 if o > 0xF0 else o
        elif fmt == 3:
            v, = struct.unpack_from("<Q", b, imports_off + i * 16)
            o, weak, name = v & 0xFFFF, (v >> 16) & 1, v >> 32
            o = o - 65536 if o > 0xFFF0 else o
        else: raise ValueError(f"chained import format {fmt}")
        out.append((o, cstr(b, symbols_off + name)[0], bool(weak)))
    return out


def bind_imports(b, lazy=False):
    """[(ordinal, name, weak)] of a dyld_info bind (or lazy bind) opcode stream."""
    out, i, o, name, weak = [], 0, 0, None, False
    while i < len(b):
        x = b[i]; i += 1; op, imm = x & 0xF0, x & 0x0F
        if op == 0x00:
            if not lazy: break
        elif op == 0x10: o = imm
        elif op == 0x20: o, i = uleb(b, i)
        elif op == 0x30: o = imm - 16 if imm else 0
        elif op == 0x40: weak = bool(imm & 1); name, i = cstr(b, i)
        elif op == 0x50: pass
        elif op == 0x60: _, i = sleb(b, i)
        elif op == 0x70: _, i = uleb(b, i)
        elif op == 0x80: _, i = uleb(b, i)
        elif op in (0x90, 0xB0): out.append((o, name, weak))
        elif op == 0xA0: _, i = uleb(b, i); out.append((o, name, weak))
        elif op == 0xC0: _, i = uleb(b, i); _, i = uleb(b, i); out.append((o, name, weak))
        elif op == 0xD0:
            if imm == 0: _, i = uleb(b, i)
        else: raise ValueError(f"bind opcode {x:#x}")
    return out


def export_trie(b):
    """Every name the export trie holds (re-exports included)."""
    out, stack = [], [(0, "")]
    while stack:
        off, pre = stack.pop()
        if off >= len(b): continue
        term, i = uleb(b, off)
        if term: out.append(pre)
        i += term; n = b[i]; i += 1
        for _ in range(n):
            edge, i = cstr(b, i); child, i = uleb(b, i); stack.append((child, pre + edge))
    return out


def der_value(b, i):
    """One DER element of an entitlements blob (CoreEntitlements form): (value, next index)."""
    tag = b[i]; i += 1
    if tag & 0x1F == 0x1F:
        t = 0
        while True:
            x = b[i]; i += 1; t = (t << 7) | (x & 0x7F)
            if x < 0x80: break
        tag = (tag & 0xE0) | 0x100 | t
    n = b[i]; i += 1
    if n & 0x80:
        k = n & 0x7F; n = int.from_bytes(b[i:i + k], "big"); i += k
    body, end = b[i:i + n], i + n
    if tag == 0x01: return body != b"\0", end
    if tag == 0x02: return int.from_bytes(body, "big", signed=True), end
    if tag == 0x0C: return body.decode("utf-8"), end
    kids, j = [], 0
    while j < len(body):
        v, j = der_value(body, j); kids.append(v)
    if tag == 0x30: return kids, end
    if tag in (0x1B0, 0xB0, 0x31): return {k: v for k, v in kids}, end   # [16] constructed (dictionary) of SEQUENCE {key, value}
    if tag in (0x170, 0x70): return next((k for k in kids if isinstance(k, dict)), {}), end   # [APPLICATION 16] { INTEGER 1, dictionary }
    raise ValueError(f"DER tag {tag:#x}")


def signature(d, base, size, cs_off, cs_size):
    """The embedded signature of one slice: CodeDirectory fields and the checks a kernel can make without a key."""
    sb = d[base + cs_off:base + cs_off + cs_size]
    if len(sb) < 12 or struct.unpack(">I", sb[:4])[0] != 0xFADE0CC0: return {"present": True, "valid_superblob": False}
    count, = struct.unpack(">I", sb[8:12])
    blobs = {}
    for k in range(count):
        typ, off = struct.unpack(">II", sb[12 + 8 * k:20 + 8 * k])
        if off + 8 > len(sb): return {"present": True, "valid_superblob": False}
        ln, = struct.unpack(">I", sb[off + 4:off + 8]); blobs[typ] = sb[off:off + ln]
    out = {"present": True, "valid_superblob": True, "cds": []}
    for typ in sorted(t for t in blobs if t == 0 or 0x1000 <= t < 0x1005):
        cd = blobs[typ]
        v, flags, hoff, ioff, nspecial, ncode, limit, hsize, htype, plat, page = struct.unpack(">IIIIIIIBBBB", cd[8:40])
        team = None
        if v >= 0x20200:
            t, = struct.unpack(">I", cd[48:52]); team = cstr(cd, t)[0] if t else None
        if v >= 0x20300:
            l64, = struct.unpack(">Q", cd[56:64]); limit = l64 or limit
        H = HASHES.get(htype)
        special = {n: cd[hoff - hsize * n:hoff - hsize * (n - 1)] for n in range(1, nspecial + 1)}
        pages_ok = None
        if H:
            ps = 1 << page if page else limit
            pages_ok = all(H(d[base + p * ps:base + min((p + 1) * ps, limit)]).digest() == cd[hoff + p * hsize:hoff + (p + 1) * hsize] for p in range(ncode))
            pages_ok = pages_ok and ncode == (limit + ps - 1) // ps
        ent_ok = {}
        for slot, blob in ((5, blobs.get(5)), (7, blobs.get(7)), (2, blobs.get(2))):
            want = special.get(slot)
            if want is None or want == b"\0" * hsize: ent_ok[slot] = slot == 2 or blob is None   # an entitlement blob no slot hashes is not bound to the code
            else: ent_ok[slot] = bool(blob is not None and H and H(blob).digest() == want)
        out["cds"].append({"slot": typ, "version": v, "flags": flags, "hash_type": htype, "identifier": cstr(cd, ioff)[0], "team": team, "page_size": 1 << page if page else 0,
                           "pages_ok": pages_ok, "slots_ok": {str(k): x for k, x in ent_ok.items()},
                           "info_plist_hash": special[1].hex() if 1 in special and special[1] != b"\0" * hsize else None,
                           "resources_hash": special[3].hex() if 3 in special and special[3] != b"\0" * hsize else None})
    cd0 = out["cds"][0] if out["cds"] else {}
    out.update(adhoc=bool(cd0.get("flags", 0) & CS_ADHOC), runtime=bool(cd0.get("flags", 0) & CS_RUNTIME), linker_signed=bool(cd0.get("flags", 0) & CS_LINKER_SIGNED),
               team=cd0.get("team"), identifier=cd0.get("identifier"))
    out["entitlements"] = None
    if 5 in blobs:
        try: out["entitlements"] = plistlib.loads(blobs[5][8:])
        except Exception: out["entitlements"] = "unreadable"
    out["der_entitlements"] = None
    if 7 in blobs:
        try: out["der_entitlements"] = der_value(blobs[7][8:], 0)[0]
        except Exception as e: out["der_entitlements"] = f"unreadable: {e}"
    cms = blobs.get(0x10000)
    out["cms"] = bool(cms and len(cms) > 8)
    out["cms_blob"] = cms[8:] if out["cms"] else None
    return out


def parse(d, base=0, size=None):
    size = len(d) - base if size is None else size
    magic, = struct.unpack_from("<I", d, base)
    if magic not in (0xFEEDFACE, 0xFEEDFACF): return {"arch": "unsupported", "magic": hex(magic)}
    # The arm64_32 slice in a device watch app uses mach_header, segment_command, section and nlist.
    wide = magic == 0xFEEDFACF
    cputype, sub, ftype, ncmds, _, flags = struct.unpack_from("<6I", d, base + 4)
    m = {"arch": arch_name(cputype, sub), "cputype": cputype, "cpusubtype": sub, "ptrauth_abi": ptrauth_version(cputype, sub), "filetype": FILETYPE.get(ftype, ftype),
         "flags": flags, "platform": None, "minos": None, "sdk": None, "dylibs": [], "rpaths": [], "id": None, "main": False, "chained_fixups": False, "dyld_info": False,
         "imports": [], "exports": [], "signature": {"present": False}, "encrypted": False, "segments": {}}
    i, sym = base + (32 if wide else 28), None
    linkedit = lambda off, n: d[base + off:base + off + n]
    for _ in range(ncmds):
        cmd, csz = struct.unpack_from("<II", d, i)
        if cmd == LC_BUILD_VERSION:
            p, minos, sdk = struct.unpack_from("<III", d, i + 8); m["platform"] = PLATFORM.get(p, str(p)); m["minos"] = version(minos); m["sdk"] = version(sdk)
        elif cmd in VERSION_MIN and m["platform"] is None:
            minos, sdk = struct.unpack_from("<II", d, i + 8); m["platform"] = VERSION_MIN[cmd]; m["minos"] = version(minos); m["sdk"] = version(sdk)
        elif cmd in DYLIB_KIND:
            off, = struct.unpack_from("<I", d, i + 8); m["dylibs"].append({"name": cstr(d, i + off)[0], "kind": DYLIB_KIND[cmd]})
        elif cmd == LC_ID_DYLIB:
            off, = struct.unpack_from("<I", d, i + 8); m["id"] = cstr(d, i + off)[0]
        elif cmd == LC_RPATH:
            off, = struct.unpack_from("<I", d, i + 8); m["rpaths"].append(cstr(d, i + off)[0])
        elif cmd == LC_MAIN: m["main"] = True
        elif cmd in (LC_SEGMENT, LC_SEGMENT_64):
            header, stride = (72, 80) if cmd == LC_SEGMENT_64 else (56, 68)
            if csz < header or i + csz > base + size:
                raise ValueError(f"truncated segment load command (cmdsize={csz}, header={header})")
            seg = d[i + 8:i + 24].rstrip(b"\0").decode(); nsect, = struct.unpack_from("<I", d, i + header - 8)
            if header + nsect * stride > csz:
                raise ValueError(f"segment {seg!r} section table overflows load command ({header} + {nsect} * {stride} > {csz})")
            m["segments"][seg] = [d[j:j + 16].rstrip(b"\0").decode() for j in range(i + header, i + header + nsect * stride, stride)]
        elif cmd in (LC_ENCRYPTION_INFO, LC_ENCRYPTION_INFO_64):
            m["encrypted"] = struct.unpack_from("<III", d, i + 8)[2] != 0
        elif cmd == LC_CODE_SIGNATURE:
            off, n = struct.unpack_from("<II", d, i + 8); m["signature"] = signature(d, base, size, off, n)
        elif cmd == LC_DYLD_CHAINED_FIXUPS:
            off, n = struct.unpack_from("<II", d, i + 8); m["chained_fixups"] = True; m["imports"] = chained_imports(linkedit(off, n))
        elif cmd == LC_DYLD_EXPORTS_TRIE:
            off, n = struct.unpack_from("<II", d, i + 8); m["exports"] = export_trie(linkedit(off, n))
        elif cmd in (LC_DYLD_INFO, LC_DYLD_INFO_ONLY):
            v = struct.unpack_from("<10I", d, i + 8); m["dyld_info"] = True
            imps = bind_imports(linkedit(v[2], v[3])) + bind_imports(linkedit(v[4], v[5])) + bind_imports(linkedit(v[6], v[7]), lazy=True)
            seen = set(); m["imports"] = [x for x in imps if not (x in seen or seen.add(x))]
            if v[9]: m["exports"] = export_trie(linkedit(v[8], v[9]))
        elif cmd == LC_SYMTAB: sym = struct.unpack_from("<IIII", d, i + 8)
        i += csz
    if not m["imports"] and sym and not m["chained_fixups"] and not m["dyld_info"]:  # old images: undefined symbols with their two-level ordinal
        symoff, nsyms, stroff, _ = sym
        for k in range(nsyms):
            strx, typ, _, desc = struct.unpack_from("<IBBh", d, base + symoff + (16 if wide else 12) * k)
            if typ & 0x0E == 0 and typ & 0x01:
                o = (desc >> 8) & 0xFF; o = o - 256 if o > 0xF0 else o
                m["imports"].append((o, cstr(d, base + stroff + strx)[0], bool(desc & 0x40)))
    return m
