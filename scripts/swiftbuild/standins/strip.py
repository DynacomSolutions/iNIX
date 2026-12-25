#!/usr/bin/env python3 -I
"""Linux `strip` stand-in for Mach-O (3.INIX-655): the form Swift Build's PbxCp runs for PBXCP_STRIP_UNSIGNED_BINARIES (default
$(COPY_PHASE_STRIP), YES), `strip [-D] -S [-no_atom_info] SRC [-o DST]`, with the output of Xcode 26.0 and 27.0's cctools strip.

Off Darwin Swift Build finds `strip` on the executable search path; without this stand-in that is GNU /usr/bin/strip, which rejects
`-no_atom_info` and does not read Mach-O. What cctools strip -S does to a thin Mach-O, as measured on Xcode's own builds (oracle655.sh,
docs/research/inix-655-macho-strip.md):
  - the debugging (N_STAB) entries of the symbol table go; every other entry stays, in order; LC_DYSYMTAB's groups and the indirect
    symbol table are renumbered;
  - a new string table: 4 zero bytes, then the strings of the external symbols (defined, then undefined, in table order), then those of the
    local ones, one copy per symbol, zero padded to the pointer size; n_strx 0 stays 0;
  - the symbol table, indirect symbol table and string table are rewritten in place at the symbol table's offset; what LINKEDIT holds before
    them (fixups, exports, function starts, data in code) is untouched;
  - a linker-signed ad hoc signature (CS_LINKER_SIGNED) is rebuilt at the next 16-byte boundary: the same CodeDirectory version, flags, hash
    and page size, the output file's name as identifier, the new code limit and page hashes, the __TEXT segment as executable segment;
    the load command reserves the SuperBlob size rounded up to 8;
  - LINKEDIT's file size and the file end follow; nothing else changes.
-D (deterministic archives) does nothing to a thin file. -no_atom_info drops LC_ATOM_INFO, which ld64.lld never writes: a file that
carries one is refused rather than guessed at. A file with any other signature is copied unchanged: PbxCp on the Mac does not strip a
signed binary ("not stripping binary because it is signed"), and off Darwin it cannot tell, so the stand-in does. Fat files, archives,
other flags and LINKEDIT layouts the measurement does not cover are refused with the reason; nothing is ever half written.
  strip.py [-D] -S [-no_atom_info] SRC [-o DST]
  strip.py --self-test
"""
import hashlib, os, struct, sys, tempfile

MH_MAGIC, MH_MAGIC_64 = 0xFEEDFACE, 0xFEEDFACF
FAT = {0xCAFEBABE, 0xBEBAFECA, 0xCAFEBABF, 0xBFBAFECA}
LC_SEGMENT, LC_SEGMENT_64, LC_SYMTAB, LC_DYSYMTAB, LC_CODE_SIGNATURE, LC_ATOM_INFO = 0x1, 0x19, 0x2, 0xB, 0x1D, 0x36
N_STAB, N_EXT = 0xE0, 0x01
INDIRECT_LOCAL, INDIRECT_ABS = 0x80000000, 0x40000000
CSMAGIC_EMBEDDED_SIGNATURE, CSMAGIC_CODEDIRECTORY = 0xFADE0CC0, 0xFADE0C02
CS_LINKER_SIGNED = 0x20000
CD_HEADER = ">IIIIIIIIIBBBBIIIIQQQQ"  # CodeDirectory through version 0x20400 (execSeg fields), 88 bytes
HASHES = {1: hashlib.sha1, 2: hashlib.sha256}
align = lambda n, a: (n + a - 1) // a * a


class Refuse(Exception): pass


def parse(argv):
    flags, src, dst, i = set(), None, None, 0
    while i < len(argv):
        x = argv[i]
        if x == "-o" and i + 1 < len(argv): dst = argv[i + 1]; i += 2; continue
        if x in ("-D", "-S", "-no_atom_info"): flags.add(x)
        elif x.startswith("-"): raise Refuse(f"unsupported option {x} (supported: [-D] -S [-no_atom_info] SRC [-o DST], the form PbxCp runs)")
        elif src is None: src = x
        else: raise Refuse("one input file only")
        i += 1
    # 10.INIX-743: without -S it is the full strip of an executable that Swift Build's Strip task runs for STRIP_STYLE all (`strip -D FILE`, xcodebuild archive)
    if not src: raise Refuse("no input file")
    return flags, src, dst or src


def signature_info(b, off, size):
    """(CodeDirectory fields, linker-signed?) of the embedded signature at OFF, or None when it is not one blob with a CodeDirectory."""
    if off + size > len(b) or size < 12: raise Refuse("LC_CODE_SIGNATURE points outside the file")
    magic, length, count = struct.unpack_from(">III", b, off)
    if magic != CSMAGIC_EMBEDDED_SIGNATURE: raise Refuse("LC_CODE_SIGNATURE data is not an embedded signature")
    blobs = [struct.unpack_from(">II", b, off + 12 + 8 * i) for i in range(count)]
    cd = next((o for t, o in blobs if t == 0), None)
    if cd is None: raise Refuse("embedded signature has no CodeDirectory")
    f = struct.unpack_from(CD_HEADER, b, off + cd)
    linker = count == 1 and bool(f[3] & CS_LINKER_SIGNED)
    return f, linker


RADR = b"radr://5614542"  # the one debugging (N_OPT) entry cctools strip leaves in a fully stripped image (Xcode 27.1 archive, oracle742.sh)
N_OPT, REFERENCED_DYNAMICALLY, MH_EXECUTE = 0x3C, 0x10, 2


def strip_thin(b, name, full=False):
    """The stripped bytes of the thin Mach-O B (output file name NAME), or B itself when it carries a signature that is not linker-signed.
    full (10.INIX-743, no -S): what Xcode 27.1's archive left of an app executable (oracle742.sh, run 43195061378): the N_OPT entry radr://5614542
    first, then only the defined symbols marked REFERENCED_DYNAMICALLY (__mh_execute_header) and every undefined symbol, in order; an indirect symbol
    entry of a removed symbol becomes INDIRECT_SYMBOL_LOCAL. Only MH_EXECUTE is done this way; other file types are refused."""
    magic = struct.unpack_from("<I", b)[0]
    if magic not in (MH_MAGIC, MH_MAGIC_64): raise Refuse("not a little-endian thin Mach-O")
    w64 = magic == MH_MAGIC_64
    hdr, nl, ptr = (32, 16, 8) if w64 else (28, 12, 4)
    _, _, _, filetype, ncmds, sizeofcmds, _ = struct.unpack_from("<IiiIIII", b)
    cmds, o = [], hdr
    for _ in range(ncmds):
        c, s = struct.unpack_from("<II", b, o)
        if s < 8 or o + s > hdr + sizeofcmds: raise Refuse("malformed load commands")
        cmds.append((c, o)); o += s
    by = lambda c: [x for k, x in cmds if k == c]
    if by(LC_ATOM_INFO): raise Refuse("LC_ATOM_INFO present: -no_atom_info removal is not implemented (ld64.lld never writes it)")
    if len(by(LC_SYMTAB)) != 1 or len(by(LC_DYSYMTAB)) != 1: raise Refuse("needs exactly one LC_SYMTAB and one LC_DYSYMTAB")
    st, dy = by(LC_SYMTAB)[0], by(LC_DYSYMTAB)[0]
    symoff, nsyms, stroff, strsize = struct.unpack_from("<IIII", b, st + 8)
    d = list(struct.unpack_from("<18I", b, dy + 8))
    ilocal, nlocal, iext, next_, iundef, nundef, tocoff, ntoc, modoff, nmod, extrefoff, nextref, indoff, nind, extreloff, nextrel, locreloff, nlocrel = d
    if ntoc or nmod or nextref or nextrel or nlocrel: raise Refuse("LC_DYSYMTAB has a table of contents, modules, references or relocations (not a linked image the measurement covers)")
    if not (ilocal == 0 and iext == nlocal and iundef == iext + next_ and iundef + nundef == nsyms): raise Refuse("symbol table groups are not local, external, undefined")
    sig = by(LC_CODE_SIGNATURE)
    cs = struct.unpack_from("<II", b, sig[0] + 8) if sig else None
    if cs:
        cd, linker = signature_info(b, *cs)
        if not linker:
            sys.stderr.write(f"warning: not stripping binary because it is signed: {name}\n")
            return b
    # the layout this rewrite assumes: symbol table, then indirect symbols, then strings, then only the signature
    segs = [(x, b[x + 8:x + 24].rstrip(b"\0")) for c, x in cmds if c in (LC_SEGMENT, LC_SEGMENT_64)]
    le = [x for x, n in segs if n == b"__LINKEDIT"]
    if len(le) != 1: raise Refuse("needs one __LINKEDIT segment")
    segf = "<QQQQ" if w64 else "<IIII"
    lvm, lvs, lfo, lfs = struct.unpack_from(segf, b, le[0] + 24)
    end_sym = symoff + nsyms * nl
    end_ind = (indoff if nind else end_sym) + nind * 4
    # ld64.lld starts the strings at the pointer size (10.INIX-743: an odd count of indirect symbols leaves 4 zero bytes before them)
    pa = 8 if w64 else 4
    if (nind and indoff != end_sym) or stroff not in (end_ind, align(end_ind, pa)) or any(b[end_ind:stroff]):
        raise Refuse("LINKEDIT is not symbol table, indirect symbols, strings in that order")
    if cs and cs[0] != align(stroff + strsize, 16): raise Refuse("code signature does not follow the string table")
    if (cs[0] + cs[1] if cs else stroff + strsize) != lfo + lfs or lfo + lfs != len(b): raise Refuse("LINKEDIT does not end the file")
    for c, x in cmds:  # nothing else may point into the part that moves
        if c in (LC_SYMTAB, LC_DYSYMTAB, LC_CODE_SIGNATURE, LC_SEGMENT, LC_SEGMENT_64): continue
        if c in (0x26, 0x29, 0x80000033, 0x80000034, 0x1E, 0x2B, 0x2E, 0x31, 0x22, 0x80000022):  # linkedit_data_command and dyld_info
            offs = struct.unpack_from("<II", b, x + 8) if c not in (0x22, 0x80000022) else struct.unpack_from("<10I", b, x + 8)
            for a, n in zip(offs[0::2], offs[1::2]):
                if n and a + n > symoff: raise Refuse(f"load command 0x{c:x} has data after the symbol table")
    # 1. symbols: drop N_STAB, keep the rest in order (full: see above)
    fmt = "<IBBhQ" if w64 else "<IBBhI"
    syms = [struct.unpack_from(fmt, b, symoff + i * nl) for i in range(nsyms)]
    if full:
        if filetype != MH_EXECUTE: raise Refuse("a full strip (no -S) is done for executables only (measured: an app's archive)")
        keep = [i for i in range(nsyms) if not syms[i][1] & N_STAB and (i >= iundef or (iext <= i < iundef and syms[i][3] & REFERENCED_DYNAMICALLY))]
        syms.append((-1, N_OPT, 0, 0, int(RADR[7:]))); keep = [nsyms] + keep   # index nsyms: the radr entry, a local
    else:
        keep = [i for i in range(nsyms) if not syms[i][1] & N_STAB]
    new_index = {old: new for new, old in enumerate(keep)}
    n_local = sum(1 for i in keep if i < iext or i == nsyms)
    n_ext = sum(1 for i in keep if iext <= i < iundef)
    n_undef = len(keep) - n_local - n_ext
    # 2. strings: 4 zero bytes, external then local names, one copy each, padded to the pointer size
    strs = bytearray(4)
    def name_of(i):
        x = syms[i][0]
        if x == -1: return RADR
        if x == 0: return None
        if x >= strsize: raise Refuse(f"symbol {i} has a string index past the string table")
        return b[stroff + x:b.index(b"\0", stroff + x)]
    strx = {}
    for i in [i for i in keep if iext <= i < nsyms] + [i for i in keep if i < iext or i == nsyms]:
        n = name_of(i)
        if n is None: strx[i] = 0; continue
        strx[i] = len(strs); strs += n + b"\0"
    strs += bytes(align(len(strs), ptr) - len(strs))
    symtab = b"".join(struct.pack(fmt, strx[i], *syms[i][1:]) for i in keep)
    ind = bytearray()
    for k in range(nind):
        v = struct.unpack_from("<I", b, indoff + 4 * k)[0]
        if v & (INDIRECT_LOCAL | INDIRECT_ABS): ind += struct.pack("<I", v); continue
        if v not in new_index:
            if not full: raise Refuse(f"indirect symbol {k} names a removed debugging symbol")
            ind += struct.pack("<I", INDIRECT_LOCAL); continue
        ind += struct.pack("<I", new_index[v])
    out = bytearray(b[:symoff])
    n_symoff, n_indoff = len(out), len(out) + len(symtab)
    out += symtab + ind
    if stroff != end_ind: out += bytes(align(len(out), pa) - len(out))
    n_stroff = len(out); out += strs
    # 3. load commands
    struct.pack_into("<IIII", out, st + 8, n_symoff if keep else 0, len(keep), n_stroff, len(strs))
    d[1], d[2], d[3], d[4], d[5] = n_local, n_local, n_ext, n_local + n_ext, n_undef
    d[12] = n_indoff if nind else 0
    struct.pack_into("<18I", out, dy + 8, *d)
    def set_linkedit(end):
        fs = end - lfo
        struct.pack_into(segf, out, le[0] + 24, lvm, lvs if fs <= lvs else align(fs, 0x4000), lfo, fs)
    if cs:
        f = list(cd)
        ident = os.path.basename(name).encode() + b"\0"
        page = 1 << f[12]
        code_limit = align(len(out), 16)
        out += bytes(code_limit - len(out))
        nslots = (code_limit + page - 1) // page
        text = [x for x, n in segs if n == b"__TEXT"]
        tfo, tfs = struct.unpack_from(segf, b, text[0] + 24)[2:] if text else (0, 0)
        hsize = f[9]
        if f[10] not in HASHES or hsize != HASHES[f[10]]().digest_size: raise Refuse(f"code signature hash type {f[10]} not supported")
        if f[2] != 0x20400 or f[6]: raise Refuse(f"linker signature CodeDirectory version 0x{f[2]:x} or special slots (measured: 0x20400, none)")
        cd_len = 88 + len(ident) + nslots * hsize
        sb_len = 20 + cd_len
        f[1], f[4], f[5], f[7], f[8], f[18], f[19] = cd_len, 88 + len(ident), 88, nslots, code_limit, tfo, tfs
        f[14] = f[15] = f[17] = 0
        reserved = align(sb_len, 8)
        # the load commands first: the page hashes cover them
        struct.pack_into("<II", out, sig[0] + 8, code_limit, reserved)
        set_linkedit(code_limit + reserved)
        blob = bytearray(struct.pack(">III", CSMAGIC_EMBEDDED_SIGNATURE, sb_len, 1) + struct.pack(">II", 0, 20) + struct.pack(CD_HEADER, *f) + ident)
        for p in range(nslots): blob += HASHES[f[10]](out[p * page:min((p + 1) * page, code_limit)]).digest()
        out += blob + bytes(reserved - sb_len)
    else:
        set_linkedit(len(out))
    return bytes(out)


def run(argv):
    flags, src, dst = parse(argv)
    try: b = open(src, "rb").read()
    except OSError as e: raise Refuse(f"cannot read {src}: {e.strerror}")
    if len(b) < 4: raise Refuse(f"{src}: not a Mach-O file")
    m = struct.unpack_from("<I", b)[0]
    if m in FAT: raise Refuse(f"{src}: fat files are not supported yet (3.INIX-655 measured thin files only)")
    if b[:8] == b"!<arch>\n": raise Refuse(f"{src}: archives are not supported")
    out = strip_thin(b, dst, full="-S" not in flags)
    mode = os.stat(src).st_mode & 0o7777
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(dst)), prefix=".strip-")
    try:
        with os.fdopen(fd, "wb") as f: f.write(out)
        os.chmod(tmp, mode); os.replace(tmp, dst)
    except BaseException:
        if os.path.exists(tmp): os.remove(tmp)
        raise


def self_test():
    """The committed oracle pairs: Xcode's input through this strip must give Xcode's output, byte for byte (its sha256)."""
    import base64, gzip, json
    here = os.path.dirname(os.path.abspath(__file__))
    ev = os.path.normpath(os.path.join(here, "..", "..", "..", "docs", "research", "evidence", "inix-655"))
    n = 0
    for fn in sorted(os.listdir(ev)):
        if not fn.startswith("oracle-"): continue
        for c in (p for cell in json.load(open(os.path.join(ev, fn)))["cells"].values() for p in cell["pairs"]):
            got = strip_thin(gzip.decompress(base64.b64decode(c["input_gz_b64"])), c["output_name"])
            assert hashlib.sha256(got).hexdigest() == c["output_sha256"], (fn, c["name"], c["flags"], len(got), c["output_size"])
            n += 1
    assert n == 32, n
    # refusals: an unknown flag, two inputs; a fat file and a non-Mach-O are refused before anything is written. No -S is the full strip (10.INIX-743)
    assert parse(["-D", "x"]) == ({"-D"}, "x", "x")
    for argv in (["-S", "-x", "x"], ["-s", "x"], ["-S", "a", "b"]):
        try: parse(argv); raise AssertionError(argv)
        except Refuse: pass
    with tempfile.TemporaryDirectory() as t:
        for name, data in (("fat", struct.pack(">II", 0xCAFEBABE, 1) + bytes(64)), ("text", b"#!/bin/sh\n")):
            src = os.path.join(t, name); open(src, "wb").write(data)
            try: run(["-S", src, "-o", src + ".out"]); raise AssertionError(name)
            except Refuse: assert not os.path.exists(src + ".out"), name
    print(f"strip stand-in self-test: {n} oracle pairs byte-equal, refusals ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test(); sys.exit(0)
    try: run(sys.argv[1:])
    except Refuse as e: sys.exit(f"strip stand-in: {e}")
