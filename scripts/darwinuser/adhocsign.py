#!/usr/bin/env python3
"""10.INIX-901: ad hoc code signature with an entitlements blob for a thin arm64 Mach-O file, on Linux, standard library only.

lldb's debugserver may take the task port of a program only when the program is signed with com.apple.security.get-task-allow
(scripts/darwinuser/lldb705_mac.sh: `codesign -s - -f --entitlements ent.plist dbg705`). dxrun refuses task_for_pid for any other program
(dbg.c, 10.INIX-724). No signer ran on Linux: codesign.py needs rcodesign. This one replaces the file's signature with a new ad hoc one.

  python3 -I scripts/darwinuser/adhocsign.py sign FILE [--get-task-allow] [--entitlements PLIST] [--identifier ID] [-o OUT]
  python3 -I scripts/darwinuser/adhocsign.py verify FILE       # structure, every hash and the entitlements, as a report; rc 1 when a check fails
  python3 -I scripts/darwinuser/adhocsign.py selftest          # offline: the committed dbg705 (linker signed), signed, tampered, stripped

The signature is a SuperBlob (0xfade0cc0) at the end of the file: CodeDirectory (version 0x20400, flags 0x2 adhoc, SHA-256, 4 KiB pages,
special slots up to the entitlements hash), an empty requirements set and the entitlements XML blob (0xfade7171, slot 5). The DER
entitlements blob (slot 7) is left out: dxrun reads slot 5 only. Same layout as `codesign -s -`. A file with a signature gets it replaced
(it must be the last thing in __LINKEDIT, as the linker and codesign write it); a file without one gets an LC_CODE_SIGNATURE if the
load commands have 16 bytes of room. A universal file is refused: sign each slice first."""
import argparse, hashlib, os, plistlib, struct, sys, tempfile

MH_MAGIC_64 = 0xfeedfacf; LC_SEGMENT_64 = 0x19; LC_CODE_SIGNATURE = 0x1d; MH_EXECUTE = 2
CSMAGIC_SUPER, CSMAGIC_CD, CSMAGIC_REQS, CSMAGIC_ENT = 0xfade0cc0, 0xfade0c02, 0xfade0c01, 0xfade7171
CS_ADHOC = 0x2; CD_VERSION = 0x20400; CD_HEADER = 88; PAGE_LOG = 12; PAGE = 1 << PAGE_LOG
CS_EXECSEG_MAIN_BINARY, CS_EXECSEG_DEBUGGER = 0x1, 0x20  # DEBUGGER is what codesign sets for get-task-allow
GTA = "com.apple.security.get-task-allow"
SLOT_REQS, SLOT_ENT = 2, 5

class SignError(Exception): pass

def be(fmt, *a): return struct.pack(">" + fmt, *a)

def layout(d):
    """The thin arm64 Mach-O in D: header facts, load command list [(offset, cmd, size)], the __LINKEDIT and __TEXT segment commands, the code signature command."""
    if len(d) < 32: raise SignError("not a Mach-O file")
    if d[:4] in (b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca"): raise SignError("universal file: sign each slice, then lipo")
    if struct.unpack("<I", d[:4])[0] != MH_MAGIC_64: raise SignError("not a 64-bit little-endian Mach-O file")
    cpu, sub, ftype, ncmds, sizeofcmds, flags = struct.unpack("<6I", d[4:28])
    cmds = []; o = 32
    for _ in range(ncmds):
        if o + 8 > len(d): raise SignError("load commands run past the file")
        c, s = struct.unpack("<II", d[o:o + 8])
        if s < 8 or o + s > 32 + sizeofcmds: raise SignError("bad load command size")
        cmds.append((o, c, s)); o += s
    seg = lambda n: next(((o, s) for o, c, s in cmds if c == LC_SEGMENT_64 and d[o + 8:o + 24].rstrip(b"\0") == n), None)
    cs = next(((o, s) for o, c, s in cmds if c == LC_CODE_SIGNATURE), None)
    return {"cpu": cpu, "ftype": ftype, "ncmds": ncmds, "sizeofcmds": sizeofcmds, "cmds": cmds, "text": seg(b"__TEXT"), "linkedit": seg(b"__LINKEDIT"), "cs": cs}

def seg_fields(d, o): return list(struct.unpack("<4Q", d[o + 24:o + 56]))  # vmaddr, vmsize, fileoff, filesize

def build_signature(d, dataoff, ident, ents, ftype, text):
    """The SuperBlob bytes for the file image D[:dataoff] (header and load commands final)."""
    ent_blob = b""
    if ents is not None:
        xml = plistlib.dumps(ents, fmt=plistlib.FMT_XML); ent_blob = be("II", CSMAGIC_ENT, 8 + len(xml)) + xml
    reqs = be("III", CSMAGIC_REQS, 12, 0)
    h = lambda b: hashlib.sha256(b).digest()
    nspecial = SLOT_ENT if ents is not None else SLOT_REQS
    special = {SLOT_REQS: h(reqs)}
    if ents is not None: special[SLOT_ENT] = h(ent_blob)
    nslots = (dataoff + PAGE - 1) // PAGE
    ident_b = ident.encode() + b"\0"
    hash_off = CD_HEADER + len(ident_b) + 32 * nspecial
    tb, tl = (seg_fields(d, text[0])[2], seg_fields(d, text[0])[3]) if text else (0, 0)
    xflags = (CS_EXECSEG_MAIN_BINARY if ftype == MH_EXECUTE else 0) | (CS_EXECSEG_DEBUGGER if ents and ents.get(GTA) is True else 0)
    cd = be("IIIIIIIIIBBBBIIIIQQQQ", CSMAGIC_CD, 0, CD_VERSION, CS_ADHOC, hash_off, CD_HEADER, nspecial, nslots, dataoff,
            32, 2, 0, PAGE_LOG, 0, 0, 0, 0, 0, tb, tl, xflags) + ident_b
    for i in range(nspecial, 0, -1): cd += special.get(i, b"\0" * 32)
    for i in range(nslots): cd += h(d[i * PAGE:min((i + 1) * PAGE, dataoff)])
    cd = cd[:4] + be("I", len(cd)) + cd[8:]
    blobs = [(0, cd), (SLOT_REQS, reqs)] + ([(SLOT_ENT, ent_blob)] if ents is not None else [])
    off = 12 + 8 * len(blobs); idx = b""; body = b""
    for slot, b in blobs: idx += be("II", slot, off + len(body)); body += b
    return be("III", CSMAGIC_SUPER, off + len(body), len(blobs)) + idx + body

def first_content(d, L):
    """The lowest file offset of any section's contents: the load commands may grow up to it."""
    offs = []
    for o, c, s in L["cmds"]:
        if c != LC_SEGMENT_64: continue
        for k in range(struct.unpack("<I", d[o + 64:o + 68])[0]):
            so = struct.unpack("<I", d[o + 72 + 80 * k + 48:o + 72 + 80 * k + 52])[0]
            if so: offs.append(so)
    return min(offs or [len(d)])

def sign_bytes(d, ents=None, ident=None, name="a.out"):
    """D (the file's bytes) with its signature replaced by a new ad hoc one holding ENTS (a dict, or None for no entitlements blob). Returns the new bytes."""
    L = layout(d)
    if L["cpu"] != 0x0100000c: raise SignError("not arm64 (cputype %#x)" % L["cpu"])
    if not L["linkedit"]: raise SignError("no __LINKEDIT segment")
    le_o, _ = L["linkedit"]; le = seg_fields(d, le_o)
    d = bytearray(d)
    if L["cs"]:
        cs_o, _ = L["cs"]; dataoff, datasize = struct.unpack("<II", d[cs_o + 8:cs_o + 16])
        if dataoff + datasize != len(d) or le[2] + le[3] != len(d): raise SignError("the signature is not at the end of __LINKEDIT and of the file")
        if ident is None:  # keep the identifier of the signature in place
            sb = bytes(d[dataoff:dataoff + datasize])
            try:
                n = struct.unpack(">I", sb[8:12])[0]
                for i in range(n):
                    t, o = struct.unpack(">II", sb[12 + 8 * i:20 + 8 * i])
                    if t == 0 and struct.unpack(">I", sb[o:o + 4])[0] == CSMAGIC_CD:
                        io = struct.unpack(">I", sb[o + 20:o + 24])[0]; ident = sb[o + io:sb.index(b"\0", o + io)].decode()
            except (struct.error, ValueError, UnicodeDecodeError): ident = None
        del d[dataoff:]
    else:
        end = 32 + L["sizeofcmds"]; first = first_content(d, L)
        if end + 16 > first or any(d[end:end + 16]): raise SignError("no room for an LC_CODE_SIGNATURE load command")
        if (le[2] + le[3]) != len(d): raise SignError("__LINKEDIT does not end the file")
        cs_o = end; d[end:end + 16] = struct.pack("<IIII", LC_CODE_SIGNATURE, 16, 0, 0)
        struct.pack_into("<II", d, 16, L["ncmds"] + 1, L["sizeofcmds"] + 16)
        dataoff = (len(d) + 15) & ~15; d.extend(b"\0" * (dataoff - len(d)))
    ident = ident or name
    # the header and load commands must be final before the page hashes are taken: set sizes with a signature of the final length, then rebuild
    for _ in range(2):
        sig = build_signature(bytes(d), dataoff, ident, ents, L["ftype"], L["text"])
        struct.pack_into("<II", d, cs_o + 8, dataoff, len(sig))
        fs = dataoff + len(sig) - le[2]; vs = fs if le[1] == le[3] else (fs + 0x3fff) & ~0x3fff
        struct.pack_into("<QQ", d, le_o + 32, vs, le[2]); struct.pack_into("<Q", d, le_o + 48, fs)
    return bytes(d[:dataoff]) + sig

def parse_signature(d):
    """The signature of the file bytes D as a dict, or raise SignError: offsets, flags, identifier, slots, the entitlements plist (None if absent)."""
    L = layout(d)
    if not L["cs"]: raise SignError("no LC_CODE_SIGNATURE")
    dataoff, datasize = struct.unpack("<II", d[L["cs"][0] + 8:L["cs"][0] + 16])
    sb = d[dataoff:dataoff + datasize]
    if len(sb) < 12 or struct.unpack(">I", sb[:4])[0] != CSMAGIC_SUPER: raise SignError("no SuperBlob")
    length, n = struct.unpack(">II", sb[4:12])
    if length > datasize: raise SignError("SuperBlob longer than its data")
    blobs = {}
    for i in range(n):
        t, o = struct.unpack(">II", sb[12 + 8 * i:20 + 8 * i]); m, l = struct.unpack(">II", sb[o:o + 8]); blobs[t] = (m, sb[o:o + l])
    return {"dataoff": dataoff, "datasize": datasize, "length": length, "blobs": blobs, "layout": L}

def verify_bytes(d):
    """[(ok, what)] for every check on the signature in D: the SuperBlob, the CodeDirectory fields, each page hash, each special slot hash, the segment sizes."""
    r = []; add = lambda ok, what: r.append((bool(ok), what))
    try: S = parse_signature(d)
    except (SignError, struct.error) as e: return [(False, "signature: %s" % e)]
    L = S["layout"]; dataoff = S["dataoff"]
    add(dataoff + S["datasize"] == len(d), "signature ends the file (offset %d size %d, file %d)" % (dataoff, S["datasize"], len(d)))
    le = seg_fields(d, L["linkedit"][0]); add(le[2] + le[3] == len(d), "__LINKEDIT ends the file")
    add(S["length"] <= S["datasize"], "SuperBlob length fits LC_CODE_SIGNATURE datasize")
    m, cd = S["blobs"].get(0, (0, b""))
    if m != CSMAGIC_CD: return r + [(False, "CodeDirectory (slot 0) present")]
    f = struct.unpack(">IIIIIIIIIBBBB", cd[:40]); _, cdlen, ver, flags, hoff, ioff, nspecial, nslots, limit, hsize, htype, _, plog = f
    add(cdlen == len(cd), "CodeDirectory length")
    add(ver >= 0x20400 and hsize == 32 and htype == 2 and plog == 12, "version %#x, SHA-256, 4 KiB pages" % ver)
    add(flags & CS_ADHOC, "ad hoc flag (flags %#x)" % flags)
    add(limit == dataoff and nslots == (limit + PAGE - 1) // PAGE, "codeLimit %d is the signature offset, %d page slots" % (limit, nslots))
    ident = cd[ioff:cd.index(b"\0", ioff)].decode(errors="replace"); add(bool(ident), "identifier %r" % ident)
    bad = [i for i in range(nslots) if cd[hoff + 32 * i:hoff + 32 * i + 32] != hashlib.sha256(d[i * PAGE:min((i + 1) * PAGE, limit)]).digest()]
    add(not bad, "all %d page hashes match%s" % (nslots, "" if not bad else " (bad pages %s)" % bad[:8]))
    for slot, what in ((SLOT_REQS, "requirements"), (SLOT_ENT, "entitlements")):
        have = S["blobs"].get(slot); h = cd[hoff - 32 * slot:hoff - 32 * slot + 32] if nspecial >= slot else b"\0" * 32
        if have: add(h == hashlib.sha256(have[1]).digest(), "special slot %d hash matches the %s blob" % (slot, what))
        else: add(h == b"\0" * 32, "no %s blob and a zero special slot %d" % (what, slot))
    if ver >= 0x20400 and L["text"]:
        xb, xl, xf = struct.unpack(">QQQ", cd[64:88]); tf = seg_fields(d, L["text"][0])
        add((xb, xl) == (tf[2], tf[3]), "execution segment base %#x limit %#x is __TEXT" % (xb, xl))
    return r

def entitlements_of(d):
    """The entitlements dict of the signature in D, or None."""
    S = parse_signature(d); m, b = S["blobs"].get(SLOT_ENT, (0, b""))
    return plistlib.loads(b[8:]) if m == CSMAGIC_ENT else None

def dxrun_get_task_allow(d):
    """What dxrun's dx_cs_get_task_allow (bsd.c) sees: slot 5 holds the key, then white space, then <true/>."""
    try: m, b = parse_signature(d)["blobs"].get(SLOT_ENT, (0, b""))
    except (SignError, struct.error): return False
    if m != CSMAGIC_ENT or len(b) <= 8: return False
    k = b"<key>" + GTA.encode() + b"</key>"; i = b.find(k, 8)
    while i >= 0:
        j = i + len(k)
        while j < len(b) and b[j:j + 1] in b" \n\t\r": j += 1
        if b[j:j + 7] == b"<true/>": return True
        i = b.find(k, i + 1)
    return False

def cmd_sign(a):
    d = open(a.file, "rb").read(); ents = None
    if a.entitlements: ents = plistlib.load(open(a.entitlements, "rb"))
    if a.get_task_allow: ents = dict(ents or {}, **{GTA: True})
    out = sign_bytes(d, ents, a.identifier, os.path.basename(a.file))
    dst = a.output or a.file; mode = os.stat(a.file).st_mode & 0o7777
    with tempfile.NamedTemporaryFile(dir=os.path.dirname(os.path.abspath(dst)), delete=False) as t: t.write(out)
    os.chmod(t.name, mode); os.replace(t.name, dst)
    bad = [w for ok, w in verify_bytes(out) if not ok]
    print("adhocsign: %s signed ad hoc%s%s" % (dst, "" if ents is None else ", entitlements " + ",".join(sorted(ents)), "; CHECK FAILED: " + "; ".join(bad) if bad else ""))
    return 1 if bad else 0

def cmd_verify(a):
    d = open(a.file, "rb").read(); r = verify_bytes(d)
    for ok, w in r: print(("ok   " if ok else "FAIL ") + w)
    try: print("entitlements:", entitlements_of(d)); print("dxrun get-task-allow:", "yes" if dxrun_get_task_allow(d) else "no")
    except (SignError, struct.error): pass
    return 0 if r and all(ok for ok, _ in r) else 1

def strip_signature(d):
    """TEST helper: D without its LC_CODE_SIGNATURE (command removed, signature cut, __LINKEDIT shortened)."""
    L = layout(d); o, s = L["cs"]; le_o, _ = L["linkedit"]; le = seg_fields(d, le_o); dataoff = struct.unpack("<I", d[o + 8:o + 12])[0]
    d = bytearray(d); end = 32 + L["sizeofcmds"]
    d[o:end - s] = d[o + s:end]; d[end - s:end] = b"\0" * s
    struct.pack_into("<II", d, 16, L["ncmds"] - 1, L["sizeofcmds"] - s)
    fs = dataoff - le[2]; struct.pack_into("<Q", d, le_o + 32, fs); struct.pack_into("<Q", d, le_o + 48, fs)
    return bytes(d[:dataoff])

def _make_synthetic_macho():
    """Build a minimal valid thin arm64 MH_EXECUTE Mach-O with __TEXT (0x5000) and __LINKEDIT (0x1000) for offline self-tests."""
    text_sz, le_sz = 0x5000, 0x1000
    # 2 LC_SEGMENT_64 commands (72 bytes each) + room for LC_CODE_SIGNATURE (16 bytes)
    cmd_text = struct.pack("<II16sQQQQIIII", 0x19, 72, b"__TEXT", 0x100000000, text_sz, 0, text_sz, 5, 5, 0, 0)
    cmd_le = struct.pack("<II16sQQQQIIII", 0x19, 72, b"__LINKEDIT", 0x100000000 + text_sz, le_sz, text_sz, le_sz, 1, 1, 0, 0)
    cmds = cmd_text + cmd_le
    hdr = struct.pack("<IIIIIIII", 0xFEEDFACF, 0x0100000C, 0, MH_EXECUTE, 2, len(cmds), 0x200085, 0)
    buf = bytearray(text_sz + le_sz)
    buf[:len(hdr)] = hdr
    buf[len(hdr):len(hdr) + len(cmds)] = cmds
    # Put a tiny ret instruction at 0x4000 inside __TEXT so page-tamper tests hit code bytes
    buf[0x4000:0x4004] = b"\xc0\x03\x5f\xd6"
    return bytes(buf)


def cmd_selftest():
    raw = _make_synthetic_macho()
    orig = sign_bytes(raw, None, "dbg705"); fails = []
    def check(c, w):
        if not c: fails.append(w)
    # the synthetic program is initially signed without entitlements: the verifier must accept it, and dxrun must refuse it
    check(all(ok for ok, _ in verify_bytes(orig)), "verifier accepts the initial ad-hoc signature: %s" % [w for ok, w in verify_bytes(orig) if not ok])
    check(not dxrun_get_task_allow(orig), "initial dbg705 has no get-task-allow")
    s1 = sign_bytes(orig, {GTA: True}, None, "dbg705"); r1 = verify_bytes(s1)
    check(all(ok for ok, _ in r1), "signed file verifies: %s" % [w for ok, w in r1 if not ok])
    check(dxrun_get_task_allow(s1), "dxrun's check accepts the signed file")
    check(entitlements_of(s1) == {GTA: True}, "entitlements read back")
    check(parse_signature(s1)["blobs"][0][1][88:88 + 7] == b"dbg705\0", "identifier kept from the prior signature")
    check(sign_bytes(s1, {GTA: True}) == s1, "signing a signed file again gives the same bytes")
    check(sign_bytes(orig, {GTA: True}, "dbg705") == s1, "same bytes with the identifier given")
    # nothing but the signature, the load command size fields and the __LINKEDIT sizes changed
    L0, L1 = layout(orig), layout(s1); dataoff = struct.unpack("<I", orig[L0["cs"][0] + 8:L0["cs"][0] + 12])[0]
    diff = [i for i in range(dataoff) if orig[i] != s1[i]]
    allowed = set(range(L0["cs"][0] + 12, L0["cs"][0] + 16)) | set(range(L0["linkedit"][0] + 32, L0["linkedit"][0] + 56))
    check(set(diff) <= allowed and L0["ncmds"] == L1["ncmds"], "only the signature size and the __LINKEDIT sizes differ before the signature")
    le = seg_fields(s1, L1["linkedit"][0]); check(le[2] + le[3] == len(s1), "__LINKEDIT ends the new file")
    check(layout(s1)["ftype"] == MH_EXECUTE, "executable program")
    # no entitlements blob: a valid signature, refused by dxrun
    s0 = sign_bytes(orig, None, None, "dbg705"); check(all(ok for ok, _ in verify_bytes(s0)) and not dxrun_get_task_allow(s0) and entitlements_of(s0) is None, "signature without entitlements")
    # other entitlements and false values
    s2 = sign_bytes(orig, {GTA: False, "com.apple.security.cs.debugger": True}); check(all(ok for ok, _ in verify_bytes(s2)) and not dxrun_get_task_allow(s2), "get-task-allow false is refused")
    s3 = sign_bytes(orig, {"a.b": True, GTA: True}); check(dxrun_get_task_allow(s3) and entitlements_of(s3)["a.b"] is True, "extra entitlement beside get-task-allow")
    # a file with no signature gets a load command
    bare = strip_signature(orig); check(layout(bare)["cs"] is None, "stripped test file has no LC_CODE_SIGNATURE")
    s4 = sign_bytes(bare, {GTA: True}, None, "dbg705"); check(layout(s4)["ncmds"] == L0["ncmds"] and all(ok for ok, _ in verify_bytes(s4)) and dxrun_get_task_allow(s4), "signing an unsigned file adds the load command")
    # breakage is caught
    def broken(name, b):
        check(not all(ok for ok, _ in verify_bytes(b)), "tamper not caught: " + name)
    t = bytearray(s1); t[0x4010] ^= 1; broken("code page byte", bytes(t))
    t = bytearray(s1); t[40] ^= 1; broken("load command byte", bytes(t))
    S = parse_signature(s1); do = S["dataoff"]; eo = do + struct.unpack(">I", s1[do + 12 + 16 + 4:do + 12 + 16 + 8])[0] + 40  # slot 5 blob offset, 40 bytes in
    t = bytearray(s1); t[eo] ^= 1; broken("entitlements blob byte", bytes(t))
    t = bytearray(s1); t[do + 12 + 24 + 88 + 8 + 5 * 32 + 3] ^= 1; broken("page hash byte", bytes(t))
    broken("truncated file", s1[:-5]); broken("junk after the signature", s1 + b"\0" * 16)
    for name, b in (("fat file", b"\xca\xfe\xba\xbe" + b"\0" * 60), ("text file", b"hello\n" * 20), ("empty", b"")):
        try: sign_bytes(b, {GTA: True}); check(False, "refused: " + name)
        except SignError: pass
    try: sign_bytes(orig + b"\0" * 16, {GTA: True}); check(False, "refused: data after the signature")
    except SignError: pass
    for f in fails: print("FAIL", f)
    print("adhocsign selftest: %s" % ("ok" if not fails else "FAILED"))
    return 1 if fails else 0

def main(argv):
    ap = argparse.ArgumentParser(description="ad hoc code signature with entitlements for a thin arm64 Mach-O file"); sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sign"); s.add_argument("file"); s.add_argument("--get-task-allow", action="store_true"); s.add_argument("--entitlements"); s.add_argument("--identifier"); s.add_argument("-o", "--output")
    v = sub.add_parser("verify"); v.add_argument("file"); sub.add_parser("selftest")
    a = ap.parse_args(argv)
    try: return {"sign": cmd_sign, "verify": cmd_verify}[a.cmd](a) if a.cmd != "selftest" else cmd_selftest()
    except SignError as e: print("adhocsign: %s" % e, file=sys.stderr); return 2

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
