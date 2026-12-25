#!/usr/bin/env python3
"""ASTC 4x4 LDR: a decoder for all 2D LDR block types and a small encoder (7.INIX-460). Python 3 standard library only.

  decode_image(data, w, h, bw=4, bh=4) -> bytes   RGBA, 4 bytes per pixel: the top 8 bits of the decoded 16 bit channels (what the sRGB profile defines)
  decode_block(block16, bw, bh) -> [(r, g, b, a)]  16 bit channels, one tuple per texel (row major); a reserved or HDR block gives None
  encode_image(rgba, w, h) -> bytes                one partition, one plane, 4x4 weight grid (3 bit weights), RGBA direct endpoints (mode 12) in range 192
Format: ASTC specification 1.0 (Khronos Data Format spec, chapter ASTC); the decoder is checked against Apple's TextureConverter (scripts/assets/make_evidence_460.py)."""
import struct, sys

QW = [2, 3, 4, 5, 6, 8, 10, 12, 16, 20, 24, 32]  # weight ranges by quant method
# range -> (extra bits k, 1 trit / 2 quint / 0 plain)
KB = {2: (1, 0), 3: (0, 1), 4: (2, 0), 5: (0, 2), 6: (1, 1), 8: (3, 0), 10: (1, 2), 12: (2, 1), 16: (4, 0), 20: (2, 2), 24: (3, 1), 32: (5, 0), 40: (3, 2), 48: (4, 1), 64: (6, 0),
      80: (4, 2), 96: (5, 1), 128: (7, 0), 160: (5, 2), 192: (6, 1), 256: (8, 0)}
CQ = [6, 8, 10, 12, 16, 20, 24, 32, 40, 48, 64, 80, 96, 128, 160, 192, 256]  # colour ranges, ascending

def ise_bits(n, r):
    k, t = KB[r]
    return n * k + ((8 * n + 4) // 5 if t == 1 else (7 * n + 2) // 3 if t == 2 else 0)

def _trits(T):
    b = lambda i: T >> i & 1
    if (T >> 2 & 7) == 7: c = ((T >> 5 & 7) << 2) | (T & 3); t4 = 2; t3 = 2
    else:
        c = T & 31
        if (T >> 5 & 3) == 3: t4 = 2; t3 = b(7)
        else: t4 = b(7); t3 = T >> 5 & 3
    if (c & 3) == 3: t2 = 2; t1 = c >> 4 & 1; t0 = ((c >> 3 & 1) << 1) | ((c >> 2 & 1) & ~(c >> 3 & 1) & 1)
    elif (c >> 2 & 3) == 3: t2 = 2; t1 = 2; t0 = c & 3
    else: t2 = c >> 4 & 1; t1 = c >> 2 & 3; t0 = ((c >> 1 & 1) << 1) | ((c & 1) & ~(c >> 1 & 1) & 1)
    return (t0, t1, t2, t3, t4)

def _quints(Q):
    if (Q >> 1 & 3) == 3 and (Q >> 5 & 3) == 0:
        q2 = ((Q & 1) << 2) | (((Q >> 4 & 1) & ~(Q & 1) & 1) << 1) | ((Q >> 3 & 1) & ~(Q & 1) & 1); return (4, 4, q2)
    if (Q >> 1 & 3) == 3: q2 = 4; c = ((Q >> 3 & 3) << 3) | ((~(Q >> 5) & 3) << 1) | (Q & 1)
    else: q2 = Q >> 5 & 3; c = Q & 31
    if (c & 7) == 5: return (c >> 3, 4, q2)
    return (c & 7, c >> 3, q2)

TRIT = [_trits(t) for t in range(256)]; QUINT = [_quints(q) for q in range(128)]
TRIT_INV = {}; QUINT_INV = {}
for _t in range(256): TRIT_INV.setdefault(TRIT[_t], _t)
for _q in range(128): QUINT_INV.setdefault(QUINT[_q], _q)

class Bits:
    def __init__(self, v): self.v = v  # int, bit 0 = first bit
    def get(self, pos, n): return (self.v >> pos) & ((1 << n) - 1)

def ise_decode(stream, n, r):
    """n values of range r from an int bit stream (bit 0 first)."""
    k, t = KB[r]; out = []; pos = 0
    if t == 0:
        for _ in range(n): out.append((stream >> pos) & ((1 << k) - 1)); pos += k
        return [(v, 0) for v in out]
    if t == 1:
        for g in range(0, n, 5):
            cnt = min(5, n - g); m = []; T = 0
            # layout: m0 T0-1 m1 T2-3 m2 T4 m3 T5-6 m4 T7
            tb = [(2, 0), (2, 2), (1, 4), (2, 5), (1, 7)]
            for i in range(5):
                m.append((stream >> pos) & ((1 << k) - 1)); pos += k
                nb, sh = tb[i]; T |= ((stream >> pos) & ((1 << nb) - 1)) << sh; pos += nb
                if i == cnt - 1 and cnt < 5: pass
            tr = TRIT[T]; out += [(m[i], tr[i]) for i in range(cnt)]
        return out
    for g in range(0, n, 3):
        cnt = min(3, n - g); m = []; Q = 0; qb = [(3, 0), (2, 3), (2, 5)]
        for i in range(3):
            m.append((stream >> pos) & ((1 << k) - 1)); pos += k
            nb, sh = qb[i]; Q |= ((stream >> pos) & ((1 << nb) - 1)) << sh; pos += nb
        qu = QUINT[Q]; out += [(m[i], qu[i]) for i in range(cnt)]
    return out

def ise_encode(vals, r):
    """vals: list of (low bits m, trit/quint d). Returns (int stream, bit count)."""
    k, t = KB[r]; n = len(vals); pos = 0; s = 0
    if t == 0:
        for m, _ in vals: s |= m << pos; pos += k
        return s, pos
    gsz, tb = (5, [(2, 0), (2, 2), (1, 4), (2, 5), (1, 7)]) if t == 1 else (3, [(3, 0), (2, 3), (2, 5)])
    for g in range(0, n, gsz):
        grp = vals[g:g + gsz]; d = [v[1] for v in grp] + [0] * (gsz - len(grp))
        code = TRIT_INV[tuple(d)] if t == 1 else QUINT_INV[tuple(d)]
        for i in range(gsz):
            m = grp[i][0] if i < len(grp) else 0
            s |= m << pos; pos += k; nb, sh = tb[i]; s |= ((code >> sh) & ((1 << nb) - 1)) << pos; pos += nb
    return s, ise_bits(n, r)

def unq_colour(m, d, r):
    k, t = KB[r]
    if t == 0: return _rep(m, k, 8)
    a = 0x1FF if m & 1 else 0; b = m >> 1 & 1; c = m >> 2 & 1; dd = m >> 3 & 1; e = m >> 4 & 1; f = m >> 5 & 1
    if t == 1:
        C, B = {6: (204, 0), 12: (93, (b << 8) | (b << 4) | (b << 2) | (b << 1)), 24: (44, (c << 8) | (b << 7) | (c << 3) | (b << 2) | (c << 1) | b),
                48: (22, (dd << 8) | (c << 7) | (b << 6) | (dd << 2) | (c << 1) | b), 96: (11, (e << 8) | (dd << 7) | (c << 6) | (b << 5) | (e << 1) | dd),
                192: (5, (f << 8) | (e << 7) | (dd << 6) | (c << 5) | (b << 4) | f)}[r]
    else:
        C, B = {10: (113, 0), 20: (54, (b << 8) | (b << 3) | (b << 2)), 40: (26, (c << 8) | (b << 7) | (c << 2) | (b << 1)),
                80: (13, (dd << 8) | (c << 7) | (b << 6) | (dd << 1) | c), 160: (6, (e << 8) | (dd << 7) | (c << 6) | (b << 5))}[r]
    T = d * C + B; T ^= a
    return (a & 0x80) | (T >> 2)

def _rep(v, bits, out):
    """bit replication of a `bits` wide value to `out` bits"""
    if bits == 0: return 0
    s = v << (out - bits); sh = bits
    while sh < out: s |= s >> sh; sh *= 2
    return s & ((1 << out) - 1)

def unq_weight(m, d, r):
    k, t = KB[r]
    if t == 0: v = _rep(m, k, 6)
    elif k == 0: return d * (32 if t == 1 else 16)  # 0 32 64 and 0 16 32 48 64
    else:
        a = 0x7F if m & 1 else 0; b = m >> 1 & 1; c = m >> 2 & 1
        C, B = {6: (50, 0), 12: (23, (b << 6) | (b << 2) | b), 24: (11, (c << 6) | (b << 5) | (c << 1) | b), 10: (28, 0), 20: (13, (b << 6) | (b << 1))}[r]
        T = d * C + B; T ^= a; v = (a & 0x20) | (T >> 2); v &= 63
    return v + 1 if v > 32 else v

def _hash52(p):
    M = 0xFFFFFFFF
    p ^= p >> 15; p = (p * 0xEEDE0891) & M; p ^= p >> 5; p = (p + (p << 16)) & M; p ^= p >> 7; p ^= p >> 3; p ^= (p << 6) & M; p ^= p >> 17
    return p & M

def partition(seed, x, y, count, small):
    if small: x <<= 1; y <<= 1
    seed += (count - 1) * 1024; r = _hash52(seed)
    s = [(r >> (4 * i)) & 15 for i in range(8)] + [(r >> 18) & 15, (r >> 22) & 15, (r >> 26) & 15, ((r >> 30) | (r << 2)) & 15]
    s = [v * v for v in s]
    if seed & 1: sh1 = 4 if seed & 2 else 5; sh2 = 6 if count == 3 else 5
    else: sh1 = 6 if count == 3 else 5; sh2 = 4 if seed & 2 else 5
    sh3 = sh1 if seed & 0x10 else sh2
    sh = [sh1, sh2, sh1, sh2, sh1, sh2, sh1, sh2, sh3, sh3, sh3, sh3]
    s = [v >> h for v, h in zip(s, sh)]
    a = (s[0] * x + s[1] * y + (r >> 14)) & 63; b = (s[2] * x + s[3] * y + (r >> 10)) & 63
    c = (s[4] * x + s[5] * y + (r >> 6)) & 63; d = (s[6] * x + s[7] * y + (r >> 2)) & 63
    if count < 4: d = 0
    if count < 3: c = 0
    if a >= b and a >= c and a >= d: return 0
    if b >= c and b >= d: return 1
    return 2 if c >= d else 3

def _clamp(v): return 0 if v < 0 else 255 if v > 255 else v
def _bts(a, b):
    b >>= 1; b |= a & 0x80; a >>= 1; a &= 0x3F
    if a & 0x20: a -= 0x40
    return a, b
def _bc(r, g, b, a): return ((r + b) >> 1, (g + b) >> 1, b, a)

def endpoints(cem, v):
    if cem == 0: return (v[0],) * 3 + (255,), (v[1],) * 3 + (255,)
    if cem == 1:
        l0 = (v[0] >> 2) | (v[1] & 0xC0); l1 = min(l0 + (v[1] & 0x3F), 255); return (l0,) * 3 + (255,), (l1,) * 3 + (255,)
    if cem == 4: return (v[0],) * 3 + (v[2],), (v[1],) * 3 + (v[3],)
    if cem == 5:
        v1, v0 = _bts(v[1], v[0]); v3, v2 = _bts(v[3], v[2]); l1 = _clamp(v0 + v1); a1 = _clamp(v2 + v3); return (v0,) * 3 + (v2,), (l1,) * 3 + (a1,)
    if cem == 6: return tuple((x * v[3]) >> 8 for x in v[:3]) + (255,), (v[0], v[1], v[2], 255)
    if cem == 10: return tuple((x * v[3]) >> 8 for x in v[:3]) + (v[4],), (v[0], v[1], v[2], v[5])
    if cem in (8, 12):
        a = (v[6], v[7]) if cem == 12 else (255, 255)
        if v[1] + v[3] + v[5] >= v[0] + v[2] + v[4]: return (v[0], v[2], v[4], a[0]), (v[1], v[3], v[5], a[1])
        return _bc(v[1], v[3], v[5], a[1]), _bc(v[0], v[2], v[4], a[0])
    if cem in (9, 13):
        v1, v0 = _bts(v[1], v[0]); v3, v2 = _bts(v[3], v[2]); v5, v4 = _bts(v[5], v[4])
        if cem == 13: v7, v6 = _bts(v[7], v[6])
        else: v7, v6 = 0, 255
        e0 = (v0, v2, v4, v6); e1 = _cl4(v0 + v1, v2 + v3, v4 + v5, v6 + v7)
        if v1 + v3 + v5 >= 0: return e0, e1
        return _bc(*e1), _bc(*e0)  # offsets pointing down: both endpoints blue-contracted and swapped
    return None  # HDR endpoint modes (2, 3, 7, 11, 14, 15)

def _cl4(*a): return tuple(_clamp(x) for x in a)

LAST = {}

def decode_block(blk, bw=4, bh=4):
    b = int.from_bytes(blk, "little"); g = lambda pos, n: (b >> pos) & ((1 << n) - 1)
    mode = g(0, 11)
    if (mode & 0x1FF) == 0x1FC:
        if g(9, 1): return None
        c = [g(64 + 16 * i, 16) for i in range(4)]; return [tuple(c)] * (bw * bh)
    if (mode & 3):
        base = (mode >> 4 & 1) | ((mode & 3) << 1); A = mode >> 5 & 3; B = mode >> 7 & 3; sel = mode >> 2 & 3
        if sel == 0: wx, wy = B + 4, A + 2
        elif sel == 1: wx, wy = B + 8, A + 2
        elif sel == 2: wx, wy = A + 2, B + 8
        else:
            B &= 1
            if mode & 0x100: wx, wy = B + 2, A + 2
            else: wx, wy = A + 2, B + 6
        H = mode >> 9 & 1; D = mode >> 10 & 1
    else:
        base = (mode >> 4 & 1) | ((mode >> 2 & 3) << 1)
        if (mode & 0x1C) == 0: return None
        A = mode >> 5 & 3; sel = mode >> 7 & 3; H = mode >> 9 & 1; D = mode >> 10 & 1
        if sel == 0: wx, wy = 12, A + 2
        elif sel == 1: wx, wy = A + 2, 12
        elif sel == 2: wx, wy = A + 6, (mode >> 9 & 3) + 6; D = H = 0
        else:
            D = H = 0
            if A & 2: return None
            wx, wy = (6, 10) if A == 0 else (10, 6)
    if base < 2: return None
    wr = QW[base - 2 + 6 * H]
    if wx > bw or wy > bh: return None
    nw = wx * wy * (1 + D); wbits = ise_bits(nw, wr)
    if wbits < 24 or wbits > 96: return None
    parts = g(11, 2) + 1
    if D and parts == 4: return None
    extra = 0
    if parts == 1: cem = [g(13, 4)] * 1; cpos = 17; seed = 0
    else:
        seed = g(13, 10); sel_ = g(23, 2)
        if sel_ == 0: cem = [g(25, 4)] * parts; cpos = 29
        else:
            extra = 3 * parts - 4; et = g(23, 6) | (((b >> (128 - wbits - extra)) & ((1 << extra) - 1)) << 6)
            cls = (et & 3) - 1; bp = 2; cem = []
            for i in range(parts): cem.append(((et >> bp & 1) + cls) << 2); bp += 1
            for i in range(parts): cem[i] |= et >> bp & 3; bp += 2
            cpos = 29
    top = 128 - wbits - extra - (2 if D else 0)
    plane = g(top, 2) if D else 0
    nv = sum((c >> 2) * 2 + 2 for c in cem)
    if nv > 18: return None
    avail = top - cpos; cr = None
    for r in CQ:
        if ise_bits(nv, r) <= avail: cr = r
    if cr is None: return None
    raw_cv = ise_decode((b >> cpos) & ((1 << ise_bits(nv, cr)) - 1), nv, cr); LAST["ise"] = raw_cv
    cv = [unq_colour(m, d, cr) for m, d in raw_cv]  # bits past the sequence read as zero
    eps = []; i = 0
    for c in cem:
        n = (c >> 2) * 2 + 2; e = endpoints(c, cv[i:i + n]); i += n
        if e is None: return None
        eps.append(e)
    LAST.update(cem=cem, cr=cr, nv=nv, parts=parts, wr=wr, grid=(wx, wy), D=D, eps=eps, seed=seed)
    ws = int(format(b, "0128b")[::-1], 2)  # weights are stored bit-reversed from the top of the block
    raw_w = ise_decode(ws & ((1 << wbits) - 1), nw, wr); LAST["wise"] = raw_w
    wv = [unq_weight(m, d, wr) for m, d in raw_w]
    # infill
    Ds = (1024 + bw // 2) // (bw - 1); Dt = (1024 + bh // 2) // (bh - 1); out = []
    def grid(plane_i, x, y):
        cs, ct = Ds * x, Dt * y; gs = (cs * (wx - 1) + 32) >> 6; gt = (ct * (wy - 1) + 32) >> 6
        js, fs, jt, ft = gs >> 4, gs & 15, gt >> 4, gt & 15; st = 1 + D
        def p(jx, jy): return wv[((jy * wx) + jx) * st + plane_i]
        w11 = (fs * ft + 8) >> 4; w10 = ft - w11; w01 = fs - w11; w00 = 16 - fs - ft + w11
        return (p(js, jt) * w00 + p(min(js + 1, wx - 1), jt) * w01 + p(js, min(jt + 1, wy - 1)) * w10 + p(min(js + 1, wx - 1), min(jt + 1, wy - 1)) * w11 + 8) >> 4
    for y in range(bh):
        for x in range(bw):
            e0, e1 = eps[partition(seed, x, y, parts, bw * bh < 31) if parts > 1 else 0]
            w0 = grid(0, x, y); px = []
            for ch in range(4):
                w = grid(1, x, y) if D and ch == plane else w0
                c0 = e0[ch] * 257; c1 = e1[ch] * 257; px.append((c0 * (64 - w) + c1 * w + 32) >> 6)
            out.append(tuple(px))
    return out

def decode_image(data, w, h, bw=4, bh=4):
    bx, by = -(-w // bw), -(-h // bh); out = bytearray(w * h * 4); bad = 0
    for j in range(by):
        for i in range(bx):
            blk = data[(j * bx + i) * 16:(j * bx + i + 1) * 16]; px = decode_block(blk, bw, bh)
            if px is None: px = [(0xFFFF, 0, 0xFFFF, 0xFFFF)] * (bw * bh); bad += 1
            for y in range(bh):
                for x in range(bw):
                    X, Y = i * bw + x, j * bh + y
                    if X < w and Y < h: out[(Y * w + X) * 4:(Y * w + X) * 4 + 4] = bytes(v >> 8 for v in px[y * bw + x])
    return bytes(out), bad

# --- encoder ---
_WQ = [unq_weight(m, 0, 8) for m in range(8)]  # the eight 3 bit weights: 0 9 18 27 37 46 55 64
_CQ_TAB = None

def _colour_table():
    global _CQ_TAB
    if _CQ_TAB is None:
        k, t = KB[192]; tab = []
        for m in range(1 << k):
            for d in range(3): tab.append((unq_colour(m, d, 192), m, d))
        _CQ_TAB = sorted(tab)
    return _CQ_TAB

def _quant_colour(v):
    tab = _colour_table(); best = min(tab, key=lambda t: abs(t[0] - v)); return best

def encode_block(px):
    """px: 16 RGBA tuples (8 bit). Returns 16 bytes."""
    n = 16; mean = [sum(p[c] for p in px) / n for c in range(4)]
    # principal axis by power iteration on the covariance
    cov = [[sum((p[i] - mean[i]) * (p[j] - mean[j]) for p in px) for j in range(4)] for i in range(4)]
    v = [1.0, 1.0, 1.0, 1.0]
    for _ in range(8):
        nv = [sum(cov[i][j] * v[j] for j in range(4)) for i in range(4)]; nrm = sum(x * x for x in nv) ** 0.5
        if nrm < 1e-9: break
        v = [x / nrm for x in nv]
    proj = [sum((p[c] - mean[c]) * v[c] for c in range(4)) for p in px]
    lo, hi = min(proj), max(proj)
    e0 = [_clamp(round(mean[c] + v[c] * lo)) for c in range(4)]; e1 = [_clamp(round(mean[c] + v[c] * hi)) for c in range(4)]
    q0 = [_quant_colour(x) for x in e0]; q1 = [_quant_colour(x) for x in e1]
    d0 = [t[0] for t in q0]; d1 = [t[0] for t in q1]
    swap = sum(d1[:3]) < sum(d0[:3])  # mode 12 wants sum(e1 rgb) >= sum(e0 rgb), or it blue-contracts
    if swap: q0, q1, d0, d1 = q1, q0, d1, d0
    # weights: the nearest of eight against the decoded endpoints
    ax = [d1[c] - d0[c] for c in range(4)]; den = sum(x * x for x in ax)
    ws = []
    for p in px:
        t = sum((p[c] - d0[c]) * ax[c] for c in range(4)) / den * 64 if den else 0
        ws.append(min(range(8), key=lambda m: abs(_WQ[m] - t)))
    vals = []
    for c in range(4): vals += [(q0[c][1], q0[c][2]), (q1[c][1], q1[c][2])]
    cs, cbits = ise_encode(vals, 192)  # order v0..v7 = r0 r1 g0 g1 b0 b1 a0 a1
    wst, wb = ise_encode([(m, 0) for m in ws], 8)
    # block mode: 4x4 grid, range 8 (R = 7 -> base 7: bit4 = 1, bits 1:0 = 11), A = 2 -> wy = 4, B = 0 -> wx = 4, sel 00
    mode = 0b11 | (0 << 2) | (1 << 4) | (2 << 5) | (0 << 7) | (0 << 9) | (0 << 10)
    blk = mode | (0 << 11) | (12 << 13) | (cs << 17)
    # weight bit i sits at block bit 127 - i
    for i in range(wb): blk |= ((wst >> i) & 1) << (127 - i)
    return blk.to_bytes(16, "little")

def encode_image(rgba, w, h, bw=4, bh=4):
    out = bytearray()
    for j in range(-(-h // bh)):
        for i in range(-(-w // bw)):
            px = [tuple(rgba[(min(j * bh + y, h - 1) * w + min(i * bw + x, w - 1)) * 4:][:4]) for y in range(bh) for x in range(bw)]
            out += encode_block(px)
    return bytes(out)

def self_test():
    # trit and quint tables: 243 and 125 valid codes
    assert len(set(TRIT)) == 243 and len(set(QUINT)) == 125
    for r in (6, 10, 192, 160, 96, 48, 8):
        k, t = KB[r]; n = 7; vals = [((i * 5 + 1) % (1 << k) if k else 0, (i * 2 % (3 if t == 1 else 5)) if t else 0) for i in range(n)]
        s, nb = ise_encode(vals, r); assert nb == ise_bits(n, r); assert ise_decode(s, n, r) == vals, r
    # unquantised ranges
    assert unq_colour(0, 0, 256) == 0 and unq_colour(255, 0, 256) == 255 and unq_colour(0, 0, 192) == 0 and min(t[0] for t in _colour_table()) == 0 and max(t[0] for t in _colour_table()) == 255 and len({t[0] for t in _colour_table()}) == 192
    assert sorted(unq_colour(m, d, 6) for m in range(2) for d in range(3)) == [0, 51, 102, 153, 204, 255] and sorted(unq_weight(m, d, 3) for m in range(1) for d in range(3)) == [0, 32, 64]
    assert [unq_weight(m, 0, 8) for m in (0, 7)] == [0, 64] and unq_weight(1, 0, 2) == 64
    # void-extent block: constant 16 bit colour
    blk = (0x1FC | (0 << 9)) | (0x1234 << 64) | (0x5678 << 80) | (0x9ABC << 96) | (0xDEF0 << 112); assert decode_block(blk.to_bytes(16, "little")) == [(0x1234, 0x5678, 0x9ABC, 0xDEF0)] * 16
    # encoder -> decoder: a flat block decodes close to itself, a gradient keeps its order
    img = bytes(v for y in range(8) for x in range(8) for v in ((x + y) * 15, 255 - (x + y) * 10, 100, 255))
    dec, bad = decode_image(encode_image(img, 8, 8), 8, 8); assert bad == 0
    err = max(abs(a - b) for a, b in zip(img, dec)); assert err <= 24, err
    flat = bytes([200, 100, 50, 255]) * 16; dec, _ = decode_image(encode_image(flat, 4, 4), 4, 4); assert max(abs(a - b) for a, b in zip(flat, dec)) <= 2
    # Apple's TextureConverter pairs (ASTC 4x4 encode and ARM decode of 4.0.200200): the decoder equals the decompressor byte for byte
    import os
    tc = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../examples/asset-oracle/t460/tc")
    def lvl0(path):
        d = open(path, "rb").read(); w, h = struct.unpack("<II", d[20:28]); off, ln, _ = struct.unpack("<QQQ", d[80:104]); return w, h, d[off:off + ln]
    for n in ("Grad-plain", "N64o-plain", "N64o-srgb", "N100a-plain", "G128-plain", "C99x67-plain", "P200-plain", "P200a-plain"):
        w, h, enc = lvl0(os.path.join(tc, n + ".ktx2")); _, _, ref = lvl0(os.path.join(tc, n + "-dec.ktx2")); dec, bad = decode_image(enc, w, h)
        assert bad == 0 and dec == ref, n
    print("ok")

if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test()
    else: sys.exit(__doc__)
