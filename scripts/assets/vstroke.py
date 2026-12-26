#!/usr/bin/env python3
"""The outline of a stroked path, to be filled with the non-zero rule (mo-u65lcr). Python 3 standard library only.

outline(path, width, cap, join, limit) takes [(subpath, closed)] with subpaths as [start, (p,), (c1, c2, p), ...] and returns subpaths of the same form. Lines give straight sides, a curve gives offset cubic curves (cut
in halves until the offset is close), round caps and joins are arcs of the pen's circle. The two sides of an open subpath and its caps are one outline; a closed subpath gives two outlines that run against each other."""
import math, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I does not put the script directory on the path
TOL = 0.01  # points: how far an offset curve may lie from the true one
THIN = (1 - 1 / 1024, 1 + 1 / 128)  # the two halves of a line that is at most one pixel wide

def norm(x, y): l = math.hypot(x, y); return (x / l, y / l) if l else None
def split(b):
    m = lambda p, q: ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2); a, c, d = m(b[0], b[1]), m(b[1], b[2]), m(b[2], b[3]); e, f = m(a, c), m(c, d); g = m(e, f); return (b[0], a, e, g), (g, f, d, b[3])

def tangents(b):
    """The directions of a cubic at its two ends; None for a curve that is one point."""
    p = [q for q in b]; d0 = next((v for v in (norm(q[0] - p[0][0], q[1] - p[0][1]) for q in p[1:]) if v), None); d1 = next((v for v in (norm(p[3][0] - q[0], p[3][1] - q[1]) for q in p[2::-1]) if v), None); return (d0, d1) if d0 and d1 else None

def side(b, r, depth=0):
    """The cubic curves at distance r to the left (y down: r > 0 is to the right) of a cubic."""
    t = tangents(b); (x0, y0), (x1, y1) = t; at = lambda p, d: (p[0] - d[1] * r, p[1] + d[0] * r); q0, q3 = at(b[0], t[0]), at(b[3], t[1])
    chord = math.hypot(b[3][0] - b[0][0], b[3][1] - b[0][1]); k = math.hypot(q3[0] - q0[0], q3[1] - q0[1]) / chord if chord else 1
    q = (q0, (q0[0] + (b[1][0] - b[0][0]) * k, q0[1] + (b[1][1] - b[0][1]) * k), (q3[0] + (b[2][0] - b[3][0]) * k, q3[1] + (b[2][1] - b[3][1]) * k), q3)
    if depth < 6:
        val = lambda c, u: tuple((1 - u) ** 3 * c[0][i] + 3 * (1 - u) ** 2 * u * c[1][i] + 3 * (1 - u) * u * u * c[2][i] + u ** 3 * c[3][i] for i in (0, 1)); der = lambda c, u: norm(*(3 * (1 - u) ** 2 * (c[1][i] - c[0][i]) + 6 * (1 - u) * u * (c[2][i] - c[1][i]) + 3 * u * u * (c[3][i] - c[2][i]) for i in (0, 1)))
        for u in (.25, .5, .75):
            p, d = val(b, u), der(b, u)
            if d is None or math.dist(at(p, d), val(q, u)) > TOL or x0 * x1 + y0 * y1 < .5: h = split(b); return side(h[0], r, depth + 1) + side(h[1], r, depth + 1) if all(tangents(x) for x in h) else [q]
    return [q]

def turn(c, a, b, r):
    """Cubic arcs of the pen's circle about c from the direction a to b (unit vectors), the shorter way; half a turn runs through a turned right."""
    t = math.atan2(a[0] * b[1] - a[1] * b[0], a[0] * b[0] + a[1] * b[1]); n = max(1, math.ceil(abs(t) / (math.pi / 2) - 1e-9)); h = t / n; k = 4 / 3 * math.tan(h / 4) * r; out, d = [], a
    for i in range(n):
        e = b if i == n - 1 else (d[0] * math.cos(h) - d[1] * math.sin(h), d[0] * math.sin(h) + d[1] * math.cos(h)); p, q = (c[0] + d[0] * r, c[1] + d[1] * r), (c[0] + e[0] * r, c[1] + e[1] * r); out.append(((p[0] - d[1] * k, p[1] + d[0] * k), (q[0] + e[1] * k, q[1] - e[0] * k), q)); d = e
    return out

def join(out, c, d0, d1, r, kind, limit):
    """Goes from the end of one side to the start of the next about the vertex c; r is signed like in side()."""
    a, b = (-d0[1] * r, d0[0] * r), (-d1[1] * r, d1[0] * r); cross = d0[0] * d1[1] - d0[1] * d1[0]; dot = d0[0] * d1[0] + d0[1] * d1[1]; end = (c[0] + b[0], c[1] + b[1])
    if abs(cross) < 1e-9 and dot > 0: return
    if cross * r >= 0 and abs(cross) >= 1e-9: out.append((c,)); out.append((end,)); return  # the inner side
    R = abs(r)
    if kind == "round": out += turn(c, (a[0] / R, a[1] / R), (b[0] / R, b[1] / R), R); return
    if kind == "miter" and dot > -1 + 1e-9 and 2 / (1 + dot) <= limit * limit: k = 1 / (1 + dot); out.append(((c[0] + (a[0] + b[0]) * k, c[1] + (a[1] + b[1]) * k),))
    out.append((end,))

def cap(out, c, d, r, kind):
    """The end of an open subpath at c in the direction d, from the side r to the side -r."""
    a = (-d[1] * r, d[0] * r); e = (c[0] - a[0], c[1] - a[1])
    if kind == "round": q = turn(c, (a[0] / abs(r), a[1] / abs(r)), d, abs(r)); out += q + turn(c, d, (-a[0] / abs(r), -a[1] / abs(r)), abs(r)); return
    if kind == "square": s = abs(r); out.append(((c[0] + a[0] + d[0] * s, c[1] + a[1] + d[1] * s),)); out.append(((e[0] + d[0] * s, e[1] + d[1] * s),))
    out.append((e,))

def outline(path, width, cap_kind="butt", join_kind="miter", limit=4.0):
    r, res = width / 2, []
    for sub, closed in path:
        segs, at = [], sub[0]
        for s in sub[1:]:
            b = (at, *s) if len(s) == 3 else (at, at, s[0], s[0]); at = s[-1]; t = tangents(b)
            if t: segs.append((b, len(s) == 1, *t))
        if closed and at != sub[0]: b = (at, at, sub[0], sub[0]); segs.append((b, True, *tangents(b)))
        if not segs:
            if len(sub) > 1 or closed:
                c = sub[0]
                if cap_kind == "round": res.append([(c[0] + r, c[1])] + turn(c, (1, 0), (0, 1), r) + turn(c, (0, 1), (-1, 0), r) + turn(c, (-1, 0), (0, -1), r) + turn(c, (0, -1), (1, 0), r))
                elif cap_kind == "square": q = r * math.sqrt(2); res.append([(c[0], c[1] - q), ((c[0] + q, c[1]),), ((c[0], c[1] + q),), ((c[0] - q, c[1]),)])  # CoreGraphics takes the diagonal for the direction of a line without a length
            continue
        back = [((b[3], b[2], b[1], b[0]), ln, (-t1[0], -t1[1]), (-t0[0], -t0[1])) for b, ln, t0, t1 in reversed(segs)]
        def run(ss, ring):
            """One side of the stroke, r to the same hand all along."""
            b, ln, t0, _ = ss[0]; first = (b[0][0] - t0[1] * r, b[0][1] + t0[0] * r); out = []
            for i, (b, ln, t0, t1) in enumerate(ss):
                if ln: out.append(((b[3][0] - t1[1] * r, b[3][1] + t1[0] * r),))
                else: out += [tuple(q[1:]) for q in side(b, r)]
                if i + 1 < len(ss) or ring: join(out, b[3], t1, ss[(i + 1) % len(ss)][2], r, join_kind, limit)
            return first, out
        f, a = run(segs, closed)
        if closed: g, b = run(back, True); res += [[f] + a, [g] + b]
        else: g, b = run(back, False); cap(a, segs[-1][0][3], segs[-1][3], r, cap_kind); cap(b, back[-1][0][3], back[-1][3], r, cap_kind); res.append([f] + a + b)
    return res

def drawn(path, cap):
    """The parts of a path that a stroke draws: a part that is one point is drawn only when it has a line, or is closed, and round or square caps (th3-ios)."""
    return [(sub, closed) for sub, closed in path if any(p != sub[0] for s in sub[1:] for p in s) or cap != "butt" and (len(sub) > 1 or closed)]

def lines(path):
    """[(start, end, (is the start an end of the path?, is the end?))] of a path of straight lines, without those that have no length; None when it has curves, or a part that is one point."""
    if any(len(s) != 1 for sub, _ in path for s in sub[1:]): return None
    out = []
    for sub, closed in path:
        p = [sub[0]] + [s[0] for s in sub[1:]] + [sub[0]] * closed; q = [(a, b) for a, b in zip(p, p[1:]) if a != b]
        if not q: return None
        out += [(a, b, (not closed and i == 0, not closed and i == len(q) - 1)) for i, (a, b) in enumerate(q)]
    return out

def bar(path, width, cap):
    """The outline of an open path that runs along one line parallel to an axis in one direction: a rectangle, also with square caps or with points on its way (square and fwd2 of th1-ios). None for any other path."""
    found = lines(path); r = width / 2
    if not found or len(path) > 1 or cap == "round" or path[0][1]: return None
    i = int(found[0][0][0] == found[0][1][0]); at = found[0][0][1 - i]; way = [b[i] > a[i] for a, b, _ in found]  # i: 0 for a line along x, 1 for one along y
    if any(p[1 - i] != at for a, b, _ in found for p in (a, b)) or len(set(way)) > 1: return None
    lo, hi = sorted((found[0][0][i], found[-1][1][i])); k = r if cap == "square" else 0; p = [(lo - k, at - r), (hi + k, at - r), (hi + k, at + r), (lo - k, at + r)]; p = [q[::-1] for q in p] if i else p; return [[p[0], *((q,) for q in p[1:])]]

def hairs(found, width, longer, w, h, frame=None):
    """({row: coverages}, is it exact?), as from vraster.coverage(), for a path of straight lines that is at most one pixel wide. found: lines() in pixels, y up; longer: what a cap adds to an end of the path; frame: the clip box.
    One line parallel to an axis is a rectangle (th0-ios). In a longer path, for which a line without a length is enough (point and same of th3-ios), each line is one pixel wide about its place and counts for its width; the lines add up, and nothing lies outside the whole pixels of the true stroke
    (th1-ios, th2-ios). Slanted lines are within two levels, and the pixels at the inner side of a corner can differ by more."""
    import vraster as V
    several = len(found) > 1; still = [a for a, b, _ in found if a == b]; found = [t for t in found if t[0] != t[1]]; flat = [abs(a[1] - b[1]) < 1e-6 for a, b, _ in found]; upright = [abs(a[0] - b[0]) < 1e-6 for a, b, _ in found]; r = width / 2; rows, box = {}, [w, h, 0, 0]
    ends = [[(c[0] + k * e * longer * (b[0] - a[0]) / l, c[1] + k * e * longer * (b[1] - a[1]) / l) for c, k, e in ((a, -1, ea and s), (b, 1, eb and s))] for (a, b, (ea, eb)), s in zip(found, map(max, flat, upright)) for l in [math.dist(a, b)]]  # a slanted line gets no caps
    if not several and (flat[0] or upright[0]):
        (x0, x1), (y0, y1) = (sorted(v) for v in zip(*ends[0])); u, v = (0, r) if flat[0] else (r, 0)
        return V.coverage([[(x0 - u, y0 - v), ((x1 + u, y0 - v),), ((x1 + u, y1 + v),), ((x0 - u, y1 + v),)]], w, h, frame=frame)[0], width * 256 >= 1  # actool leaves a trace of a thinner line (tiny of hl0-ios)
    share = lambda v: math.floor(255 * math.ceil(256 * v - 1 / 32) / 256 + 1e-9); shared = []
    def add(x, y, v):
        if v and 0 <= y < h and 0 <= x < w: q = rows.setdefault(y, bytearray(w)); shared.extend([1] * (q[x] > 0 and not shared)); q[x] = min(255, q[x] + v)
    for (p, q), along_x, along_y in zip(ends, flat, upright):
        dx, dy = q[0] - p[0], q[1] - p[1]; l = math.hypot(dx, dy); n, m = r * abs(dy) / l, r * abs(dx) / l
        for x, y in (p, q): box = [min(box[0], x - n), min(box[1], y - m), max(box[2], x + n), max(box[3], y + m)]
        if along_x or along_y:
            i = int(along_y); at = p[1 - i] - .5; k = math.floor(at + 1 / 512); low = share(k + 1 - at) if at - k > 1 / 512 else 255; lo, hi = sorted((p[i], q[i]))  # i: 0 for a line along x, 1 for one along y
            for side, v in ((k, low), (k + 1, 256 - low if low < 255 else 0)):
                v = math.floor(v * width + 1e-9)
                for c in range(max(0, math.floor(lo)), min((w, h)[i], math.ceil(hi))): part = math.floor(v * (min(hi, c + 1) - max(lo, c)) + 1e-6); add(*((c, side) if not i else (side, c)), part); shared.extend([1] * (v > 0 and not part and len(found) > 1 and not shared))  # many dashes that are too short to count can make a visible part
        else:
            t = l / max(abs(dx), abs(dy)) / 2; (a, b), (c, d) = ((0, -t * THIN[0]), (0, t * THIN[1])) if abs(dx) >= abs(dy) else ((-t * THIN[0], 0), (t * THIN[1], 0))
            left, right = max(0, math.floor(min(p[0], q[0])) - 1), min(w, math.ceil(max(p[0], q[0])) + 1)  # only the columns of the line: whole pixels change nothing in the coverage
            if left < right:
                for y, line in V.coverage([[(p[0] + a - left, p[1] + b), ((q[0] + a - left, q[1] + b),), ((q[0] + c - left, q[1] + d),), ((p[0] + c - left, p[1] + d),)]], right - left, h)[0].items():
                    for x in range(len(line) - len(line.lstrip(b"\0")), len(line.rstrip(b"\0"))): add(x + left, h - 1 - y, math.floor(line[x] * width + 1e-9))
    x0, y0, x1, y1 = math.floor(box[0] + 1e-6), math.floor(box[1] + 1e-6), math.ceil(box[2] - 1e-6), math.ceil(box[3] - 1e-6); out = {}; fx, fy = V.framed(w, h, frame) if frame else (None, None)
    for y, q in rows.items():
        line = bytearray(max(0, x0)) + q[max(0, x0):x1]; line += bytes(w - len(line))
        if fx: line = V.boxed(line, fx, fy[y])
        if y0 <= y < y1 and any(line): out[h - 1 - y] = line
    return out, all(map(max, flat, upright)) and not (still and longer) and (not shared or all(abs(v % 1 - .5) < 1e-6 for a, b, _ in found for v in (*a, *b)))  # lines that share pixels are exact when they lie on whole pixels

def dashed(path, dashes, offset):
    """The path cut into dashes; lines only (a dashed curve returns None)."""
    if any(len(s) != 1 for sub, _ in path for s in sub[1:]): return None
    d = dashes * 2 if len(dashes) % 2 else dashes; total = sum(d); out = []; long = sum(math.dist(a[-1], b[-1]) for sub, _ in path for a, b in zip([(sub[0],), *sub[1:]], sub[1:]))
    if min(d) < 0 or not 0 < total or long / total * len(d) > 0xffff: raise ValueError(f"a line of {long:g} points in dashes of {dashes}")
    for sub, closed in path:
        p = [sub[0]] + [s[0] for s in sub[1:]] + ([sub[0]] if closed else []); k, left = 0, offset % total
        while left >= d[k]: left -= d[k]; k = (k + 1) % len(d)
        left = d[k] - left; cur = [p[0]] if k % 2 == 0 else None
        for a, b in zip(p, p[1:]):
            l = math.dist(a, b); at = 0
            while l - at > left + 1e-12:
                at += left; q = (a[0] + (b[0] - a[0]) * at / l, a[1] + (b[1] - a[1]) * at / l)
                if cur: out.append(([cur[0]] + [(v,) for v in cur[1:]] + [(q,)], False)); cur = None
                else: cur = [q]
                k = (k + 1) % len(d); left = d[k]
            left -= l - at
            if cur: cur.append(b)
        if cur and len(cur) > 1: out.append(([cur[0]] + [(v,) for v in cur[1:]], False))
    return out

def self_test():
    import vraster as V
    row = lambda subs, y, eo=False: list(V.coverage(subs, 16, 16, eo)[0].get(y, bytes(16)))
    line = outline([([(2, 8), ((14, 8),)], False)], 2); assert row(line, 7) == [0, 0] + [255] * 12 + [0, 0] == row(line, 8) and not any(row(line, 6)), line
    sq = outline([([(2, 8), ((14, 8),)], False)], 2, "square"); assert row(sq, 7) == [0] + [255] * 14 + [0]
    box = outline([([(4, 4), ((12, 4),), ((12, 12),), ((4, 12),)], True)], 2); assert row(box, 8) == [0, 0, 0, 255, 255] + [0] * 6 + [255, 255, 0, 0, 0] and row(box, 3) == [0] * 3 + [255] * 10 + [0] * 3
    ring = outline([(V.ellipse(8, 8, 5, 5)[0], True)], 2); assert row(ring, 8)[2] > 230 and row(ring, 8)[8] == 0 and abs(sum(sum(r) for r in V.coverage(ring, 16, 16)[0].values()) / 255 - 20 * math.pi) < .6
    dot = outline([([(8, 8), ((8, 8),)], False)], 6, "round"); assert abs(sum(sum(r) for r in V.coverage(dot, 16, 16)[0].values()) / 255 - 9 * math.pi) < .2
    hair = lambda more, width=1.0, longer=0: {y: list(r[4:14]) for y, r in hairs(more, width, longer, 16, 16)[0].items()}; line = lambda a, b, ends=(1, 1): (a, b, ends)
    assert hair([line((4, 8), (12, 8))], .5) == {7: [63] * 8 + [0, 0], 8: [63] * 8 + [0, 0]} and hair([line((5, 8.5), (11, 8.5))], 1, .5)[7] == [127, *[255] * 6, 127, 0, 0], "one line is a rectangle"
    ell = lambda f: [line((4 + f, 20 - f), (20 + f, 20 - f), (1, 0)), line((20 + f, 20 - f), (20 + f, 6 - f), (0, 1))]; rows, exact = hairs(ell(.25), 1, 0, 24, 24); assert list(rows[4][4:22]) == [143, *[191] * 14, 238, 191, 0] and not exact, "lines add up"
    rows, exact = hairs(ell(.5), 1, 0, 24, 24); assert exact and sorted(rows) == list(range(4, 19)) and list(rows[4][3:22]) == [0, 127, *[255] * 15, 254, 0] and list(rows[9][18:23]) == [0, 0, 255, 0, 0], "lines on whole pixels"
    assert [(s[0], s[1][0]) for s, _ in dashed([([(0, 0), ((10, 0),)], False)], [4, 2], 0)] == [((0, 0), (4, 0)), ((6, 0), (10, 0))]
    line = lambda *p: [([p[0], *((q,) for q in p[1:])], False)]; assert bar(line((2, 8), (11, 8)), 2, "square") and bar(line((2, 8), (11, 8)), 2, "butt") != bar(line((2, 8), (11, 8)), 2, "square") and not bar(line((2, 8), (11, 9)), 2, "butt")
    print("vstroke ok")

if __name__ == "__main__": self_test()
