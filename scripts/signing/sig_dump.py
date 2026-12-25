#!/usr/bin/env python3
"""Dump the embedded code signature of Mach-O files as JSON, field by field (8.INIX-424). Standard library only, Python 3.9 compatible, runs on Linux and on the macOS runner.

  sig_dump.py FILE...          one JSON document per file, slices of a fat file included
  sig_dump.py --diff A B       the keys whose values differ between two dumps of the same file (first slice)
  sig_dump.py --self-test

Per slice: Mach-O header (cputype, filetype, flags), LC_CODE_SIGNATURE (offset, size, alignment of offset, whether it ends the file), the __LINKEDIT segment (fileoff, filesize) and
the SuperBlob: every blob's slot, magic and length, and for the CodeDirectory version, flags, hash type, page size, code limit, special-slot count, special digests, execSeg fields,
identifier and team; the requirements, entitlements and DER entitlements as hex or text; the CMS signature's length. Digests are hex, blobs larger than 256 bytes are summarised by SHA-256.
"""
import hashlib, json, plistlib, struct, sys

LC_CODE_SIGNATURE, LC_SEGMENT_64, LC_SEGMENT = 0x1D, 0x19, 0x1
SLOTS = {0: "CodeDirectory", 2: "Requirements", 3: "ResourceDir", 5: "Entitlements", 7: "DEREntitlements", 0x10000: "CMS"}
FLAGS = {0x2: "adhoc", 0x20: "forceHard", 0x200: "forceExpiration", 0x10000: "runtime", 0x20000: "linker-signed", 0x100: "restrict", 0x400: "enforcement", 0x2000: "libraryValidation"}


def slices(d):
    if d[:4] == b"\xca\xfe\xba\xbe":
        n = struct.unpack(">I", d[4:8])[0]
        return [struct.unpack(">5I", d[8 + 20 * i:28 + 20 * i])[2:4] for i in range(n)]
    if d[:4] == b"\xca\xfe\xba\xbf": raise SystemExit("fat64 is not supported")
    return [(0, len(d))]


def summarise(b): return b.hex() if len(b) <= 256 else {"len": len(b), "sha256": hashlib.sha256(b).hexdigest()}


def code_directory(b):
    v, flags, hoff, ioff, nspecial, ncode, limit, hsize, htype, plat, page, spare2 = struct.unpack(">IIIIIIIBBBBI", b[8:44])
    out = {"version": hex(v), "flags": hex(flags), "flag_names": [n for k, n in FLAGS.items() if flags & k], "hashType": htype, "hashSize": hsize, "pageSize_log2": page, "codeLimit": limit,
           "nSpecialSlots": nspecial, "nCodeSlots": ncode, "platform": plat, "identifier": b[ioff:b.index(b"\0", ioff)].decode()}
    off = 44
    if v >= 0x20100: scatter, = struct.unpack(">I", b[off:off + 4]); off += 4
    if v >= 0x20200: teamoff, = struct.unpack(">I", b[off:off + 4]); off += 4; out["team"] = b[teamoff:b.index(b"\0", teamoff)].decode() if teamoff else None
    if v >= 0x20300: off += 4; out["codeLimit64"], = struct.unpack(">Q", b[off:off + 8]); off += 8
    if v >= 0x20400:
        es = struct.unpack(">QQQ", b[off:off + 24]); out["execSeg"] = {"base": es[0], "limit": es[1], "flags": hex(es[2])}; off += 24
    out["hashOffset"] = hoff; out["special"] = {str(i): b[hoff - hsize * i:hoff - hsize * (i - 1)].hex() for i in range(nspecial, 0, -1) if b[hoff - hsize * i:hoff - hsize * (i - 1)] != b"\0" * hsize}
    return out


def dump_slice(d, off, size):
    s = d[off:off + size]; magic = struct.unpack("<I", s[:4])[0]
    if magic not in (0xFEEDFACF, 0xFEEDFACE): return {"error": "not a little-endian Mach-O", "magic": hex(magic)}
    wide = magic == 0xFEEDFACF   # arm64_32 (watchOS device) is a 32-bit Mach-O: 28-byte header, LC_SEGMENT with 32-bit fields (8.INIX-268)
    cpu, sub, ftype, ncmds, szcmds, flags = struct.unpack("<6I", s[4:28]); o = 32 if wide else 28; res = {"cputype": hex(cpu), "filetype": ftype, "header_flags": hex(flags), "size": size}
    for _ in range(ncmds):
        cmd, sz = struct.unpack("<2I", s[o:o + 8])
        if cmd == LC_SEGMENT_64 and wide and s[o + 8:o + 24].rstrip(b"\0") == b"__LINKEDIT": res["linkedit"] = {"fileoff": struct.unpack("<Q", s[o + 40:o + 48])[0], "filesize": struct.unpack("<Q", s[o + 48:o + 56])[0], "vmsize": struct.unpack("<Q", s[o + 32:o + 40])[0]}
        if cmd == LC_SEGMENT and not wide and s[o + 8:o + 24].rstrip(b"\0") == b"__LINKEDIT": res["linkedit"] = {"fileoff": struct.unpack("<I", s[o + 32:o + 36])[0], "filesize": struct.unpack("<I", s[o + 36:o + 40])[0], "vmsize": struct.unpack("<I", s[o + 28:o + 32])[0]}
        if cmd == LC_CODE_SIGNATURE:
            so, ss = struct.unpack("<2I", s[o + 8:o + 16]); res["lc_code_signature"] = {"cmdsize": sz, "offset": so, "size": ss, "offset_mod_16": so % 16, "ends_file": so + ss == size, "slice_size_mod_16": size % 16}
            sb = s[so:so + ss]; m, ln, cnt = struct.unpack(">3I", sb[:12]); res["superblob"] = {"magic": hex(m), "length": ln, "count": cnt, "padding_after": ss - ln, "blobs": []}
            for i in range(cnt):
                slot, boff = struct.unpack(">2I", sb[12 + 8 * i:20 + 8 * i]); bm, bl = struct.unpack(">2I", sb[boff:boff + 8]); blob = sb[boff:boff + bl]
                e = {"slot": SLOTS.get(slot, hex(slot)), "offset": boff, "magic": hex(bm), "length": bl}
                if slot == 0 or 0x1000 <= slot < 0x1005: e.update(code_directory(blob))
                elif slot == 5: e["xml"] = plistlib.loads(blob[8:]) if blob[8:9] == b"<" else summarise(blob[8:])
                elif slot == 2: e["hex"] = summarise(blob)
                elif slot == 7: e["hex"] = summarise(blob)
                elif slot == 0x10000: e["cms_len"] = bl - 8
                else: e["hex"] = summarise(blob)
                e["sha256"] = hashlib.sha256(blob).hexdigest(); res["superblob"]["blobs"].append(e)
        o += sz
    return res


def dump(path):
    d = open(path, "rb").read(); return [dump_slice(d, o, sz) for o, sz in slices(d)]


def flat(x, p=""):
    if isinstance(x, dict):
        for k, v in x.items(): yield from flat(v, f"{p}.{k}" if p else str(k))
    elif isinstance(x, list):
        for i, v in enumerate(x): yield from flat(v, f"{p}[{i}]")
    else: yield p, x


def diff(a, b):
    fa, fb = dict(flat(a)), dict(flat(b)); return {k: [fa.get(k), fb.get(k)] for k in sorted(set(fa) | set(fb)) if fa.get(k) != fb.get(k) and not k.endswith(("sha256", "cms_len"))}


def self_test():
    # a hand-built thin slice: header, __LINKEDIT, LC_CODE_SIGNATURE and a one-blob superblob holding a version 0x20400 CodeDirectory
    ident = b"x.y\0"; hsize = 32
    ident_off = 88; hash_off = ident_off + len(ident)
    cd = struct.pack(">II", 0xFADE0C02, 0) + struct.pack(">IIIIIIIBBBBI", 0x20400, 0x20002, hash_off, ident_off, 0, 1, 4096, hsize, 2, 0, 12, 0) + b"\0" * 20 + struct.pack(">QQQ", 0, 4096, 1) + ident + b"\1" * hsize
    cd = cd[:4] + struct.pack(">I", len(cd)) + cd[8:]
    sb = struct.pack(">3I", 0xFADE0CC0, 12 + 8 + len(cd), 1) + struct.pack(">2I", 0, 20) + cd
    lc_sig = struct.pack("<4I", LC_CODE_SIGNATURE, 16, 4096, len(sb)); seg = struct.pack("<2I16sQQQQ4I", LC_SEGMENT_64, 72, b"__LINKEDIT", 0x4000, 0x4000, 4096, len(sb), 0, 0, 0, 0)
    hdr = struct.pack("<8I", 0xFEEDFACF, 0x0100000C, 0, 2, 2, len(seg) + len(lc_sig), 0, 0)
    body = hdr + seg + lc_sig; body += b"\0" * (4096 - len(body)) + sb
    import tempfile, os
    with tempfile.NamedTemporaryFile(delete=False) as f: f.write(body)
    try:
        r = dump(f.name)[0]; c = r["superblob"]["blobs"][0]
        assert r["lc_code_signature"] == {"cmdsize": 16, "offset": 4096, "size": len(sb), "offset_mod_16": 0, "ends_file": True, "slice_size_mod_16": len(body) % 16}, r["lc_code_signature"]
        assert c["slot"] == "CodeDirectory" and c["version"] == "0x20400" and c["identifier"] == "x.y" and c["flag_names"] == ["adhoc", "linker-signed"] and c["pageSize_log2"] == 12 and c["execSeg"]["flags"] == "0x1", c
        assert diff(r, r) == {} and "superblob.blobs[0].flags" in diff(r, json.loads(json.dumps(r).replace('"0x20002"', '"0x2"')))
    finally: os.unlink(f.name)
    # the same signature in a 32-bit slice (arm64_32): 28-byte header, LC_SEGMENT with 32-bit fields
    seg32 = struct.pack("<2I16s8I", LC_SEGMENT, 56, b"__LINKEDIT", 0x4000, 0x4000, 4096, len(sb), 0, 0, 0, 0)
    body32 = struct.pack("<7I", 0xFEEDFACE, 0x0200000C, 0, 2, 2, len(seg32) + len(lc_sig), 0) + seg32 + lc_sig; body32 += b"\0" * (4096 - len(body32)) + sb
    with tempfile.NamedTemporaryFile(delete=False) as f: f.write(body32)
    try:
        r = dump(f.name)[0]
        assert r["cputype"] == "0x200000c" and r["linkedit"] == {"fileoff": 4096, "filesize": len(sb), "vmsize": 0x4000} and r["superblob"]["blobs"][0]["hashType"] == 2, r
    finally: os.unlink(f.name)
    print("self-test sig_dump: header, LC_CODE_SIGNATURE, CodeDirectory v0x20400 fields, 32-bit slice and diff pass")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--self-test"]: self_test()
    elif a[:1] == ["--diff"]: print(json.dumps(diff(json.load(open(a[1])), json.load(open(a[2]))), indent=1))
    else: print(json.dumps({p: dump(p) for p in a}, indent=1))
