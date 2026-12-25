#!/usr/bin/env python3
"""4.INIX-587: binary re-fit toolkit. Read one Apple tool out of two Xcode releases in the public Cirrus images, hash it, disassemble it and diff it function by function.

  python3 -I scripts/sdk/refit.py extract --release 27.0 --tool TextureConverter --out DIR      binaries of the tool under DIR/<release>/ (+ DIR/<release>/extract.json)
  python3 -I scripts/sdk/refit.py diff --tool TextureConverter --old 26.0 --new 27.0 --work DIR --out REPORT.json [--functions] [--keep-asm]
  python3 -I scripts/sdk/refit.py compare OLD_BINARY NEW_BINARY [--out REPORT.json]               local files only (what the self-test and the runner cell use)
  python3 -I scripts/sdk/refit.py compact REPORTDIR --out FILE.json                              the committed form of a multi-tool diff (docs/research/artifacts/inix-587)
  python3 -I scripts/sdk/refit.py bytes OLD_BINARY NEW_BINARY [--out R.json]                       byte compare of two thin binaries, Apple's build directory masked
  python3 -I scripts/sdk/refit.py asm BINARY SYMBOL                                               the normalised listing of one function
  python3 -I scripts/sdk/refit.py --self-test

`diff` extracts what is missing under --work (one Cirrus session per release, only the image layers the files live in are fetched; INIX_LAYER_CACHE=DIR keeps them),
then writes a JSON report: status `unchanged` (every binary has the same sha256), `changed` (with, per binary, the changed, added and removed functions by symbol),
`new` (the tool is not in the old release) or `removed`. A tool is a list of files below Xcode.app/Contents: the components of scripts/intake/fetch.py, TOOLS below,
or Developer/usr/bin/<name> for any other name. An entry `dyld:/usr/lib/...` is a dylib of the macOS dyld shared cache in the image's cryptex (scripts/sdk/dyldcache.py);
it is rebuilt as a small Mach-O (its __text and function starts) and goes through the same diff.

Function by function: the function starts come from LC_FUNCTION_STARTS, the names from the symbol table, the export trie and the Objective-C method lists
(`-[Class sel]`); a start without a name is `<previous name>+N`. Each function is disassembled by llvm-objdump (LLVM_OBJDUMP, default llvm-objdump on PATH) and normalised
so layout does not count: branch targets become function names or offsets in the function, adrp/add/ldr pairs and literal loads become what they point at
(a C string, a selector, an import, a function, or the 16 bytes of a constant), and stubs become the imported symbol or `objc_msgSend$sel`. A function is
changed when its normalised listing differs. The method is the one 4.INIX-580 used by hand for TextureConverter (docs/research/inix-587-refit-toolkit.md).
Needs INIX_PYDEPS (pyfsapfs, pyliblzfse) only for extract and diff. Run under systemd-run --user --scope -p IOWeight=10 -p RuntimeMaxSec=...
"""
import bisect, hashlib, json, os, re, struct, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
sys.path += [os.environ["INIX_PYDEPS"]] if os.environ.get("INIX_PYDEPS") else []
U = struct.unpack_from
OBJDUMP = os.environ.get("LLVM_OBJDUMP", "llvm-objdump")

# Cirrus image per Xcode release. 27.0 and 27.1 are the pins of xcode_images.py; 26.0 is ghcr.io/cirruslabs/macos-tahoe-xcode:26 (Xcode 26.0, 17A324), pinned here by digest.
RELEASES = {
    "26.0": {"ref": "ghcr.io/cirruslabs/macos-tahoe-xcode", "tag": "26", "manifest": "sha256:49c83cf0989d5c3039b8f1a5c543aa25b2cd920784fdaf30be22e18e4edeaa95", "app": "Xcode_26.app"},
    "27.0": {"pin": "xcode-27-cirrus", "app": "Xcode_27.app"},
    "27.1": {"pin": "xcode-27.1-cirrus", "app": "Xcode_27.1.app"},
}
TOOLS = {"TextureConverter": ["Developer/usr/bin/TextureConverter"],
         "CoreUI": ["dyld:/System/Library/PrivateFrameworks/CoreUI.framework/Versions/A/CoreUI"],      # the renderer behind actool's cars (4.INIX-238)
         }


def release_pin(rel):
    r = dict(RELEASES[rel])
    if "pin" in r:
        import xcode_images
        r.update(xcode_images.PINS[r.pop("pin")])
    return r


def tool_files(tool):
    if tool in TOOLS: return list(TOOLS[tool])
    sys.path.insert(0, os.path.join(HERE, "..", "intake"))
    import fetch
    if tool in fetch.COMPONENTS: return [p for p in fetch.COMPONENTS[tool] if not p.endswith(".plist")]
    return [f"Developer/usr/bin/{tool}"]


def bundle_main(path):
    """Candidate paths of the Mach-O of a COMPONENTS entry (a .framework or .ideplugin is a bundle)."""
    if not path.endswith((".framework", ".ideplugin", ".app", ".xpc")): return [path]
    name = os.path.basename(path).rsplit(".", 1)[0]
    return [f"{path}/Versions/A/{name}", f"{path}/{name}", f"{path}/Contents/MacOS/{name}"]


def safe(rel): return rel.replace("/", "__")


def extract(rel, tools, out):
    """Write each tool's binaries of release `rel` to out/<rel>/<safe path>; returns {tool: {path: {"file", "sha256", "size"} | {"missing": True}}}."""
    import lazy_sdks as L, apfs_extract as A, pyfsapfs
    pin = release_pin(rel); L.PIN = pin
    reg = L.Registry(); disk = L.LazyDisk(reg.blob, reg.manifest(), 6)
    c = pyfsapfs.container(); c.open_file_object(A.Slice(disk, *A.gpt_container(disk)))
    vol = next(c.get_volume(i) for i in range(c.number_of_volumes) if c.get_volume(i).name == L.VOLUME)
    base = f"/Applications/{pin['app']}/Contents"; d = os.path.join(out, rel); os.makedirs(d, exist_ok=True)
    res = {"release": rel, "image": f"{pin['ref']}@{pin['manifest']}", "app": pin["app"], "tools": {}}
    vp = vol.get_file_entry_by_path(base + "/version.plist")
    if vp is not None:
        import plistlib
        p = plistlib.loads(A.read_file(vp)); res["xcode"] = {k: p.get(k) for k in ("CFBundleShortVersionString", "ProductBuildVersion")}
    dyld = []
    for tool in tools:
        row = res["tools"][tool] = {}
        for path in tool_files(tool):
            if path.startswith("dyld:"): dyld.append((tool, path)); continue
            for cand in bundle_main(path):
                e = vol.get_file_entry_by_path(f"{base}/{cand}")
                if e is not None and e.size: break
            else:
                row[path] = {"missing": True}; continue
            b = A.read_file(e); f = os.path.join(d, safe(cand)); open(f, "wb").write(b)
            row[path] = {"file": os.path.relpath(f, out), "path": cand, "sha256": hashlib.sha256(b).hexdigest(), "size": len(b)}
    if dyld:
        dmg = os.path.join(d, "os.dmg")
        if not os.path.exists(dmg):
            pre = c.get_volume(1); ent = None
            for s in pre.get_file_entry_by_path("/").sub_file_entries:
                ent = pre.get_file_entry_by_path(f"/{s.name}/cryptex1/current/os.dmg")
                if ent is not None: break
            assert ent is not None, "no cryptex os.dmg in the Preboot volume"
            n, done = ent.size, 0; ent.seek_offset(0)
            with open(dmg + ".part", "wb") as fo:
                while done < n: b = ent.read_buffer(min(32 << 20, n - done)); fo.write(b); done += len(b)
            os.rename(dmg + ".part", dmg)
        for tool, path in dyld:
            b = dyld_macho(dmg, path[5:])
            if b is None: res["tools"][tool][path] = {"missing": True}; continue
            f = os.path.join(d, safe(path[5:])); open(f, "wb").write(b)
            res["tools"][tool][path] = {"file": os.path.relpath(f, out), "path": path, "sha256": hashlib.sha256(b).hexdigest(), "size": len(b), "rebuilt_from_cache": True}
    res["bytes_downloaded"] = reg.down
    return res


# ---------------------------------------------------------------- Mach-O

CPU_ARM64 = 0x0100000C


class MachO:
    """One arm64 slice: sections, symbols, function starts, imports (chained fixups or classic binds), Objective-C methods."""
    def __init__(self, data):
        if U(">I", data, 0)[0] in (0xCAFEBABE, 0xCAFEBABF):
            n = U(">I", data, 4)[0]; w = 32 if U(">I", data, 0)[0] == 0xCAFEBABF else 20; sl = None
            for i in range(n):
                ct, st = U(">ii", data, 8 + i * w)
                off, sz = (U(">QQ", data, 8 + i * w + 8) if w == 32 else U(">II", data, 8 + i * w + 8))
                if ct == CPU_ARM64 and (sl is None or st & 0xff == 0): sl = data[off:off + sz]  # plain arm64 before arm64e
            assert sl is not None, "no arm64 slice"
            data = sl
        assert U("<I", data, 0)[0] == 0xFEEDFACF, "not a 64-bit Mach-O"
        self.d = data; self.cpu, self.sub = U("<ii", data, 4); ncmds = U("<I", data, 16)[0]
        self.segs, self.sects, self.syms, self.starts, self.imports = [], [], {}, [], []
        self.chain_fmt = None; o = 32; fstarts = symtab = dysym = fixups = exports = None
        for _ in range(ncmds):
            cmd, sz = U("<II", data, o)
            if cmd == 0x19:
                name = data[o + 8:o + 24].rstrip(b"\0").decode(); va, vs, fo, fs = U("<QQQQ", data, o + 24); ns = U("<I", data, o + 64)[0]
                self.segs.append((name, va, vs, fo, fs))
                for k in range(ns):
                    s = o + 72 + 80 * k
                    sn = data[s:s + 16].rstrip(b"\0").decode(); a, z, so = U("<QQI", data, s + 32); fl, r1, r2 = U("<III", data, s + 64)
                    self.sects.append({"seg": name, "name": sn, "addr": a, "size": z, "off": so, "flags": fl, "r1": r1, "r2": r2})
            elif cmd == 0x2: symtab = U("<IIII", data, o + 8)
            elif cmd == 0xB: dysym = U("<18I", data, o + 8)
            elif cmd == 0x26: fstarts = U("<II", data, o + 8)
            elif cmd == 0x80000034: fixups = U("<II", data, o + 8)
            elif cmd == 0x80000033: exports = U("<II", data, o + 8)
            elif cmd in (0x22, 0x80000022): exports = U("<II", data, o + 40)  # LC_DYLD_INFO(_ONLY): export trie
            o += sz
        self.base = next((s[1] for s in self.segs if s[0] == "__TEXT"), 0)
        self.sects.sort(key=lambda s: s["addr"]); self._sa = [s["addr"] for s in self.sects]
        self.text = next((s for s in self.sects if s["seg"] == "__TEXT" and s["name"] == "__text"), None)
        if symtab:
            so, ns, stro, _ = symtab
            for i in range(ns):
                sx, ty, sec, desc, val = U("<IBBHQ", data, so + 16 * i)
                if ty & 0xe0 or (ty & 0x0e) != 0x0e or not val: continue  # N_SECT only, no stabs
                nm = data[stro + sx:data.index(b"\0", stro + sx)].decode("utf-8", "replace")
                self.syms.setdefault(val, nm)
            self.nlist = (so, ns, stro)
        if exports and exports[1]: self._trie(data[exports[0]:exports[0] + exports[1]])
        if fstarts:
            a = self.base; p = fstarts[0]; e = p + fstarts[1]
            while p < e:
                v = 0; sh = 0
                while True:
                    b = data[p]; p += 1; v |= (b & 0x7f) << sh; sh += 7
                    if b < 0x80: break
                if v == 0: break
                a += v; self.starts.append(a)
        if self.text:
            t0, t1 = self.text["addr"], self.text["addr"] + self.text["size"]
            self.starts = sorted(set([a for a in self.starts if t0 <= a < t1] + [a for a in self.syms if t0 <= a < t1] + [t0]))
        if fixups: self._chained(data[fixups[0]:fixups[0] + fixups[1]])
        self.stub_names = self._stubs(dysym)
        self._objc()

    def _trie(self, t):
        def walk(p, pre):
            v = 0; sh = 0
            while True:
                b = t[p]; p += 1; v |= (b & 0x7f) << sh; sh += 7
                if b < 0x80: break
            if v:
                q = p; fl = t[q]; q += 1
                if not fl & 0x18:
                    a = 0; sh = 0
                    while True:
                        b = t[q]; q += 1; a |= (b & 0x7f) << sh; sh += 7
                        if b < 0x80: break
                    self.syms.setdefault(self.base + a, pre)
            p += v; n = t[p]; p += 1
            for _ in range(n):
                e = t.index(b"\0", p); s = t[p:e].decode("utf-8", "replace"); p = e + 1
                o = 0; sh = 0
                while True:
                    b = t[p]; p += 1; o |= (b & 0x7f) << sh; sh += 7
                    if b < 0x80: break
                walk(o, pre + s)
        try: walk(0, "")
        except (IndexError, RecursionError): pass

    def _chained(self, f):
        """Import names of LC_DYLD_CHAINED_FIXUPS (the targets a bind pointer's ordinal refers to) and the pointer format."""
        _, so, io, sym, cnt, ifmt, sfmt = U("<IIIIIII", f, 0)
        for i in range(cnt):
            if ifmt == 1: nm = U("<I", f, io + 4 * i)[0] >> 9
            elif ifmt == 2: nm = U("<I", f, io + 8 * i)[0] >> 9
            else: nm = U("<Q", f, io + 16 * i)[0] >> 32
            e = f.index(b"\0", sym + nm); self.imports.append(f[sym + nm:e].decode("utf-8", "replace"))
        segc = U("<I", f, so)[0]
        for i in range(segc):
            oo = U("<I", f, so + 4 + 4 * i)[0]
            if oo: self.chain_fmt = U("<H", f, so + oo + 6)[0]; break

    def ptr(self, raw):
        """Decode an on-disk 64-bit pointer: ('addr', vmaddr) or ('bind', import name) or (None, raw)."""
        fmt = self.chain_fmt
        if fmt is None: return ("addr", raw) if raw else (None, 0)
        if fmt in (1, 9, 12):  # arm64e
            auth, bind = raw >> 63 & 1, raw >> 62 & 1
            if bind:
                o = raw & (0xffffff if fmt == 12 else 0xffff)
                return ("bind", self.imports[o]) if o < len(self.imports) else (None, raw)
            if auth: return ("addr", self.base + (raw & 0xffffffff))
            t = raw & ((1 << 43) - 1); return ("addr", t if fmt == 1 else self.base + t)
        if raw >> 63:
            o = raw & 0xffffff; return ("bind", self.imports[o]) if o < len(self.imports) else (None, raw)
        t = raw & ((1 << 36) - 1); return ("addr", t if fmt == 2 else self.base + t)

    def sect_at(self, a):
        i = bisect.bisect_right(self._sa, a) - 1
        if i >= 0 and a < self.sects[i]["addr"] + max(self.sects[i]["size"], 1): return self.sects[i]
        return None

    def read(self, a, n):
        s = self.sect_at(a)
        if s is None or s["flags"] & 0xff in (1, 0xc, 0x12): return None  # zerofill
        o = s["off"] + a - s["addr"]; return self.d[o:o + n]

    def cstr(self, a, cap=200):
        b = self.read(a, cap)
        if b is None: return None
        return b.split(b"\0", 1)[0].decode("utf-8", "replace")

    def _stubs(self, dysym):
        """Address of each __stubs / __auth_stubs entry -> imported symbol (indirect symbol table)."""
        out = {}
        if not dysym or not hasattr(self, "nlist"): return out
        so, ns, stro = self.nlist; ind, nind = dysym[12], dysym[13]
        for s in self.sects:
            t = s["flags"] & 0xff
            if t not in (6, 7, 8): continue  # non-lazy pointers, lazy pointers, stubs
            es = s["r2"] if t == 8 else 8
            if not es: continue
            for k in range(s["size"] // es):
                j = s["r1"] + k
                if j >= nind: break
                si = U("<I", self.d, ind + 4 * j)[0]
                if si & 0xC0000000 or si >= ns: continue
                sx = U("<I", self.d, so + 16 * si)[0]
                out[s["addr"] + k * es] = self.d[stro + sx:self.d.index(b"\0", stro + sx)].decode("utf-8", "replace")
        return out

    def _objc(self):
        """-[Class sel] / +[Class sel] for every method of __objc_classlist and __objc_catlist (relative and pointer method lists)."""
        self.methods = {}
        def p64(a):
            b = self.read(a, 8); return self.ptr(U("<Q", b)[0]) if b and len(b) == 8 else (None, 0)
        def mlist(a, cls, plus):
            b = self.read(a, 8)
            if not b or len(b) < 8: return
            ef, cnt = U("<II", b); es = ef & 0xfff; rel = ef & 0x80000000
            if cnt > 100000: return
            for i in range(cnt):
                e = a + 8 + i * es
                if rel:
                    nb = self.read(e, 12)
                    if not nb or len(nb) < 12: return
                    no, _, io = U("<iii", nb)
                    k, sa = p64(e + no)  # name is an offset to a selref
                    sel = self.cstr(sa) if k == "addr" else None
                    imp = e + 8 + io
                else:
                    k, na = p64(e); sel = self.cstr(na) if k == "addr" else None
                    k2, imp = p64(e + 16)
                    if k2 != "addr": continue
                if sel is not None and imp: self.methods.setdefault(imp & ~3, f"{'+' if plus else '-'}[{cls} {sel}]")
        def ro_of(ca):
            k, ro = p64(ca + 32); return ro & ~7 if k == "addr" else None
        for s in self.sects:
            if s["name"] in ("__objc_classlist", "__objc_catlist") and s["seg"].startswith("__DATA"):
                for i in range(s["size"] // 8):
                    k, ca = p64(s["addr"] + 8 * i)
                    if k != "addr": continue
                    try:
                        if s["name"] == "__objc_classlist":
                            ro = ro_of(ca)
                            if ro is None: continue
                            k, na = p64(ro + 24); cls = self.cstr(na) if k == "addr" else "?"
                            k, ml = p64(ro + 32)
                            if k == "addr" and ml: mlist(ml, cls, False)
                            k, meta = p64(ca)
                            if k == "addr" and (mro := ro_of(meta)):
                                k, ml = p64(mro + 32)
                                if k == "addr" and ml: mlist(ml, cls, True)
                        else:
                            k, na = p64(ca); nm = self.cstr(na) if k == "addr" else "?"
                            k, c = p64(ca + 8); base = (self.syms.get(c, "?").removeprefix("_OBJC_CLASS_$_") if k == "addr" else c if k == "bind" else "?").removeprefix("_OBJC_CLASS_$_")
                            for off, plus in ((16, False), (24, True)):
                                k, ml = p64(ca + off)
                                if k == "addr" and ml: mlist(ml, f"{base}({nm})", plus)
                    except (struct.error, TypeError, ValueError): continue

    def functions(self):
        """[(name, start, end)] over __text; unnamed starts are `<previous name>+N`; duplicate names get #2, #3."""
        if not self.text: return []
        t1 = self.text["addr"] + self.text["size"]; out = []; last, k = "__text", 0; seen = {}
        for i, a in enumerate(self.starts):
            nm = self.syms.get(a) or self.methods.get(a)
            if nm: last, k = nm, 0
            else: k += 1; nm = f"{last}+{k}"
            if nm in seen: seen[nm] += 1; nm = f"{nm}#{seen[nm]}"
            else: seen[nm] = 1
            out.append((nm, a, self.starts[i + 1] if i + 1 < len(self.starts) else t1))
        return out


def dyld_macho(dmg, install):
    """A dylib of the dyld shared cache as a small Mach-O: its __text, LC_FUNCTION_STARTS and the exported names (enough for functions() and the disassembly)."""
    import dyldcache
    c = dyldcache.Cache(dmg)
    txt = c.a.lookup  # noqa: F841 (keeps the APFS object alive)
    mp = None
    for nm in sorted(n for (p, n) in c.a.drec if p == c.a.lookup(c.D) and n.endswith(".map")):
        f = dyldcache.CFile(c.a, c.D + nm); mp = f.read(0, f.size).decode("utf-8", "replace"); break
    if mp is None: return None
    m = re.search(r"^" + re.escape(install) + r"\n\s*__TEXT\s+0x([0-9A-F]+) -> 0x([0-9A-F]+)", mp, re.M)
    if not m: return None
    ta, te = int(m.group(1), 16), int(m.group(2), 16); hdr = c.read(ta, 0x8000)
    real = MachO.__new__(MachO); real.d = hdr
    ncmds = U("<I", hdr, 16)[0]; o = 32; text = fst = exp = None; le = None
    for _ in range(ncmds):
        cmd, sz = U("<II", hdr, o)
        if cmd == 0x19:
            nm = hdr[o + 8:o + 24].rstrip(b"\0").decode(); va, vs, fo, fs = U("<QQQQ", hdr, o + 24)
            if nm == "__LINKEDIT": le = (va, fo)
            for k in range(U("<I", hdr, o + 64)[0]):
                s = o + 72 + 80 * k
                if hdr[s:s + 16].rstrip(b"\0") == b"__text": text = U("<QQ", hdr, s + 32)
        elif cmd == 0x26: fst = U("<II", hdr, o + 8)
        elif cmd == 0x80000033: exp = U("<II", hdr, o + 8)
        elif cmd in (0x22, 0x80000022): exp = U("<II", hdr, o + 40)
        o += sz
    if not text or not le: return None
    code = c.read(text[0], text[1])
    lin = lambda off, n: c.read(le[0] + off - le[1], n)
    starts = []
    if fst:
        b = lin(*fst); a = ta; p = 0
        while p < len(b):
            v = sh = 0
            while True:
                x = b[p]; p += 1; v |= (x & 0x7f) << sh; sh += 7
                if x < 0x80: break
            if v == 0: break
            a += v; starts.append(a)
    names = {}
    if exp:
        fake = MachO.__new__(MachO); fake.syms = {}; fake.base = ta; fake._trie(lin(*exp)); names = fake.syms
    return build_macho(text[0], code, starts, names)


def build_macho(addr, code, starts, names):
    """Minimal arm64 MH_BUNDLE (no LC_ID_DYLIB needed): __TEXT,__text at `addr`, LC_FUNCTION_STARTS and an nlist symbol table."""
    syms = sorted((a, n) for a, n in names.items() if addr <= a < addr + len(code))
    strtab = b"\0" + b"".join(n.encode() + b"\0" for _, n in syms)
    hdr_sz = 32 + (72 + 80) + 16 + 24
    text_off = (hdr_sz + 0xfff) & ~0xfff
    fs = bytearray(); prev = addr - (text_off)  # deltas from the __TEXT vmaddr (= addr - text_off)
    for a in sorted(set(starts)):
        if not addr <= a < addr + len(code): continue
        v = a - prev; prev = a
        while True:
            b = v & 0x7f; v >>= 7; fs.append(b | (0x80 if v else 0))
            if not v: break
    fs += b"\0"; fs += b"\0" * (-len(fs) % 8)
    fs_off = text_off + len(code) + (-len(code) % 8); sym_off = fs_off + len(fs); str_off = sym_off + 16 * len(syms)
    out = bytearray(struct.pack("<IiiIIIII", 0xFEEDFACF, CPU_ARM64, 0, 8, 3, hdr_sz - 32, 0, 0))
    out += struct.pack("<II16sQQQQiiII", 0x19, 72 + 80, b"__TEXT", addr - text_off, text_off + len(code), 0, text_off + len(code), 5, 5, 1, 0)
    out += struct.pack("<16s16sQQIIIIIIII", b"__text", b"__TEXT", addr, len(code), text_off, 2, 0, 0, 0x80000400, 0, 0, 0)
    out += struct.pack("<IIII", 0x26, 16, fs_off, len(fs))
    out += struct.pack("<IIIIII", 0x2, 24, sym_off, len(syms), str_off, len(strtab))
    out += b"\0" * (text_off - len(out)); out += code; out += b"\0" * (fs_off - len(out)); out += fs
    si = 1
    for a, n in syms:
        out += struct.pack("<IBBHQ", si, 0x0f, 1, 0, a); si += len(n.encode()) + 1
    out += strtab
    return bytes(out)


# ---------------------------------------------------------------- disassembly and normalisation

LINE = re.compile(r"^\s*([0-9a-f]+):\s+(?:[0-9a-f]{8}\s+)?(\S+)\s*(.*)$")
HEX = re.compile(r"0x[0-9a-f]+")
BUILD_ROOT = re.compile(r"/AppleInternal/Library/BuildRoots/[^/\"]+/Library/Caches/com\.apple\.xbs/TemporaryDirectory\.[^/\"]+/")  # 4.INIX-606: differs per build
BUILD_ROOT_B = re.compile(BUILD_ROOT.pattern.replace('\\"', "").encode())
ANON = re.compile(r"\+\d+(#\d+)?$")  # `<previous name>+N`: a function start without a name of its own
LITERAL_SECTS = {"__const", "__literal4", "__literal8", "__literal16", "__ustring"}


def objdump(path, start, stop):
    if stop <= start: return ""  # an empty text range (a plug-in without code of its own)
    r = subprocess.run([OBJDUMP, "-d", "--no-show-raw-insn", "--print-imm-hex", "--triple=arm64-apple-macos",
                        "--mattr=+v8.5a,+fp-armv8,+neon,+crypto,+fullfp16,+pauth,+bf16,+i8mm,+sme,+sme2",
                        f"--start-address=0x{start:x}", f"--stop-address=0x{stop:x}", path], capture_output=True, text=True, timeout=1800)
    if r.returncode: raise RuntimeError(f"llvm-objdump failed on {path}: {r.stderr[-400:]}")
    return r.stdout


class Normaliser:
    def __init__(self, m):
        self.m = m; self.fn = {a: n for n, a, _ in m.functions()}
        self.objc_stubs = {s["addr"]: s for s in m.sects if s["name"] == "__objc_stubs"}

    def target(self, a):
        """What address `a` stands for, independent of layout."""
        m = self.m
        if a in self.fn: return self.fn[a]
        if a in m.stub_names: return "stub:" + m.stub_names[a]
        s = m.sect_at(a)
        if s is None: return "?"
        n = s["name"]
        if n == "__objc_stubs":
            return "objc_msgSend$" + (self.objc_stub_sel(a) or "?")
        if n in ("__stubs", "__auth_stubs"): return "stub:" + m.stub_names.get(a, "?")
        if n in ("__cstring", "__objc_methname", "__objc_classname", "__objc_methtype", "__oslogstring", "__swift5_reflstr"):
            return "str:" + json.dumps(m.cstr(a))
        if n == "__cfstring":
            b = m.read(a + 16, 8)
            if b:
                k, v = m.ptr(U("<Q", b)[0])
                if k == "addr": return "cfstr:" + json.dumps(m.cstr(v))
        if n in ("__objc_selrefs", "__got", "__auth_got", "__objc_classrefs", "__objc_superrefs", "__la_symbol_ptr", "__nl_symbol_ptr", "__const", "__auth_ptr", "__objc_protorefs") and a % 8 == 0 and s["seg"] != "__TEXT":
            b = m.read(a, 8)
            if b and len(b) == 8:
                k, v = m.ptr(U("<Q", b)[0])
                if k == "bind": return f"{n}:{v}"
                if k == "addr":
                    if n == "__objc_selrefs": return "sel:" + str(m.cstr(v))
                    if a in m.stub_names: return f"{n}:{m.stub_names[a]}"
                    return f"{n}->" + self.named(v)
        if a in m.syms: return "sym:" + m.syms[a]
        if n in LITERAL_SECTS and s["seg"] == "__TEXT":
            b = m.read(a, 16); return f"{n}:{b.hex() if b else '?'}"
        return f"{s['seg']},{n}"

    def named(self, v):
        if v in self.fn: return self.fn[v]
        if v in self.m.syms: return self.m.syms[v]
        s = self.m.sect_at(v)
        if s and s["name"] in ("__cstring", "__objc_methname", "__objc_classname"): return "str:" + json.dumps(self.m.cstr(v))
        return f"{s['seg']},{s['name']}" if s else "?"

    def objc_stub_sel(self, a):
        """An __objc_stubs entry is adrp x1, selref@PAGE; ldr x1, [x1, selref@PAGEOFF]; ... -> the selector."""
        b = self.m.read(a, 8)
        if not b or len(b) < 8: return None
        i0, i1 = U("<II", b)
        if i0 & 0x9f000000 != 0x90000000 or i1 & 0xffc00000 != 0xf9400000: return None
        imm = ((i0 >> 29) & 3) | ((i0 >> 5) & 0x7ffff) << 2
        if imm & (1 << 20): imm -= 1 << 21
        ref = (a & ~0xfff) + (imm << 12) + ((i1 >> 10) & 0xfff) * 8
        rb = self.m.read(ref, 8)
        if not rb: return None
        k, v = self.m.ptr(U("<Q", rb)[0])
        return self.m.cstr(v) if k == "addr" else None

    def listing(self, text, ranges):
        """objdump text -> {name: [normalised lines]} for the functions in `ranges` [(name, start, end)]."""
        starts = [r[1] for r in ranges]; out = {r[0]: [] for r in ranges}; cur = None; pages = {}
        for ln in text.splitlines():
            mm = LINE.match(ln)
            if not mm: continue
            a = int(mm.group(1), 16); op, ops = mm.group(2), mm.group(3)
            i = bisect.bisect_right(starts, a) - 1
            if i < 0 or a >= ranges[i][2]: continue
            if cur != i: cur = i; pages = {}
            f0, f1 = ranges[i][1], ranges[i][2]
            ops = ops.split("//")[0].strip()
            ops = re.sub(r"\s*<[^>]*>", "", ops)
            regs = re.findall(r"\b[xw](\d+|sp)\b", ops)
            if op == "adrp" and regs:
                pages[regs[0]] = int(HEX.findall(ops)[-1], 16); out[ranges[i][0]].append(f"adrp x{regs[0]}, PAGE"); continue
            mb = re.match(r"\[?([xw])(\d+)", ops.split(",", 1)[1].strip()) if "," in ops else None
            src = None
            if op in ("add",) and len(regs) >= 2 and regs[1] in pages:
                im = HEX.findall(ops); src = pages[regs[1]] + (int(im[-1], 16) if im else 0)
                if regs[0] != regs[1]: pass
                ops = f"{('x' + regs[0])}, -> {self.target(src)}"
            elif re.match(r"^(ldr|ldrb|ldrh|ldrsw|ldrsb|ldrsh|str|strb|strh|ldp|stp|ldur|stur|prfm|ld1|st1|ldar|ldapr)", op) and "[" in ops:
                mm2 = re.search(r"\[x(\d+|sp)(?:,\s*#(-?0x[0-9a-f]+|-?\d+))?\]", ops)
                if mm2 and mm2.group(1) in pages and not ops.rstrip().endswith("!"):
                    off = int(mm2.group(2), 0) if mm2.group(2) else 0; src = pages[mm2.group(1)] + off
                    ops = ops[:mm2.start()] + "[-> " + self.target(src) + "]" + ops[mm2.end():]
            elif op in ("b", "bl") or re.match(r"^(b\.|cbn?z|tbn?z|bc\.)", op) or op in ("adr", "ldr", "ldrsw", "prfm") and HEX.search(ops) and "[" not in ops:
                hs = HEX.findall(ops)
                if hs:
                    t = int(hs[-1], 16)
                    rep = f"L{t - f0:+#x}" if f0 <= t < f1 and op not in ("adr", "ldr", "ldrsw", "prfm") else self.target(t)
                    k = ops.rfind(hs[-1]); ops = ops[:k] + rep + ops[k + len(hs[-1]):]
            # a register written by anything but adrp no longer holds a page
            if regs and op not in ("str", "strb", "strh", "stp", "stur", "cmp", "cmn", "tst", "st1", "prfm") and not op.startswith(("b", "cb", "tb")):
                pages.pop(regs[0], None)
            out[ranges[i][0]].append(f"{op} {ops}".strip())
        return out


def analyse(path, want=None):
    """{name: sha256 of the normalised listing} for every function of `path` (or only `want`), plus the listings when asked."""
    m = MachO(open(path, "rb").read())
    fns = m.functions()
    if want is not None: fns = [f for f in fns if f[0] in want]
    if not fns: return m, {}, {}
    # thin slice for llvm-objdump (it would otherwise pick the host-ish slice of a universal file)
    with tempfile.TemporaryDirectory() as td:
        p = path
        if m.d is not None and U(">I", open(path, "rb").read(4))[0] in (0xCAFEBABE, 0xCAFEBABF):
            p = os.path.join(td, "slice"); open(p, "wb").write(m.d)
        nz = Normaliser(m); lst = {}
        # chunks of about 4 MB of code, disassembled in parallel
        chunks, cur, size = [], [], 0
        for f in fns:
            cur.append(f); size += f[2] - f[1]
            if size > (4 << 20): chunks.append(cur); cur, size = [], 0
        if cur: chunks.append(cur)
        def run(ch):
            return nz.listing(objdump(p, ch[0][1], ch[-1][2]), ch)
        with ThreadPoolExecutor(max_workers=min(16, len(chunks))) as ex:
            for part in ex.map(run, chunks): lst.update(part)
    h = {n: hashlib.sha256("\n".join(v).encode()).hexdigest()[:16] for n, v in lst.items()}
    return m, h, lst


def compare(old, new, functions=True):
    """Report for one binary (paths may be None when the file is absent in a release)."""
    if old is None and new is None: return {"status": "missing"}
    if old is None: return {"status": "new", "new_sha256": sha(new)}
    if new is None: return {"status": "removed", "old_sha256": sha(old)}
    r = {"old_sha256": sha(old), "new_sha256": sha(new)}
    if r["old_sha256"] == r["new_sha256"]: r["status"] = "unchanged"; return r
    r["status"] = "changed"
    if not functions: return r
    mo, ho, lo = analyse(old); mn, hn, ln = analyse(new)
    # a function without a name of its own is called `<previous name>+N`, so an insertion renames all that follow it: pair those by their listing first (a moved, renamed body is unchanged)
    po, pn = {}, {}
    for n, h in ho.items():
        if ANON.search(n): po.setdefault(h, []).append(n)
    for n, h in hn.items():
        if ANON.search(n): pn.setdefault(h, []).append(n)
    paired_o, paired_n = set(), set()
    for h in set(po) & set(pn):
        for a, b in zip(sorted(po[h]), sorted(pn[h])): paired_o.add(a); paired_n.add(b)
    rho = {n: h for n, h in ho.items() if n not in paired_o}; rhn = {n: h for n, h in hn.items() if n not in paired_n}
    added = sorted(set(rhn) - set(rho)); removed = sorted(set(rho) - set(rhn))
    changed = sorted(n for n in set(rho) & set(rhn) if rho[n] != rhn[n])
    # 4.INIX-606: a listing that differs only in Apple's build directory (the __FILE__ of an assertion, `/AppleInternal/Library/BuildRoots/<id>/.../TemporaryDirectory.<id>/`) is the same code
    root_only = [n for n in changed if [BUILD_ROOT.sub("<buildroot>/", x) for x in lo[n]] == [BUILD_ROOT.sub("<buildroot>/", x) for x in ln[n]]]
    if root_only:
        r["build_root_only"] = root_only; ro = set(root_only); changed = [n for n in changed if n not in ro]
    r["functions"] = {"old": len(ho), "new": len(hn), "unchanged": len(set(rho) & set(rhn)) - len(changed) - len(root_only) + len(paired_o), "changed": len(changed), "build_root_only": len(root_only), "added": len(added), "removed": len(removed),
                      "named_old": sum(1 for n in ho if not ANON.search(n)), "named_new": sum(1 for n in hn if not ANON.search(n))}
    r["changed"], r["added"], r["removed"] = changed, added, removed
    if r["functions"]["changed"] == r["functions"]["added"] == r["functions"]["removed"] == 0: r["status"] = "relinked"; r["note"] = "bytes differ but every function's normalised listing is equal (layout, data or signature only" + (", and Apple's build directory in assertion paths)" if root_only else ")")
    return r


def sha(p): return hashlib.sha256(open(p, "rb").read()).hexdigest()


def demangle_names(names):
    """C++ names through llvm-cxxfilt (when present), kept next to the raw symbol."""
    cx = [n for n in names if n.lstrip("_").startswith("Z")]
    if not cx: return {}
    try:
        r = subprocess.run([os.environ.get("LLVM_CXXFILT", "llvm-cxxfilt"), "-n"], input="\n".join(n[1:] if n.startswith("__Z") else n for n in cx), capture_output=True, text=True, timeout=300)
        return {a: b for a, b in zip(cx, r.stdout.splitlines()) if a != b}
    except (OSError, subprocess.TimeoutExpired): return {}


def tool_report(tool, old, new, xo, xn, base, functions=True):
    """xo / xn: extract() results of the two releases (paths relative to `base`)."""
    rows = {}; files = sorted(set(xo["tools"][tool]) | set(xn["tools"][tool]))
    for f in files:
        a, b = xo["tools"][tool].get(f, {}), xn["tools"][tool].get(f, {})
        pa = os.path.join(base, a["file"]) if "file" in a else None; pb = os.path.join(base, b["file"]) if "file" in b else None
        rows[f] = compare(pa, pb, functions)
        if pa or pb: rows[f]["path"] = (b or a).get("path", f)
    sts = {r["status"] for r in rows.values()}
    if sts <= {"missing", "new"} and "new" in sts: st = "new"
    elif sts <= {"missing", "removed"} and "removed" in sts: st = "removed"
    elif sts == {"missing"}: st = "missing"
    elif sts <= {"unchanged", "missing"}: st = "unchanged"            # every binary has the same bytes
    elif sts <= {"unchanged", "relinked", "missing"}: st = "relinked"   # other bytes, but every function's normalised listing is equal: the fitted behaviour holds
    else: st = "changed"
    names = [n for r in rows.values() for k in ("changed", "added", "removed") for n in r.get(k, [])]
    dm = demangle_names(names)
    return {"tool": tool, "status": st, "old": {k: xo.get(k) for k in ("release", "xcode", "image", "app")}, "new": {k: xn.get(k) for k in ("release", "xcode", "image", "app")},
            "summary": {f: {k: r.get(k) for k in ("status", "functions", "note") if r.get(k) is not None} for f, r in rows.items()},
            "binaries": rows, "demangled": dm, "method": "scripts/sdk/refit.py (4.INIX-587)", "objdump": objdump_version()}


def same_bytes(old, new):
    """4.INIX-606: two thin Mach-O files of equal size, compared byte by byte with Apple's build directory replaced by a mask of the same length. Returns the sha256 of both, the build directories
    and where the remaining differing bytes are: `identical_but_root` is True when they are all in LC_UUID and the code signature, so the two files are the same program whatever the input."""
    a, b = open(old, "rb").read(), open(new, "rb").read(); ra, rb = sorted(set(BUILD_ROOT_B.findall(a))), sorted(set(BUILD_ROOT_B.findall(b)))
    r = {"old_sha256": hashlib.sha256(a).hexdigest(), "new_sha256": hashlib.sha256(b).hexdigest(), "old_size": len(a), "new_size": len(b), "old_build_root": [x.decode() for x in ra], "new_build_root": [x.decode() for x in rb]}
    if len(a) != len(b) or [len(x) for x in ra] != [len(x) for x in rb]: r["identical_but_root"] = False; return r
    r["bytes_differing_raw"] = sum(x != y for x, y in zip(a, b))
    ma = BUILD_ROOT_B.sub(lambda m: b"#" * len(m.group(0)), a); mb = BUILD_ROOT_B.sub(lambda m: b"#" * len(m.group(0)), b)
    ranges = []; n, = U("<I", a, 16); p = 32
    for _ in range(n):
        cmd, sz = U("<II", a, p)
        if cmd == 0x1b: ranges.append(("LC_UUID", p + 8, p + 24))
        elif cmd == 0x1d: o, l = U("<II", a, p + 8); ranges.append(("LC_CODE_SIGNATURE", o, o + l))
        p += sz
    where = {}
    for i, (x, y) in enumerate(zip(ma, mb)):
        if x != y:
            k = next((nm for nm, lo, hi in ranges if lo <= i < hi), "other"); where[k] = where.get(k, 0) + 1
    r["bytes_differing_masked"] = where; r["identical_but_root"] = "other" not in where
    return r


def compact(rdir, tools, sample=40):
    """4.INIX-606: the committed form of a `diff` report directory (one TOOL.json per tool): status, hashes and counts per binary, the changed functions in full when there are
    at most `sample` of them (else the first `sample`), and for TextureConverter the PixelBuffer functions that were added or removed (the 27 feature signal)."""
    out = {"tools": {}}
    for t in tools:
        r = json.load(open(os.path.join(rdir, f"{t}.json")))
        for side in ("old", "new"):
            x = r[side]; out[side] = f"{x['release']} ({(x.get('xcode') or {}).get('ProductBuildVersion')}, {x['image'].split('@')[0]})"
        rows = {}
        for f, b in r["binaries"].items():
            c = {k: b[k] for k in ("status", "old_sha256", "new_sha256", "functions", "note") if k in b}
            ch = b.get("changed", [])
            if "functions" in b: c["changed" if len(ch) <= sample else "changed_sample"] = ch[:sample]
            if b.get("build_root_only"): c["build_root_only_sample"] = b["build_root_only"][:sample]
            if t == "TextureConverter" and "functions" in b:
                pa = [n for n in b.get("added", []) if n.startswith("__ZN11PixelBuffer")]; pr = [n for n in b.get("removed", []) if n.startswith("__ZN11PixelBuffer")]
                c.update(added_PixelBuffer=pa, n_added_PixelBuffer=len(pa), removed_PixelBuffer=len(pr))
            rows[f] = c
        out["tools"][t] = {"status": r["status"], "binaries": rows}
    out["method"] = "scripts/sdk/refit.py diff, then compact (4.INIX-587, 4.INIX-606)"; out["objdump"] = r.get("objdump")
    return out


def objdump_version():
    try: return subprocess.run([OBJDUMP, "--version"], capture_output=True, text=True, timeout=30).stdout.split("version", 1)[1].split()[0]
    except (OSError, IndexError, subprocess.TimeoutExpired): return None


def ensure(rel, tools, work):
    p = os.path.join(work, rel, "extract.json")
    have = json.load(open(p)) if os.path.exists(p) else {"tools": {}}
    miss = [t for t in tools if t not in have["tools"]]
    if miss:
        x = extract(rel, miss, work); have.update({k: v for k, v in x.items() if k != "tools"}); have["tools"].update(x["tools"])
        json.dump(have, open(p, "w"), indent=1, sort_keys=True)
    return have


# ---------------------------------------------------------------- self-test


def _asm(words): return b"".join(struct.pack("<I", w) for w in words)


def gate_check():
    """The committed result of the gate run (docs/research/artifacts/inix-587/refit-26.0-27.0.json, made by `diff` over the four tools of 4.INIX-587): the known changes between Xcode 26.0 and 27.0 must be there."""
    p = os.path.join(HERE, "..", "..", "docs", "research", "artifacts", "inix-587", "refit-26.0-27.0.json")
    if not os.path.exists(p): return
    g = json.load(open(p))["tools"]
    assert set(g) == {"TextureConverter", "actool", "ibtool", "momc"}, set(g)
    tc = g["TextureConverter"]["binaries"]["Developer/usr/bin/TextureConverter"]
    assert tc["status"] == "changed" and tc["n_added_PixelBuffer"] >= 50 and tc["removed_PixelBuffer"] == 0 and any(n.startswith("__ZN11PixelBuffer") for n in tc["added_PixelBuffer"]), "TextureConverter: PixelBuffer is new in 27"
    assert g["actool"]["binaries"]["Frameworks/AssetCatalogAppleWatchFoundation.framework"]["status"] == "new", "AssetCatalogAppleWatchFoundation is new in 27"
    for t in g.values(): assert t["status"] == "changed"
    # 4.INIX-606: regenerated with nameless functions paired by listing. A row must add up, the framework with stripped functions dropped its false added and removed pairs, and a binary with no changed function is `relinked`, not `changed`.
    ibk = g["ibtool"]["binaries"]["PlugIns/IDEInterfaceBuilderKit.framework"]["functions"]
    assert (ibk["added"], ibk["removed"], ibk["changed"]) == (844, 280, 11657), ibk
    assert g["ibtool"]["binaries"]["PlugIns/IBCocoaBuildSupport.ideplugin"]["status"] == "relinked"
    for t in g.values():
        for b in t["binaries"].values():
            f = b.get("functions")
            if f: assert f["unchanged"] + f["changed"] + f["build_root_only"] + f["removed"] == f["old"] and f["unchanged"] + f["changed"] + f["build_root_only"] + f["added"] == f["new"], f
    # a real pair (4.INIX-587b): 27.0 against 27.1 is a rebuild of the same code. momc is function-unchanged, and so are most binaries of actool and ibtool; the few changed ones are named.
    q = os.path.join(HERE, "..", "..", "docs", "research", "artifacts", "inix-587", "refit-27.0-27.1.json")
    if os.path.exists(q):
        h = json.load(open(q))["tools"]
        assert all(t["status"] == "relinked" for t in h.values()), "27.1 is 27.0 rebuilt: no function changed in any of the four tools"
        assert all(b["functions"]["changed"] == b["functions"]["added"] == b["functions"]["removed"] == 0 for t in h.values() for b in t["binaries"].values())
        assert h["TextureConverter"]["binaries"]["Developer/usr/bin/TextureConverter"]["functions"]["build_root_only"] == 136   # 4.INIX-606: the 136 listed by 4.INIX-587b are assertion paths
        assert h["actool"]["binaries"]["Frameworks/AssetCatalogFoundation.framework"]["functions"]["build_root_only"] == 1 and h["actool"]["binaries"]["Frameworks/AssetCatalogKit.framework"]["functions"]["build_root_only"] == 2 and h["ibtool"]["binaries"]["PlugIns/IDEInterfaceBuilderKit.framework"]["functions"]["build_root_only"] == 3
        assert all(b["old_sha256"] != b["new_sha256"] for t in h.values() for b in t["binaries"].values()), "no binary is byte-identical between 27.0 and 27.1 (signatures differ)"
        y = os.path.join(HERE, "..", "..", "docs", "research", "artifacts", "inix-606", "texture-converter-27.0-27.1-bytes.json")
        if os.path.exists(y):
            k = json.load(open(y)); tb = h["TextureConverter"]["binaries"]["Developer/usr/bin/TextureConverter"]
            assert k["identical_but_root"] and set(k["bytes_differing_masked"]) == {"LC_UUID", "LC_CODE_SIGNATURE"} and (k["old_sha256"], k["new_sha256"]) == (tb["old_sha256"], tb["new_sha256"]), k
    # the dyld:/ path against the real shared cache (CoreUI of the 26.0 and 27.0 images)
    c = os.path.join(HERE, "..", "..", "docs", "research", "artifacts", "inix-587", "refit-coreui-26.0-27.0.json")
    if os.path.exists(c):
        u = json.load(open(c)); assert u["functions"]["old"] > 5000 and u["functions"]["new"] > 5000 and u["functions"]["unchanged"] > 3000 and u["functions"]["changed"] > 0 and any(n.startswith("_CUI") for n in u["changed_named_sample"] + u["added_named_sample"]), u["functions"]


def self_test():
    RET, NOP = 0xd65f03c0, 0xd503201f
    def bl(src, dst): return 0x94000000 | ((dst - src) >> 2) & 0x3ffffff
    A0 = 0x1000
    def image(extra_nop, body_b):
        # f0 calls f1; f1 is body_b; f2 is new only when extra_nop. Layout moves f1 when a function is inserted in front of it.
        fns = [("_f0", [None, RET])]
        if extra_nop: fns.append(("_fnew", [NOP, RET]))
        fns += [("_f1", body_b), ("_f2", [NOP, NOP, RET])]
        addrs, a = {}, A0
        for n, w in fns: addrs[n] = a; a += 4 * len(w)
        code = []
        for n, w in fns:
            for i, x in enumerate(w):
                code.append(bl(addrs[n] + 4 * i, addrs["_f1"]) if x is None else x)
        return build_macho(A0, _asm(code), list(addrs.values()), {v: k for k, v in addrs.items()})
    with tempfile.TemporaryDirectory() as td:
        def w(n, b):
            p = os.path.join(td, n); open(p, "wb").write(b); return p
        a = w("a", image(False, [NOP, RET])); b = w("b", image(True, [NOP, RET])); c = w("c", image(False, [0xd2800020, RET]))
        m = MachO(open(b, "rb").read())
        assert [f[0] for f in m.functions()] == ["_f0", "_fnew", "_f1", "_f2"], m.functions()
        _, h, lst = analyse(b)
        assert lst["_f0"][0] == "bl _f1", lst["_f0"]
        r = compare(a, b)  # a function inserted: f0 and f1 move, nothing but the insertion is reported
        assert r["status"] == "changed" and r["added"] == ["_fnew"] and r["changed"] == [] and r["removed"] == [], r
        r = compare(a, c)
        assert r["changed"] == ["_f1"] and r["added"] == [] and r["functions"]["unchanged"] == 2, r
        assert compare(a, a)["status"] == "unchanged" and compare(None, a)["status"] == "new" and compare(a, None)["status"] == "removed"
        # unnamed starts and the chained-fixup pointer decoder
        m2 = MachO(build_macho(A0, _asm([RET, RET, RET]), [A0, A0 + 4, A0 + 8], {A0: "_x"}))
        assert [f[0] for f in m2.functions()] == ["_x", "_x+1", "_x+2"]
        m2.chain_fmt, m2.base, m2.imports = 6, 0x100000000, ["_objc_msgSend"]
        assert m2.ptr(0x1234) == ("addr", 0x100001234) and m2.ptr((1 << 63) | 0) == ("bind", "_objc_msgSend")
        m2.chain_fmt = 1; assert m2.ptr((1 << 63) | 0x40) == ("addr", 0x100000040)
        # tool table: COMPONENTS entries resolve to bundle mains
        assert tool_files("TextureConverter") == ["Developer/usr/bin/TextureConverter"] and "Developer/usr/bin/actool" in tool_files("actool")
        assert bundle_main("Frameworks/X.framework")[0] == "Frameworks/X.framework/Versions/A/X"
        assert release_pin("26.0")["tag"] == "26" and release_pin("27.0")["app"] == "Xcode_27.app"
    gate_check()
    # 4.INIX-606: a file with another build directory and the same code is the same program; a changed byte outside it is not
    with tempfile.TemporaryDirectory() as td:
        root = "/AppleInternal/Library/BuildRoots/%s/Library/Caches/com.apple.xbs/TemporaryDirectory.%s/src/x.cpp\0"
        hdr = struct.pack("<IIIIIIII", 0xfeedfacf, 0x100000c, 0, 2, 0, 0, 0, 0)
        def w(n, b):
            p = os.path.join(td, n); open(p, "wb").write(b); return p
        pa, pb, pc = w("a", hdr + (root % ("4~aa", "ABC")).encode() + b"code"), w("b", hdr + (root % ("4~bb", "XYZ")).encode() + b"code"), w("c", hdr + (root % ("4~bb", "XYZ")).encode() + b"cOde")
        assert same_bytes(pa, pb)["identical_but_root"] and not same_bytes(pa, pc)["identical_but_root"]
        assert BUILD_ROOT.sub("<buildroot>/", root % ("4~aa", "ABC")) == BUILD_ROOT.sub("<buildroot>/", root % ("4~bb", "XYZ"))
    print("refit self-test: ok (insertion is not a change, body change found, names, pointers, tool table, the 26.0 to 27.0 gate, build directories)")


def main(a):
    kw = {}; flags = set(); pos = []
    i = 0
    while i < len(a):
        if a[i] in ("--functions", "--no-functions", "--keep-asm"): flags.add(a[i]); i += 1
        elif a[i].startswith("--"): kw[a[i]] = a[i + 1]; i += 2
        else: pos.append(a[i]); i += 1
    cmd = pos[0] if pos else None
    if cmd == "extract":
        tools = kw["--tool"].split(","); x = ensure(kw["--release"], tools, kw["--out"]); print(json.dumps({t: x["tools"][t] for t in tools}, indent=1))
    elif cmd == "diff":
        tools = kw["--tool"].split(","); work = kw["--work"]
        xo, xn = ensure(kw["--old"], tools, work), ensure(kw["--new"], tools, work)
        reps = [tool_report(t, kw["--old"], kw["--new"], xo, xn, work, "--no-functions" not in flags) for t in tools]
        out = kw.get("--out")
        for t, r in zip(tools, reps):
            p = out if len(tools) == 1 else os.path.join(out, f"{t}.json")
            if len(tools) > 1: os.makedirs(out, exist_ok=True)
            json.dump(r, open(p, "w"), indent=1, sort_keys=True)
            print(t, r["status"], json.dumps(r["summary"]))
    elif cmd == "bytes":
        r = same_bytes(pos[1], pos[2]); t = json.dumps(r, indent=1, sort_keys=True) + "\n"
        open(kw["--out"], "w").write(t) if "--out" in kw else print(t, end="")
    elif cmd == "compact":
        json.dump(compact(pos[1], kw.get("--tools", "TextureConverter,actool,ibtool,momc").split(",")), open(kw["--out"], "w"), indent=1, sort_keys=True); open(kw["--out"], "a").write("\n")
    elif cmd == "compare":
        r = compare(pos[1], pos[2]); s = json.dumps(r, indent=1, sort_keys=True)
        open(kw["--out"], "w").write(s) if "--out" in kw else print(s)
    elif cmd == "asm":
        _, _, lst = analyse(pos[1], {pos[2]}); print("\n".join(lst.get(pos[2], ["(no such function)"])))
    else: sys.exit(__doc__)


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test()
    else: main(sys.argv[1:])
