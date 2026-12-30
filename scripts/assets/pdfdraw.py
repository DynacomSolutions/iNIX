#!/usr/bin/env python3
"""PDF files of image sets: the first page as shapes to draw, and the file actool keeps for it (mo-u65lcr). Python 3 standard library only.

document(data, where) reads filled and stroked paths, clip paths, form XObjects, transparency groups, opacity and the colour spaces DeviceRGB, DeviceGray and ICCBased (matrix and curve profiles). Text, images, shadings,
patterns, CMYK, soft masks and blend modes raise CarError; nothing is dropped in silence.

actool does not keep the file as it is: it draws the page into a new PDF 1.3 file. Writer makes that file. Its rules were read from the 184 different files that Apple's actool 25098 wrote for probe pages: a state operator is only
written when a painted path needs it, points are in page space with seven significant digits, lines break after 72 characters, streams are zlib level 1 and the file identifier is zero.
Two of the colour profiles that CoreGraphics embeds (generic grey, generic RGB) carry Apple's own text. They are not reproduced: such a file gets a plain profile of the same meaning, and the notes of the document say so."""
import functools, hashlib, math, os, re, struct, sys, zlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I does not put the script directory on the path
import svgdraw as S, watchcar as W
CarError = W.CarError

def bad(where, msg): raise CarError(where, f"unsupported PDF: {msg} (mo-u65lcr)")

# ---- objects ----
class Name(str): pass
class Op(str): pass
class Ref(int): pass
class Stream:
    def __init__(s, d, raw): s.d, s.raw = d, raw

GAP = re.compile(rb"(?:[\0\t\n\f\r ]|%[^\r\n]*)*"); NAME = re.compile(rb"/([^\0\t\n\f\r ()<>\[\]{}/%]*)"); WORD = re.compile(rb"[^\0\t\n\f\r ()<>\[\]{}/%]+")
REF = re.compile(rb"(\d+)[\0\t\n\f\r ]+\d+[\0\t\n\f\r ]+R(?![^\0\t\n\f\r ()<>\[\]{}/%])"); NUMBER = re.compile(rb"([-+]?)(\d*)(?:\.(\d*))?"); OBJ = re.compile(rb"[\0\t\n\f\r ]*(\d+)[\0\t\n\f\r ]+(\d+)[\0\t\n\f\r ]+obj")

def number(t):
    """A number as CoreGraphics reads it: up to eight decimals all digits are one integer times a power of ten. None when t is no number."""
    m = NUMBER.fullmatch(t)
    if not m or not (m[2] or m[3]): return None
    n = len(m[3] or b""); v = int(m[2] + (m[3] or b"")) * 10.0 ** -n if 0 < n <= 8 else float(m[2] + b"." + m[3] + b"0") if n else int(m[2]); return -v if m[1] == b"-" else v

_NON_HEX = bytes(b for b in range(256) if b not in b"0123456789ABCDEFabcdef")

class Lexer:
    def __init__(s, b, i, where, budget=None): s.b, s.i, s.where, s.budget = b, i, where, budget
    def value(s):
        """The next object, Op for a keyword and None at the end."""
        if s.budget is not None:
            s.budget[0] -= 1
            if s.budget[0] < 0: raise W.SecurityError(s.where, "PDF exceeds token limit")
        s.i = GAP.match(s.b, s.i).end(); b, i = s.b, s.i; c = b[i:i + 1]
        if not c: return None
        if c == b"/": m = NAME.match(b, i); s.i = m.end(); return Name(re.sub(rb"#([0-9A-Fa-f]{2})", lambda h: bytes((int(h[1], 16),)), m[1]).decode("latin1"))
        if b[i:i + 2] == b"<<":
            s.i += 2; d = {}
            while True:
                k = s.value()
                if k == ">>" and isinstance(k, Op): return d
                if not isinstance(k, Name): bad(s.where, "damaged dictionary")
                d[k] = s.value()
        if c == b"[":
            s.i += 1; out = []
            while True:
                v = s.value()
                if isinstance(v, Op) and v == "]": return out
                if v is None or isinstance(v, Op) and v not in ("null",): bad(s.where, "damaged array")
                out.append(v)
        if c == b"<": j = b.index(b">", i); h = b[i:j].translate(None, _NON_HEX); s.i = j + 1; return bytes.fromhex((h + b"0" * (len(h) % 2)).decode("ascii"))
        if c == b"(":
            out, depth, i = bytearray(), 1, i + 1
            while depth:
                c = b[i:i + 1]; i += 1
                if not c: bad(s.where, "string without an end")
                if c == b"\\":
                    m = re.compile(rb"[0-7]{1,3}").match(b, i)
                    if m: out.append(int(m[0], 8) & 255); i = m.end()
                    else: out += {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f", b"\n": b"", b"\r": b""}.get(b[i:i + 1], b[i:i + 1]); i += 1
                else: depth += (c == b"(") - (c == b")"); out += c if depth else b""
            s.i = i; return bytes(out)
        if c in b"]>)}{": n = 2 if b[i:i + 2] == b">>" else 1; s.i += n; return Op(b[i:i + n].decode())
        m = REF.match(b, i)
        if m: s.i = m.end(); return Ref(m[1])
        t = WORD.match(b, i)[0]; s.i += len(t); v = number(t)
        return v if v is not None else {b"true": True, b"false": False}[t] if t in (b"true", b"false") else Op(t.decode("latin1"))

class File:
    """The objects of a PDF file. A file whose cross-reference table is damaged is searched for its objects."""
    def __init__(s, data, where):
        s.b, s.where, s.at, s.done, s.trailer, s._packs, s._decoded_bytes, s._tokens = data, where, {}, {}, {}, {}, 0, [500000]
        if b"%PDF-" not in data[:1024]: raise CarError(where, "not a PDF document")
        try: s.tables(); ok = isinstance(s.get(s.get(s.trailer.get("Root"))["Pages"]), dict)
        except W.SecurityError: raise
        except (CarError, KeyError, ValueError, TypeError, IndexError, AttributeError, struct.error, zlib.error): ok = False
        if not ok:
            s.at, s.done, s.trailer = {int(m[1]): m.start() for m in OBJ.finditer(data)}, {}, {}
            for m in re.finditer(rb"trailer[\0\t\n\f\r ]*(?=<<)", data): s.trailer.update(Lexer(data, m.end(), where, s._tokens).value())
            for n in list(s.at):
                o = s.get(Ref(n))
                if isinstance(o, Stream) and o.d.get("Type") == "ObjStm": s.at.update({k: (n, i) for i, k in enumerate(s.pack(n)[0]) if k not in s.at})
            for n in s.at:
                o = s.get(Ref(n))
                if isinstance(o, dict) and o.get("Type") == "Catalog": s.trailer["Root"] = Ref(n)
            if not isinstance(s.get(s.trailer.get("Root")), dict): raise CarError(where, "the PDF document has no catalogue")
        if "Encrypt" in s.trailer: bad(where, "encrypted document")
    def tables(s):
        m = re.compile(rb"startxref[\0\t\n\f\r ]*(\d+)").findall(s.b); todo, seen, total_xref = [int(m[-1])], set(), 0
        while todo:
            i = todo.pop(0)
            if i in seen: continue
            seen.add(i); x = Lexer(s.b, i, s.where, s._tokens); t = x.value()
            if t == "xref":
                while True:
                    a = x.value()
                    if a == "trailer": break
                    if not isinstance(a, int): raise CarError(s.where, "damaged cross-reference table")
                    cnt = x.value()
                    if not isinstance(cnt, int) or cnt < 0 or cnt > (len(s.b) - x.i) // 10 + 1: raise CarError(s.where, "damaged cross-reference table")
                    total_xref += cnt
                    if total_xref > 100000: raise W.SecurityError(s.where, "PDF exceeds cross-reference entry limit")
                    for k in range(a, a + cnt):
                        off, _, kind = x.value(), x.value(), x.value()
                        if off is None or kind is None: raise CarError(s.where, "damaged cross-reference table")
                        if kind == "n": s.at.setdefault(k, off)
                d = x.value(); todo += [d[k] for k in ("XRefStm", "Prev") if k in d]
            else:
                st = s.object(i); d = st.d; w = d["W"]; raw = s.data(st); idx = d.get("Index") or [0, d["Size"]]; p = 0
                if not isinstance(w, list) or len(w) != 3 or any(not isinstance(x, int) or x < 0 for x in w): raise CarError(s.where, "damaged cross-reference stream")
                row_w = sum(w)
                if row_w <= 0 or not isinstance(idx, list) or len(idx) % 2: raise CarError(s.where, "damaged cross-reference stream")
                f = lambda n: int.from_bytes(raw[p:p + n], "big")
                for a, n in zip(idx[::2], idx[1::2]):
                    if not isinstance(a, int) or not isinstance(n, int) or n < 0 or p + n * row_w > len(raw): raise CarError(s.where, "damaged cross-reference stream")
                    total_xref += n
                    if total_xref > 100000: raise W.SecurityError(s.where, "PDF exceeds cross-reference entry limit")
                    for k in range(a, a + n):
                        kind = f(w[0]) if w[0] else 1; p += w[0]; v = f(w[1]); p += w[1]; g = f(w[2]); p += w[2]
                        if kind == 1: s.at.setdefault(k, v)
                        elif kind == 2: s.at.setdefault(k, (v, g))
                todo += [d["Prev"]] if "Prev" in d else []
            s.trailer = {**d, **s.trailer}
    def object(s, i, want=None):
        m = OBJ.match(s.b, i)
        if not m or want is not None and int(m[1]) != want: raise CarError(s.where, "damaged cross-reference table")
        x = Lexer(s.b, m.end(), s.where, s._tokens); v = x.value(); j = GAP.match(s.b, x.i).end()
        if not isinstance(v, dict) or s.b[j:j + 6] != b"stream": return v
        j += 6; j += 2 if s.b[j:j + 2] == b"\r\n" else 1; n = s.get(v.get("Length"))
        if not isinstance(n, int) or not re.compile(rb"[\0\t\n\f\r ]*endstream").match(s.b, j + n): n = s.b.index(b"endstream", j) - j
        return Stream(v, s.b[j:j + n])
    def pack(s, n):
        """The numbers, raw bytes, first offset and member offsets of an object stream."""
        if n in s._packs: return s._packs[n]
        st = s.get(Ref(n)); raw = s.data(st); cnt, first = s.get(st.d["N"]), s.get(st.d["First"])
        if not isinstance(cnt, int) or cnt < 0 or cnt > len(raw) // 2 + 1 or not isinstance(first, int) or first < 0 or first > len(raw): raise CarError(s.where, "damaged object stream")
        x = Lexer(raw, 0, s.where, s._tokens); h = [x.value() for _ in range(2 * cnt)]; res = (h[::2], raw, first, h[1::2])
        s._packs[n] = res; return res
    def get(s, v):
        for _ in range(20):
            if not isinstance(v, Ref): return v
            if v not in s.done:
                e = s.at.get(int(v))
                if e is None: s.done[v] = None
                elif isinstance(e, int): s.done[v] = s.object(e, int(v))
                else: _, raw, first, offs = s.pack(e[0]); s.done[v] = Lexer(raw, first + offs[e[1]], s.where, s._tokens).value()
            v = s.done[v]
        bad(s.where, "reference loop")
    def data(s, st):
        """The decoded bytes of a stream."""
        fs, ps = s.get(st.d.get("Filter")) or [], s.get(st.d.get("DecodeParms")) or []; raw = st.raw
        flist = fs if isinstance(fs, list) else [fs]
        if len(flist) > 8: bad(s.where, "too many stream filters")
        if not flist:
            s._decoded_bytes += len(raw)
            if s._decoded_bytes > 32 * 1024 * 1024: raise W.SecurityError(s.where, "PDF exceeds decoded stream size limit")
        for i, f in enumerate(flist):
            f = s.get(f); p = s.get(ps[i]) if isinstance(ps, list) and i < len(ps) else ps if isinstance(ps, dict) else {}
            if f in ("FlateDecode", "Fl"):
                raw = W.zlib_decompress(raw, max_bytes=32 * 1024 * 1024, path=s.where)
                if p and s.get(p.get("Predictor", 1)) > 1: raw = s.unpredict(raw, p)
            elif f in ("ASCIIHexDecode", "AHx"):
                h = raw.split(b">", 1)[0].translate(None, _NON_HEX)
                raw = bytes.fromhex((h + b"0" * (len(h) % 2)).decode("ascii"))
            elif f in ("ASCII85Decode", "A85"):
                est = len(raw) + 3 * raw.count(b"z")
                if est > 32 * 1024 * 1024 or s._decoded_bytes + est > 32 * 1024 * 1024: raise W.SecurityError(s.where, "PDF exceeds decoded stream size limit")
                import base64; raw = base64.a85decode(b"<~" + raw.strip().removeprefix(b"<~").removesuffix(b"~>") + b"~>", adobe=True)
            else: bad(s.where, f"stream filter {f}")
            s._decoded_bytes += len(raw)
            if s._decoded_bytes > 32 * 1024 * 1024: raise W.SecurityError(s.where, "PDF exceeds decoded stream size limit")
        return raw
    def unpredict(s, raw, p):
        kind, n, bpc, ch = s.get(p["Predictor"]), s.get(p.get("Columns", 1)), s.get(p.get("BitsPerComponent", 8)), s.get(p.get("Colors", 1))
        if not all(isinstance(v, int) and v > 0 for v in (n, bpc, ch)): bad(s.where, "invalid predictor parameters")
        w, bpp = (n * bpc * ch + 7) // 8, max(1, bpc * ch // 8)
        if w > len(raw) + 1 or w > 16 * 1024 * 1024: bad(s.where, "invalid predictor width")
        if kind < 10: bad(s.where, "TIFF predictor")
        out, prev = bytearray(), bytes(w)
        for i in range(0, len(raw), w + 1):
            f, row = raw[i], bytearray(raw[i + 1:i + 1 + w])
            for j in range(len(row)):
                a, b, c = row[j - bpp] if j >= bpp else 0, prev[j], prev[j - bpp] if j >= bpp else 0; pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                row[j] = row[j] + (0, a, b, (a + b) // 2, a if pa <= pb and pa <= pc else b if pb <= pc else c)[f if f < 5 else 0] & 255
            out.extend(row); prev = row
        return bytes(out)

# ---- colour ----
def srgb_profile():
    """The public sRGB profile "sRGB IEC61966-2.1" (3144 bytes) that CoreGraphics puts in place of DeviceRGB, put together from its published values; its curve is the sRGB function at 1024 points."""
    s15 = lambda *v: struct.pack(f">{len(v)}i", *v); desc = lambda t: b"desc" + struct.pack(">II", 0, len(t) + 1) + t + bytes(11) + bytes((len(t) + 1,)) + t.ljust(67, b"\0"); xyz = lambda *v: b"XYZ " + bytes(4) + s15(*v)
    curve = b"curv" + struct.pack(">II1024H", 0, 1024, *(math.floor(srgb_linear(i / 1023) * 65535 + .5) for i in range(1024)))
    tags = [(b"cprt", b"text" + bytes(4) + b"Copyright (c) 1998 Hewlett-Packard Company\0"), (b"desc", desc(b"sRGB IEC61966-2.1")), (b"wtpt", xyz(62289, 65536, 71372)), (b"bkpt", xyz(0, 0, 0)), (b"rXYZ", xyz(28578, 14581, 912)), (b"gXYZ", xyz(25241, 46981, 6362)), (b"bXYZ", xyz(9376, 3972, 46799)),
            (b"dmnd", desc(b"IEC http://www.iec.ch")), (b"dmdd", desc(b"IEC 61966-2.1 Default RGB colour space - sRGB")), (b"vued", desc(b"Reference Viewing Condition in IEC61966-2.1")), (b"view", b"view" + bytes(4) + s15(1287422, 1335086, 1101588, 257484, 267019, 220318, 1)), (b"lumi", xyz(4983126, 5242880, 5709799)),
            (b"meas", b"meas" + bytes(4) + struct.pack(">7I", 1, 0, 0, 0, 0, 655, 2)), (b"tech", b"sig " + bytes(4) + b"CRT "), (b"rTRC", curve), (b"gTRC", curve), (b"bTRC", curve)]
    at, table, body = {}, b"", b""
    for t, d in tags:
        if d not in at: at[d] = 132 + 12 * len(tags) + len(body); body += d + bytes(-len(d) % 4)
        table += t + struct.pack(">II", at[d], len(d))
    head = struct.pack(">I4sI4s4s4s6H4s4sI4s4sQI", 132 + len(table) + len(body), b"Lino", 0x02100000, b"mntr", b"RGB ", b"XYZ ", 1998, 2, 9, 6, 49, 0, b"acsp", b"MSFT", 0, b"IEC ", b"sRGB", 0, 0) + s15(63190, 65536, 54061) + b"HP  " + bytes(44); return head + struct.pack(">I", len(tags)) + table + body

def srgb_linear(v): return v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4
def srgb_encoded(v): v = max(0.0, min(1.0, v)); return v * 12.92 if v <= .0031308 else 1.055 * v ** (1 / 2.4) - .055

def grey_profile():
    """A plain grey profile with gamma 2.2, for CoreGraphics' generic grey profile, whose text is Apple's."""
    tags = [(b"desc", b"desc" + struct.pack(">II", 0, 10) + b"Gamma 2.2\0" + bytes(78)), (b"cprt", b"text" + bytes(4) + b"No copyright\0"), (b"wtpt", b"XYZ " + bytes(4) + struct.pack(">3i", 62289, 65536, 71372)), (b"kTRC", b"curv" + struct.pack(">IIH", 0, 1, 563) + bytes(2))]; table, body = b"", b""
    for t, d in tags: table += t + struct.pack(">II", 180 + len(body), len(d)); body += d + bytes(-len(d) % 4)
    return struct.pack(">I4sI4s4s4s6H4s4sI4s4sQI", 180 + len(body), bytes(4), 0x02100000, b"mntr", b"GRAY", b"XYZ ", 2026, 1, 1, 0, 0, 0, b"acsp", bytes(4), 0, bytes(4), bytes(4), 0, 0) + struct.pack(">3i", 63190, 65536, 54061) + bytes(48) + struct.pack(">I", 4) + table + body

PROFILE = functools.lru_cache(None)(lambda n: srgb_profile() if n == 3 else grey_profile())
ZLIB = functools.lru_cache(None)(lambda: hashlib.sha256(zlib.compress(PROFILE(3), 1)).hexdigest().startswith(PACKED))  # a Python built with another zlib packs the streams in another way
PACKED = "80e79ecf6f2fbcc7"

class Space:
    """A colour space. raw: what the document names; the key of a device space never equals that of its profile. rgb(components): sRGB values 0 to 1."""
    def __init__(s, n, profile=None, alternate=None): s.n, s.device = n, profile is None; s.profile = PROFILE(3 if n == 4 else n) if s.device else profile; s.key = (n, s.profile); s.alternate = alternate or ("DeviceCMYK" if n == 4 else "DeviceRGB" if n == 3 else "DeviceGray"); s.exact, s.curves = n != 4, None
    def read(s, where):
        """Reads the curves and the matrix of an ICC profile other than sRGB."""
        p = s.profile
        if s.device or s.n == 3 and p == PROFILE(3): return s
        if len(p) < 132 or p[36:40] != b"acsp": bad(where, "damaged colour profile")
        tags = {p[i:i + 4]: p[slice(*(lambda o, n: (o, o + n))(*struct.unpack(">II", p[i + 4:i + 12])))] for i in range(132, 132 + 12 * struct.unpack(">I", p[128:132])[0], 12)}; names = (b"rTRC", b"gTRC", b"bTRC") if s.n == 3 else (b"kTRC",)
        if any(t not in tags for t in names) or p[16:20] != (b"RGB " if s.n == 3 else b"GRAY") or b"A2B0" in tags: bad(where, "colour profile without curves")
        s.curves = [curve(where, tags[t]) for t in names]; s.exact = False
        if s.n == 3:
            m = [[v / 65536 for v in struct.unpack(">3i", tags[t][8:20])] for t in (b"rXYZ", b"gXYZ", b"bXYZ")]; q = [[v / 65536 for v in c] for c in ((28578, 14581, 912), (25241, 46981, 6362), (9376, 3972, 46799))]; s.m = solve(q, m)
        return s
    def rgb(s, c):
        if not s.curves: return _cmyk_to_rgb(*c) if s.n == 4 else tuple(c) if s.n == 3 else (c[0],) * 3
        lin = [f(v) for f, v in zip(s.curves, c)]
        return tuple(srgb_encoded(sum(lin[j] * s.m[j][i] for j in range(3))) for i in range(3)) if s.n == 3 else (srgb_encoded(lin[0]),) * 3

def curve(where, d):
    if d[:4] == b"curv":
        n, = struct.unpack(">I", d[8:12]); v = struct.unpack(f">{n}H", d[12:12 + 2 * n])
        if n < 2: g = v[0] / 256 if n else 1.0; return lambda x: x ** g
        def f(x): p = x * (n - 1); i = min(int(p), n - 2); return (v[i] + (v[i + 1] - v[i]) * (p - i)) / 65535
        return f
    if d[:4] == b"para":
        k, _ = struct.unpack(">HH", d[8:12]); g, *r = [x / 65536 for x in struct.unpack(f">{(1, 3, 4, 5, 7)[k]}i", d[12:12 + 4 * (1, 3, 4, 5, 7)[k]])] if k < 5 else bad(where, "colour curve")
        if k == 0: return lambda x: x ** g
        if k == 3: a, b, c, e = r; return lambda x: (a * x + b) ** g if x >= e else c * x
        if k == 4: a, b, c, e, h, i = r; return lambda x: (a * x + b) ** g + h if x >= e else c * x + i
    bad(where, "colour curve")

def solve(q, m):
    """The rows of m as combinations of the rows of q (3 x 3)."""
    (a, b, c), (d, e, f), (g, h, i) = q; det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g); inv = [[(e * i - f * h) / det, (c * h - b * i) / det, (b * f - c * e) / det], [(f * g - d * i) / det, (a * i - c * g) / det, (c * d - a * f) / det], [(d * h - e * g) / det, (b * g - a * h) / det, (a * e - b * d) / det]]
    return [[sum(r[k] * inv[k][j] for k in range(3)) for j in range(3)] for r in m]

# ---- paths ----
def tidy(ops):
    """Path operators without the points CoreGraphics drops: a move that another move follows, and a second close."""
    out = []
    for o in ops:
        if out and (o[0] == "m" and out[-1][0] == "m"): out.pop()
        if o[0] == "h" and (not out or out[-1][0] == "h"): continue
        out.append(o)
    return out

def moved(ops, m):
    """The operators in the space that m leads to. A rectangle stays one when the matrix keeps it upright and does not mirror it, else it becomes ("re", four corners)."""
    a, b, c, d, e, f = m; t = lambda p: (a * p[0] + c * p[1] + e, b * p[0] + d * p[1] + f); out = []
    for k, *p in ops:
        if k != "re": out.append((k, *map(t, p))); continue
        (x, y), (w, h) = p
        if (b == c == 0 or a == d == 0) and w * h * (a * d - b * c) >= 0: (x0, y0), (x1, y1) = t((x, y)), t((x + w, y + h)); out.append(("re", (min(x0, x1), min(y0, y1)), (abs(x1 - x0), abs(y1 - y0))))
        else: out.append(("re", t((x, y)), t((x + w, y)), t((x + w, y + h)), t((x, y + h))))
    return out

def rectangle(ops):
    """((x, y), (width, height)) of a path that is one upright rectangle, else None."""
    if len(ops) == 1 and ops[0][0] == "re": return ops[0][1:] if len(ops[0]) == 3 else None
    k = "".join(o[0] for o in ops)
    if k not in ("mlllh", "mllllh"): return None
    p = [o[1] for o in ops[:-1]]
    if len(p) == 5 and p.pop() != p[0]: return None
    (ax, ay), (bx, by), (cx, cy), (dx, dy) = p
    if not (ay == by and bx == cx and cy == dy and dx == ax or ax == bx and by == cy and cx == dx and dy == ay): return None
    return (min(ax, cx), min(ay, cy)), (abs(cx - ax), abs(cy - ay))

def lines(ops):
    """The operators with every rectangle as four lines."""
    out = []
    for k, *p in ops:
        if k == "re" and len(p) == 2: (x, y), (w, h) = p; p = (x, y), (x + w, y), (x + w, y + h), (x, y + h)
        if k == "re": out += [("m", p[0]), *(("l", q) for q in p[1:]), ("h",)]
        else: out.append((k, *p))
    return out

def subpaths(ops):
    """[(subpath, closed)] as svgdraw has them."""
    out, start = [], None
    for k, *p in lines(ops):
        if k == "m": out.append([[p[0]], False]); start = p[0]
        elif k == "h": out[-1][1] = True
        else:
            if out[-1][1]: out.append([[start], False])  # a line after a close starts where the closed part began
            out[-1][0].append(tuple(p))
    return [(s, c) for s, c in out if len(s) > 1 or c]

class Clip:
    """What painting is cut to: rectangles are cut with each other, other paths are kept in their order."""
    def __init__(s, rect=None, paths=(), subs=()): s.rect, s.paths, s.subs, s._rect_sub = rect, paths, subs, None
    def cut(s, ops, evenodd):
        r = rectangle(ops)
        if not r: return Clip(s.rect, (*s.paths, (ops, evenodd)), (*s.subs, (subpaths(ops), evenodd)))
        return Clip(r if s.rect is None else meet(s.rect, r), s.paths, s.subs)

def meet(a, b):
    x0, y0 = max(a[0][0], b[0][0]), max(a[0][1], b[0][1]); x1, y1 = min(a[0][0] + a[1][0], b[0][0] + b[1][0]), min(a[0][1] + a[1][1], b[0][1] + b[1][1]); return ((x0, y0), (x1 - x0, y1 - y0)) if x1 > x0 and y1 > y0 else ((0, 0), (0, 0))

# ---- the file CoreGraphics writes ----
def digits(v):
    """A number as CoreGraphics writes it (1894 of 1894 probe values): seven significant digits; a value under 1 stops at the first of its digits, up to the ninth decimal, that leaves less than 1/100000 of a unit, and has
    zeros at its end when none does; a value under 0.000001 is 0."""
    a = abs(v)
    if a < 1e-6: return "0"
    if abs(a - round(a)) < 1e-6: return "%.0f" % v
    if a >= 1: return "%.7g" % v
    k = 6 - math.floor(math.log10(a))
    for j in range(k - 6, min(9, k - 1) + 1):
        x = a * 10.0 ** j
        if abs(x - round(x)) < 1e-5: return "%.*f" % (j, v)
    return "%.*f" % (k, v)

def wrap(pieces):
    out, col = [], 0
    for p in pieces:
        if out: s = "\n" if col > 72 else " "; out.append(s); col = 0 if s == "\n" else col + 1
        out.append(p); col += len(p)
    return "".join(out)

def spelled(ops):
    """The pieces of a path."""
    r = rectangle(ops); return [" ".join(digits(v) for p in r for v in p), "re"] if r else plain(ops)

def plain(ops): return [t for k, *p in lines(ops) for t in [*(digits(v) for q in p for v in q), k]]

class Content:
    """One content stream. Every state operator waits until a painted path needs it. group: the colour space of a transparency group."""
    group = None
    def __init__(s, w): s.w, s.out, s.clip, s.spaces, s.states, s.forms = w, ["q"], s, [], [], []; s.fresh()  # no clip yet: the first path writes `Q q`
    def fresh(s): s.line, s.intent, s.colour, s.raw, s.alpha = (1, 0, 0, 10, ((), 0)), "RelativeColorimetric", {k: ((0,), None, 1) for k in "fs"}, {"f": None, "s": None}, {"f": 1, "s": 1}
    def sync(s, clip):
        if clip is s.clip: return
        s.out += ["Q", "q"]; s.clip = clip; s.fresh()
        if clip:
            for ops, evenodd in clip.paths:
                s.w.clip_ops += len(ops)
                if s.w.clip_ops > 200000: raise W.SecurityError(s.w.where, "PDF exceeds clip path output limit")
                s.out += [*spelled(ops), "W*" if evenodd else "W", "n"]
            if clip.rect: s.out += [*spelled([("re", *clip.rect)]), "W", "n"]
    def opacity(s, k, v):
        if v != s.alpha[k]: s.alpha[k] = v; s.out += ["/" + s.w.state(s, "ca" if k == "f" else "CA", v), "gs"]
    def paint(s, g, ops, how):
        fill, stroke = how[0] in "fB", how[0] in "SB"; s.sync(g.clip)
        if stroke:
            new = (g.width, g.cap, g.join, g.miter, g.dash)
            for v, old, o in zip(new, s.line, "wJjMd"):
                if v != old: s.out += (["[", *map(digits, v[0]), "]"] if v[0] else ["[]"]) + [digits(v[1]), o] if o == "d" else [digits(v), o]
            s.line = new
        if g.intent != s.intent: s.intent = g.intent; s.out += ["/" + g.intent, "ri"]
        for k, on, op in (("f", fill, "sc"), ("s", stroke, "SC")):
            space, comps, alpha = (g.fill, g.stroke)[k == "s"]; alpha = (g.ca, g.CA)[k == "s"]
            if space.device and space.n == 4: space, comps = Space(3), _cmyk_to_rgb(*comps)
            c = (comps, None if space.device and space.n == 1 else space.key, alpha)
            if not on or c == s.colour[k]: continue
            if c[:2] != s.colour[k][:2] or s.raw[k] or c[1]:
                if s.raw[k] != space.key: s.out += ["/" + s.w.space(s, space), "cs" if k == "f" else "CS"]
                out_comps = _cmyk_to_rgb(*comps) if space.device and space.n == 4 else comps
                s.out += [*map(digits, out_comps), op]; s.raw[k] = None if space.device else space.key
            s.colour[k] = c; s.opacity(k, alpha)
        if stroke and g.ctm != (1, 0, 0, 1, 0, 0): mirrored = any(len(o) == 5 for o in moved(ops, g.ctm)); s.out += ["q", *map(digits, g.ctm), "cm", *(plain(ops) if mirrored else spelled(ops)), how, "Q"]
        else: s.out += [*spelled(moved(ops, g.ctm)), how]
    def form(s, clip, alpha):
        """Draws the transparency group whose content is written later; returns its Content."""
        s.w.count += 2; f = Content(s.w); f.ids = (s.w.count - 1, s.w.count); s.w.forms.append(f); f.name = f"Fm{len(s.w.forms)}"; s.forms.append(f); s.clip = s; s.sync(clip); s.opacity("f", alpha); s.out += ["/" + f.name, "Do"]; s.clip = s; return f
    def stream(s): return wrap(s.out + ["Q"]).encode()
    def resources(s):
        d = ["<<", "/ProcSet", "[", "/PDF", "]"]
        for n, names in (("ColorSpace", s.spaces), ("ExtGState", s.states), ("XObject", [(f.name, f.ids[1]) for f in s.forms])):
            if names: d += ["/" + n, "<<", *(t for a, i in sorted(names, key=lambda v: (len(v[0]), v[0])) for t in ("/" + a, f"{i} 0 R")), ">>"]
        return d + [">>"]

class Writer:
    def __init__(s, box, where="."): s.box, s.where, s.count, s.clip_ops, s.names, s.gs, s.forms, s.notes = box, where, 4, 0, {}, {}, [], set(); s.page = Content(s)
    def space(s, content, space):
        if space.key not in s.names:
            s.count += 1; s.names[space.key] = (f"Cs{len(s.names) + 1}", s.count, space)
            if space.device and space.n == 1: s.notes.add("it has a plain grey profile in place of Apple's")
        n = s.names[space.key][:2]
        if content and n not in content.spaces: content.spaces.append(n)
        return n[0]
    def state(s, content, k, v):
        if (k, v) not in s.gs: s.count += 1; s.gs[k, v] = (f"Gs{len(s.gs) + 1}", s.count)
        if s.gs[k, v] not in content.states: content.states.append(s.gs[k, v])
        return s.gs[k, v][0]
    def file(s, play):
        """play(content, form): paints the page and then each group into its Content."""
        play(s.page, None); objs = []; put = lambda i, d, st=None: objs.append((i, wrap(d), st)); num = lambda v: "[" + " ".join(map(digits, v)) + "]"
        def stream(i, d, raw, swap=False): z = zlib.compress(raw, 1); n, f = ["/Length", str(len(z))], ["/Filter", "/FlateDecode"]; put(i, ["<<", *d, *(f + n if swap else n + f), ">>"], z)
        old = W.XCODE == 26; res, page = (4, 3) if old else (3, 4)  # the CoreGraphics of Xcode 26.0's Mac numbers the page's content and resources the other way round
        if old and s.forms: s.notes.add("it has transparency groups, which were not compared with the PDF writer of Xcode 26")
        k = 0
        while k < len(s.forms): play(s.forms[k], k); k += 1  # a group in a group is added at the end
        stream(page, [], s.page.stream(), old); put(1, ["<<", "/Type", "/Page", "/Parent", "2 0 R", "/Resources", f"{res} 0 R", "/Contents", f"{page} 0 R", ">>"]); put(res, s.page.resources())
        for f in s.forms:
            stream(f.ids[1], ["/Type", "/XObject", "/Subtype", "/Form", "/FormType", "1", "/BBox", num(f.bounds), "/Resources", f"{f.ids[0]} 0 R", "/Group", "<<", "/S", "/Transparency", "/CS", f"{s.names[f.group.key][1]} 0 R", "/I", "true", "/K", "false", ">>"], f.stream()); put(f.ids[0], f.resources())
        for (key, v), (_, i) in s.gs.items(): put(i, ["<<", "/Type", "/ExtGState", "/" + key, "%.4g" % v, ">>"])
        for _, i, space in s.names.values():
            s.count += 1
            out_n, out_alt = (3, "DeviceRGB") if space.device and space.n == 4 else (space.n, space.alternate)
            stream(s.count, ["/N", str(out_n), "/Alternate", "/" + out_alt], space.profile)
            put(i, ["[", "/ICCBased", f"{s.count} 0 R", "]"])
        put(2, ["<<", "/Type", "/Pages", "/MediaBox", num(s.box), "/Count", "1", "/Kids", "[", "1 0 R", "]", ">>"]); put(s.count + 1, ["<<", "/Type", "/Catalog", "/Pages", "2 0 R", *(["/Version", "/1.4"] if s.forms else []), ">>"]); put(s.count + 2, ["<<", ">>"])
        out, at = bytearray(b"%PDF-1.3\n%\xc4\xe5\xf2\xe5\xeb\xa7\xf3\xa0\xd0\xc4\xc6\n"), {}
        for i, d, st in objs: at[i] = len(out); out += b"%d 0 obj\n%s\n" % (i, d.encode()) + (b"stream\n" + st + b"\nendstream\n" if st is not None else b"") + b"endobj\n"
        x = len(out); n = len(objs) + 1; z = "<" + "0" * 32 + ">"
        out += b"xref\n0 %d\n0000000000 65535 f \n" % n + b"".join(b"%010d 00000 n \n" % at[i] for i in range(1, n)) + f"trailer\n{wrap(['<<', '/Size', str(n), '/Root', f'{n - 2} 0 R', '/Info', f'{n - 1} 0 R', '/ID', '[', z, z, ']', '>>'])}\nstartxref\n{x}\n%%EOF\n".encode(); return bytes(out)

# ---- the page ----
def _cmyk_to_rgb(c, m, y, k):
    clamp = lambda v: max(0.0, min(1.0, v))
    c, m, y, k = clamp(c), clamp(m), clamp(y), clamp(k)
    return ((1.0 - c) * (1.0 - k), (1.0 - m) * (1.0 - k), (1.0 - y) * (1.0 - k))

def _pdf_str_text(b):
    if isinstance(b, bytes):
        return b.decode("latin1", errors="replace")
    return str(b)

class State:
    def __init__(s, clip):
        s.ctm, s.clip, s.fill, s.stroke, s.ca, s.CA, s.width, s.cap, s.join, s.miter, s.dash, s.intent = (1, 0, 0, 1, 0, 0), clip, (Space(1), (0,), 1), (Space(1), (0,), 1), 1, 1, 1, 0, 0, 10, ((), 0), "RelativeColorimetric"
        s.tm = s.tlm = (1, 0, 0, 1, 0, 0)
        s.font_size, s.leading, s.tc, s.tw, s.tz, s.tr, s.ts = 12.0, 0.0, 0.0, 0.0, 100.0, 0, 0.0
    def copy(s): g = State.__new__(State); g.__dict__.update(s.__dict__); return g

IGNORED = {"BMC": 1, "BDC": 2, "EMC": 0, "MP": 1, "DP": 2, "BX": 0, "EX": 0, "i": 1}
TEXT_OPS = {"BT": 0, "ET": 0, "Tc": 1, "Tw": 1, "Tz": 1, "TL": 1, "Tf": 2, "Tr": 1, "Ts": 1, "Td": 2, "TD": 2, "Tm": 6, "T*": 0, "Tj": 1, "TJ": 1, "'": 1, '"': 3}
COUNT = {**IGNORED, **TEXT_OPS, "q": 0, "Q": 0, "cm": 6, "w": 1, "J": 1, "j": 1, "M": 1, "d": 2, "ri": 1, "gs": 1, "m": 2, "l": 2, "c": 6, "v": 4, "y": 4, "h": 0, "re": 4, "S": 0, "s": 0, "f": 0, "F": 0, "f*": 0, "B": 0, "B*": 0, "b": 0, "b*": 0, "n": 0, "W": 0, "W*": 0, "CS": 1, "cs": 1, "G": 1, "g": 1, "RG": 3, "rg": 3, "K": 4, "k": 4, "BI": 0, "Do": 1}
UNDRAWN = {"sh": "shading"}

class Page:
    """Runs the content of the first page: every painted path goes to the Content that is being written and to the list of shapes."""
    def __init__(s, f, where):
        s.f, s.where, get = f, where, f.get; root = get(f.trailer["Root"]); page = get(root.get("Pages")); inherited = {}
        if (get((get((get(root.get("OCProperties")) or {}).get("D")) or {}).get("OFF")) or []): bad(where, "hidden layers")
        for _ in range(50):
            if not isinstance(page, dict): raise CarError(where, "the PDF document has no page")
            inherited.update({k: page[k] for k in ("Resources", "MediaBox", "CropBox") if k in page})
            if page.get("Type") == "Page" or "Kids" not in page: break
            page = next((get(k) for k in get(page["Kids"]) if get(k)), None)
        box = lambda k: (lambda v: (min(v[0], v[2]), min(v[1], v[3]), max(v[0], v[2]), max(v[1], v[3])))([get(x) for x in get(inherited[k])]) if inherited.get(k) else None
        s.box = box("MediaBox") or (0, 0, 612, 792); c = box("CropBox")
        if c: s.box = max(s.box[0], c[0]), max(s.box[1], c[1]), min(s.box[2], c[2]), min(s.box[3], c[3])
        x0, y0, x1, y1 = s.box
        if x1 <= x0 or y1 <= y0: bad(where, "page without a size")
        s.flip = (1, 0, 0, -1, -x0, y1); s.sheet = ((x0, y0), (x1 - x0, y1 - y0)); c = get(page.get("Contents"))
        if isinstance(c, list) and len(c) > 4096: raise W.SecurityError(where, "PDF exceeds content stream reference limit")
        s.raw = b"\n".join(f.data(get(v)) for v in (c if isinstance(c, list) else [page["Contents"]] if c else [])); s.res = get(inherited.get("Resources")) or {}
        s.top, s.notes, s.pending, s.spaces, s.forms, s.ops = S.Group(), set(), [], {}, 0, 0
    def play(s, content, form):
        """Runs the page (form None) or a transparency group."""
        if form is None: s.items, s.bounds = s.top, None; s.run(content, s.raw, s.res, State(None), 0); return
        st, g, items, depth = s.pending[form]; s.items, s.bounds = items, None; content.group = s.group(st, g[1])
        content.w.space(None, content.group); s.run(content, s.f.data(st), g[1], g[0], depth); b = s.bounds or [0, 0, 0, 0]; (x, y), (w, h) = s.sheet; content.bounds = max(b[0], x), max(b[1], y), min(b[2], x + w), min(b[3], y + h)
    def group(s, st, res):
        cs = s.f.get(s.f.get(st.d["Group"]).get("CS"))
        if cs is None: s.notes.add("a transparency group has no colour space"); return Space(3)
        return s.space(cs, res)
    def space(s, v, res):
        """The colour space for a name or an array."""
        v = s.f.get(v); named = s.f.get(s.f.get(res.get("ColorSpace")) or {}) or {}
        if isinstance(v, Name) and v in named and v not in ("DeviceRGB", "DeviceGray"): v = s.f.get(named[v])
        if isinstance(v, list) and len(v) == 1: v = s.f.get(v[0])
        if v in ("DeviceRGB", "RGB", "DeviceGray", "G"):
            if ("DefaultRGB" if "RGB" in v else "DefaultGray") in named: bad(s.where, "default colour space")
            return Space(3 if "RGB" in v else 1)
        if v in ("DeviceCMYK", "CMYK"):
            s.notes.add("CMYK colour converted to sRGB on Linux")
            return Space(4)
        if isinstance(v, list) and v and v[0] == "ICCBased":
            st = s.f.get(v[1]); n = s.f.get(st.d.get("N"))
            if n not in (1, 3): bad(s.where, "CMYK colour profile" if n == 4 else "colour profile")
            if id(st) not in s.spaces: s.spaces[id(st)] = Space(n, s.f.data(st)).read(s.where)
            return s.spaces[id(st)]
        bad(s.where, f"colour space {v[0] if isinstance(v, list) and v else v}")
    def grow(s, content, ops, g, how):
        """Adds a painted path to the bounds of the group."""
        p = [q for _, *pts in lines(moved(ops, g.ctm)) for q in pts]
        if not p: return
        e = 0
        if how[0] in "SB": e = g.width / 2 * (g.miter if g.join == 0 else 1) * math.sqrt(abs(g.ctm[0] * g.ctm[3] - g.ctm[1] * g.ctm[2])); s.notes |= {"a transparency group holds strokes with round or bevel joins"} if content.group and g.join else set()
        b = [min(q[0] for q in p) - e, min(q[1] for q in p) - e, max(q[0] for q in p) + e, max(q[1] for q in p) + e]; s.bounds = b if s.bounds is None else [min(s.bounds[0], b[0]), min(s.bounds[1], b[1]), max(s.bounds[2], b[2]), max(s.bounds[3], b[3])]
    def paint(s, content, g, ops, how):
        ops = tidy(ops)
        if not ops or all(o[0] in "mh" for o in ops): return
        content.paint(g, ops, how); s.grow(content, ops, g, how); path = subpaths(ops); m = S.mul(s.flip, g.ctm); clip = []
        if g.clip:
            clip = [(p, s.flip, eo) for p, eo in g.clip.subs]
            if g.clip.rect and (g.clip.rect[0][0] > s.box[0] or g.clip.rect[0][1] > s.box[1] or g.clip.rect[0][0] + g.clip.rect[1][0] < s.box[2] or g.clip.rect[0][1] + g.clip.rect[1][1] < s.box[3]):
                if g.clip._rect_sub is None: g.clip._rect_sub = subpaths([("re", *g.clip.rect)])
                clip.append((g.clip._rect_sub, s.flip, False))
        for k, (space, comps, _), alpha in (("f", g.fill, g.ca), ("s", g.stroke, g.CA)):
            if how[0] not in ("fB", "SB")[k == "s"]: continue
            s.notes |= set() if space.exact else {"it has colours of a profile other than sRGB: its pictures can differ too, and actool adds pictures in Display P3 when the profile has more colours than sRGB"}; colour = (*(255 * v for v in space.rgb(comps)), alpha); stroke = None
            if k == "s":
                if g.dash[0] and any(o[0] == "c" for o in ops): bad(s.where, "dashes along a curve")
                stroke = (g.width, ("butt", "round", "square")[g.cap], ("miter", "round", "bevel")[g.join], g.miter, list(g.dash[0]) if sum(g.dash[0]) else [], g.dash[1])
            s.items.append(S.Shape(path, m, how.endswith("*") and k == "f", colour, stroke, clip))
    def run(s, content, raw, res, g, depth):
        if depth > 20: bad(s.where, "forms that draw each other")
        x, args, stack, path, at, start, cut = Lexer(raw, 0, s.where, s.f._tokens), [], [], [], None, None, None; get = s.f.get; clamp = lambda v: max(0, min(1, v))
        def named(kind, n):
            v = get((get(res.get(kind)) or {}).get(n))
            if v is None: raise CarError(s.where, f"the PDF page names the {kind} /{n}, which it does not have")
            return v
        while True:
            o = x.value()
            if o is None: break
            s.ops += 1
            if s.ops > 500000: raise W.SecurityError(s.where, "PDF exceeds operator limit")
            if not isinstance(o, Op):
                if isinstance(o, int) and not -1 << 31 <= o < 1 << 31: bad(s.where, f"integer {o} of more than 32 bits (CoreGraphics stops there and leaves the page empty)")
                args.append(o); continue
            if o in UNDRAWN: bad(s.where, UNDRAWN[o])
            if o in ("sc", "scn", "SC", "SCN"): need = (g.fill if o[0] == "s" else g.stroke)[0].n
            elif o in COUNT: need = COUNT[o]
            else: bad(s.where, f"operator '{o}'")
            if len(args) < need or o not in ("BDC", "DP", "BMC", "MP", "d", "ri", "gs", "CS", "cs", "Do", "Tf", "Tj", "TJ", "'", '"') and any(isinstance(v, (str, bytes, list, dict)) for v in args): bad(s.where, f"operands of '{o}'")
            a, args = args[-need:] if need else [], []; pts = list(zip(a[::2], a[1::2])) if o in ("m", "l", "c", "v", "y", "re") else None
            if o == "q": stack.append(g.copy())
            elif o == "Q": g = stack.pop() if stack else g
            elif o == "cm": g.ctm = S.mul(g.ctm, tuple(a))
            elif o in "wJjM" and len(o) == 1: setattr(g, {"w": "width", "J": "cap", "j": "join", "M": "miter"}[o], a[0])
            elif o == "d": g.dash = (tuple(a[0]), a[1])
            elif o == "ri": g.intent = str(a[0])
            elif o == "gs":
                d = named("ExtGState", a[0])
                for k, v in d.items():
                    v = get(v)
                    if k in ("ca", "CA"): setattr(g, k, clamp(v))
                    elif k in ("LW", "LC", "LJ", "ML"): setattr(g, {"LW": "width", "LC": "cap", "LJ": "join", "ML": "miter"}[k], v)
                    elif k == "RI": g.intent = str(v)
                    elif k == "SMask" and v != "None": bad(s.where, "soft mask")
                    elif k == "BM" and (v[0] if isinstance(v, list) else v) not in ("Normal", "Compatible"): bad(s.where, f"blend mode {v}")
            elif o == "m": path.append(("m", pts[0])); at = start = pts[0]
            elif pts and o != "re":
                if at is None: bad(s.where, "path without a start")
                path.append(("l" if o == "l" else "c", *([at] if o == "v" else []), *pts, *([pts[-1]] if o == "y" else []))); at = pts[-1]
            elif o == "re": path.append(("re", *pts)); at = start = pts[0]
            elif o == "h": path += [("h",)] if path else []; at = start
            elif o in ("W", "W*"): cut = o == "W*"
            elif o in ("S", "s", "f", "F", "f*", "B", "B*", "b", "b*", "n"):
                if o in ("s", "b", "b*"): path.append(("h",))
                if o != "n": s.paint(content, g, path, {"s": "S", "F": "f", "b": "B", "b*": "B*"}.get(o, str(o)))
                if cut is not None: g.clip = (g.clip or Clip()).cut(moved(tidy(path), g.ctm), cut)
                path, at, cut = [], None, None
            elif o in ("CS", "cs"):
                sp = s.space(a[0], res)
                default_c = (0.0, 0.0, 0.0, 1.0) if sp.n == 4 else (0,) * sp.n
                setattr(g, "stroke" if o == "CS" else "fill", (sp, default_c, 1))
            elif o in ("sc", "scn", "SC", "SCN"): k = "fill" if o[0] == "s" else "stroke"; setattr(g, k, (getattr(g, k)[0], tuple(map(clamp, a)), 1))
            elif o in ("g", "G", "rg", "RG"): sp = s.space(Name("DeviceGray" if o in "gG" else "DeviceRGB"), res); setattr(g, "fill" if o.islower() else "stroke", (sp, tuple(map(clamp, a)), 1))
            elif o in ("k", "K"):
                rgb = _cmyk_to_rgb(*a)
                sp = s.space(Name("DeviceRGB"), res)
                setattr(g, "fill" if o.islower() else "stroke", (sp, rgb, 1))
                s.notes.add("CMYK colour converted to sRGB on Linux")
            elif o == "BT": g.tm = g.tlm = (1, 0, 0, 1, 0, 0)
            elif o == "ET": pass
            elif o == "Tc": g.tc = float(a[0])
            elif o == "Tw": g.tw = float(a[0])
            elif o == "Tz": g.tz = float(a[0])
            elif o == "TL": g.leading = float(a[0])
            elif o == "Tf": g.font_size = float(a[1])
            elif o == "Tr": g.tr = int(a[0])
            elif o == "Ts": g.ts = float(a[0])
            elif o in ("Td", "TD"):
                tx, ty = float(a[0]), float(a[1])
                if o == "TD": g.leading = -ty
                g.tlm = S.mul(g.tlm, (1, 0, 0, 1, tx, ty)); g.tm = g.tlm
            elif o == "Tm": g.tm = g.tlm = tuple(float(v) for v in a)
            elif o == "T*":
                g.tlm = S.mul(g.tlm, (1, 0, 0, 1, 0, -g.leading)); g.tm = g.tlm
            elif o in ("Tj", "TJ", "'", '"'):
                if o == '"':
                    g.tw, g.tc = float(a[0]), float(a[1])
                    g.tlm = S.mul(g.tlm, (1, 0, 0, 1, 0, -g.leading)); g.tm = g.tlm
                    items_t = [a[2]]
                elif o == "'":
                    g.tlm = S.mul(g.tlm, (1, 0, 0, 1, 0, -g.leading)); g.tm = g.tlm
                    items_t = [a[0]]
                elif o == "TJ" and isinstance(a[0], list):
                    items_t = a[0]
                else:
                    items_t = [a[0]]
                if g.tr != 3 and g.font_size != 0:
                    s.notes.add("PDF text rendered with built-in glyph outlines on Linux")
                    fs = abs(g.font_size)
                    hz = g.tz / 100.0
                    cur_x = 0.0
                    t_ops = []
                    for it in items_t:
                        if isinstance(it, (int, float)):
                            cur_x -= (it / 1000.0) * fs * hz
                            continue
                        txt = _pdf_str_text(it)
                        if not txt: continue
                        subs, width = S.text_subpaths(txt, cur_x, g.ts, fs, anchor="start", y_up=True, max_rects=500000 - s.ops, where=s.where)
                        for sub, _closed in subs:
                            s.ops += 1
                            if s.ops > 500000: raise W.SecurityError(s.where, "PDF exceeds operator limit")
                            x0, y0 = sub[0]
                            x1, y1 = sub[2][0]
                            t_ops.append(("re", (x0 * hz, y0), ((x1 - x0) * hz, y1 - y0)))
                        cur_x += (width + (fs / 7.0)) * hz
                    if t_ops:
                        tg = g.copy(); tg.ctm = S.mul(g.ctm, g.tm)
                        s.paint(content, tg, t_ops, "S" if g.tr == 1 else "B" if g.tr == 2 else "f")
            elif o == "BI":
                d = {}
                while True:
                    k = x.value()
                    if isinstance(k, Op) and k == "ID": break
                    if k is None: bad(s.where, "inline image missing ID")
                    if not isinstance(k, Name): bad(s.where, "inline image dictionary")
                    d[str(k)] = x.value()
                # Skip a single whitespace byte after ID per PDF spec.
                pos = x.i
                if pos < len(raw) and raw[pos:pos + 1] in (b"\r", b"\n", b" ", b"\t", b"\f", b"\0"):
                    if raw[pos:pos + 2] == b"\r\n": pos += 2
                    else: pos += 1
                m_ei = re.compile(rb"[\0\t\n\f\r ]EI(?=$|[\0\t\n\f\r ])").search(raw, pos)
                if not m_ei: bad(s.where, "inline image missing EI")
                img_raw = raw[pos:m_ei.start()]
                x.i = m_ei.end()
                iw = int(d.get("W", d.get("Width", 0)))
                ih = int(d.get("H", d.get("Height", 0)))
                bpc = int(d.get("BPC", d.get("BitsPerComponent", 8)))
                if d.get("IM") or d.get("ImageMask"): bad(s.where, "inline image mask")
                if iw <= 0 or ih <= 0 or iw * ih > W.MAX_PIXELS: bad(s.where, "invalid inline image dimensions")
                if bpc not in (1, 8): bad(s.where, f"inline image BitsPerComponent {bpc}")
                cs_val = d.get("CS", d.get("ColorSpace", "RGB"))
                cs_name = str(cs_val)
                if cs_name in ("G", "DeviceGray"): ncomp = 1
                elif cs_name in ("RGB", "DeviceRGB"): ncomp = 3
                elif cs_name in ("CMYK", "DeviceCMYK"): ncomp = 4
                else: bad(s.where, f"inline image colour space {cs_name}")
                if bpc == 1 and ncomp != 1: bad(s.where, f"1-bit inline image with colour space {cs_name}")
                flt = d.get("F", d.get("Filter"))
                if flt:
                    flt_map = {"Fl": "FlateDecode", "AHx": "ASCIIHexDecode", "A85": "ASCII85Decode"}
                    flist = [Name(flt_map.get(str(f), str(f))) for f in (flt if isinstance(flt, list) else [flt])]
                    img_raw = s.f.data(Stream({"Filter": flist}, img_raw))
                row_bytes_len = (iw * ncomp * bpc + 7) // 8
                expected_len = row_bytes_len * ih
                if len(img_raw) != expected_len:
                    bad(s.where, f"inline image data length {len(img_raw)} does not match expected {expected_len}")
                s.notes.add("PDF inline image converted to vector runs on Linux")
                def _px_rgb(row_bytes, px_idx):
                    if bpc == 1:
                        byte_i = px_idx // 8
                        bit = (row_bytes[byte_i] >> (7 - (px_idx % 8))) & 1
                        return (float(bit), float(bit), float(bit))
                    off = px_idx * ncomp
                    vals = [row_bytes[off + c] / 255.0 for c in range(ncomp)]
                    if ncomp == 1: return (vals[0], vals[0], vals[0])
                    if ncomp == 4: return _cmyk_to_rgb(*vals)
                    return (vals[0], vals[1], vals[2])
                ig = g.copy()
                rgb_sp = s.space(Name("DeviceRGB"), res)
                for py in range(ih):
                    rstart = py * row_bytes_len
                    rslice = img_raw[rstart:rstart + row_bytes_len]
                    y0 = 1.0 - (py + 1) / ih
                    rh = 1.0 / ih
                    px = 0
                    while px < iw:
                        col = _px_rgb(rslice, px)
                        px0 = px
                        px += 1
                        while px < iw and _px_rgb(rslice, px) == col: px += 1
                        s.ops += 1
                        if s.ops > 500000: raise W.SecurityError(s.where, "PDF exceeds operator limit")
                        ig.fill = (rgb_sp, col, 1)
                        s.paint(content, ig, [("re", (px0 / iw, y0), ((px - px0) / iw, rh))], "f")
            elif o == "Do":
                s.forms += 1
                if s.forms > 4096: raise W.SecurityError(s.where, "PDF exceeds form expansion limit")
                st = named("XObject", a[0]); kind = get(st.d.get("Subtype"))
                if kind != "Form": bad(s.where, "image" if kind == "Image" else f"XObject {kind}")
                n = g.copy(); own = get(st.d.get("Resources")) or res
                if "Matrix" in st.d: n.ctm = S.mul(n.ctm, tuple(get(v) for v in get(st.d["Matrix"])))
                x0, y0, x1, y1 = (get(v) for v in get(st.d["BBox"])); n.clip = (n.clip or Clip()).cut(moved([("re", (min(x0, x1), min(y0, y1)), (abs(x1 - x0), abs(y1 - y0)))], n.ctm), False)
                if (get(st.d.get("Group")) or {}).get("S") == "Transparency":
                    if depth: s.notes.add("a transparency group holds another one")
                    sub = S.Group(); sub.opacity = g.ca; sub.layer = True; s.items.append(sub); s.grow(content, [("re", *(n.clip.rect or s.sheet))], State(None), "f") if depth else None
                    content.form(g.clip, g.ca); n.clip = Clip(s.sheet, ()).cut([("re", *n.clip.rect)], False) if n.clip.rect else Clip(s.sheet); n.clip.paths = (g.clip or Clip()).paths + tuple(p for p in (n.clip.paths or ())); n.clip.subs = (g.clip or Clip()).subs + n.clip.subs; n.ca = n.CA = 1; s.pending.append((st, (n, own), sub, depth + 1))
                else: s.run(content, s.f.data(st), own, n, depth + 1)

def document(data, where):
    """(svgdraw.Document, the PDF file that actool keeps). notes of the document: why that file can differ from actool's; vectorcar.load() hands them to the stand-in."""
    p = Page(File(data, where), where); w = Writer(p.box, where); out = w.file(p.play); doc = S.Document(p.box[2] - p.box[0], p.box[3] - p.box[1], p.top, True)
    doc.notes = sorted(p.notes | w.notes | (set() if ZLIB() else {"this Python packs streams in another way than zlib level 1"})); return doc, out

def self_test():
    assert hashlib.sha256(srgb_profile()).hexdigest() == "2b3aa1645779a9e634744faf9b01e9102b0c9b88fd6deced7934df86b949af7e", "the public sRGB profile"
    page = lambda body, res="", box="0 0 8 8": (lambda b: b"%%PDF-1.4\n1 0 obj\n<</Type/Catalog/Pages 2 0 R>>\nendobj\n2 0 obj\n<</Type/Pages/Kids[3 0 R]/Count 1>>\nendobj\n3 0 obj\n<</Type/Page/Parent 2 0 R/MediaBox[%s]/Resources<<%s>>/Contents 4 0 R>>\nendobj\n4 0 obj\n<</Length %d>>\nstream\n%s\nendstream\nendobj\ntrailer\n<</Root 1 0 R>>\n" % (box.encode(), res.encode(), len(b), b))(body.encode("latin1"))
    def text(body, **k): out = document(page(body, **k), "t")[1]; return zlib.decompress(re.search(rb"stream\n(.*?)\nendstream", out, re.S)[1]).decode()
    assert text("") == "q Q" and text("0 g 1 1 2 2 re f") == "q Q q 1 1 2 2 re f Q"
    assert text("q 1 0 0 rg 2 0 0 2 1 1 cm 1 1 2 2 re f Q 0 0 5 5 re W n 0 0 1 RG 1 1 m 3 4 l S") == "q Q q /Cs1 cs 1 0 0 sc 3 3 4 4 re f Q q 0 0 5 5 re W n /Cs1 CS 0 0 1 SC 1\n1 m 3 4 l S Q"
    assert [digits(v) for v in (0.123456789, 1234567.8, 29.999999, 1.1e-6, 9e-7, -.5, 0.45982895, 1e7)] == ["0.1234568", "1234568", "30", "0.0000011", "0", "-0.5", "0.4598290", "10000000"]
    d = document(page("1 0 0 rg 1 2 3 4 re f"), "t")[0]; assert d.width == 8 and d.items[0].colour == (255, 0, 0, 1) and S.V.transform([d.items[0].path[0][0]], d.items[0].m)[0][0] == (1, 6)
    form = lambda body, group="/S/Transparency/CS/DeviceRGB": f"<</Subtype/Form/BBox[0 0 8 8]/Group<<{group}>>/Resources<</XObject<</G 6 0 R>>>>/Length {len(body)}>>\nstream\n{body}\nendstream\nendobj\n"; notes = lambda body, res="", *objs: document(page(body, res).replace(b"trailer", b"".join(f"{i} 0 obj\n{o}".encode() for i, o in enumerate(objs, 5)) + b"trailer"), "t")[0].notes; F = "/XObject<</F 5 0 R>>"; red = "1 0 0 rg 1 1 2 2 re f"
    grey = lambda d: f"<</N 1/Filter/ASCIIHexDecode/Length {2 * len(d) + 1}>>\nstream\n{d.hex()}>\nendstream\nendobj\n"
    assert notes("1 j 1 0 0 RG 1 1 2 2 re S") == notes("0 g 1 1 2 2 re f") == [] and notes("0.5 g 1 1 2 2 re f") == ["it has a plain grey profile in place of Apple's"]
    if W.XCODE != 26: assert notes("/F Do", F, form(red)) == [] and [len(notes("/F Do", F, *f)) for f in ((form(red, "/S/Transparency"),), (form("1 j 1 0 0 RG 1 1 2 2 re S"),), (form("/G Do"), form(red)))] == [1, 1, 1]
    assert "other than sRGB" in notes("/C cs 0.5 sc 1 1 2 2 re f", "/ColorSpace<</C[/ICCBased 5 0 R]>>", grey(grey_profile()))[0]
    assert document(page("/F 12 Tf BT 0 0 Td (A) Tj ET"), "t")[0].items
    assert document(page("1 0 0 0 k 0 0 5 5 re f"), "t")[0].items[0].colour[:3] == (0, 255, 255)
    assert document(page("/DeviceCMYK cs 0 0 0 1 sc 0 0 5 5 re f"), "t")[0].items[0].colour[:3] == (0, 0, 0)
    assert document(page("/DeviceCMYK cs 0 0 5 5 re f"), "t")[0].items[0].colour[:3] == (0, 0, 0)
    assert document(page("/DeviceCMYK CS 0 0 5 5 re S"), "t")[0].items[0].colour[:3] == (0, 0, 0)
    cmyk_grp_pdf = document(page("/F Do", F).replace(b"trailer", f"5 0 obj\n{form('1 0 0 0 k 1 1 2 2 re f', '/S/Transparency/CS/DeviceCMYK')}trailer".encode()), "t")[1]
    assert b"/N 3 /Alternate /DeviceRGB" in cmyk_grp_pdf and b"/N 4" not in cmyk_grp_pdf and b"/Alternate /DeviceCMYK" not in cmyk_grp_pdf
    cmyk_cs_pdf = document(page("/DeviceCMYK cs 0 0 5 5 re f"), "t")[1]
    assert b"/N 3 /Alternate /DeviceRGB" in cmyk_cs_pdf and b"/N 4" not in cmyk_cs_pdf and b"/Alternate /DeviceCMYK" not in cmyk_cs_pdf
    assert document(page("BI /W 2 /H 1 /CS /RGB /BPC 8 ID \xff\x00\x00\x00\x00\xff EI"), "t")[0].items
    for b in ("1 m", "zz", "0 0 2147483648 1 re f", "BI /W 2 /H 1 /CS /RGB /BPC 0 ID \x00 EI",
              "BI /W 2 /H 1 /CS /RGB /BPC 4 ID \x00\x00\x00 EI",
              "BI /W 2 /H 1 /CS /RGB /BPC 8 ID \xff\x00 EI",
              "BI /W 2 /H 1 /CS /Indexed /BPC 8 ID \x00\x00 EI",
              "BI /W 1 /H 1 /IM true /BPC 1 ID \x00 EI"):
        try: document(page(b), "t"); raise AssertionError(b)
        except CarError: pass
    try: document(page("/F 12 Tf BT 0 0 Td (" + ("A" * 60000) + ") Tj ET"), "t"); raise AssertionError("text DoS")
    except W.SecurityError: pass
    print("pdfdraw ok")

if __name__ == "__main__": self_test()
