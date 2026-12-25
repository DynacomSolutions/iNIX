#!/usr/bin/env python3
"""4.INIX-596: build the Darwin root that dxrun serves to a program: the arm64e dyld shared cache of the cryptex volume, decompressed and patched.

  python3 -I scripts/darwinuser/mkroot.py extract DMG ROOT [JOBS]   # decompress the arm64e cache files of os.dmg (from dyldcache.py os-dmg) into ROOT/System/Library/dyld
  python3 -I scripts/darwinuser/mkroot.py cryptex DMG ROOT LIST     # 14.INIX-814: copy the trees of root/cryptex.txt out of the cryptex volume of os.dmg to ROOT/System/Cryptexes/OS (what the links of ROOT/System/Library/Frameworks resolve to)
  python3 -I scripts/darwinuser/mkroot.py patch ROOT                # rewrite svc #0x80, mrs TPIDRRO_EL0 and mrs TPIDR_EL0 in the cached images, in place, ONCE (on a fresh extract: the rewrite is not idempotent)
  python3 -I scripts/darwinuser/mkroot.py jitperm ROOT              # 14.INIX-814 G10: the SPRR and APRR msr become nop, their mrs movz Xt,#0 (idempotent; writes ROOT/System/Library/dyld/.inix-jitperm)
  python3 -I scripts/darwinuser/mkroot.py simjitperm SIMROOT         # 10.INIX-830: jitperm for the simulator cache (the marker is SIMD/.inix-jitperm)
  python3 -I scripts/darwinuser/mkroot.py simpatch SIMROOT          # the same two rewrites for a simulator RuntimeRoot's dyld_sim_shared_cache_arm64 (ONCE)
  python3 -I scripts/darwinuser/mkroot.py simunpac SIMROOT
  python3 -I scripts/darwinuser/mkroot.py unpac ROOT                # rewrite the pointer authentication instructions of the cached images to what they do with the keys disabled (needs numpy; idempotent)
  python3 -I scripts/darwinuser/mkroot.py prebind ROOT              # apply the cache's slide info once, offline, for slide 0 (4.INIX-640; idempotent)

Every cached dylib's sections that hold instructions are patched before the cache is ever mapped, because dyld maps 5 GB of cache with mmap and dxrun must not scan that on every start.
Rewriting the files does not disturb dyld: a private mapping (DYLD_SHARED_REGION=private) checks the cache's UUIDs, not its code signature. The rewrites are the ones in macho.c."""
import multiprocessing, os, re, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.join(HERE, "..", "sdk"), HERE]
sys.path += [os.environ["INIX_PYDEPS"]] if os.environ.get("INIX_PYDEPS") else []  # 10.INIX-760: numpy for unpac from a pip --target dir (-I drops PYTHONPATH)
U = struct.unpack_from
SVC, BRK = 0xd4001001, 0xd420fba0
MRS_MASK, MRS_TPIDRRO, MRS_TPIDR, MOVZ0 = 0xffffffe0, 0xd53bd060, 0xd53bd040, 0xd2800000
D = "/System/Library/dyld/"
SIMD, SIMBASE = "/System/Library/Caches/com.apple.dyld/", "dyld_sim_shared_cache_arm64"  # a simulator RuntimeRoot (4.INIX-597)

def _chunk(a):
    import dyldcache as C
    dmg, name, i, n, part = a
    x = _chunk.state.get(name)
    if x is None:
        x = _chunk.state[name] = C.CFile(_chunk.apfs, D + name)
    fd = os.open(part, os.O_WRONLY)
    for k in range(i, n): os.pwrite(fd, x.chunk(k), k * 65536); x.cache.clear()
    os.close(fd)
_chunk.state = {}

def _init(dmg):
    import dyldcache as C
    _chunk.apfs = C.APFS(dmg)

def extract(dmg, root, jobs):
    import dyldcache as C
    a = C.APFS(dmg); d = a.lookup(D); out = root + D; os.makedirs(out, exist_ok=True)
    names = sorted(n for (p, n) in a.drec if p == d and re.fullmatch(r"dyld_shared_cache_arm64e(\.\d+(\.\w+)?)?(\.map|\.atlas)?", n))
    # 10.INIX-911: every worker holds its own APFS (all records of the volume in dicts), so memory grows with the worker count. Main run 45380283088: 16 workers
    # went from 1 to 11.5 GiB in 4 minutes and the kubelet evicted the 2 GiB pod. INIX_MKROOT_EXTRACT_JOBS caps the workers (default 4).
    jobs = max(1, min(jobs, int(os.environ.get("INIX_MKROOT_EXTRACT_JOBS") or 4)))
    with multiprocessing.Pool(jobs, _init, (dmg,)) as pool:
        for n in names:
            dst = out + n
            f = C.CFile(a, D + n)
            if os.path.exists(dst) and os.path.getsize(dst) == f.size: continue
            part = dst + ".part"
            with open(part, "wb") as w: w.truncate(f.size)
            total = -(-f.size // 65536); step = 256
            list(pool.imap_unordered(_chunk, [(dmg, n, i, min(i + step, total), part) for i in range(0, total, step)]))
            os.rename(part, dst); print(n, f.size, flush=True)

CRYPTEX = "/System/Cryptexes/OS"   # where the root's links (System/Library/Frameworks/WebKit.framework -> ../../../System/Cryptexes/OS/System/Library/Frameworks/WebKit.framework) land

def cryptex_paths(text):
    """The paths of a cryptex.txt: one per line, absolute, inside the cryptex volume; blank lines and # comments are dropped."""
    out = []
    for ln in text.splitlines():
        ln = ln.split("#")[0].strip()
        if not ln: continue
        if not ln.startswith("/") or ".." in ln.split("/"): sys.exit("cryptex list: %r is not an absolute path without .." % ln)
        out.append(ln.rstrip("/"))
    return out

def cryptex(dmg, root, lst):
    """14.INIX-814: the real executables of the cryptex that are not in the dyld shared cache (WebKit's XPC services). The same B-tree reader as sysvol.py
    over os.dmg (its sealed cryptex volume, the only one); regular files, symbolic links, the executable bits. A path the volume lacks is skipped with a note.
    A file that exists is kept (idempotent; a hard-link copy of a root is never written in place)."""
    import sysvol
    paths = cryptex_paths(open(lst).read()); n = skipped = 0
    with open(dmg, "rb") as f:
        v = sysvol.Vol(f, None)
        for p in paths:
            try: v.lookup(p)
            except KeyError: print("cryptex: %s is not in the volume, skipped" % p, flush=True); skipped += 1; continue
            n += sysvol.tree(v, p, root + CRYPTEX + p)
    print("cryptex: %d files from %d trees (%d skipped) into %s%s" % (n, len(paths) - skipped, skipped, root, CRYPTEX))

def unpac_section(mv, arm64e):
    """The rewrite of unpac() in macho.c over one section, a writable memoryview of uint32. Returns (rewritten, LDRA that cannot be rewritten)."""
    import numpy as np
    w = np.frombuffer(mv, dtype=np.uint32); new = w.copy(); n = 0
    def put(mask, val):
        nonlocal n
        n += int(mask.sum()); new[mask] = val[mask] if hasattr(val, "shape") else val
    NOP = 0xd503201f
    put(((w & 0xffffc000) == 0xdac10000) | ((w & 0xfffffbe0) == 0xdac143e0) | np.isin(w, HINTS), NOP)
    put((w & 0xffe0fc00) == 0x9ac03000, 0xd2800000 | (w & 31))
    put(((w & 0xfffff81f) == 0xd61f081f) | ((w & 0xfffff800) == 0xd71f0800), 0xd61f0000 | (w & 0x3e0))
    put(((w & 0xfffff81f) == 0xd63f081f) | ((w & 0xfffff800) == 0xd73f0800), 0xd63f0000 | (w & 0x3e0))
    put((w & 0xfffffbff) == 0xd65f0bff, 0xd65f03c0)
    bad = 0
    # Plain arm64 text can contain LDRA-shaped data.
    ldra_indices = np.flatnonzero((w & 0xff200400) == 0xf8200400) if arm64e else ()
    for i in ldra_indices:
        v = int(w[i]); imm = ((v >> 12) & 0x1ff) - (512 if v & (1 << 22) else 0); wb = (v >> 11) & 1; off = imm * 8; rr = v & 0x3ff
        if wb and -256 <= off <= 255: new[i] = 0xf8400c00 | ((off & 0x1ff) << 12) | rr
        elif not wb and off >= 0: new[i] = 0xf9400000 | ((off // 8) << 10) | rr
        elif not wb and off >= -256: new[i] = 0xf8400000 | ((off & 0x1ff) << 12) | rr
        else: bad += 1; continue
        n += 1
    if n: w[:] = new
    return n, bad

HINTS = [0xd50320ff, 0xd503211f, 0xd503215f, 0xd503219f, 0xd50321df, 0xd503231f, 0xd503233f, 0xd503235f, 0xd503237f, 0xd503239f, 0xd50323bf, 0xd50323df, 0xd50323ff]

def patch(root, pac=False, cdir=D, base="dyld_shared_cache_arm64e"):
    """Walk the cache's image list; for each image, each section with S_ATTR_PURE_INSTRUCTIONS or S_ATTR_SOME_INSTRUCTIONS.
    cdir and base name the simulator runtime's cache for simpatch and simunpac (4.INIX-597)."""
    d = root + cdir; mm = {}
    import mmap
    maps = []
    names = sorted(n for n in os.listdir(d) if re.fullmatch(re.escape(base) + r"(\.\d+(\.\w+)?)?", n))
    for n in names:
        f = open(d + n, "r+b"); m = mmap.mmap(f.fileno(), 0); mm[n] = m
        mo, mc = U("<II", m, 0x10)
        maps += [(*U("<QQQ", m, mo + 32 * i), n) for i in range(mc)]
    main = mm[base]
    def tofile(addr):
        for ad, sz, fo, n in maps:
            if ad <= addr < ad + sz: return n, fo + addr - ad, ad + sz - addr
        raise KeyError(hex(addr))
    io, ic = U("<II", main, 0x1c0)   # imagesOffset, imagesCount (the old 0x18 pair is zero)
    if ic == 0: io, ic = U("<II", main, 0x18)
    assert ic > 100, ic
    svc = mrs = cpu = sect = pre = npac = nbad = 0; dup = set()
    for k in range(ic):
        addr = U("<Q", main, io + 32 * k)[0]
        n, off, _ = tofile(addr); m = mm[n]
        magic, cputype, subtype, _, nc = U("<IIIII", m, off); assert magic == 0xfeedfacf, hex(magic)
        arm64e = cputype == 0x0100000c and (subtype & 0x00ffffff) == 2
        p = off + 32
        for _ in range(nc):
            cmd, cs = U("<II", m, p)
            if cmd == 0x19:
                ns = U("<I", m, p + 64)[0]
                for j in range(ns):
                    s = p + 72 + 80 * j; sa, sz = U("<QQ", m, s + 32); fl = U("<I", m, s + 64)[0]
                    if not fl & 0x80000400 or sa in dup: continue
                    dup.add(sa)
                    sn, so, left = tofile(sa); t = mm[sn]; sect += 1
                    if sz & 3 or sz > left: print("skip", hex(sa), sz); continue
                    if pac:
                        mv = memoryview(t)[so:so + sz]; a, b = unpac_section(mv, arm64e); mv.release(); npac += a; nbad += b
                        continue
                    if t.find(b"\xa0\xfb\x20\xd4", so, so + sz) >= 0 and any(not (k - so) & 3 for k in _all(t, b"\xa0\xfb\x20\xd4", so, so + sz)): pre += 1
                    w = memoryview(t)[so:so + sz].cast("I")
                    for i in _hits(t, so, sz):
                        v = w[i]
                        if v == SVC: w[i] = BRK; svc += 1
                        elif v & MRS_MASK == MRS_TPIDR: w[i] = (v & 31) | MOVZ0; cpu += 1  # Darwin keeps the CPU number in TPIDR_EL0: read as 0
                        elif v & MRS_MASK == MRS_TPIDRRO: w[i] = (v & 31) | MRS_TPIDR; mrs += 1
                    w.release()
            p += cs
    for m in mm.values(): m.flush()
    if pac: print("images", ic, "sections", sect, "rewritten", npac, "LDRA left", nbad); return
    print("images", ic, "sections", sect, "svc", svc, "mrs", mrs, "cpu", cpu, "sections that already held brk #0x7dd", pre)

def _all(t, pat, a, b):
    i = t.find(pat, a, b)
    while i >= 0: yield i; i = t.find(pat, i + 1, b)

def _hits(t, so, sz):
    """Offsets (in words) of possible hits. bytes.find is much quicker than a Python loop."""
    b = t[so:so + sz]; out = []
    i = b.find(b"\x01\x10\x00\xd4")
    while i >= 0:
        if not i & 3: out.append(i // 4)
        i = b.find(b"\x01\x10\x00\xd4", i + 1)
    i = b.find(b"\x3b\xd5")
    while i >= 0:
        o = i - 2
        if o >= 0 and not o & 3 and U("<I", b, o)[0] & MRS_MASK in (MRS_TPIDRRO, MRS_TPIDR): out.append(o // 4)
        i = b.find(b"\x3b\xd5", i + 1)
    return out

def prebind(root, cdir=D, base="dyld_shared_cache_arm64e"):
    """4.INIX-640: pre-bind the shared cache. dxrun maps the cache privately (DYLD_SHARED_REGION=private), so dyld rebased every pointer of
    its data mappings in process on every start: 27 million chained pointers in 23,000 pages, about a second under qemu. dyld always maps
    the cache at its unslid address (slide 0) here, and with the keys disabled (unpac) it stores an authenticated pointer unsigned. So the
    rebase gives the same bytes in every process and is done here once: each chain is replaced by the pointers dyld would write, and each
    page start is set to NO_REBASE (0xffff), so dyld's rebase loop finds nothing to do. The slide info stays in place, the header is not
    touched. A file is rewritten as a copy that replaces it, so a root that shares it through a hard link keeps its own. Idempotent."""
    import mmap, shutil
    d = root + cdir
    with open(d + base, "rb") as f: h = f.read(0x4000)
    mo = U("<I", h, 0x138)[0]; cbase = U("<Q", h, mo)[0]      # the cache's unslid start, the first mapping of the main file (0x180000000)
    assert cbase == U("<Q", h, 0xe0)[0], hex(cbase)          # sharedRegionStart
    total = pages = 0
    for n in sorted(os.listdir(d)):
        if not re.fullmatch(re.escape(base) + r"(\.\d+(\.\w+)?)?", n): continue
        with open(d + n, "rb") as f:
            h = f.read(0x4000); mo, mc = U("<II", h, 0x138); todo = []
            for i in range(mc):
                a, sz, fo, so, ss = U("<QQQQQ", h, mo + 56 * i)
                if not ss: continue
                ver, ps, cnt = U("<III", os.pread(f.fileno(), 12, so))
                if ver != 5: sys.exit("%s %#x: slide info version %d, only 5 is known" % (n, a, ver))
                assert cnt * ps == sz and 24 + 2 * cnt <= ss, (n, hex(a))
                if any(x != 0xffff for x in U("<%dH" % cnt, os.pread(f.fileno(), 2 * cnt, so + 24))): todo.append((a, fo, so, ps, cnt))
        if not todo: continue                                  # no slide info, or pre-bound already
        part = d + n + ".prebind"; shutil.copyfile(d + n, part); nf = np = 0
        with open(part, "r+b") as f:
            m = mmap.mmap(f.fileno(), 0); q = memoryview(m)[:len(m) & ~7].cast("Q")
            for a, fo, so, ps, cnt in todo:
                st = memoryview(m)[so + 24:so + 24 + 2 * cnt].cast("H")
                for p in range(cnt):
                    s = st[p]
                    if s == 0xffff: continue
                    k = (fo + p * ps + s) >> 3
                    while True:
                        v = q[k]; nx = (v >> 52) & 0x7ff; off = cbase + (v & 0x3ffffffff)
                        q[k] = off if v >> 63 else off | ((v >> 34) & 0xff) << 56   # auth: the target, unsigned; plain: target and high8
                        nf += 1
                        if not nx: break
                        k += nx
                    st[p] = 0xffff; np += 1
                st.release()
            q.release(); m.flush(); m.close()
        os.rename(part, d + n); total += nf; pages += np
        print(n, "pages", np, "pointers", nf, flush=True)
    print("pre-bound pages", pages, "pointers", total)

JITMARK = ".inix-jitperm"
JITPAT = [(b"\xf1\x1e\xd5", 0xd51ef1a0, 0), (b"\xf1\x3e\xd5", 0xd53ef1a0, 1), (b"\xf2\x1c\xd5", 0xd51cf2e0, 0), (b"\xf2\x3c\xd5", 0xd53cf2e0, 1)]

def jitperm(root, cdir=D, base="dyld_shared_cache_arm64e"):
    """14.INIX-814 G10: fast JIT write-protect. In every cached image, `msr S3_6_C15_C1_5, Xt` and `msr S3_4_C15_C2_7, Xt` (SPRR and APRR) become nop,
    `mrs Xt, ...` of the same two registers become `movz Xt, #0` (dxrun's commpage holds 0 where JSC and libsystem_pthread compare the read-back).
    Idempotent: the new words are not hits. The marker file is written after the last hit, and dxrun reads it (commpage byte 0x10C)."""
    import mmap
    d = root + cdir; mark = d + JITMARK
    if os.path.exists(mark): print("jitperm: marker present, nothing to do"); return
    mm = {}; maps = []
    names = sorted(n for n in os.listdir(d) if re.fullmatch(re.escape(base) + r"(\.\d+(\.\w+)?)?", n))
    for n in names:
        f = open(d + n, "r+b"); m = mmap.mmap(f.fileno(), 0); mm[n] = m
        mo, mc = U("<II", m, 0x10)
        maps += [(*U("<QQQ", m, mo + 32 * i), n) for i in range(mc)]
    main = mm[base]
    def tofile(addr):
        for ad, sz, fo, n in maps:
            if ad <= addr < ad + sz: return n, fo + addr - ad, ad + sz - addr
        raise KeyError(hex(addr))
    io, ic = U("<II", main, 0x1c0)
    if ic == 0: io, ic = U("<II", main, 0x18)
    assert ic > 100, ic
    dup = set(); hits = [0, 0]; sect = 0
    for k in range(ic):
        n, off, _ = tofile(U("<Q", main, io + 32 * k)[0]); m = mm[n]
        magic, _, _, _, nc = U("<IIIII", m, off); assert magic == 0xfeedfacf, hex(magic)
        p = off + 32
        for _ in range(nc):
            cmd, cs = U("<II", m, p)
            if cmd == 0x19:
                for j in range(U("<I", m, p + 64)[0]):
                    s = p + 72 + 80 * j; sa, sz = U("<QQ", m, s + 32); fl = U("<I", m, s + 64)[0]
                    if not fl & 0x80000400 or sa in dup: continue
                    dup.add(sa); sn, so, left = tofile(sa); t = mm[sn]; sect += 1
                    if sz & 3 or sz > left: print("skip", hex(sa), sz); continue
                    for pat, val, isrd in JITPAT:
                        for i in _all(t, pat, so, so + sz):
                            o = i - 1 - so   # the word starts one byte before the pattern
                            if o & 3: continue
                            v = U("<I", t, so + o)[0]
                            if v & MRS_MASK != val: continue
                            U_ = struct.pack_into
                            U_("<I", t, so + o, (0xd2800000 | (v & 31)) if isrd else 0xd503201f); hits[isrd] += 1
            p += cs
    for m in mm.values(): m.flush()
    print("jitperm: images", ic, "sections", sect, "msr->nop", hits[0], "mrs->movz", hits[1], "total", sum(hits))
    with open(mark, "w") as f: f.write("%d\n" % sum(hits))

def main(a):
    if a[:1] == ["extract"] and len(a) in (3, 4): extract(a[1], a[2], int(a[3]) if len(a) > 3 else 16)
    elif a[:1] == ["cryptex"] and len(a) == 4: cryptex(a[1], a[2], a[3])
    elif a[:1] == ["patch"] and len(a) == 2: patch(a[1])
    elif a[:1] == ["unpac"] and len(a) == 2: patch(a[1], True)
    elif a[:1] == ["jitperm"] and len(a) == 2: jitperm(a[1])
    elif a[:1] == ["prebind"] and len(a) == 2: prebind(a[1])
    elif a[:1] == ["simpatch"] and len(a) == 2: patch(a[1], False, SIMD, SIMBASE)
    elif a[:1] == ["simunpac"] and len(a) == 2: patch(a[1], True, SIMD, SIMBASE)
    elif a[:1] == ["simjitperm"] and len(a) == 2: jitperm(a[1], SIMD, SIMBASE)   # 10.INIX-830: the same JIT write-protect rewrite for the simulator cache
    else: sys.exit(__doc__)
if __name__ == "__main__": main(sys.argv[1:])
