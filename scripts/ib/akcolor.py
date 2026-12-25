"""mo-hmukin: what ibtool 27.0 writes for a colour of a custom colour space, found by measurement only (no Apple code or constants were read).

generic_rgb(r, g, b) gives the NSRGB numbers of an sRGB colour (the colour in the generic RGB space, three float32 values) where the result is
proven; exposure(components, space) gives NSLinearExposure. Everything that the measurements do not prove raises ValueError with the reason.

Proven steps of the conversion, all in single precision with round to nearest even:
1. x = float32(component); below or at 0.04045 the linear value is x * f32(1/12.92). Above that ibtool uses its own power function (open, see 4).
2. One 3x3 matrix (M), each row as fma(m2, b, fma(m0, r, m1 * g)).
3. A value v below 2^-9 is written as 16 * v (0 when v <= 0); above that ibtool uses its own power function again.
4. The power function is close to exp2(f32(e * L)) with L = ibtool's own log2(x), but its digits are not known: a colour that needs it is
   refused. r = g = b is converted too (only 0 and 1 stay as they are)."""
import struct

_F = struct.Struct("<f"); _I = struct.Struct("<i")


def f32(x): return _F.unpack(_F.pack(x))[0]


def _next(x, k): return _F.unpack(_I.pack(_I.unpack(_F.pack(x))[0] + k))[0]


def _mul(a, b): return f32(a * b)  # a float32 product is exact in a double, so one rounding


def _fma(a, b, c):
    """float32 fma: a * b is exact in a double, and a double sum that is not a float32 halfway point rounds as the exact sum does"""
    p = a * b; s = p + c; t = s - p; err = (p - (s - t)) + (c - t); f = f32(s)
    if err == 0 or f == s: return f
    g = _next(f, 1 if s > f else -1)
    if s != (f + g) / 2: return f
    return g if (err > 0) == (g > f) else f


# generic RGB from linear sRGB, float32 values measured to the last bit in the linear part
M = [[0.9748595952987671, 0.02729376219213009, -0.0021534189581871033], [-0.020008111372590065, 1.0542303323745728, -0.034222252666950226], [0.001683750539086759, 0.001555427210405469, 0.9967608451843262]]
K = f32(1 / 12.92)
OPEN = "ibtool 27.0 uses its own log2 for this colour, and that function was not found"


def _row(m, lin): return _fma(m[2], lin[2], _fma(m[0], lin[0], _mul(m[1], lin[1])))


def generic_rgb(r, g, b):
    """The NSRGB numbers that ibtool 27.0 writes for an sRGB colour: three float32 values. ValueError where the result is not proven."""
    x = [f32(float(c)) for c in (r, g, b)]
    if any(not 0 <= c <= 1 for c in x): raise ValueError("an sRGB component outside 0..1 was not measured")
    if any(c > 0.04045 for c in x): raise ValueError(OPEN)
    out = []
    for m in M:
        v = _row(m, [_mul(c, K) for c in x])
        if v >= 2 ** -9: raise ValueError(OPEN)
        out.append(max(16 * v, 0.0))
    return out


def nsrgb(r, g, b, a):
    """The NSRGB text: the three numbers with %.10g, and the alpha (%.10g of the double) only when it is not 1"""
    return " ".join(["%.10g" % v for v in generic_rgb(r, g, b)] + ([] if float(a) == 1 else ["%.10g" % float(a)]))


def _k255(x): return x == round(x * 255) / 255


def _cent(x): return x == round(x * 100) / 100


def _short(x):
    """x is the double nearest to p / (100 * 2^n) with p < 2^24 (measured: odd p 16777215 gives 1, 16777217 gives 0)"""
    for n in range(46):
        q = 100 * 2 ** n; p = round(x * q)
        if x == p / q:
            return p < 2 ** 24
    return False


def _one(x): return _k255(x) or _short(x)


def exposure(components, space="sRGB"):
    """'1' or '0': NSLinearExposure of a custom colour. components = (r, g, b, a) for sRGB, displayP3 and adobeRGB1998, (white, alpha) for the
    generic grey space ("grey"). An RGB colour with r = g = b counts as the grey (r, a), but two components that are not 0 or 1 must then be
    k/255; in the grey space two hundredths also do."""
    x = [float(c) for c in components]
    if space == "grey":
        if len(x) != 2: raise ValueError("a grey colour has two components")
    elif space in ("sRGB", "displayP3", "adobeRGB1998"):
        if len(x) != 4: raise ValueError("an RGB colour has four components")
        if not x[0] == x[1] == x[2]: return "1" if all(map(_k255, x)) else "0"
        x = [x[0], x[3]]
    else: raise ValueError(f"NSLinearExposure of the colour space {space} was not measured")
    free = [v for v in x if v not in (0.0, 1.0)]
    if len(free) < 2: return "1" if all(map(_one, free)) else "0"
    return "1" if all(map(_k255, free)) or (space == "grey" and all(map(_cent, free))) else "0"
