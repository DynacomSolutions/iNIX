#!/usr/bin/env python3
"""List and selectively fetch members of a remote IPSW (a zip) using HTTP range requests only.

  python3 -I ipsw_zip.py list URL            # JSON list: name, size, compressed size, method, offset
  python3 -I ipsw_zip.py get URL NAME OUT [--max BYTES]   # fetch one member (refuses if compressed size > --max, default 100 MB)
  python3 -I ipsw_zip.py prefix URL NAME OUT N   # first N raw bytes (N <= 256 MB) of a STORED member, e.g. to test .aea decryption of leading clusters
  python3 -I ipsw_zip.py selftest            # parses a local synthetic zip64-free archive through the same code
Never downloads a whole archive. Output files are data; nothing is executed.
"""
import json, struct, sys, zlib, urllib.request

def rng(url, start, end):
    r = urllib.request.Request(url, headers={"Range": f"bytes={start}-{end}"})
    with urllib.request.urlopen(r, timeout=60) as f:
        if f.status != 206: raise SystemExit(f"server ignored Range: HTTP {f.status}")
        return f.read(), int(f.headers["Content-Range"].split("/")[1])

class Src:  # abstract byte source so the self-test can use a local buffer
    def __init__(s, read, size): s.read, s.size = read, size

def remote(url):
    _, size = rng(url, 0, 0)
    return Src(lambda a, b: rng(url, a, b - 1)[0], size)

def entries(src):
    tail = src.read(max(0, src.size - 70000), src.size)
    i = tail.rfind(b"PK\x05\x06")
    if i < 0: raise ValueError("no end of central directory")
    n, cdsz, cdoff = struct.unpack("<HII", tail[i + 10:i + 20])
    if cdoff == 0xFFFFFFFF or n == 0xFFFF:  # zip64
        j = tail.rfind(b"PK\x06\x07", 0, i)
        loc = struct.unpack("<I", tail[j + 4:j + 8])[0], struct.unpack("<Q", tail[j + 8:j + 16])[0]
        rec = src.read(loc[1], loc[1] + 56)
        n, cdsz, cdoff = struct.unpack("<QQQ", rec[32:56])
    cd = src.read(cdoff, cdoff + cdsz); p = 0; out = []
    for _ in range(n):
        if cd[p:p + 4] != b"PK\x01\x02": raise ValueError("bad central directory entry")
        meth, = struct.unpack("<H", cd[p + 10:p + 12])
        csz, usz, nl, el, cl = struct.unpack("<IIHHH", cd[p + 20:p + 30]) if False else (0, 0, 0, 0, 0)
        csz, usz = struct.unpack("<II", cd[p + 20:p + 28]); nl, el, cl = struct.unpack("<HHH", cd[p + 28:p + 34])
        off, = struct.unpack("<I", cd[p + 42:p + 46]); name = cd[p + 46:p + 46 + nl].decode()
        ex = cd[p + 46 + nl:p + 46 + nl + el]; q = 0
        while q + 4 <= len(ex):
            tag, sz = struct.unpack("<HH", ex[q:q + 4])
            if tag == 1:
                f = ex[q + 4:q + 4 + sz]; k = 0
                if usz == 0xFFFFFFFF: usz, = struct.unpack("<Q", f[k:k + 8]); k += 8
                if csz == 0xFFFFFFFF: csz, = struct.unpack("<Q", f[k:k + 8]); k += 8
                if off == 0xFFFFFFFF: off, = struct.unpack("<Q", f[k:k + 8])
            q += 4 + sz
        out.append({"name": name, "size": usz, "compressed": csz, "method": meth, "offset": off})
        p += 46 + nl + el + cl
    return out

def member(src, e, cap=100 << 20):
    if e["compressed"] > cap: raise SystemExit(f"{e['name']}: {e['compressed']} bytes exceeds cap {cap}")
    h = src.read(e["offset"], e["offset"] + 30); nl, el = struct.unpack("<HH", h[26:30])
    raw = src.read(e["offset"] + 30 + nl + el, e["offset"] + 30 + nl + el + e["compressed"])
    return raw if e["method"] == 0 else zlib.decompress(raw, -15)

def selftest():
    import io, zipfile
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("BuildManifest.plist", "x" * 1000, zipfile.ZIP_DEFLATED); z.writestr("a/b.bin", b"abc", zipfile.ZIP_STORED)
    d = b.getvalue(); s = Src(lambda a, e: d[a:e], len(d)); es = {e["name"]: e for e in entries(s)}
    assert member(s, es["BuildManifest.plist"]) == b"x" * 1000 and member(s, es["a/b.bin"]) == b"abc"
    try: member(s, es["a/b.bin"], cap=1); raise AssertionError("cap not enforced")
    except SystemExit: pass
    print("selftest ok")

if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["selftest"]: selftest()
    elif a[:1] == ["list"]: print(json.dumps(entries(remote(a[1])), indent=0))
    elif a[:1] == ["prefix"]:
        s = remote(a[1]); e = {e["name"]: e for e in entries(s)}[a[2]]; n = int(a[4])
        if e["method"] != 0 or n > 256 << 20: raise SystemExit("prefix needs a stored member and N <= 256 MB")
        e = dict(e, compressed=min(n, e["compressed"])); open(a[3], "wb").write(member(s, e, cap=256 << 20))
    elif a[:1] == ["get"]:
        s = remote(a[1]); es = {e["name"]: e for e in entries(s)}
        cap = int(a[a.index("--max") + 1]) if "--max" in a else 100 << 20
        open(a[3], "wb").write(member(s, es[a[2]], cap))
    else: raise SystemExit(__doc__)
