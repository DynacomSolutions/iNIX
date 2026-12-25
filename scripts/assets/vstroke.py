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

def thin(path, width, scale):
    """The outline of a path of straight lines that is at most one pixel wide on the bitmap (`scale` pixels to the unit): each line is a parallelogram whose ends are cut along its minor axis, without joins or caps.
    None when the path has curves or is wider. Horizontal and vertical lines are exact, slanted ones are within two levels."""
    if width * scale > 1 + 1e-9 or any(len(s) != 1 for sub, _ in path for s in sub[1:]): return None
    out = []
    for sub, closed in path:
        p = [sub[0]] + [s[0] for s in sub[1:]] + ([sub[0]] if closed else [])
        for a, b in zip(p, p[1:]):
            dx, dy = b[0] - a[0], b[1] - a[1]; l = math.hypot(dx, dy)
            if not l: continue
            if abs(dx) >= abs(dy): t = width / 2 * l / abs(dx); u, v = (0, t * THIN[0]), (0, -t * THIN[1])
            else: t = width / 2 * l / abs(dy); u, v = (-t * THIN[0], 0), (t * THIN[1], 0)
            q = [(a[0] + u[0], a[1] + u[1]), ((b[0] + u[0], b[1] + u[1]),), ((b[0] + v[0], b[1] + v[1]),), ((a[0] + v[0], a[1] + v[1]),)]
            out.append(q if (dx * (v[1] - u[1]) - dy * (v[0] - u[0])) > 0 else [q[0], q[3], q[2], q[1]])
    return out

def dashed(path, dashes, offset):
    """The path cut into dashes; lines only (a dashed curve returns None)."""
    if any(len(s) != 1 for sub, _ in path for s in sub[1:]): return None
    d = dashes * 2 if len(dashes) % 2 else dashes; total = sum(d); out = []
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
    th = thin([([(4, 8), ((12, 8),)], False)], 1, 1); assert row([[(x, 16 - y) for x, y in [q[0]] + [s[0] for s in q[1:]]] and [(q[0][0], 16 - q[0][1])] + [((s[0][0], 16 - s[0][1]),) for s in q[1:]] for q in th] + [[(20, 20), ((21, 20),), ((21, 21),)]], 7)[4:12] == [129] * 8
    assert [(s[0], s[1][0]) for s, _ in dashed([([(0, 0), ((10, 0),)], False)], [4, 2], 0)] == [((0, 0), (4, 0)), ((6, 0), (10, 0))]
    print("vstroke ok")

if __name__ == "__main__": self_test()
