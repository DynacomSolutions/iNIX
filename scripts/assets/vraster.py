#!/usr/bin/env python3
"""Anti-aliased path coverage as CoreGraphics works it out for bitmap contexts (mo-u65lcr). Python 3 standard library only.

Every rule was fitted to the alpha channels of bitmaps that Apple's actool 25098 drew from probe SVG files (black shapes on clear), never taken from Apple code:
  * a path is clipped to the canvas; positions are 1/4096 px, y points up; an edge carries dx/dy and dy/dx cut to 1/4096 and is walked from its lower end;
  * a pixel row is split at every vertex and at every crossing of two edges; in such a part the edges are sorted, and only those where the path's inside begins or ends count;
  * coverage is the area in 1/256, cut, at most 255; a path that is one axis-aligned rectangle, its sides moved outwards to 1/256 px (1/8192 px of tolerance), multiplies its two overlaps instead;
  * curves are cubic Beziers cut by adaptive forward differencing in power-of-two steps, limit 0.4 px on the difference terms.
coverage() reports whether only rectangles were drawn: those are exact, a slanted or curved edge can differ from actool by one level in single pixels (56 of 109510 edge pixels of the probes)."""
import bisect, math
F = 12; ONE = 1 << F; KAPPA = 0.5522847498307936; LIMIT = 0.4; EPS = 1e-6

def FRAC(a, b): return a * b // 255
FRACS = [bytes(FRAC(a, b) for a in range(256)) for b in range(256)]  # translate tables

def tdiv(a, b): q = abs(a) // abs(b); return q if (a < 0) == (b < 0) else -q
def fix(v): return math.floor(v * ONE + .5)

def flatten(p0, p1, p2, p3):
    """The points after p0 of a cubic in pixels, in 1/4096 px."""
    e = [[a, d - a, 6 * (b - 2 * c + d), 6 * (a - 2 * b + c)] for a, b, c, d in zip(p0, p1, p2, p3)]; n, out = 1, []
    while max(abs(v) for c in e for v in c[2:]) > LIMIT:
        for c in e: c[2] = (c[2] + c[3]) / 8; c[1] = (c[1] - c[2]) / 2; c[3] /= 4
        n *= 2
        if n > 1 << 16: raise ValueError("a curve of more than a thousand million pixels")
    while n > 1:
        for c in e: c[0] += c[1]; t = c[2]; c[1] += t; c[2] += t - c[3]; c[3] = t
        out.append((fix(e[0][0]), fix(e[1][0]))); n -= 1
        if max(abs(v) for c in e for v in c[2:]) > LIMIT:
            while max(abs(v) for c in e for v in c[2:]) > LIMIT and n < 1 << 16:
                for c in e: c[2] = (c[2] + c[3]) / 8; c[1] = (c[1] - c[2]) / 2; c[3] /= 4
                n *= 2
        else:
            while n % 2 == 0 and max(max(abs(c[2] * 8 - c[3] * 4), abs(c[3] * 4)) for c in e) <= LIMIT:
                for c in e: c[1] += c[1] + c[2]; c[3] *= 4; c[2] = c[2] * 8 - c[3]
                n //= 2
    out.append((fix(p3[0]), fix(p3[1]))); return out

def clip(poly, w, h):
    """The polygon inside the canvas, in 1/4096 px."""
    for ax, lim, sg in ((0, 0, 1), (0, w << F, -1), (1, 0, 1), (1, h << F, -1)):
        if all((p[ax] - lim) * sg >= 0 for p in poly): continue
        out = []
        for a, b in zip(poly, poly[1:] + poly[:1]):
            if (a[ax] - lim) * sg >= 0: out.append(a)
            if ((a[ax] - lim) * sg >= 0) != ((b[ax] - lim) * sg >= 0): d = b[ax] - a[ax]; o = 1 - ax; v = a[o] + (2 * (b[o] - a[o]) * (lim - a[ax]) + abs(d) * (1 if d > 0 else -1)) // (2 * d); out.append((lim, v) if ax == 0 else (v, lim))
        poly = out
        if len(poly) < 3: return []
    return poly

def rectangle(subs):
    """(x0, y0, x1, y1) of a path that is one axis-aligned rectangle, else None. subs: subpaths as [start, (p,), (c1, c2, p), ...]."""
    if len(subs) != 1 or any(len(s) != 1 for s in subs[0][1:]): return None
    p = [subs[0][0]] + [s[0] for s in subs[0][1:]]
    if len(p) == 5 and p[4] == p[0]: p = p[:4]
    if len(p) != 4: return None
    if not (p[0][1] == p[1][1] and p[1][0] == p[2][0] and p[2][1] == p[3][1] and p[3][0] == p[0][0] or p[0][0] == p[1][0] and p[1][1] == p[2][1] and p[2][0] == p[3][0] and p[3][1] == p[0][1]): return None
    return min(p[0][0], p[2][0]), min(p[0][1], p[2][1]), max(p[0][0], p[2][0]), max(p[0][1], p[2][1])

def polygons(subs, w, h):
    """The subpaths as clipped polygons in 1/4096 px."""
    beyond = lambda x, y: max(x) < -1 or min(x) > w + 1 or max(y) < -1 or min(y) > h + 1  # clip() leaves nothing of such a curve: its end is enough
    for s in subs:
        p = [(fix(s[0][0]), fix(s[0][1]))]; at = s[0]
        for q in s[1:]:
            if len(q) == 1 or beyond(*zip(at, *q)): p.append((fix(q[-1][0]), fix(q[-1][1])))
            else: p += flatten(at, *q)
            at = q[-1]
        p = [a for i, a in enumerate(p) if i == 0 or a != p[i - 1]]
        if len(p) > 1 and p[0] == p[-1]: p.pop()
        if len(p) > 2:
            p = clip(p, w, h)
            if len(p) > 2: yield p

def framed(w, h, size):
    """The coverage of the columns and of the rows (from the bottom) by a clip box of size (width, height) whose lower left corner is that of the canvas; its sides go to the nearest 1/256 px."""
    def part(n, v): e = math.floor(v * 256 + .5) / 256; k = max(0, min(n, math.floor(e))); return b"\xff" * k + bytes((math.floor(255 * (e - k) + 1e-9),) if 0 <= k < n and e > k else ()) + bytes(max(0, n - k - (1 if e > k else 0)))
    return part(w, size[0]), part(h, size[1])

def boxed(line, fx, f):
    """A row of coverages through a clip box; f: the share of the box in this row."""
    j = len(fx) - len(fx.lstrip(b"\xff")); return (line[:j] if f == 255 else line[:j].translate(FRACS[f])) + bytearray(v * (k * f // 255) // 255 for v, k in zip(line[j:], fx[j:]))  # the columns before j have no part of its right side

PARTS = 1 << 20  # more than any winding number
def inside(wn, erases):
    """Is a place inside a path that is put together from parts? wn: the sum of the winding numbers in all parts, each times a power of PARTS; erases: for each part, does it take away from the parts before it?"""
    got = False
    for e in erases:
        n = (wn + PARTS // 2) % PARTS - PARTS // 2; wn = (wn - n) // PARTS
        if n: got = not e
    return got

def coverage(subs, w, h, evenodd=False, add=False, frame=None, parts=None):
    """{row from the top: bytearray of w coverages} for the rows that are not empty, and whether the rule is exact. subs in pixels, y up; add: overlapping parts add up (the lines of a stroke of at most one pixel);
    frame: (width, height) of a clip box in pixels: a rectangle is cut to it side by side, another shape pixel by pixel; parts: instead of subs, the parts [(does it erase?, subs), ...] of one path in their order."""
    if parts and len(parts) == 1 and not parts[0][0]: subs, parts = parts[0][1], None
    r = None if parts else rectangle(subs); out = {}; fx, fy = framed(w, h, frame) if frame else (None, None)
    if r:
        if not frame: fx, fy = b"\xff" * w, b"\xff" * h
        lo, hi = lambda v: math.floor(v * 256 + 1 / 32) / 256, lambda v: math.ceil(v * 256 - 1 / 32) / 256; x0, y0, x1, y1 = lo(r[0]), lo(r[1]), hi(r[2]), hi(r[3]); xs = bytearray(w)
        part = lambda a, b, c, clip: max(0, math.floor(255 * (c + 1 - max(a, c)) + 1e-9) + math.floor(255 * (min(b, c + 1) - c) + 1e-9) * clip[c] // 255 - 255)  # the clip box takes its share of the higher side only (fr2-ios)
        a, b = max(0, math.floor(x0)), min(w, math.ceil(x1)); m, n = max(a, math.ceil(x0)), min(b, math.floor(x1))  # the columns from m to n are covered in full
        if m < n: xs[m:n] = fx[m:n]
        for c in range(a, b):
            if m <= c < n: continue
            xs[c] = part(x0, x1, c, fx)
        for c in range(max(0, math.floor(y0)), min(h, math.ceil(y1))):
            f = part(y0, y1, c, fy)
            if f: out[h - 1 - c] = bytearray(xs) if f == 255 else xs.translate(FRACS[f])
        return out, True
    E, ev, erases = [], set(), [e for e, _ in parts or ()]  # an edge: (low y, high y, x at the low end, dx, dx/dy, dy/|dx|, direction)
    for unit, p in ((PARTS ** i, p) for i, (_, q) in enumerate(parts or [(False, subs)]) for p in polygons(q, w, h)):
        for (x0, y0), (x1, y1) in zip(p, p[1:] + p[:1]):
            ev.add(y0)
            if y0 == y1: continue
            sg = unit
            if y0 > y1: x0, y0, x1, y1, sg = x1, y1, x0, y0, -unit
            dx, dy = x1 - x0, y1 - y0; E.append((y0, y1, x0, dx, tdiv(dx << F, dy), tdiv(dy << F, abs(dx)) if dx else 0, sg))
    if not E: return out, False
    E.sort(); ev = sorted(ev); act, k = [], 0
    for cy in range(E[0][0] >> F, -(-max(e[1] for e in E) >> F)):
        lo, hi = cy << F, (cy + 1) << F
        while k < len(E) and E[k][0] < hi: act.append(E[k]); k += 1
        act = [e for e in act if e[1] > lo]; ys = [lo] + ev[bisect.bisect_right(ev, lo):bisect.bisect_left(ev, hi)] + [hi]; todo = list(zip(ys, ys[1:]))[::-1]; row = {}
        while todo:
            a, b = todo.pop(); L = sorted(((e[2] + e[3] * (a - e[0]) / (e[1] - e[0]), e[2] + e[3] * (b - e[0]) / (e[1] - e[0]), e) for e in act if e[0] <= a and e[1] >= b), key=lambda t: t[:2]); cut = set()
            if not L: continue
            top = L[0][1]
            for i, q in enumerate(L):  # the exact lines decide which edges cross; the walk below uses their cut slopes
                if q[1] < top - EPS:
                    for p in L[:i]:
                        if p[1] > q[1] + EPS and p[0] < q[0] - EPS: cut.add(math.floor(a + (b - a) * (q[0] - p[0]) / (p[1] - q[1] + q[0] - p[0]) + .5))
                else: top = max(top, q[1])
            cut = sorted(c for c in cut if a < c < b)
            if cut: z = [a] + cut + [b]; todo += list(zip(z, z[1:]))[::-1]; continue
            L = [(e[2] + ((a - e[0]) * e[4] >> F), e[2] + ((b - e[0]) * e[4] >> F), e) for _, _, e in sorted(L, key=lambda t: t[0] + t[1])]; wn = 0
            for xa, xb, e in L:
                old = wn; wn += e[6]
                if add: sg = e[6]
                elif evenodd: sg = 1 if wn & 1 else -1
                elif parts:
                    sg = inside(wn, erases) - inside(old, erases)
                    if not sg: continue
                elif (old != 0) == (wn != 0): continue
                else: sg = 1 if wn else -1
                piece(row, a, b, xa, xb, e, sg)
        line, cover, at = bytearray(w), 0, 0
        for cx in sorted(row):
            if cx >= w: break
            cv, ar = row[cx]; v = min(255, abs(cover) >> 4)
            if v and cx > at: line[at:cx] = bytes((v,)) * (cx - at)
            if cx >= 0: line[cx] = min(255, abs((cover + cv << 13) - ar) >> 17); at = cx + 1
            cover += cv
        v = min(255, abs(cover) >> 4)
        if v and at < w: line[at:w] = bytes((v,)) * (w - at)
        if fx: line = boxed(line, fx, fy[cy])
        if any(line): out[h - 1 - cy] = line
    return out, False

def piece(row, ya, yb, x, xb, e, sg):
    """Adds the part of an edge from (x, ya) to (xb, yb) to row[column] = [height, height * doubled distance from the column's left side]."""
    y0, _, x0, dx, _, m, _ = e; y = ya; cx = x >> F if dx >= 0 else (x - 1) >> F
    while dx:
        X = (cx + 1 if dx > 0 else cx) << F
        if not (xb > X if dx > 0 else xb < X): break
        v = y0 + (abs(X - x0) * m >> F); d = (v - y) * sg
        if d: c = row.setdefault(cx, [0, 0]); c[0] += d; c[1] += d * (x + X - 2 * (cx << F))
        x, y = X, v; cx += 1 if dx > 0 else -1
    d = (yb - y) * sg
    if d: c = row.setdefault(cx, [0, 0]); c[0] += d; c[1] += d * (x + xb - 2 * (cx << F))

# ---- outlines of the basic shapes ----
def ellipse(cx, cy, rx, ry):
    """Four quarter arcs, from the right end through the bottom of the SVG (y down)."""
    a, b = KAPPA * rx, KAPPA * ry
    return [[(cx + rx, cy), ((cx + rx, cy + b), (cx + a, cy + ry), (cx, cy + ry)), ((cx - a, cy + ry), (cx - rx, cy + b), (cx - rx, cy)), ((cx - rx, cy - b), (cx - a, cy - ry), (cx, cy - ry)), ((cx + a, cy - ry), (cx + rx, cy - b), (cx + rx, cy))]]

def point(p, m): a, b, c, d, e, f = m; return a * p[0] + c * p[1] + e, b * p[0] + d * p[1] + f
def transform(subs, m):
    a, b, c, d, e, f = m; t = lambda p: (a * p[0] + c * p[1] + e, b * p[0] + d * p[1] + f); return [[t(s[0])] + [tuple(t(p) for p in q) for q in s[1:]] for s in subs]

def self_test():
    full = lambda subs, eo=False: {y: bytes(r) for y, r in coverage(subs, 8, 8, eo)[0].items()}
    box = lambda x0, y0, x1, y1: [(x0, y0), ((x1, y0),), ((x1, y1),), ((x0, y1),)]
    assert full([box(1, 1, 3, 3)]) == {5: b"\0\xff\xff\0\0\0\0\0", 6: b"\0\xff\xff\0\0\0\0\0"}
    assert full([box(1.5, 1, 3, 2)]) == {6: b"\0\x7f\xff\0\0\0\0\0"} and full([box(1.5, 1, 3, 2), box(4, 1, 5, 2)]) == {6: b"\0\x80\xff\0\xff\0\0\0"}  # one rectangle 127, in a path of two 128
    assert full([box(0, 0, 8, 8), box(2, 2, 4, 4)], True)[4] == b"\xff\xff\0\0\xff\xff\xff\xff" and full([box(0, 0, 8, 8), box(2, 2, 4, 4)])[4] == b"\xff" * 8
    assert full([[(1, 1), ((5, 1),), ((1, 5),)]])[3] == b"\0\x80\0\0\0\0\0\0" and full([box(-4, -4, 20, 1)]) == {7: b"\xff" * 8}
    assert full([[(1, 1), ((7, 7),), ((7, 1),), ((1, 7),)]])[3][3:5] == b"\x80\x80", "a path that crosses itself fills both sides of the crossing"
    assert coverage(None, 8, 8, parts=[(False, [box(0, 0, 8, 1.5)]), (True, [box(2, 0, 4, 1.5)]), (False, [box(3, 0, 4, 1.5)])])[0][6] == b"\x80\x80\0\x80\x80\x80\x80\x80", "a part that erases leaves no edge behind"
    c = coverage(ellipse(4, 4, 3, 3), 8, 8)[0]; assert sum(sum(r) for r in c.values()) in range(7150, 7260) and c[4] == c[3], "a circle of radius 3"
    print("vraster ok")

if __name__ == "__main__": self_test()
