#!/usr/bin/env python3 -I
"""Linux `lipo` stand-in (3.INIX-553, 3.INIX-567): the forms Swift Build runs, `lipo -create IN ... -output OUT` (CreateUniversalBinary, with
OTHER_LIPOFLAGS empty) and `lipo SRC -output DST -extract ARCH [-extract ARCH ...]` (Lipo.swift, CopyAndPreserveArchs: the WatchKit stub of a
watchOS app, the Messages stubs, XCTRunner), `lipo SRC -thin ARCH -output DST`, plus `-info` and `-archs` for checks.

`-create` takes thin Mach-O files (or universal ones, whose entries it keeps) and writes the same layout as `-extract`, in the same order. A thin
input's alignment is as measured (macho_align). Xcode 26: 2^14 for an object file, otherwise the smallest guess_align(vmaddr) over its segments (the lowest set
bit of the address, 2 to 15, and 15 for address 0), from 2^15; a static archive of 64-bit objects gets 2^3. Xcode 27 gives an object file 2^3 and
any other file its cputype's page size (2^12 x86, 2^14 arm64). Two inputs with one architecture are refused, as Apple lipo does.
`-thin` writes the named slice's bytes alone. Both are measured against Apple lipo by oracle567.sh section G (probes567.py LIPO_CREATE, LIPO_THIN;
Xcode 26 runs 41048370225, 41049105476 and 41066324918, Xcode 27 runs 41049109974 and 41066329951).
`-extract` writes a universal file that holds only the named slices: a 32-bit fat header (FAT_MAGIC, big endian), each slice at the next multiple of
2^align after the previous one, the bytes in between zero, nothing after the last slice. Each slice is copied byte for byte. The alignment is the input
entry's, except that Xcode 27's lipo writes 2^12 for an x86_64 or i386 slice (oracle runs 40972375390 and 40972385450, `oracle553.sh` probes).
The slice order (3.INIX-567, oracle567.sh probes, runs 41010549765, 41010552789 and 41048370225, with the oracle553.sh device probes) is
neither the -extract order nor always the input's. Xcode 26's lipo sorts as cctools' cmp_qsort: slices of one cputype by subtype, arm64 after
every other cputype, the rest by alignment, ties in input order (so arm64e,arm64,x86_64 comes out x86_64,arm64,arm64e, and the watchOS device stub
arm64_32,arm64,arm64e). Xcode 27's lipo sorts by output alignment, smallest first; at equal alignment x86 slices (i386, x86_64) come before the
others, and otherwise the input order holds (the watchOS device stub stays arm64,arm64e,arm64_32).
The Xcode version comes from $INIX_XCODE_VERSION, which make_developer_dir.py bakes in from --xcode-version-plist; without it the stand-in behaves
as Xcode 26.
Refused, with the reason: a thin input (Apple lipo: "input file must be a fat file when the -extract option is specified"), an architecture the
input lacks, a 64-bit fat header, for Xcode 27 x86 slices next to a slice other than arm64 or arm64e at equal alignment (only that mix was measured), two x86
slices of equal alignment whose input order is not cputype order (the tie was only seen where both agree), a -create input that is not Mach-O, a
single-architecture static archive or universal, and every other command line (-remove, -replace, -arch, -verify_arch, ...), with the forms that are supported.

  lipo.py --self-test
"""
import functools, os, struct, sys, tempfile

FAT_MAGIC, FAT_MAGIC_64 = 0xCAFEBABE, 0xCAFEBABF
ARM64, ARM64_32, X86_64, I386, ARM = 0x0100000C, 0x0200000C, 0x01000007, 7, 12
# the names macho_arch_name_for_cpu_type gives; the capability bits of the subtype are ignored (Swift Build patch 0014 uses the same table)
NAMES = {(ARM64, 0): "arm64", (ARM64, 1): "arm64v8", (ARM64, 2): "arm64e", (ARM64_32, 1): "arm64_32", (X86_64, 3): "x86_64", (X86_64, 8): "x86_64h",
         (I386, 3): "i386", (ARM, 6): "armv6", (ARM, 7): "armv5", (ARM, 9): "armv7", (ARM, 11): "armv7s", (ARM, 12): "armv7k", (ARM, 14): "armv6m",
         (ARM, 15): "armv7m", (ARM, 16): "armv7em"}
MH = {0xFEEDFACE: "<", 0xFEEDFACF: "<", 0xCEFAEDFE: ">", 0xCFFAEDFE: ">"}


def die(msg): sys.exit("lipo stand-in: " + msg)


def name(cpu, sub): return NAMES.get((cpu, sub & 0x00FFFFFF), "cputype %d cpusubtype %d" % (cpu, sub & 0x00FFFFFF))


def slices(data, path):
    """[(cputype, cpusubtype, align, bytes)] of a universal file, or None for a thin Mach-O."""
    if len(data) < 8: die(f"{path}: not a Mach-O or universal file")
    if data[:8] == b"!<arch>\n": return None
    magic = struct.unpack(">I", data[:4])[0]
    if magic == FAT_MAGIC_64: die(f"{path}: 64-bit fat headers are not supported")
    if magic != FAT_MAGIC:
        m = struct.unpack("<I", data[:4])[0]
        if m in MH or struct.unpack(">I", data[:4])[0] in MH: return None
        die(f"{path}: not a Mach-O or universal file")
    n = struct.unpack(">I", data[4:8])[0]
    if 8 + 20 * n > len(data): die(f"{path}: truncated fat header")
    out = []
    for i in range(n):
        cpu, sub, off, size, align = struct.unpack(">iiIII", data[8 + 20 * i: 28 + 20 * i])
        if off + size > len(data) or align > 15: die(f"{path}: bad fat_arch entry {i}")
        out.append((cpu & 0xFFFFFFFF, sub & 0xFFFFFFFF, align, data[off:off + size]))
    return out


def thin_arch(data):
    e = MH[struct.unpack("<I", data[:4])[0]] if struct.unpack("<I", data[:4])[0] in MH else ">"
    cpu, sub = struct.unpack(e + "II", data[4:12])
    return cpu, sub


def xcode_major():
    try: return int(os.environ.get("INIX_XCODE_VERSION", "26").split(".")[0])
    except ValueError: die("INIX_XCODE_VERSION is not a version: " + os.environ["INIX_XCODE_VERSION"])


def cctools_order(x, y):
    """cctools lipo's cmp_qsort, which Xcode 26's lipo follows (oracle567.sh section G, run 41048370225): one cputype sorts by subtype, arm64 slices
    go after every other cputype, the rest sort by alignment. Apple's qsort is an insertion sort below 7 elements, so ties keep the input order."""
    if x[0] == y[0]: return (x[1] & 0x00FFFFFF) - (y[1] & 0x00FFFFFF)
    if x[0] == ARM64: return 1
    if y[0] == ARM64: return -1
    return x[2] - y[2]


def arm64_last_order(x, y):
    """Xcode 27's lipo (oracle567.sh section G, run 41049109974, and the -extract probes): one cputype sorts by subtype, the arm64 family (arm64 and
    arm64_32) goes after every other cputype, the rest by alignment; ties keep the input order (a stable sort). Unlike cctools, arm64_32 counts as
    arm64, so the watchOS device stub stays arm64,arm64e,arm64_32."""
    if x[0] == y[0]: return (x[1] & 0x00FFFFFF) - (y[1] & 0x00FFFFFF)
    xa, ya = x[0] in (ARM64, ARM64_32), y[0] in (ARM64, ARM64_32)
    if xa != ya: return 1 if xa else -1
    return x[2] - y[2]


def order(out, major, op="-extract"):
    """The slices in Apple lipo's order for the Xcode major version (see the module docstring)."""
    if major < 27: return sorted(out, key=functools.cmp_to_key(cctools_order))
    for al in {x[2] for x in out}:
        tie = [x for x in out if x[2] == al]; x86 = [x for x in tie if x[0] in (X86_64, I386)]
        if x86 and any(x[0] not in (X86_64, I386, ARM64, ARM64_32) for x in tie):
            die(f"{op} mixes x86 with " + ", ".join(name(c, s) for c, s, _, _ in tie if c not in (X86_64, I386, ARM64, ARM64_32)) + " at one alignment: that order was not measured")
        for x, y in zip(x86, x86[1:]):
            if x[0] > y[0]: die(f"{op} {name(x[0], x[1])} before {name(y[0], y[1])} at the same alignment: the tie order was only measured in cputype order")
    arm = [x[1] & 0x00FFFFFF for x in out if x[0] == ARM64]
    if any(x[0] == ARM64_32 for x in out) and arm != sorted(arm):
        die(f"{op} arm64 slices out of subtype order next to arm64_32: that order was not measured")
    return sorted(out, key=functools.cmp_to_key(arm64_last_order))


def extract(sl, want, major):
    """The slices named in want, in Apple lipo's order; Xcode 27 aligns x86 slices to 2^12 (run 40972385450)."""
    return order([(c, s, 12 if major >= 27 and c in (X86_64, I386) else a, b) for c, s, a, b in sl if name(c, s) in want], major)


def fat(sl):
    head = struct.pack(">II", FAT_MAGIC, len(sl))
    off, entries, body = 8 + 20 * len(sl), b"", []
    for cpu, sub, align, b in sl:
        off = (off + (1 << align) - 1) & ~((1 << align) - 1)
        entries += struct.pack(">IIIII", cpu, sub, off, len(b), align); body.append((off, b)); off += len(b)
    out = bytearray(head + entries)
    for o, b in body:
        out += b"\0" * (o - len(out)); out += b
    return bytes(out)


def macho_align(data, path, major):
    """The alignment Apple lipo -create gives a thin Mach-O (oracle567.sh section G; Xcode 26 runs 41048370225 and 41049105476, Xcode 27 run
    41049109974).
    Xcode 26: an MH_OBJECT gets 2^14 whatever its segment address or section alignment. Any other file gets the smallest guess over its segments,
    from 2^15 for a file without segments; a segment's guess is the lowest set bit of its vmaddr, clamped to 2..15, and 2^15 for vmaddr 0 (cctools
    guess_align). So an x86_64 dylib (__TEXT at 0, the rest on 4 KiB pages) gets 2^12, an arm64 one 2^14, an executable with only a segment at 0 2^15.
    Xcode 27: an MH_OBJECT gets 2^3 whatever its sections (2^2 and 2^4 measured, run 41066329951) or segment address; any other file
    the page size of its cputype, 2^12 for i386 and x86_64, 2^14 for arm64 and arm64_32 (other cputypes were not measured and are refused).
    """
    magic = struct.unpack("<I", data[:4])[0]
    if magic not in MH: die(f"{path}: -create takes Mach-O files, static archives of them, or universal files; this is none of them")
    e = MH[magic]; is64 = struct.unpack(e + "I", data[:4])[0] == 0xFEEDFACF
    cpu, _, ftype, ncmds = struct.unpack(e + "IIII", data[4:20])
    if ftype == 1 and major >= 27: return 3
    if ftype == 1: return 14
    if major >= 27:
        if cpu in (X86_64, I386): return 12
        if cpu in (ARM64, ARM64_32): return 14
        die(f"{path}: -create of a {name(cpu, 0)} file was not measured for Xcode 27")
    off, cur = 32 if is64 else 28, 15
    for _ in range(ncmds):
        if off + 8 > len(data): die(f"{path}: truncated load commands")
        cmd, size = struct.unpack(e + "II", data[off:off + 8])
        if size < 8: die(f"{path}: bad load command size")
        if cmd in (0x1, 0x19):
            vmaddr = struct.unpack(e + ("Q" if cmd == 0x19 else "I"), data[off + 24:off + (32 if cmd == 0x19 else 28)])[0]
            cur = min(cur, min(max((vmaddr & -vmaddr).bit_length() - 1, 2), 15) if vmaddr else 15)
        off += size
    return cur


def ar_members(data, path):
    """[(name, bytes)] of a BSD ar archive (`#1/N` long names, as libtool writes), the symbol table left out."""
    out, off = [], 8
    while off + 60 <= len(data):
        h = data[off:off + 60]
        if h[58:60] != b"`\n": die(f"{path}: bad archive member header at {off}")
        n, size = h[:16].decode("ascii", "replace").rstrip(), int(h[48:58].decode().strip())
        body = data[off + 60:off + 60 + size]
        if n.startswith("#1/"): k = int(n[3:]); n, body = body[:k].rstrip(b"\0").decode("ascii", "replace"), body[k:]
        if not n.startswith("__.SYMDEF"): out.append((n.rstrip("/"), body))
        off += 60 + size + (size & 1)
    return out


def archive_slice(data, path, major=26):
    """(cputype, cpusubtype, align) of a thin static archive: its members' architecture, which must be one, and 2^3 whatever the members'
    section alignment (archives of 64-bit objects with sections of 2^2 and 2^3, and of 2^2 and 2^4, both get 2^3: runs 41049105476 and
    41066324918). Archives of 32-bit objects were not measured and are refused."""
    arch = set()
    for n, m in ar_members(data, path):
        if len(m) < 4 or struct.unpack("<I", m[:4])[0] not in MH: continue
        mm = struct.unpack("<I", m[:4])[0]
        if MH[mm] == "<" and mm != 0xFEEDFACF or MH[mm] == ">" and mm != 0xCFFAEDFE: die(f"{path}({n}): an archive of 32-bit objects was not measured")
        if struct.unpack(MH[mm] + "I", m[12:16])[0] != 1: die(f"{path}({n}): an archive member that is not an object file was not measured")
        arch.add(thin_arch(m))
    if len(arch) != 1: die(f"{path}: an archive for -create must hold Mach-O members of exactly one architecture, not {sorted(name(*x) for x in arch)}")
    return (*arch.pop(), 3)


def create(inputs, major):
    """`lipo -create IN ... -output OUT`: thin inputs at their get_align alignment, universal inputs with their own entries, in -extract's order."""
    sl, seen = [], {}
    for p in inputs:
        data = open(p, "rb").read(); f = slices(data, p)
        one = (*archive_slice(data, p, major), data) if data[:8] == b"!<arch>\n" else (*thin_arch(data), macho_align(data, p, major), data)
        for c, s, a, b in ([one] if f is None else f):
            n = name(c, s)
            if n in seen: die(f"{seen[n]} and {p} have the same architectures ({n}) and can't be in the same fat output file")
            seen[n] = p; sl.append((c, s, a, b))
    return order(sl, major, "-create")


USAGE = ("only `lipo -create IN ... -output OUT`, `lipo IN -thin ARCH -output OUT`, `lipo IN -output OUT -extract ARCH ...`, `-info` and `-archs` "
         "are supported (the forms Swift Build and the macOS lab run)")


def write(dst, data, mode):
    tmp = dst + ".lipo-tmp"
    with open(tmp, "wb") as f: f.write(data)
    os.chmod(tmp, mode); os.replace(tmp, dst)


def main(argv):
    if argv == ["--self-test"]: return self_test()
    if len(argv) == 2 and argv[0] in ("-info", "-archs") or len(argv) == 2 and argv[1] in ("-info", "-archs"):
        flag, src = (argv[0], argv[1]) if argv[0].startswith("-") else (argv[1], argv[0])
        data = open(src, "rb").read(); sl = slices(data, src)
        archs = [name(*(archive_slice(data, src)[:2] if data[:8] == b"!<arch>\n" else thin_arch(data)))] if sl is None else [name(c, s) for c, s, _, _ in sl]
        if flag == "-archs": print(" ".join(archs))
        elif sl is None: print(f"Non-fat file: {src} is architecture: {archs[0]}")
        else: print(f"Architectures in the fat file: {src} are: {' '.join(archs)} ")
        return
    files, out, op, want, i = [], None, None, [], 0
    while i < len(argv):
        a = argv[i]
        if a == "-output" and i + 1 < len(argv) and out is None: out = argv[i + 1]; i += 2; continue
        if a == "-create" and op in (None, "create"): op = "create"; i += 1; continue
        if a in ("-extract", "-thin") and i + 1 < len(argv) and op in (None, a[1:]) and not (a == "-thin" and want):
            op = a[1:]; want.append(argv[i + 1]); i += 2; continue
        if a.startswith("-"): die(f"{a}: {USAGE}: " + " ".join(argv))
        files.append(a); i += 1
    if op is None or out is None or not files or op != "create" and len(files) != 1: die(USAGE + ": " + " ".join(argv))
    if op == "create":
        modes = 0
        for p in files: modes |= os.stat(p).st_mode & 0o7777
        return write(out, fat(create(files, xcode_major())), modes)
    src = files[0]
    data = open(src, "rb").read(); sl = slices(data, src)
    if sl is None: die(f"input file ({src}) must be a fat file when the -{op} option is specified")
    have = {name(c, s): (c, s, a, b) for c, s, a, b in sl}
    missing = [w for w in want if w not in have]
    if missing: die(f"-{op} {missing[0]} specified but fat file: {src} does not contain that architecture")
    mode = os.stat(src).st_mode & 0o7777
    if op == "thin": return write(out, have[want[0]][3], mode)
    write(out, fat(extract(sl, set(want), xcode_major())), mode)


def self_test():
    def thin(cpu, sub, n):  # a minimal Mach-O header, then filler
        return struct.pack("<IIIIIIII", 0xFEEDFACF if cpu != ARM64_32 else 0xFEEDFACE, cpu, sub, 2, 0, 0, 0, 0) + bytes([n]) * 100
    a, b, c = thin(X86_64, 3, 1), thin(ARM64, 0, 2), thin(ARM64_32, 1, 3)
    src = fat([(ARM64, 0, 14, b), (X86_64, 3, 14, a), (ARM64_32, 1, 14, c)])
    assert struct.unpack(">II", src[:8]) == (FAT_MAGIC, 3)
    assert [name(x[0], x[1]) for x in slices(src, "s")] == ["arm64", "x86_64", "arm64_32"]
    with tempfile.TemporaryDirectory() as t:
        p = os.path.join(t, "WK"); open(p, "wb").write(src); os.chmod(p, 0o755)
        o = os.path.join(t, "out")
        main([p, "-output", o, "-extract", "arm64"])
        d = open(o, "rb").read()
        assert d[:28] == struct.pack(">IIIIIII", FAT_MAGIC, 1, ARM64, 0, 0x4000, len(b), 14) and d[28:0x4000] == b"\0" * (0x4000 - 28) and d[0x4000:] == b
        assert os.stat(o).st_mode & 0o777 == 0o755
        got = lambda: [(name(x[0], x[1]), x[2]) for x in slices(open(o, "rb").read(), o)]
        p2 = os.path.join(t, "WK2"); open(p2, "wb").write(fat([(ARM64_32, 1, 14, c), (ARM64, 2, 14, b), (ARM64, 0, 14, b), (X86_64, 3, 14, a), (I386, 3, 14, a)]))
        for v in ("26.0", "27.0"):
            os.environ["INIX_XCODE_VERSION"] = v
            main([p, "-output", o, "-extract", "x86_64", "-extract", "arm64"])
            assert got() == [("x86_64", 14 if v == "26.0" else 12), ("arm64", 14)]
            main([p, "-output", o, "-extract", "arm64", "-extract", "arm64_32"])
            assert [n for n, _ in got()] == (["arm64_32", "arm64"] if v == "26.0" else ["arm64", "arm64_32"])  # Xcode 27 keeps the input order of ARM slices
            try:
                main([p2, "-output", o, "-extract", "arm64", "-extract", "arm64e", "-extract", "arm64_32"])
                assert v == "26.0" and [n for n, _ in got()] == ["arm64_32", "arm64", "arm64e"]
            except SystemExit as e: assert v == "27.0" and "not measured" in str(e), e  # Xcode 27: arm64e before arm64 next to arm64_32
            main([p2, "-output", o, "-extract", "x86_64", "-extract", "arm64_32"])  # Xcode 26: cmp_qsort, ties in input order; Xcode 27: x86_64 at 2^12 first
            assert [n for n, _ in got()] == (["arm64_32", "x86_64"] if v == "26.0" else ["x86_64", "arm64_32"])
            if v == "26.0": main([p2, "-output", o, "-extract", "x86_64", "-extract", "i386"]); assert [n for n, _ in got()] == ["x86_64", "i386"]
            else:  # Xcode 27: two x86 slices at 2^12 whose input order is not cputype order were never measured
                try: main([p2, "-output", o, "-extract", "x86_64", "-extract", "i386"]); raise AssertionError("x86 tie")
                except SystemExit as e: assert "only measured" in str(e), e
        os.environ.pop("INIX_XCODE_VERSION")
        main([p, "-thin", "x86_64", "-output", o]); assert open(o, "rb").read() == a and os.stat(o).st_mode & 0o777 == 0o755
        def exe(cpu, sub, vm):  # MH_EXECUTE with __PAGEZERO at 0 and __TEXT at 0x100000000, __DATA at vm
            segs = b"".join(struct.pack("<II16sQQQQiiII", 0x19, 72, n, v, 0x1000, 0, 0, 0, 0, 0, 0) for n, v in ((b"__PAGEZERO", 0), (b"__TEXT", 1 << 32), (b"__DATA", vm)))
            return struct.pack("<7II", 0xFEEDFACF, cpu, sub, 2, 3, len(segs), 0, 0) + segs + b"\x01" * 50
        ea, ex = exe(ARM64, 0, (1 << 32) + 0x4000), exe(X86_64, 3, (1 << 32) + 0x1000)
        obj = struct.pack("<7II", 0xFEEDFACF, ARM64, 0, 1, 1, 152, 0, 0) + struct.pack("<II16sQQQQiiII", 0x19, 152, b"", 0, 8, 184, 8, 7, 7, 1, 0) + \
            struct.pack("<16s16sQQIIIIIIII", b"__text", b"__TEXT", 0, 8, 184, 3, 0, 0, 0, 0, 0, 0) + b"\0" * 8
        assert [macho_align(x, "m", 26) for x in (ea, ex, obj, a)] == [14, 12, 14, 15] and [macho_align(x, "m", 27) for x in (ea, ex, obj, a)] == [14, 12, 3, 12]
        fa, fx, fo = (os.path.join(t, n) for n in ("ea", "ex", "fo"))
        for f, d in ((fa, ea), (fx, ex), (fo, obj)): open(f, "wb").write(d)
        main(["-create", fa, fx, "-output", o])
        assert open(o, "rb").read() == fat([(X86_64, 3, 12, ex), (ARM64, 0, 14, ea)])
        main(["-create", fo, "-output", o]); assert open(o, "rb").read() == fat([(ARM64, 0, 14, obj)])
        def ar(*ms): return b"!<arch>\n" + b"".join(b"#1/12           0           0     0     100644  %-10d`\n" % (12 + len(m)) + n.ljust(12, b"\0") + m + b"\0" * (len(m) & 1) for n, m in ms)
        objx = obj[:4] + struct.pack("<ii", X86_64, 3) + obj[12:]
        aa, ax = os.path.join(t, "a.a"), os.path.join(t, "x.a")
        open(aa, "wb").write(ar((b"__.SYMDEF", b"\0" * 8), (b"o.o", obj))); open(ax, "wb").write(ar((b"o.o", objx)))
        main(["-create", aa, ax, "-output", o]); assert open(o, "rb").read() == fat([(X86_64, 3, 3, open(ax, "rb").read()), (ARM64, 0, 3, open(aa, "rb").read())])
        open(ax, "wb").write(ar((b"o.o", objx), (b"p.o", obj)))
        for bad in ([p, "-output", o, "-extract", "armv7k"], ["-create", ax, "-output", o], [p, "-remove", "arm64", "-output", o], [p, "-replace", "arm64", fa, "-output", o],
                    ["-create", fa, fa, "-output", o], [p, "-thin", "arm64", "-thin", "x86_64", "-output", o], ["-create", fa, "-arch", "arm64", fa, "-output", o],
                    [p, p, "-thin", "arm64", "-output", o]):
            try: main(bad); raise AssertionError(bad)
            except SystemExit as e: assert "lipo stand-in" in str(e), e
        th = os.path.join(t, "thin"); open(th, "wb").write(b)
        for op in (["-output", o, "-extract", "arm64"], ["-thin", "arm64", "-output", o]):
            try: main([th, *op]); raise AssertionError("thin")
            except SystemExit as e: assert "must be a fat file" in str(e)
    print("lipo stand-in self-test ok")


if __name__ == "__main__":
    main(sys.argv[1:])
