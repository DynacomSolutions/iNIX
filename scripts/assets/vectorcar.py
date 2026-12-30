#!/usr/bin/env python3
"""Vector images (SVG and PDF files) of image sets: the container that keeps the file and the bitmaps actool draws from it (mo-u65lcr). Python 3 standard library only. unicar.py calls bitmaps().

The containers are exact: their keys, flags, sizes and content boxes were compared with Apple's actool 25098 on five platforms. The drawn pixels come from vraster.py: shapes made of rectangles are exact, slanted and
curved edges can differ in single pixels (those of a fill by one level, those of a stroke by more), so such a file is noted in car.inexact and the stand-in refuses it in strict mode."""
import math, os, re, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I does not put the script directory on the path
import svgdraw, svgdraw as S, unicar as U, vraster as V, vstroke, watchcar as W
CarError = W.CarError
VECTOR_EXT = (".svg", ".pdf")

def m255(a, b): t = a * b + 128; return (t + (t >> 8)) >> 8
MUL = [bytes(m255(a, b) for b in range(256)) for a in range(256)]
def up(v): return math.floor(v + .5)

FLAT = re.compile(rb"\xff{16,}|\0{16,}")
def product(a, b):
    """The coverage a cut by the mask b. A mask is mostly full or empty, so its long runs are not worked out pixel by pixel."""
    out, at, few = [], 0, lambda i, j: bytes(MUL[x][y] if x and y else 0 for x, y in zip(a[i:j], b[i:j]))
    for m in FLAT.finditer(b): i, j = m.span(); out += few(at, i), a[i:j] if b[i] else bytes(j - i); at = j
    return b"".join((*out, few(at, len(b))))
RUN = re.compile(rb"([^\0])\1*", re.S)
def runs(line):
    """(start, length, value) of the runs of one coverage other than 0."""
    return ((m.start(), m.end() - m.start(), line[m.start()]) for m in RUN.finditer(line))

MAX_MASK_BYTES = 64 * 1024 * 1024  # cap total cached clip mask bytes per page (mo-5p7xe5)
_MASK_ENTRY_OVERHEAD = 256  # approximate dict entry + key/metadata overhead
_MASK_ROW_OVERHEAD = 140  # approximate Python dict row slot + int key + bytes object header


def _mask_cost(m):
    return _MASK_ENTRY_OVERHEAD + sum(_MASK_ROW_OVERHEAD + len(line) for line in m.values())


class Page:
    """A premultiplied BGRA bitmap, top row first."""
    def __init__(s, w, h, frame=None):
        if w <= 0 or h <= 0 or w * h > W.MAX_PIXELS: raise CarError(".", f"unsupported picture of {w} x {h} pixels: exceeds pixel limit")
        s.w, s.h, s.rows, s.exact, s.masks, s.mask_bytes, s.frame = w, h, [bytearray(4 * w) for _ in range(h)], True, {}, [0], frame  # frame: the clip box of vraster.coverage
    def cut(s):
        """Does the clip box end inside a pixel?"""
        return s.frame is not None and any(set(f) - {0, 255} for f in V.framed(s.w, s.h, s.frame))
    def mask(s, clip):
        """The coverage left by all clip paths: {row: coverages}. clip: ((subpaths in pixels, even-odd rule), ...)."""
        m = s.masks.get(clip)
        if m is not None:
            s.masks[clip] = s.masks.pop(clip)  # LRU: move hit to end
            return m
        i = len(clip) - 1
        while i > 0 and clip[:i] not in s.masks: i -= 1
        m = s.masks[clip[:i]] if i else None
        for j in range(i, len(clip)):
            subs, evenodd = clip[j]
            c, exact = V.coverage([list(q) for q in subs], s.w, s.h, evenodd); s.exact &= exact
            m = c if m is None else {y: product(m[y], c[y]) for y in m.keys() & c.keys()}
        size = _mask_cost(m)
        while s.masks and s.mask_bytes[0] + size > MAX_MASK_BYTES:
            old_k = next(iter(s.masks))
            old_m = s.masks.pop(old_k)
            s.mask_bytes[0] -= _mask_cost(old_m)
        if size <= MAX_MASK_BYTES:
            s.masks[clip] = m
            s.mask_bytes[0] += size
        return m
    def fill(s, subs, evenodd, colour, clip=(), part=1):
        """Source over of a colour (r, g, b, alpha) through the coverage of an outline in pixels, y up."""
        cov, exact = V.coverage(subs, s.w, s.h, evenodd, frame=s.frame); s.exact &= exact
        if part < 1: thin = bytes(v * math.floor(256 * part) >> 8 for v in range(256)); cov = {y: line.translate(thin) for y, line in cov.items()}
        s.paint(cov, colour, clip)
    def paint(s, cov, colour, clip):
        """Source over of a colour through {row: coverages}."""
        r, g, b, a = colour; src = (up(b * a), up(g * a), up(r * a), up(255 * a)); sol = {}
        if clip: m = s.mask(clip); cov = {y: product(cov[y], m[y]) for y in cov.keys() & m.keys()}
        for y, line in cov.items():
            row = s.rows[y]
            for x, n, k in runs(line):
                p = sol.get(k)
                if p is None: t = bytes(MUL[c][k] for c in src); p = sol[k] = (t, MUL[255 - t[3]], [])
                t, keep, tab = p; i, j = 4 * x, 4 * (x + n)
                if t[3] == 255 or not any(row[i + 3:j:4]): row[i:j] = t * n
                elif n < 8:
                    for i in range(i, j, 4): row[i], row[i + 1], row[i + 2], row[i + 3] = (min(255, t[0] + keep[row[i]]), min(255, t[1] + keep[row[i + 1]]), min(255, t[2] + keep[row[i + 2]]), min(255, t[3] + keep[row[i + 3]]))
                else:
                    if not tab: tab += [bytes(min(255, c + v) for v in keep) for c in t]
                    for c in range(4): row[i + c:j:4] = row[i + c:j:4].translate(tab[c])
    def lay(s, page, alpha):
        """Source over of another page with one opacity."""
        s.exact &= page.exact; k = MUL[up(255 * alpha)]
        for row, src in zip(s.rows, page.rows):
            if not any(src): continue
            if not any(row): row[:] = src.translate(k); continue
            pairs = list(zip(memoryview(src).cast("I"), memoryview(row).cast("I"))); new = {}  # each pair of a pixel of the other page and one of this page is worked out once
            for a, b in set(pairs): t = [k[v] for v in a.to_bytes(4, sys.byteorder)]; keep = MUL[255 - t[3]]; new[a, b] = bytes(min(255, u + keep[v]) for u, v in zip(t, b.to_bytes(4, sys.byteorder))) if t[3] else b.to_bytes(4, sys.byteorder)
            row[:] = b"".join(map(new.__getitem__, pairs))

def _blur_rows(rows, w, h, rx, ry):
    """Deterministic separable box blur approximating Gaussian blur on premultiplied BGRA rows."""
    rx = min(32, max(0, int(round(rx))))
    ry = min(32, max(0, int(round(ry))))
    if rx == 0 and ry == 0: return rows
    cur = [bytearray(r) for r in rows]
    for _ in range(3 if (rx or ry) else 0):
        if rx > 0:
            nxt = [bytearray(4 * w) for _ in range(h)]
            span = 2 * rx + 1
            for y in range(h):
                src, dst = cur[y], nxt[y]
                for c in range(4):
                    acc = sum(src[4 * min(w - 1, max(0, x)) + c] for x in range(-rx, rx + 1))
                    for x in range(w):
                        dst[4 * x + c] = acc // span
                        x_out = max(0, x - rx)
                        x_in = min(w - 1, x + rx + 1)
                        acc += src[4 * x_in + c] - src[4 * x_out + c]
            cur = nxt
        if ry > 0:
            nxt = [bytearray(4 * w) for _ in range(h)]
            span = 2 * ry + 1
            for x in range(w):
                base = 4 * x
                for c in range(4):
                    acc = sum(cur[min(h - 1, max(0, y))][base + c] for y in range(-ry, ry + 1))
                    for y in range(h):
                        nxt[y][base + c] = acc // span
                        y_out = max(0, y - ry)
                        y_in = min(h - 1, y + ry + 1)
                        acc += cur[y_in][base + c] - cur[y_out][base + c]
            cur = nxt
    return cur

def _offset_rows(rows, w, h, dx, dy):
    ix, iy = int(round(dx)), int(round(dy))
    if ix == 0 and iy == 0: return [bytearray(r) for r in rows]
    out = [bytearray(4 * w) for _ in range(h)]
    for y in range(h):
        sy = y - iy
        if not (0 <= sy < h): continue
        src, dst = rows[sy], out[y]
        for x in range(w):
            sx = x - ix
            if 0 <= sx < w:
                dst[4 * x:4 * x + 4] = src[4 * sx:4 * sx + 4]
    return out

def _colormatrix_rows(rows, w, h, m):
    out = [bytearray(4 * w) for _ in range(h)]
    for y in range(h):
        src, dst = rows[y], out[y]
        for x in range(w):
            i = 4 * x
            b, g, r, a = src[i] / 255.0, src[i + 1] / 255.0, src[i + 2] / 255.0, src[i + 3] / 255.0
            if a > 0: r, g, b = r / a, g / a, b / a
            nr = max(0.0, min(1.0, m[0] * r + m[1] * g + m[2] * b + m[3] * a + m[4]))
            ng = max(0.0, min(1.0, m[5] * r + m[6] * g + m[7] * b + m[8] * a + m[9]))
            nb = max(0.0, min(1.0, m[10] * r + m[11] * g + m[12] * b + m[13] * a + m[14]))
            na = max(0.0, min(1.0, m[15] * r + m[16] * g + m[17] * b + m[18] * a + m[19]))
            dst[i] = up(nb * na * 255)
            dst[i + 1] = up(ng * na * 255)
            dst[i + 2] = up(nr * na * 255)
            dst[i + 3] = up(na * 255)
    return out

MAX_FILTER_PIXEL_OPS = 4_000_000  # cap total canvas_pixels * filter_ops per document

def _charge_filter(filter_budget, cost):
    if filter_budget is None: return
    filter_budget[0] -= cost
    if filter_budget[0] < 0: raise W.SecurityError(".", "SVG filter exceeds pixel operation budget")

def _apply_filters(page, filters, scale, filter_budget=None):
    """Apply parsed SVG filter primitives to a Page's premultiplied BGRA rows."""
    w, h = page.w, page.h
    if not filters: return
    px_count = w * h
    rows = page.rows
    for f in filters:
        op = f["op"]
        if op == "blur":
            rx = min(32, max(0, int(round(f["sx"] * scale))))
            ry = min(32, max(0, int(round(f["sy"] * scale))))
            passes = max(1, 3 * ((1 if rx > 0 else 0) + (1 if ry > 0 else 0)))
            _charge_filter(filter_budget, px_count * passes)
            rows = _blur_rows(rows, w, h, f["sx"] * scale, f["sy"] * scale)
        elif op == "offset":
            _charge_filter(filter_budget, px_count)
            rows = _offset_rows(rows, w, h, f["dx"] * scale, f["dy"] * scale)
        elif op == "colormatrix":
            _charge_filter(filter_budget, px_count)
            rows = _colormatrix_rows(rows, w, h, f["m"])
        elif op == "flood":
            _charge_filter(filter_budget, px_count)
            r, g, b, a = f["colour"]
            px = bytes((up(b * a), up(g * a), up(r * a), up(255 * a)))
            rows = [bytearray(px * w) for _ in range(h)]
        elif op == "drop-shadow":
            rx = min(32, max(0, int(round(f["sx"] * scale))))
            ry = min(32, max(0, int(round(f["sy"] * scale))))
            passes = 2 + 3 * ((1 if rx > 0 else 0) + (1 if ry > 0 else 0))
            _charge_filter(filter_budget, px_count * passes)
            sr, sg, sb, sa = f["colour"]
            sh = [bytearray(4 * w) for _ in range(h)]
            for y in range(h):
                src, dst = rows[y], sh[y]
                for x in range(w):
                    al = src[4 * x + 3] / 255.0 * sa
                    if al > 0:
                        dst[4 * x] = up(sb * al)
                        dst[4 * x + 1] = up(sg * al)
                        dst[4 * x + 2] = up(sr * al)
                        dst[4 * x + 3] = up(255 * al)
            sh = _offset_rows(_blur_rows(sh, w, h, f["sx"] * scale, f["sy"] * scale), w, h, f["dx"] * scale, f["dy"] * scale)
            comp = Page(w, h)
            comp.rows = sh
            fg = Page(w, h)
            fg.rows = rows
            comp.lay(fg, 1.0)
            rows = comp.rows
    page.rows = rows
    page.exact = False

def draw(items, page, m, scale, clips=None, filter_budget=None):
    """Draws svgdraw items; m maps the document's points to pixels with y up, scale is its size."""
    if clips is None: clips = {}
    if filter_budget is None: filter_budget = [MAX_FILTER_PIXEL_OPS]
    for it in items:
        if isinstance(it, svgdraw.Group):
            page.exact &= it.plain and len(it) == 1 or not page.cut()  # actool cuts the layer of a group with the clip box once more (fg-ios); a shape with a fill and a stroke is such a layer too
            if len(it) == 1 and not isinstance(it[0], svgdraw.Group) and not it.layer and not it.filters: draw([it[0].faded(it.opacity)], page, m, scale, clips, filter_budget)
            else:
                p = Page(page.w, page.h, page.frame); p.masks = page.masks; p.mask_bytes = page.mask_bytes; draw(it, p, m, scale, clips, filter_budget)
                if it.filters: _apply_filters(p, it.filters, scale, filter_budget)
                page.lay(p, it.opacity)
        else:
            clip = []
            for path, n, eo in it.clip:
                ck = (id(path), n, eo, m)
                if ck not in clips: clips[ck] = (tuple(map(tuple, V.transform([s for s, _ in path], S.mul(m, n)))), eo)
                clip.append(clips[ck])
            clip = tuple(clip); hairs = it.hairs(scale)
            if hairs: cov, exact = vstroke.hairs([(V.point(p, m), V.point(q, m), ends) for p, q, ends in hairs[0]], *hairs[1:], page.w, page.h, page.frame); page.exact &= exact; page.paint(cov, it.colour, clip)
            else:
                subs, evenodd, part = it.outline(scale)
                if subs: page.fill(V.transform(subs, m), evenodd, it.colour, clip, part); page.exact &= part == 1  # a thin stroke that is no set of lines
            if it.inexact: page.exact = False

def render(doc, scale, w, h):
    """The bitmap of w x h pixels with the document at `scale` pixels to the point in its bottom left corner."""
    p = Page(w, h, None if doc.pdf else (doc.width * scale, doc.height * scale)); draw(doc.items, p, (scale, 0, 0, -scale, 0, doc.height * scale), scale); return p

def container(car, key, name, data, kind, flags=4):
    """The rendition that keeps a vector file; an SVG file is compressed when that makes it smaller, a PDF file never is (its streams are)."""
    z = W.lzfse_pack(data) if kind == b" GVS" else data; packed = len(z) < len(data); body = z if packed else data
    car.add(key, U.csi(9, name, flags, 0, 0, 0, kind, W.tlv(1004, struct.pack("<If", 0, 1.0)) + W.tlv(1006, struct.pack("<I", 1)), b"DWAR" + struct.pack("<II", int(packed), len(body)) + body)); car.note(key)

def load(car, folder, fn):
    """(the drawing, the bytes the car keeps, the pixel format word) of a vector file; car.redone gets the reasons for which those bytes can differ from actool's."""
    path = os.path.join(folder, fn); data = U.read(folder, fn)
    with S.reading(path):
        if not fn.lower().endswith(".pdf"): return svgdraw.document(data, path), data, b" GVS"
        import pdfdraw
        doc, out = pdfdraw.document(data, path); car.redone.update({path: doc.notes} if doc.notes else {}); return doc, out, b" FDP"

def stored(page):
    """(rows, pixel format) of a page: grey drawings are kept as grey and alpha."""
    if all(r[0::4] == r[1::4] == r[2::4] for r in page.rows): return [bytes(v for i in range(0, 4 * page.w, 4) for v in (r[i], r[i + 3])) for r in page.rows], W.GA8
    return [bytes(r) for r in page.rows], b"BGRA"

def bitmaps(car, folder, done, base, flags, keep):
    """[Bmp] of an image set that has vector files. done: [(key attributes, entry)] as unicar.assign returns them."""
    out, slots = [], {}
    if len({U.SCALE in k for k, _ in done}) > 1: raise CarError(folder, 'the image set has a file for "Any" scale and files for single scales: give every file a scale, or keep one file')
    for k, e in done: slots.setdefault(tuple(sorted((a, v) for a, v in k.items() if a != U.SCALE and v)), []).append((k, e))
    gamuts = {s: tuple(p for p in s if p[0] != U.GAMUT) for s in slots if (U.GAMUT, 1) in s}
    for wide, plain in gamuts.items():  # a display-P3 vector without an sRGB one serves both
        if plain not in slots: slots[plain] = [(k, e) for k, e in slots[wide] if e["filename"].lower().endswith(VECTOR_EXT)]
    for slot, es in slots.items():
        vec = [(k, e) for k, e in es if e["filename"].lower().endswith(VECTOR_EXT)]; pix = [(k, e) for k, e in es if not e["filename"].lower().endswith(VECTOR_EXT)]; at = dict(slot)
        out += U.image_bitmaps(car, folder, pix, base, flags)
        if not vec: continue
        files = {k.get(U.SCALE, 0): (e, *load(car, folder, e["filename"])) for k, e in vec}; taken = {k.get(U.SCALE, 1) for k, _ in pix}; ext = 4 | flags & 64
        if keep:
            for s, (e, _, data, kind) in files.items(): container(car, {**at, **base, U.SCALE: s or 1, U.PART: U.VECTOR}, e["filename"], data, kind, ext)
        else: e, _, data, kind = files[max(files)]; container(car, {**at, **base, U.SCALE: 0}, e["filename"], data, kind, ext)
        for s in car.plat.vector_scales:
            if s in taken: continue
            own = s if s in files else min(files) if min(files) < 2 else max(files)  # the file for "Any" scale or 1x, else the one for the highest scale
            e, doc, _, _ = files[own]; per = s / (own or 1); fn = e["filename"]; path = os.path.join(folder, fn)
            with S.reading(path):
                w, h = (max(1, up(doc.width * s)), max(1, up(doc.height * s))) if doc.pdf else (math.ceil(doc.width * s - 1e-9), math.ceil(doc.height * s - 1e-9))
                if not doc.pdf and max(w, h) > 0xFFFF and w * h <= W.MAX_PIXELS:
                    cw, ch, cscale = S.clamp_dimensions(w, h)
                    w, h = cw, ch
                    rscale = s * cscale
                    p_page = Page(w, h, (doc.width * rscale, doc.height * rscale))
                    draw(doc.items, p_page, (rscale, 0, 0, -rscale, 0, doc.height * rscale), rscale)
                    p_page.exact = False
                    page = p_page
                    car.notes.append(f"{path}: note: scaled down proportionally to {w} x {h} pixels to fit the 65535 px CoreUI side limit")
                else:
                    page = render(doc, s, *S.sized(path, w, h))  # a file for 2x fills the bitmap all the same
            if not page.exact: car.inexact.add(path)
            rows, fmt = stored(page); n = U.BYTES[fmt]; lay, rect, box = 12, None, struct.pack("<5I", 1, 0, h - min(h, up(doc.height * per)), min(w, up(doc.width * per)), min(h, up(doc.height * per)))
            place = w, h
            if e.get("resizing"):
                lay, cut, slices = U.slicing(folder, e["resizing"], s); xs, ys, _, _ = cut(w, h); rows = [b"".join(rows[y][x * n:(x + m) * n] for x, m in xs) for y0, m0 in ys for y in range(y0, y0 + m0)]; w, h = sum(m for _, m in xs), sum(m for _, m in ys); box = slices(w, h)
            if e.get("alignment-insets"): rect = U.insets(folder, e["alignment-insets"], w, h, s)
            key = {**at, **base, U.SCALE: s}; car.note(key); out.append(U.Bmp(key, fn, flags | 4, w, h, rows, fmt, False, box, rect, lay, solid=all(r[n - 1::n].count(255) == w for r in rows), place=place))  # a drawing counts as opaque only where it is stored alone
    return out

def self_test():
    svg = lambda b, w=8, h=8: f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}">{b}</svg>'.encode(); page = lambda t, s=1: render(svgdraw.document(t, "t"), s, 8 * s, 8 * s)
    p = page(svg('<rect x="1" y="2" width="3" height="4" fill="#336699"/>')); assert p.exact and bytes(p.rows[2]) == bytes(4) + bytes((0x99, 0x66, 0x33, 255)) * 3 + bytes(16) and not any(p.rows[1])
    p = page(svg('<rect width="8" height="8" fill="#ff0000"/><rect width="8" height="8" fill="#0000ff" fill-opacity=".5"/>')); assert bytes(p.rows[0][:4]) == bytes((128, 0, 127, 255)), bytes(p.rows[0][:4])
    p = page(svg('<g opacity=".5"><rect width="8" height="8" fill="#ff0000"/><rect width="4" height="8" fill="#0000ff"/></g>')); assert bytes(p.rows[0][:4]) == bytes((128, 0, 0, 128)) and bytes(p.rows[0][16:20]) == bytes((0, 0, 128, 128))
    assert not page(svg('<path d="M1 1L7 2L3 7Z"/>')).exact
    # Filter pixel-op budget rejects excessive repeated blurs cleanly.
    big = svg('<defs><filter id="f"><feGaussianBlur stdDeviation="4"/></filter></defs>' + ('<rect width="1024" height="1024" filter="url(#f)"/>' * 2), w=1024, h=1024)
    try: render(svgdraw.document(big, "t"), 1, 1024, 1024); raise AssertionError("filter budget DoS")
    except W.SecurityError: pass
    print("vectorcar ok")

if __name__ == "__main__": self_test()
