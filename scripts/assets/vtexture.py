#!/usr/bin/env python3
"""visionOS app icon layer textures (7.INIX-237): the signed distance field and the normal field that `actool` writes beside every layer of a solid image stack. Python 3 standard library only.

  distance_field(alpha) -> array('f')   R32Float, row-major, dimension1 1: alpha is the layer's 1024x1024 alpha plane (bytes)
  normal_field(sdf)     -> bytes         RG8Snorm, interleaved (x, y), dimension1 2

Reversed from actool 24127 (Xcode 26.0, CoreUI 969): the layers of examples/asset-oracle/v149-lab and v149-two and 66 probe layers (docs/research/inix-237-visionos-textures.md).

Distance field: exact (bit for bit equal on all 71 layers measured). A pixel with 0 < alpha and a zero (or off-image) 8-neighbour is an edge pixel holding alpha/255 - 0.5 (float32 arithmetic `0.5f - (1.0f - a / 255.0f)`),
inside pixels are positive, outside pixels negative, both found by one forward and one backward chamfer sweep (weights 1 and float32 sqrt 2) in the order below. Outside pixels no sweep reaches stay
-FLT_MAX, which is how the whole field of an empty layer and the last pixel look in the oracle. Quirks that the oracle has and that are kept: the sweeps run over flat indexes (the south-west neighbour of
column 0 in the backward pass is the last pixel of its own row) and the forward pass does not visit row 0, the backward pass does not visit the last row.

Normal field: exact (bit for bit equal on all 71 layers measured: 5 of the two committed oracle cars and the 66 probe layers, recaptured in run 39899762217; docs/research/inix-389-normal-field.md). Read from CoreUI 969
(`CUICreateSDFGradientTextureFromImage` -> `RECALayerCreateEdgeBevelDataForMask` -> `re::CAEdgeBevelProcessing::processEdgeBevelWithAlphaMaskCPU`): per pixel the gradient of the distance field from the one-sided
differences f = s[x+1] - s[x] and b = s[x] - s[x-1] (the one of smaller magnitude, the other when one is zero; zero in the first two and the last row and column), negated and scaled by an approximate float32
1 / sqrt(gx^2 + gy^2) (FRSQRTE and two Newton steps); both components are convolved with a 13 x 13 Gaussian (taps float32(expf(-r^2 / 8) * (1 / 8 pi)), not normalised, zero outside) by
vImageConvolve_PlanarF, and the result is stored as the int8 `trunc(128 v)`. vImage sums every output pixel with four fused multiply-add chains (by kernel column modulo 4), then (a0 + a1) + (a2 + a3).
Python does the convolution in double (separable) and re-sums, vImage's way, the few pixels whose value lies within EPS of an integer, since only there can the float32 sum change the truncation.
Speed: about 4 s per layer."""
import array, math, struct, sys
from operator import add, mul, sub

FLT_MAX = 3.4028234663852886e38
W2 = struct.unpack("<f", struct.pack("<f", math.sqrt(2.0)))[0]  # float32 sqrt 2, 1.41421354
KSCALE = 0.039788735772973836  # 1 / (8 pi) as a double
EPS = 5e-4  # share of a level within which the double precision blur is re-summed

def f32(x): return struct.unpack("<f", struct.pack("<f", x))[0]

def distance_field(alpha, n=1024):
    """alpha: n*n bytes. Returns array('f') of n*n float32."""
    if len(alpha) != n * n: raise ValueError(f"alpha plane needs {n * n} bytes, got {len(alpha)}")
    N = n; size = N * N; BIG = 1e29
    edge_value = [f32(0.5 - f32(1.0 - f32(a / 255.0))) for a in range(256)]  # float32 chain of the C reference
    zero = [a == 0 for a in alpha]
    cls = bytearray(size)  # 0 outside, 1 edge, 2 inside
    f = array.array("f", [0.0]) * size
    for y in range(N):
        r0 = y * N
        up = zero[r0 - N:r0] if y else [True] * N
        mid = zero[r0:r0 + N]
        dn = zero[r0 + N:r0 + 2 * N] if y < N - 1 else [True] * N
        for x in range(N):
            i = r0 + x; a = alpha[i]
            if a == 0: f[i] = -FLT_MAX; continue
            lo = x - 1 if x else 0; hi = x + 2 if x < N - 1 else N
            if (not x or x == N - 1 or True in up[lo:hi] or True in mid[lo:hi] or True in dn[lo:hi]): cls[i] = 1; f[i] = edge_value[a]
            else: cls[i] = 2; f[i] = FLT_MAX
    t = array.array("f", [0.0])
    def inside(i, q, w):  # f[i] = min(f[i], f[q] + w) for an inside pixel i; edge pixels count, outside pixels do not
        if cls[q] == 0: return
        v = f[q]
        if v > BIG: return
        t[0] = v + w; c = t[0]
        if c < f[i]: f[i] = c
    def outside(i, q, w):  # f[i] = max(f[i], f[q] - w) for an outside pixel i
        if cls[q] == 2: return
        v = f[q]
        if v < -BIG: return
        t[0] = v - w; c = t[0]
        if c > f[i]: f[i] = c
    # forward: rows 1..N-1, columns 1..N-2 from W, NW, N, NE; then columns N-2..0 from E
    for y in range(1, N):
        r0 = y * N
        for x in range(1, N - 1):
            i = r0 + x; k = cls[i]
            if k == 1: continue
            op = inside if k == 2 else outside
            op(i, i - 1, 1.0); op(i, i - N - 1, W2); op(i, i - N, 1.0); op(i, i - N + 1, W2)
        for x in range(N - 2, -1, -1):
            i = r0 + x; k = cls[i]
            if k == 1: continue
            (inside if k == 2 else outside)(i, i + 1, 1.0)
    # backward: rows N-2..0, columns N-2..0 from E, SE, S, SW (flat indexes, so SW of column 0 is column N-1 of the same row); then columns 1..N-1 from W
    for y in range(N - 2, -1, -1):
        r0 = y * N
        for x in range(N - 2, -1, -1):
            i = r0 + x; k = cls[i]
            if k == 1: continue
            op = inside if k == 2 else outside
            op(i, i + 1, 1.0); op(i, i + N + 1, W2); op(i, i + N, 1.0); op(i, i + N - 1, W2)
        for x in range(1, N):
            i = r0 + x; k = cls[i]
            if k == 1: continue
            (inside if k == 2 else outside)(i, i - 1, 1.0)
    return f

def _rsqrte(x):
    """Arm FRSQRTE of a positive normal float32: the 8 bit estimate of 1/sqrt(x) (FPRSqrtEstimate of the Arm ARM)."""
    bits = struct.unpack("<I", struct.pack("<f", x))[0]; e = bits >> 23 & 255; fr = bits & 0x7fffff
    a = 256 | fr >> 15 if e % 2 == 0 else 128 | fr >> 16
    a = a * 2 + 1 if a < 256 else ((a >> 1 << 1) + 1) * 2
    b = 512
    while a * (b + 1) * (b + 1) < 1 << 28: b += 1
    return struct.unpack("<f", struct.pack("<I", (380 - e) // 2 << 23 | ((b + 1) // 2 & 255) << 15))[0]

def _step(a, b): return f32((3.0 - a * b) / 2)  # Arm FRSQRTS

_RSQRT = {}
def _rsqrt(x):
    """What CoreUI computes for 1 / sqrt(x): FRSQRTE and two FRSQRTS Newton steps, all in float32 (x is a float32 sum of squares)."""
    r = _RSQRT.get(x)
    if r is None:
        if x == math.inf: r = 0.0  # FRSQRTE gives 0, and FRSQRTS(inf, 0) is 1.5, so the result is 0
        else:
            v2 = _rsqrte(x); v3 = _step(x, f32(v2 * v2)); v2 = f32(v2 * v3); r = f32(v2 * _step(x, f32(v2 * v2)))
        _RSQRT[x] = r
    return r

def _pick(b, f):  # the one-sided difference of smaller magnitude (backward b = s[x] - s[x-1], forward f = s[x+1] - s[x]); the other one when it is zero
    return (b if b else f) if abs(b) < abs(f) else (f if f else b)

def _unit_gradient(sdf, N):
    """re::CAEdgeBevelProcessing::computeSDFGradient: minus the one-sided gradient scaled by an approximate float32 rsqrt of its squared length; zero in the first two and the last row and column. Lists of float32 values."""
    rows = [sdf[y * N:(y + 1) * N] for y in range(N)]; zero = [0.0] * N; ux = []; uy = []
    def f32s(it): return array.array("f", it)  # one rounding of the exact double result is the float32 operation
    for y in range(N):
        r = rows[y]
        gx = [0.0] * 2 + [_pick(b, f) for b, f in zip(f32s(map(sub, r[2:N - 1], r[1:N - 2])), f32s(map(sub, r[3:N], r[2:N - 1])))] + [0.0]
        gy = [_pick(b, f) for b, f in zip(f32s(map(sub, r, rows[y - 1])), f32s(map(sub, rows[y + 1], r)))] if 2 <= y < N - 1 else zero
        l = f32s(map(add, f32s(map(mul, gx, gx)), f32s(map(mul, gy, gy))))
        rs = [_rsqrt(v) if v > 0 else 0.0 for v in l]
        ux.append(f32s(-g * q for g, q in zip(gx, rs)).tolist()); uy.append(f32s(-g * q for g, q in zip(gy, rs)).tolist())
    return ux, uy

_G = [math.exp(-j * j / 8) for j in range(7)]
KERNEL = [[f32(f32(math.exp(-((i - 6) ** 2 + (j - 6) ** 2) / 8)) * KSCALE) for j in range(13)] for i in range(13)]  # float32 expf times the double 1 / (8 pi), rounded to float32

def _dot(u, N, y, x):
    """vImageConvolve_PlanarF's float32 sum for one pixel: four accumulators by kernel column modulo 4, each a chain of fused multiply-adds in kernel row order, then (a0 + a1) + (a2 + a3)
    (found with the summation probes of scripts/assets/vimage389.c; the products are exact in double, so one rounding per step). Taps outside the image are zero and leave the sums alone."""
    ch = [0.0] * 4
    for i in range(max(0, 6 - y), min(13, N + 6 - y)):
        row = u[y + i - 6]; kr = KERNEL[i]
        for j in range(max(0, 6 - x), min(13, N + 6 - x)): ch[j & 3] = f32(ch[j & 3] + kr[j] * row[x + j - 6])
    return f32(f32(ch[0] + ch[1]) + f32(ch[2] + ch[3]))

def _levels(u, N):
    """vImageConvolve_PlanarF (13 x 13, zero outside) times 128, truncated: int8 levels of one component. A separable double precision blur finds all values; the few within EPS of an integer
    are summed again the way vImage sums them (_dot), which is what decides them."""
    Z = [0.0] * 6; h = []
    for r in u:
        p = Z + r + Z; acc = [_G[0] * v for v in r]
        for j in range(1, 7): acc = [a + _G[j] * (l + q) for a, l, q in zip(acc, p[6 - j:6 - j + N], p[6 + j:6 + j + N])]
        h.append(acc)
    zero = [0.0] * N; out = bytearray(N * N); scale = 128 * KSCALE
    for y in range(N):
        acc = [_G[0] * v for v in h[y]]
        for j in range(1, 7):
            up = h[y - j] if y - j >= 0 else zero; dn = h[y + j] if y + j < N else zero
            acc = [a + _G[j] * (p + q) for a, p, q in zip(acc, up, dn)]
        for x, v in enumerate(acc):
            v *= scale; k = int(v)
            if abs(v) > 0.5 and abs(v - round(v)) < EPS: k = int(_dot(u, N, y, x) * 128)  # (a value that truncates to 0 on both sides of 0 needs no second look)
            out[y * N + x] = k & 255  # fcvtzs, then a byte store; |value| < 128
    return out

def normal_field(sdf, n=1024):
    """sdf: array('f') of n*n. Returns bytes of n*n*2 signed bytes (x, y interleaved)."""
    out = bytearray(n * n * 2)
    for comp, u in enumerate(_unit_gradient(sdf, n)): out[comp::2] = _levels(u, n)
    return bytes(out)

def sdf_bytes(sdf):
    a = array.array("f", sdf)
    if sys.byteorder != "little": a.byteswap()
    return a.tobytes()

def self_test():
    n = 16
    # an empty layer keeps every pixel at -FLT_MAX and has no normals
    empty = distance_field(bytes(n * n), n); assert all(v == -FLT_MAX for v in empty), "empty layer"
    assert normal_field(empty, n) == bytes(2 * n * n)
    # an opaque layer: edge pixels hold +0.5 (alpha 255), inside pixels the chamfer distance to the border plus 0.5
    full = distance_field(b"\xff" * (n * n), n)
    for y in range(n):
        for x in range(n): assert full[y * n + x] == min(x, y, n - 1 - x, n - 1 - y) + 0.5, (x, y)
    nf = normal_field(full, n); assert len(nf) == 2 * n * n
    # one anti-aliased edge pixel: alpha 128 is a hair above the half-way value, its outside neighbours step down by one (axis) or sqrt 2 (diagonal)
    dot = bytearray(n * n); dot[8 * n + 8] = 128; d = distance_field(bytes(dot), n); e = f32(0.5 - f32(1.0 - f32(128 / 255.0)))
    assert d[8 * n + 8] == e and abs(e - 0.0019608) < 1e-6
    assert d[8 * n + 9] == f32(e - 1.0) and d[9 * n + 9] == f32(e - W2) and d[8 * n + 10] == f32(f32(e - 1.0) - 1.0)
    # FRSQRTE of the Arm ARM (1.0 gives 0.998046875) and the Newton refined float32 rsqrt used for the unit gradient
    assert _rsqrte(1.0) == 0.998046875 and _rsqrt(4.0) == 0.5 and _rsqrt(1.0) == 1.0 and all(abs(_rsqrt(v) * math.sqrt(v) - 1) < 2e-7 for v in (0.5, 2.0, 3.0, 1e-6, 12345.5))
    # a unit impulse convolves to the taps (the 13 x 13 window is symmetric); three impulses sharing a column class are summed in the taps
    imp = [[0.0] * 16 for _ in range(16)]; imp[8][8] = 1.0; assert _dot(imp, 16, 8, 8) == KERNEL[6][6] and _dot(imp, 16, 5, 7) == KERNEL[9][7] and _dot(imp, 16, 8, 0) == 0.0
    # sdf_bytes is little endian float32
    assert sdf_bytes(array.array("f", [1.0, -FLT_MAX])) == struct.pack("<ff", 1.0, -FLT_MAX)
    # a layer of the wrong size is refused
    try: distance_field(bytes(10), n)
    except ValueError: pass
    else: raise AssertionError("size accepted")
    # normals away from the edges of a vertical strip: unit length along x times 127 (64 px wide so that the blur of 5 px has room)
    m = 64; half = bytearray(m * m)
    for y in range(m): half[y * m + 20:(y + 1) * m] = b"\xff" * (m - 20)
    nn = array.array("b", normal_field(distance_field(bytes(half), m), m))
    for x in (26, 30): assert (nn[2 * (32 * m + x)], nn[2 * (32 * m + x) + 1]) == (-127, 0), ("vertical edge normals", x)  # the field slopes up to the right, so the normal points left
    print("ok")

if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test()
    else: sys.exit(__doc__)
