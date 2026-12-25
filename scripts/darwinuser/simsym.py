#!/usr/bin/env python3
"""10.INIX-662: name addresses in the iOS simulator shared cache from dxrun backtraces, by symbol table only (no disassembly).

  python3 -I scripts/darwinuser/simsym.py CACHE ADDR...      # CACHE = .../com.apple.dyld/dyld_sim_shared_cache_arm64

Reads the cache header and its subcaches (dyld's open-source dyld_cache_format.h: mappings at 16/20, subcaches as the .01, .02... files beside it), finds the
image whose __TEXT holds each address from CACHE.map, and prints the nearest preceding defined symbol of that image's LC_SYMTAB
(the nlist entries the cache keeps; local symbols are stripped into a .symbols file that the runtime does not ship)."""
import bisect, os, re, struct, sys
U = struct.unpack_from


class Cache:
    def __init__(s, path):
        s.maps = []  # (addr, size, file, fileoff)
        d, b = os.path.split(path)  # subcaches: .01, .02... (simulator) or .01, .02.dylddata, .04.dyldlinkedit... (macOS, 12.INIX-697)
        files = [path] + sorted(os.path.join(d, n) for n in os.listdir(d) if re.fullmatch(re.escape(b) + r"\.\d\d(\.\w+)?", n) and not n.endswith(".map"))
        for p in files:
            f = open(p, "rb"); mo, mc = U("<II", f.read(24), 16); f.seek(mo); m = f.read(32 * mc)
            for i in range(mc):
                a, sz, off = U("<QQQ", m, 32 * i)
                if sz: s.maps.append((a, sz, f, off))
        s.images = []  # (text start, text end, name)
        cur = None
        for line in open(path + ".map"):
            if line.startswith("/"): cur = line.strip()
            m = re.match(r"\s+__TEXT 0x([0-9A-F]+) -> 0x([0-9A-F]+)", line)
            if m and cur: s.images.append((int(m[1], 16), int(m[2], 16), cur))
        s.images.sort(); s.starts = [x[0] for x in s.images]; s.syms = {}

    def read(s, addr, n):
        for a, sz, f, off in s.maps:
            if a <= addr < a + sz: f.seek(off + addr - a); return f.read(n)
        raise KeyError(hex(addr))

    def symbols(s, base):
        if base in s.syms: return s.syms[base]
        h = s.read(base, 32); ncmds, sizeofcmds = U("<II", h, 16); lc = s.read(base + 32, sizeofcmds); o = 0; st = le = None
        for _ in range(ncmds):
            cmd, sz = U("<II", lc, o)
            if cmd == 0x2: st = U("<IIII", lc, o + 8)
            if cmd == 0x19 and lc[o + 8:o + 24].rstrip(b"\0") == b"__LINKEDIT": le = U("<QQQ", lc, o + 24)
            o += sz
        out = []
        if st and le:
            symoff, nsyms, stroff, strsize = st; lva, _, lfo = le
            nl = s.read(lva + symoff - lfo, 16 * nsyms); strs = s.read(lva + stroff - lfo, strsize)
            for i in range(nsyms):
                strx, typ, sect, desc, val = U("<IBBHQ", nl, 16 * i)
                if typ & 0xe0 or (typ & 0x0e) != 0x0e or not val: continue
                out.append((val, strs[strx:strs.index(b"\0", strx)].decode(errors="replace")))
        out.sort(); s.syms[base] = out; return out

    def name(s, addr):
        i = bisect.bisect_right(s.starts, addr) - 1
        if i < 0 or addr >= s.images[i][1]: return "?"
        base, _, img = s.images[i]; syms = s.symbols(base); j = bisect.bisect_right([v for v, _ in syms], addr) - 1
        lib = img.rsplit("/", 1)[-1]
        return f"{lib}`{syms[j][1]}+{addr - syms[j][0]:#x}" if j >= 0 else f"{lib}+{addr - base:#x}"


if __name__ == "__main__":
    if len(sys.argv) < 3: sys.exit(__doc__)
    c = Cache(sys.argv[1])
    for a in sys.argv[2:]: print(a, c.name(int(a, 16)))
