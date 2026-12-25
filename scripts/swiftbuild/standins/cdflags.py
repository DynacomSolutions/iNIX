"""Set CodeDirectory flag bits in a signed Mach-O in place (3.INIX-221). rcodesign 0.29.0 cannot write `restrict` (0x800) and ignores `linker-signed` (0x20000).

An ad-hoc signature has no CMS, and nothing else hashes the CodeDirectory flags, so the bits can be ORed into every CodeDirectory (slots 0 and 0x1000..0x1004) of each slice
right after rcodesign wrote the signature. Thin and universal (32- and 64-bit offset) files; anything else raises ValueError.

3.INIX-398: the same module aligns two more things with Apple's codesign, measured on mac-vm-apple (docs/research/inix-398-slots.md): repage() hashes the code of an arm64 or arm64_32 slice in
16 KiB pages (rcodesign writes 4 KiB pages, so its CodeDirectory has four times the code slots), and default_identifier() gives the identifier Apple chooses for a bare Mach-O without `-i`.
"""
import hashlib, os, struct

RESTRICT, LINKER_SIGNED = 0x800, 0x20000


def _slices(d):
    if d[:4] == b"\xca\xfe\xba\xbe": return [struct.unpack(">4I", d[8 + 20 * i + 8:8 + 20 * i + 24])[:2] for i in range(struct.unpack(">I", d[4:8])[0])]
    if d[:4] == b"\xca\xfe\xba\xbf": return [struct.unpack(">2Q", d[16 + 32 * i:32 + 32 * i]) for i in range(struct.unpack(">I", d[4:8])[0])]  # fat_arch_64: cputype, subtype, offset, size, align, reserved
    return [(0, len(d))]


def set_flags(path, bits):
    """OR `bits` into the flags of every CodeDirectory of the file; returns how many were patched. ValueError when a slice has no signature."""
    d = bytearray(open(path, "rb").read()); n = 0
    for off, _ in _slices(d):
        if bytes(d[off:off + 4]) != b"\xcf\xfa\xed\xfe": raise ValueError("not a 64-bit little-endian Mach-O")
        ncmds, p, sig = struct.unpack_from("<I", d, off + 16)[0], off + 32, None
        for _ in range(ncmds):
            cmd, size = struct.unpack_from("<2I", d, p)
            if cmd == 0x1d: sig = struct.unpack_from("<2I", d, p + 8)[0]
            p += size
        if sig is None: raise ValueError("no LC_CODE_SIGNATURE")
        sb = off + sig
        if struct.unpack_from(">I", d, sb)[0] != 0xfade0cc0: raise ValueError("signature is not an embedded SuperBlob")
        for i in range(struct.unpack_from(">I", d, sb + 8)[0]):
            typ, o = struct.unpack_from(">2I", d, sb + 12 + 8 * i)
            if typ == 0 or 0x1000 <= typ <= 0x1004:
                struct.pack_into(">I", d, sb + o + 12, struct.unpack_from(">I", d, sb + o + 12)[0] | bits); n += 1
    open(path, "wb").write(d)
    return n


PAGE16 = (0x0100000C, 0x0200000C)  # CPU_TYPE_ARM64 (also arm64e) and CPU_TYPE_ARM64_32: Apple hashes their code in 16 KiB pages, every other CPU in 4 KiB pages
CDS = lambda t: t == 0 or 0x1000 <= t <= 0x1004


def _macho(d, off):
    """Slice start -> (header size, cputype, [(cmd, offset of the command)]) of a little-endian 32- or 64-bit Mach-O, or None."""
    hdr = {b"\xcf\xfa\xed\xfe": 32, b"\xce\xfa\xed\xfe": 28}.get(bytes(d[off:off + 4]))
    if hdr is None: return None
    cmds, p = [], off + hdr
    for _ in range(struct.unpack_from("<I", d, off + 16)[0]):
        cmd, size = struct.unpack_from("<2I", d, p); cmds.append((cmd, p)); p += size
    return hdr, struct.unpack_from("<I", d, off + 4)[0], cmds


def repage(path, page=16384):
    """Rewrite the CodeDirectories of every arm64 / arm64_32 slice of a signed Mach-O so that the code is hashed in 16 KiB pages, as Apple's codesign does; returns the number of CodeDirectories changed.
    The CodeDirectory gets fewer code-slot hashes, so the SuperBlob shrinks inside the space the signature already has (LC_CODE_SIGNATURE and the file size stay as they are, the rest is zero).
    A file that is not a Mach-O, slices of other CPUs and slices without a signature are left alone. ValueError when a slice has a signature this cannot read."""
    d = bytearray(open(path, "rb").read()); n = 0
    for off, _ in _slices(d):
        m = _macho(d, off)
        if m is None or m[1] not in PAGE16: continue
        sig = next((struct.unpack_from("<2I", d, p + 8) for c, p in m[2] if c == 0x1d), None)
        if sig is None: continue  # nothing signed it, so there is nothing to repage (rcodesign always writes one)
        sb = off + sig[0]
        if struct.unpack_from(">I", d, sb)[0] != 0xfade0cc0: raise ValueError("signature is not an embedded SuperBlob")
        count, oldlen = struct.unpack_from(">I", d, sb + 8)[0], struct.unpack_from(">I", d, sb + 4)[0]
        ents = [struct.unpack_from(">2I", d, sb + 12 + 8 * i) for i in range(count)]
        blobs = {o: bytes(d[sb + o:sb + o + struct.unpack_from(">I", d, sb + o + 4)[0]]) for _, o in ents}
        for typ, o in ents:
            cd = blobs[o]
            if not CDS(typ) or cd[39] == page.bit_length() - 1: continue
            hoff, nspecial, ncode, size, kind = struct.unpack_from(">I", cd, 16)[0], struct.unpack_from(">I", cd, 24)[0], struct.unpack_from(">I", cd, 28)[0], cd[36], cd[37]
            limit = struct.unpack_from(">I", cd, 32)[0] or struct.unpack_from(">Q", cd, 56)[0]
            if hoff + ncode * size != len(cd) or ncode != -(-limit // (1 << (cd[39] or 12))): raise ValueError("CodeDirectory has an unexpected layout")
            algo = {1: "sha1", 2: "sha256", 3: "sha256", 4: "sha384"}[kind]
            code = bytes(d[off:off + limit])
            hashes = b"".join(hashlib.new(algo, code[i:i + page]).digest()[:size] for i in range(0, limit, page))
            new = bytearray(cd[:hoff] + hashes); new[39] = page.bit_length() - 1
            struct.pack_into(">I", new, 4, len(new)); struct.pack_into(">I", new, 28, len(hashes) // size)
            blobs[o] = bytes(new); n += 1
        body, pos, index = b"", 12 + 8 * count, []
        for typ, o in ents: index.append(struct.pack(">2I", typ, pos + len(body))); body += blobs[o]
        out = struct.pack(">3I", 0xfade0cc0, pos + len(body), count) + b"".join(index) + body
        if len(out) > oldlen: raise ValueError("signature grew")
        d[sb:sb + oldlen] = out + bytes(oldlen - len(out))
    open(path, "wb").write(d)
    return n


WATCHOS = 4   # LC_BUILD_VERSION platform id of watchOS devices
WATCHOS_SHA256_ONLY = 12   # first minimum OS major at which Apple's codesign writes no SHA-1 CodeDirectory for watchOS device code (measured on macOS 26.0, 8.INIX-268: both at 7.0, 10.0 and 11.0, SHA-256 alone at 12.0 to 27.0; arm64 and arm64_32)


def drop_sha1(path, first_major=WATCHOS_SHA256_ONLY):
    """rcodesign 0.29.0 writes a SHA-1 primary and a SHA-256 alternate CodeDirectory for every watchOS device slice, whatever the minimum OS (8.INIX-268). Apple's codesign writes the SHA-256 one alone
    from `first_major` (12) on; below it both, as rcodesign. Per such slice: the alternate becomes the primary (slot 0), the SHA-1 one goes; the SuperBlob shrinks inside the space the signature already has (as repage()). Returns how many
    slices changed. ValueError when the CMS signature holds more than the empty blob of an ad hoc signature: it covers the SHA-1 CodeDirectory and cannot be redone here (identity signatures keep both)."""
    d = bytearray(open(path, "rb").read()); n = 0
    for off, _ in _slices(d):
        m = _macho(d, off)
        if m is None: continue
        plat = minos = sig = None
        for c, p in m[2]:
            if c == 0x32: plat, minos = struct.unpack_from("<2I", d, p + 8)[0], struct.unpack_from("<I", d, p + 12)[0]
            if c == 0x1d: sig = struct.unpack_from("<2I", d, p + 8)
        if plat != WATCHOS or minos is None or (minos >> 16) < first_major or sig is None: continue
        sb = off + sig[0]
        if struct.unpack_from(">I", d, sb)[0] != 0xfade0cc0: raise ValueError("signature is not an embedded SuperBlob")
        count, oldlen = struct.unpack_from(">I", d, sb + 8)[0], struct.unpack_from(">I", d, sb + 4)[0]
        ents = [struct.unpack_from(">2I", d, sb + 12 + 8 * i) for i in range(count)]
        blobs = [(t, bytes(d[sb + o:sb + o + struct.unpack_from(">I", d, sb + o + 4)[0]])) for t, o in ents]
        by = dict(blobs)
        if 0 not in by or 0x1000 not in by or by[0][37] != 1 or by[0x1000][37] != 2: continue   # not the SHA-1 primary plus SHA-256 alternate pair
        if len(by.get(0x10000, b"")) > 8: raise ValueError("a CMS signature covers the SHA-1 CodeDirectory")
        keep = [(0, by[0x1000])] + [(t, b) for t, b in blobs if t not in (0, 0x1000)]
        pos, body, index = 12 + 8 * len(keep), b"", []
        for t, b in keep: index.append(struct.pack(">2I", t, pos + len(body))); body += b
        out = struct.pack(">3I", 0xfade0cc0, pos + len(body), len(keep)) + b"".join(index) + body
        if len(out) > oldlen: raise ValueError("signature grew")
        d[sb:sb + oldlen] = out + bytes(oldlen - len(out)); n += 1
    open(path, "wb").write(d)
    return n


def default_identifier(path):
    """Identifier Apple's codesign gives a Mach-O file signed without -i (3.INIX-398): the file name without its last extension; when that still has no `.`, `-` and the hex of "UUID" and the
    16 bytes of LC_UUID are added (`libswiftCore-555549444c4c44...`). A universal file takes the arm64 slice, else the first (Apple took the arm64 slice of an x86_64 + arm64 file; a file with the
    arm64 slice first was not measured). Without LC_UUID (3.INIX-411) the suffix is the SHA-1 of the first 28 header bytes (the 64-bit `reserved` word is left out) and the load commands (32-bit
    slices were not measured). None when the file is not a Mach-O."""
    try: d = open(path, "rb").read()
    except OSError: return None
    base = os.path.splitext(os.path.basename(path))[0]
    try: sl = [(o, _macho(d, o)) for o, _ in _slices(d)]
    except (struct.error, ValueError): return None
    sl = [(o, m) for o, m in sl if m]
    if not sl: return None
    o, m = next(((o, m) for o, m in sl if m[1] == 0x0100000C), sl[0])
    uuid = next((d[p + 8:p + 24] for c, p in m[2] if c == 0x1b), None)
    if uuid is not None: suffix = (b"UUID" + uuid).hex()
    else: suffix = hashlib.sha1(d[o:o + 28] + d[o + m[0]:o + m[0] + struct.unpack_from("<I", d, o + 20)[0]]).hexdigest()
    return base if "." in base else f"{base}-{suffix}"
