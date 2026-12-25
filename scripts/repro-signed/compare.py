#!/usr/bin/env python3
"""Byte-compare two build.py runs and attribute every difference (2.INIX-112).

  compare.py RUN_A RUN_B [--json FILE]      exit 0 when every output is identical, 1 otherwise (differences are explained, not hidden)
  compare.py --verdict RES_DIR             check the four-pass result of run.sh: exit 0 when the expectations below hold
  compare.py --verdict-apple RES_DIR       check the natural.json and pinned.json that compare.py wrote for the vm_apple.sh runs (8.INIX-218)
  compare.py --self-test

For each output file: equal or not. A differing Mach-O is split into slices; bytes outside the code signature are reported as such, the signature
SuperBlob is split into its blobs, and the CMS blob is decoded with `openssl cms -cmsout -print` and diffed line by line. A differing .ipa or .zip is
compared entry by entry (name, time, attributes, CRC). A differing .dmg is unwrapped to its raw image; each differing byte range is mapped to the
file whose contents it falls inside (or reported as image metadata).
"""
import difflib, hashlib, json, os, re, struct, subprocess, sys, zipfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bundle"))
from archive import dmg_read

def files(root):
    out = {}
    for dp, _, fn in os.walk(root):
        for n in fn:
            if not n.startswith("._"): out[os.path.relpath(os.path.join(dp, n), root)] = os.path.join(dp, n)
    return out

def ranges(a, b):
    """Maximal [start, end) ranges where a and b differ (a length difference counts as a range at the tail)."""
    r = []; n = min(len(a), len(b)); i = 0
    while i < n:
        if a[i] != b[i]:
            j = i
            while j < n and a[j] != b[j]: j += 1
            if r and i - r[-1][1] < 16: r[-1] = (r[-1][0], j)
            else: r.append((i, j))
            i = j
        else: i += 1
    if len(a) != len(b): r.append((n, max(len(a), len(b))))
    return r

def slices(d):
    if d[:4] == b"\xca\xfe\xba\xbe":
        n = struct.unpack(">I", d[4:8])[0]
        return [(struct.unpack(">II", d[8 + 20 * i + 8:8 + 20 * i + 16])) for i in range(n)]   # (offset, size)
    if d[:4] == b"\xcf\xfa\xed\xfe": return [(0, len(d))]
    return None

def signature(d, off, size):
    """(dataoff, datasize) of LC_CODE_SIGNATURE within the slice, or None."""
    nc = struct.unpack("<I", d[off + 16:off + 20])[0]; p = off + 32
    for _ in range(nc):
        c, s = struct.unpack("<II", d[p:p + 8])
        if c == 0x1D: return struct.unpack("<II", d[p + 8:p + 16])
        p += s
    return None

def blobs(sig):
    if struct.unpack(">I", sig[:4])[0] != 0xfade0cc0: return {}
    n = struct.unpack(">I", sig[8:12])[0]; ix = [struct.unpack(">II", sig[12 + 8 * i:20 + 8 * i]) for i in range(n)]
    ends = sorted(o for _, o in ix) + [struct.unpack(">I", sig[4:8])[0]]
    out = {}
    for t, o in ix: ln = struct.unpack(">I", sig[o + 4:o + 8])[0]; out[t] = sig[o:o + ln]
    return out

def cms_text(der):
    return subprocess.run(["openssl", "cms", "-cmsout", "-print", "-inform", "DER"], input=der, capture_output=True).stdout.decode(errors="replace").splitlines()

def classify_cms(ta, tb, cd_differs=False):
    """Label the difference of two decoded CMS blobs: signingTime attribute, signerInfo RSA signature value, the RFC 3161 token in unsignedAttrs, or UNEXPLAINED."""
    ua = lambda t: next(i for i, l in enumerate(t) if l.strip() == "unsignedAttrs:")
    ha, hb = ta[:ua(ta)], tb[:ua(tb)]; ka, kb = ta[ua(ta):], tb[ua(tb):]; out = []
    if len(ha) != len(hb): return [f"CMS text before unsignedAttrs has {len(ha)} vs {len(hb)} lines (UNEXPLAINED)"]
    si = next(i for i, l in enumerate(ha) if l.strip() == "signerInfos:"); sig = next(i for i in range(si, len(ha)) if ha[i].strip() == "signature:")
    st = next(i for i, l in enumerate(ha) if "signingTime" in l); cnt = {}
    for i, (x, y) in enumerate(zip(ha, hb)):
        if x != y:
            k = "signingTime attribute" if st < i <= st + 3 else "signerInfo signature value (RSA over the signed attributes)" if i > sig else "CodeDirectory digest attributes (messageDigest, cdhashes: follow the differing CodeDirectory)" if cd_differs and i <= sig else "UNEXPLAINED"
            cnt[k] = cnt.get(k, 0) + 1
    if cnt: out.append(f"differing CMS lines before unsignedAttrs: {cnt}")
    t = [(x.strip(), y.strip()) for x, y in zip(ha, hb) if "UTCTIME" in x and x != y]
    if t: out.append(f"signing times {t[0][0]} / {t[0][1]}")
    if ka != kb: out.append(f"unsignedAttrs (RFC 3161 time-stamp token: TSTInfo serial, genTime and nonce, TSA signed attributes and signature) differs: {len(ka)} vs {len(kb)} lines")
    return out or ["CMS text identical"]


LC = {0x1B: "LC_UUID", 0x19: "LC_SEGMENT_64", 0x2: "LC_SYMTAB", 0x1D: "LC_CODE_SIGNATURE", 0xB: "LC_DYSYMTAB", 0x32: "LC_BUILD_VERSION", 0x26: "LC_FUNCTION_STARTS", 0x29: "LC_DATA_IN_CODE", 0x80000028: "LC_MAIN", 0xC: "LC_LOAD_DYLIB", 0x80000034: "LC_DYLD_CHAINED_FIXUPS", 0x80000033: "LC_DYLD_EXPORTS_TRIE"}

def macho_regions(d, off):
    """[(start, end, label)] inside a thin 64-bit Mach-O at `off`: load commands, sections, symbol table (nlist entries, string table)."""
    nc = struct.unpack("<I", d[off + 16:off + 20])[0]; p = off + 32; out = [(off, p, "mach_header")]
    for _ in range(nc):
        c, sz = struct.unpack("<II", d[p:p + 8]); out.append((p, p + sz, LC.get(c, hex(c))))
        if c == 0x19:
            nm = d[p + 8:p + 24].rstrip(b"\0").decode(); nsec = struct.unpack("<I", d[p + 64:p + 68])[0]
            for i in range(nsec):
                q = p + 72 + 80 * i; sn = d[q:q + 16].rstrip(b"\0").decode(); so = struct.unpack("<I", d[q + 48:q + 52])[0]; sl = struct.unpack("<Q", d[q + 40:q + 48])[0]
                if so: out.append((off + so, off + so + sl, f"section {nm},{sn}"))
        if c == 2:
            so, ns, sto, sts = struct.unpack("<IIII", d[p + 8:p + 24]); out.append((off + sto, off + sto + sts, "string table"))
            for i in range(ns):
                q = off + so + 16 * i; t = d[q + 4]; out.append((q, q + 16, "nlist N_OSO (object file path, mtime)" if t == 0x66 else "nlist stab" if t & 0xE0 else "nlist"))
        p += sz
    return out

def label_ranges(regions, rs):
    """Count the differing ranges per region label (the innermost, i.e. last listed, region that contains the start)."""
    cnt = {}
    for s, e in rs:
        lab = next((l for a, b, l in reversed(regions) if a <= s < b), "unmapped")
        cnt[lab] = cnt.get(lab, 0) + 1
    return cnt

def explain_macho(a, b):
    out = []
    sa, sb = slices(a), slices(b)
    if sa is None or sb is None or len(sa) != len(sb): return None
    for i, ((oa, za), (ob, zb)) in enumerate(zip(sa, sb)):
        ga, gb = signature(a, oa, za), signature(b, ob, zb)
        if not ga or not gb:
            out.append(f"slice {i}: no code signature; differs: {bool(a[oa:oa+za] != b[ob:ob+zb])}")
            if za == zb and a[oa:oa + za] != b[ob:ob + zb]: out.append(f"  differing ranges by region: {label_ranges(macho_regions(a, oa), [(x + oa, y + oa) for x, y in ranges(a[oa:oa + za], b[ob:ob + zb])])}")
            continue
        pre_a, pre_b = a[oa:oa + ga[0]], b[ob:ob + gb[0]]
        out.append(f"slice {i}: bytes before the signature {'identical' if pre_a == pre_b else 'DIFFER'} ({len(pre_a)} bytes)")
        if pre_a != pre_b and len(pre_a) == len(pre_b): out.append(f"  differing ranges by region: {label_ranges(macho_regions(a, oa), [(x + oa, y + oa) for x, y in ranges(pre_a, pre_b)])}")
        ba, bb = blobs(a[oa + ga[0]:oa + ga[0] + ga[1]]), blobs(b[ob + gb[0]:ob + gb[0] + gb[1]])
        for t in sorted(set(ba) | set(bb)):
            name = {0: "CodeDirectory", 2: "Requirements", 5: "Entitlements", 7: "DER entitlements", 0x1000: "alternate CodeDirectory (SHA-256)", 0x10000: "CMS signature"}.get(t, hex(t))
            if ba.get(t) == bb.get(t): out.append(f"  {name}: identical ({len(ba.get(t, b''))} bytes)"); continue
            out.append(f"  {name}: DIFFERS ({len(ba.get(t, b''))} vs {len(bb.get(t, b''))} bytes)")
            if t == 0x10000:
                out += ["    " + x for x in classify_cms(cms_text(ba[t][8:]), cms_text(bb[t][8:]), ba.get(0) != bb.get(0))]
        if a[oa + ga[0] + ga[1]:oa + za] != b[ob + gb[0] + gb[1]:ob + zb]: out.append("  bytes after the signature DIFFER")
    return out


def xar_parts(path):
    """(header, TOC text, {name: (id, heap bytes)}, TOC checksum bytes) of a xar archive (.pkg)."""
    import re, zlib
    d = open(path, "rb").read(); hs, cl, ul, al = struct.unpack(">HxxQQI", d[4:28]) if False else (struct.unpack(">H", d[4:6])[0], struct.unpack(">Q", d[8:16])[0], struct.unpack(">Q", d[16:24])[0], struct.unpack(">I", d[24:28])[0])
    toc = zlib.decompress(d[hs:hs + cl]).decode(); heap = d[hs + cl:]; parts = {}
    for m in re.finditer(r'<file id="\d+">.*?</file>', toc, re.S):
        x = m.group(0); n = re.search(r"<name>(.*?)</name>", x).group(1); o = int(re.search(r"<offset>(\d+)", x).group(1)); ln = int(re.search(r"<length>(\d+)", x).group(1)); parts[n] = heap[o:o + ln]
    return (hs, cl, ul, al), toc, parts, heap[:20]

def odc_entries(d):
    """cpio odc archive -> [(name, fields..., mtime, content)]."""
    p = 0; out = []
    while p < len(d):
        h = d[p:p + 76]; f = [int(h[6 + 6 * i:12 + 6 * i], 8) for i in range(7)]; mt = int(h[48:59], 8); ns = int(h[59:65], 8); fs = int(h[65:76], 8)
        nm = d[p + 76:p + 75 + ns].decode(); p += 76 + ns; out.append((nm, f, mt, d[p:p + fs])); p += fs
        if nm == "TRAILER!!!": break
    return out

def posix_cksum(b):
    """POSIX cksum(1), the checksum a Bom stores per file."""
    c = 0
    for x in b + len(b).to_bytes((len(b).bit_length() + 7) // 8, "little"):
        c ^= x << 24
        for _ in range(8): c = ((c << 1) ^ 0x04C11DB7 if c & 0x80000000 else c << 1) & 0xFFFFFFFF
    return ~c & 0xFFFFFFFF

def explain_pkg(pa, pb):
    """A .pkg is a xar: TOC (zlib XML) plus a heap holding PackageInfo, Bom and Payload. Account for every difference: TOC leaves, then each part."""
    import re, zlib, gzip
    ha, ta, A, ca = xar_parts(pa); hb, tb, B, cb = xar_parts(pb); out = []
    leaf = lambda t: [(m.group(1), m.group(2)) for m in re.finditer(r"<(creation-time|ctime|mtime|atime|inode|time|offset|length|size|extracted-checksum|archived-checksum|deviceno|uid|gid|mode|name|type)[^>]*>([^<]*)</", t)]
    la, lb = leaf(ta), leaf(tb); kinds = {}
    if [k for k, _ in la] != [k for k, _ in lb]: return ["TOC structure differs (UNEXPLAINED)"]
    cur = None
    for (k, x), (_, y) in zip(la, lb):
        if k == "name": cur = x
        if x != y:
            lab = ("timestamp (wall clock at build)" if k in ("creation-time", "ctime", "mtime", "atime") else "FinderCreateTime (not initialised; varies per run)" if k == "time" else "inode number of the staged file" if k == "inode" else "heap offset/length/size/checksum: follows the part's changed bytes")
            kinds[lab] = kinds.get(lab, 0) + 1
    out.append(f"TOC leaves that differ ({sum(kinds.values())} of {len(la)}): {kinds}"); out.append(f"xar header {'identical' if ha[:1] == hb[:1] else 'differs'} apart from the compressed TOC length {ha[1]} vs {hb[1]}; TOC checksum {'identical' if ca == cb else 'differs (it hashes the TOC)'}")
    for n in sorted(A):
        out.append(f"part {n}: {'identical' if A[n] == B[n] else 'DIFFERS'} ({len(A[n])} vs {len(B[n])} bytes)")
    if A["Payload"] != B["Payload"]:
        ea, eb = odc_entries(gzip.decompress(A["Payload"])), odc_entries(gzip.decompress(B["Payload"])); d = {}
        for x, y in zip(ea, eb):
            what = tuple(sorted(("mtime" if x[2] != y[2] else "", "mode/uid/gid/ino/other header" if x[1] != y[1] else "", "content" if x[3] != y[3] else "") ) )
            what = tuple(w for w in what if w); d[what] = d.get(what, 0) + 1
        out.append(f"  Payload: gunzipped cpio, {len(ea)} entries, names {'identical' if [e[0] for e in ea] == [e[0] for e in eb] else 'DIFFER'}; entries by differing field: { {', '.join(k) or 'none': v for k, v in d.items()} } (the gzip stream differs because its input does)")
        mts = {e[2] for e in ea} | {e[2] for e in eb}; cks = {posix_cksum(e[3]) for e in ea + eb if e[3]} | {len(e[3]) for e in ea + eb} | {v for e in ea + eb for sl in [slices(e[3])] if sl for o, z in sl for v in (posix_cksum(e[3][o:o + z]), z, o)}
    else: mts = cks = set()
    if A["Bom"] != B["Bom"]:
        ba, bb = zlib.decompress(A["Bom"]), zlib.decompress(B["Bom"]); words = {}
        if len(ba) == len(bb):
            for i in range(len(ba) - 3):
                if ba[i:i + 4] != bb[i:i + 4] and (lambda x, y: (x in mts and y in mts) or (x in cks and y in cks))(int.from_bytes(ba[i:i + 4], "big"), int.from_bytes(bb[i:i + 4], "big")): words[i] = 1
            cover = {j for i in words for j in range(i, i + 4)}; rest = [i for i in range(len(ba)) if ba[i] != bb[i] and i not in cover]
            out.append(f"  Bom: {len(ba)} bytes inflated; {len(words)} four-byte words differ and each equals a Payload entry mtime, size or cksum(1), or a fat slice's offset, size or cksum(1), on both sides; bytes differing outside those words: {len(rest)}{' (UNEXPLAINED)' if rest else ''}")
        else: out.append("  Bom: inflated sizes differ (UNEXPLAINED)")
    return out

APFS_TS = (1_400_000_000 * 10**9, 2_000_000_000 * 10**9)

def explain_apfs_gpt(ia, ib, exes=()):
    """Label the differing ranges of two raw hdiutil APFS images: GPT GUID/CRC fields, APFS block checksums and UUIDs, nanosecond timestamps, `.BC.T_xxxxxx` copy temporary names, rest."""
    rs = ranges(ia, ib); P = ia.find(b"NXSB") - 32; lab = {}; rest = []; where = [(ia.find(e[:4096]), ia.find(e[:4096]) + len(e)) for e in exes if ia.find(e[:4096]) >= 0]
    tails = set(); tmpnames = set()   # every place where the 6-character random suffix of a `.BC.T_` name (a copyfile temporary) sits, a name is stored in more than one record
    for m in re.finditer(rb"\.BC\.T_(.{6})", ia):
        if ia[m.start():m.end()] != ib[m.start():m.end()] and ib[m.start():m.start() + 6] == b".BC.T_":
            na, nb = m.group(1), ib[m.start() + 6:m.end()]; tails.add((na[-2:], nb[-2:]))
            for q in re.finditer(re.escape(na), ia):
                if ib[q.start():q.end()] == nb: tmpnames.add(q.start())
    layout = P >= 0 and any(ia[b + 8:b + 28] != ib[b + 8:b + 28] for b in range(P, len(ia) - 4096, 4096))   # a block holds a different object
    mark = lambda k, n=1: lab.__setitem__(k, lab.get(k, 0) + n)
    for s, e in rs:
        if s < 34 * 512 or s > len(ia) - 34 * 512: mark("GPT: disk and partition GUIDs, header and entry-array CRCs"); continue
        left = s
        while left < e:
            if ia[left] == ib[left]: left += 1; continue
            if (ia[left:left + 2], ib[left:left + 2]) in tails: mark("copy temporary name `.BC.T_xxxxxx` (last two characters, stored again in another record)"); left += 2; continue
            if left in tmpnames: mark("copy temporary name `.BC.T_xxxxxx` (6 random characters)"); left += 6; continue
            if any(w0 <= left < w1 for w0, w1 in where): mark("inside a file extent (the differing signed executable)"); left = next(w1 for w0, w1 in where if w0 <= left < w1); continue
            r = (left - P) % 4096
            if r < 8 and P >= 0: mark("APFS block checksum (Fletcher-64, follows the block's other changes)"); left = left - r + 8; continue
            blk0 = (left - P) // 4096 * 4096 + P
            if P >= 0 and ia[blk0 + 8:blk0 + 28] != ib[blk0 + 8:blk0 + 28]: mark("APFS block holds a different object in the two images (oid, xid or type differ: metadata allocation order differs between the runs)"); left = blk0 + 4096; continue
            hit = False
            for w in range(max(left - 7, 0), left + 1):
                v = struct.unpack("<Q", ia[w:w + 8])[0]
                if APFS_TS[0] < v < APFS_TS[1] and ia[w:w + 8] != ib[w:w + 8]: mark("APFS timestamp (nanoseconds since 1970, wall clock)"); left = w + 8; hit = True; break
            if hit: continue
            blk = (left - P) // 4096 * 4096 + P
            if ia[blk + 32:blk + 36] == b"NXSB" and (left - blk) in range(72, 88) or ia[blk + 32:blk + 36] == b"APSB" and (left - blk) in range(240, 256): mark("APFS container/volume UUID"); left = left + 16 - ((left - blk) - (72 if (left - blk) < 100 else 240)); continue
            w8 = left // 4 * 4
            if layout and struct.unpack("<I", ia[w8:w8 + 4])[0] < 2**24 and struct.unpack("<I", ib[w8:w8 + 4])[0] < 2**24: mark("APFS block number or count (allocation bookkeeping, only where the layout differs)"); left = w8 + 4; continue
            rest.append(left); left += 1
    out = [f"{len(rs)} differing ranges: {lab}"]
    if rest: out.append(f"  bytes not matched by those labels (UNEXPLAINED): {len(rest)} at image offsets {rest[:12]}")
    return out

def is_apfs_dmg(path):
    try: return b"NXSB" in dmg_read(path, verify=False)[0][:200_000]
    except ValueError: return False

def explain_dmg_apple(pa, pb, exes=()):
    ia, _ = dmg_read(pa, verify=False); ib, _ = dmg_read(pb, verify=False)
    out = [f"UDIF wrapper (hdiutil): {os.path.getsize(pa)} vs {os.path.getsize(pb)} bytes; raw images {len(ia)} vs {len(ib)} bytes, {'identical' if ia == ib else 'differ'}"]
    return out if ia == ib else out + explain_apfs_gpt(ia, ib, exes)

def explain_zip(pa, pb):
    A, B = zipfile.ZipFile(pa), zipfile.ZipFile(pb); ia, ib = A.infolist(), B.infolist(); out = []
    if [i.filename for i in ia] != [i.filename for i in ib]: out.append("entry names/order differ")
    for x, y in zip(ia, ib):
        d = [k for k in ("filename", "date_time", "external_attr", "CRC", "file_size", "compress_size", "extra") if getattr(x, k) != getattr(y, k)]
        if d: out.append(f"  {x.filename}: differs in {', '.join(d)}")
    return out or ["every entry has the same name, time, attributes, CRC and sizes; compressed bytes or container framing differ"]

def unsign_dmg(path):
    """(unsigned image bytes path, code signature SuperBlob or None): rcodesign puts the signature between the plist and the koly trailer and records it at koly+296/+304."""
    import tempfile
    d = open(path, "rb").read(); off, ln = struct.unpack(">QQ", d[-512 + 296:-512 + 312])
    if not ln: return path, None
    k = d[-512:-512 + 296] + b"\0" * 16 + d[-512 + 312:]
    t = tempfile.NamedTemporaryFile(suffix=".dmg", delete=False); t.write(d[:off] + k); t.close(); return t.name, d[off:off + ln]

def explain_dmg(pa, pb, exes=()):
    (pa, sa), (pb, sb) = unsign_dmg(pa), unsign_dmg(pb); extra = []
    if sa or sb:
        if sa == sb: extra.append("code signature SuperBlob identical")
        else:
            ba, bb = blobs(sa), blobs(sb); extra += [f"code signature blob {hex(t)}: {'identical' if ba.get(t) == bb.get(t) else 'DIFFERS'}" for t in sorted(set(ba) | set(bb))]
            if ba.get(0) != bb.get(0): extra.append("  (the CodeDirectory hashes the data fork, which holds the executable with the differing signature)")
            if ba.get(0x10000) != bb.get(0x10000): extra += ["  " + x for x in classify_cms(cms_text(ba[0x10000][8:]), cms_text(bb[0x10000][8:]), ba.get(0) != bb.get(0))]
    ia, _ = dmg_read(pa, verify=False); ib, _ = dmg_read(pb, verify=False); out = extra + [f"raw images: {len(ia)} vs {len(ib)} bytes, {'identical' if ia == ib else 'differ'}"]
    if ia == ib: return out + ["(raw image bytes identical; the .dmg differs only in the signature trailer above)"]
    # a differing range lies inside a file when that file's bytes (taken from the .app next to the images) cover it; otherwise it is image metadata
    ex = [open(p, "rb").read() for p in exes] if exes else []; rs = ranges(ia, ib); where = []
    for e in ex:
        pos = ia.find(e[:4096])
        if pos >= 0: where.append((pos, pos + len(e)))
    inside = [r for r in rs if any(w0 <= r[0] and r[1] <= w1 for w0, w1 in where)]
    return out + [f"  {len(rs)} differing ranges, {len(inside)} inside the extent of a signed executable, {len(rs) - len(inside)} elsewhere: {[r for r in rs if r not in inside][:6]}"]

def compare(ra, rb):
    fa, fb = files(ra + "/out"), files(rb + "/out"); res = {"identical": [], "different": {}, "only_one_side": sorted(set(fa) ^ set(fb))}
    for k in sorted(set(fa) & set(fb)):
        a, b = open(fa[k], "rb").read(), open(fb[k], "rb").read()
        if a == b: res["identical"].append(k); continue
        if k.endswith((".ipa", ".zip")): e = explain_zip(fa[k], fb[k])
        elif k.endswith(".pkg"): e = explain_pkg(fa[k], fb[k])
        elif k.endswith(".yml"): e = [f"line differs: {x.strip()[:70]!r} vs {y.strip()[:70]!r}" for x, y in zip(a.decode().splitlines(), b.decode().splitlines()) if x != y]
        elif k.endswith(".dmg") and is_apfs_dmg(fa[k]): e = explain_dmg_apple(fa[k], fb[k], [open(fa[x], 'rb').read() for x in fa if x.startswith('mac/') and x in fb and open(fa[x], 'rb').read() != open(fb[x], 'rb').read()])
        elif k.endswith(".dmg"): e = explain_dmg(fa[k], fb[k], [fa[x] for x in fa if x.startswith("mac/") and ("/MacOS/" in x or "/Frameworks/" in x)])
        else: e = explain_macho(a, b) or [f"differing ranges {ranges(a, b)[:6]}"]
        res["different"][k] = e
    return res

def verdict(d):
    """run.sh expectations, per fixture (Objective-C passes `default`..`nomap`, Swift passes `swift-*`, whichever were run): `fixed` identical; `default` (and `tsa`) differ and every
    difference is explained; the controls (`naive`, `nomap`, and for Swift `nocache`, `nohash`) differ. `swift-nocache` and `swift-nohash` are probes: this fixture may not exercise them, so they are reported, not failed, in `INFO`. macro-/swb- (2.INIX-395): `nocache` (compile inside the run directory) is a control that must differ; `nohash` is a probe."""
    bad, info, shown = [], [], []
    for pre, diff, ctl, soft in (("", ("default", "tsa"), ("naive", "nomap"), ()), ("swift-", ("default",), ("nomap",), ("nocache", "nohash")), ("spm-", ("default",), ("nomap",), ()), ("macro-", ("default",), ("nomap", "nocache"), ("nohash",)), ("swb-", ("default",), ("nomap", "nocache"), ("nohash",))):
        if not os.path.exists(f"{d}/{pre}fixed.json"): continue
        r = {n: json.load(open(f"{d}/{pre}{n}.json")) for n in ("fixed",) + diff + ctl + soft if os.path.exists(f"{d}/{pre}{n}.json")}
        if r["fixed"]["different"] or r["fixed"]["only_one_side"]: bad.append(f"{pre}fixed pass is not byte-identical")
        for n in diff + ctl:
            if n not in r or not r[n]["different"]: bad.append(f"{pre}{n} pass shows no difference (control or sensitivity lost)")
        for n in diff:
            if n in r and ("UNEXPLAINED" in json.dumps(r[n]) or r[n]["only_one_side"]): bad.append(f"{pre}{n} pass has an unexplained difference")
            if n in r and any(not k.endswith((".dmg", ".zip", ".ipa")) and "Demo" not in k for k in r[n]["different"]): bad.append(f"{pre}{n}: unexpected file differs")
        for n in soft: info.append(f"{pre}{n}: {len(r[n]['different'])} files differ" if n in r else f"{pre}{n}: not run")
        shown.append(f"{pre or 'objc '}fixed: {len(r['fixed']['identical'])} files identical; default differs in {sorted(r['default']['different'])}")
    print("verdict:", "FAIL " + "; ".join(bad) if bad else "ok (" + " | ".join(shown) + ")" + (" INFO " + "; ".join(info) if info else "")); return not bad

def verdict_apple(d):
    """8.INIX-218 expectations for vm_apple.sh runs compared into D/natural.json and D/pinned.json: every difference classified (no UNEXPLAINED), the natural pass differs in more files than the pinned pass (the control still sees changes)."""
    r = {n: json.load(open(f"{d}/{n}.json")) for n in ("natural", "pinned")}; bad = [f"{n}: unexplained difference" for n in r if "UNEXPLAINED" in json.dumps(r[n]) or r[n]["only_one_side"]]
    if len(r["natural"]["different"]) <= len(r["pinned"]["different"]): bad.append("natural pass does not differ more than the pinned pass (control lost)")
    print("verdict:", "FAIL " + "; ".join(bad) if bad else "ok (" + "; ".join(f"{n}: {len(r[n]['identical'])} identical, {len(r[n]['different'])} differ" for n in r) + ")"); return not bad

def self_test():
    assert ranges(b"abcdef" + b"x" * 40 + b"Z", b"abXdef" + b"x" * 40 + b"Y") == [(2, 3), (46, 47)] and ranges(b"ab", b"abc") == [(2, 3)]
    d = b"\xcf\xfa\xed\xfe" + b"\0" * 12 + struct.pack("<II", 1, 16) + b"\0" * 8 + struct.pack("<IIII", 0x1D, 16, 100, 50) + b"\0" * 200
    assert slices(d) == [(0, len(d))] and signature(d, 0, len(d)) == (100, 50)
    sig = struct.pack(">III", 0xfade0cc0, 28, 1) + struct.pack(">II", 0, 20) + struct.pack(">II", 0xfade0c02, 8)
    assert blobs(sig) == {0: struct.pack(">II", 0xfade0c02, 8)}
    assert posix_cksum(b"123456789") == 930766865   # POSIX cksum(1) check value
    odc = lambda n, mt, c: b"070707" + b"000000" * 7 + b"%011o" % mt + b"%06o" % (len(n) + 1) + b"%011o" % len(c) + n + b"\0" + c
    assert odc_entries(odc(b"a", 5, b"xy") + odc(b"TRAILER!!!", 0, b""))[0] == ("a", [0] * 7, 5, b"xy")
    assert label_ranges([(0, 32, "mach_header"), (32, 80, "LC_UUID")], [(40, 44), (100, 101)]) == {"LC_UUID": 1, "unmapped": 1}
    print("0 failures")

if __name__ == "__main__":
    if "--verdict" in sys.argv: sys.exit(0 if verdict(sys.argv[-1]) else 1)
    if "--verdict-apple" in sys.argv: sys.exit(0 if verdict_apple(sys.argv[-1]) else 1)
    if "--self-test" in sys.argv: self_test(); sys.exit(0)
    args = [x for x in sys.argv[1:]]; js = args[args.index("--json") + 1] if "--json" in args else None
    if js: args.remove("--json"); args.remove(js)
    ra, rb = args; r = compare(ra, rb)
    print(f"identical: {len(r['identical'])}; different: {len(r['different'])}; only on one side: {r['only_one_side']}")
    for k, e in r["different"].items(): print("DIFF", k); [print("   ", x) for x in e]
    if js: json.dump(r, open(js, "w"), indent=1)
    sys.exit(1 if r["different"] or r["only_one_side"] else 0)
