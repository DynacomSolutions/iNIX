#!/usr/bin/env python3
"""14.INIX-806 (render plan R0), 14.INIX-865: compare a screenshot or render with its Mac oracle.

    imgcmp.py ACTUAL.png EXPECTED.png [--exact] [--tolerance 8] [--min-fraction 0.99]
              [--mask X,Y,W,H]... [--mask-top ROWS] [--foreground X,Y,W,H] [--diff OUT.png] [--json]

The owner's rule (2026-11-14): the images have the same size, and at least 99 % of the pixels that are not masked are within
8/255 of the Mac's in every channel (R, G, B and A). The status bar is masked (--mask-top, or a --mask rectangle). --exact asks
for every unmasked pixel to be equal instead (the CPU render lane: AppKit's render is byte-equal to the Mac's).

--foreground also checks the shape of high-contrast content in an unmasked region with a flat background.
The region's upper left pixel in the reference supplies the background colour.

imgcmp.py --self-test runs the checks of this tool on synthetic images.

Exit status: 0 the images match by the rule, 1 they do not, 2 bad input (unreadable PNG, a mask outside the image).
One summary line goes to stdout (or a JSON object with --json): size, pixels compared, pixels within tolerance and the fraction,
pixels that differ at all, the largest channel difference, and the bounding box of the pixels over the tolerance.
--diff writes a PNG of the actual image with every pixel over the tolerance in red and the masked areas darkened.

PNG input: 8-bit greyscale, grey+alpha, RGB, RGBA or palette, not interlaced; all is read as RGBA. Python standard library only,
so the tool runs in any CI pod.
"""
import argparse, json, struct, sys, zlib

class PNGError(Exception): pass

def read_png(path):
    data = open(path, "rb").read()
    if data[:8] != b"\x89PNG\r\n\x1a\n": raise PNGError("%s: not a PNG" % path)
    pos, idat, plte, trns, hdr = 8, [], None, None, None
    while pos < len(data):
        n, kind = struct.unpack(">I4s", data[pos:pos + 8]); body = data[pos + 8:pos + 8 + n]; pos += 12 + n
        if kind == b"IHDR": hdr = struct.unpack(">IIBBBBB", body)
        elif kind == b"PLTE": plte = body
        elif kind == b"tRNS": trns = body
        elif kind == b"IDAT": idat.append(body)
        elif kind == b"IEND": break
    if not hdr: raise PNGError("%s: no IHDR" % path)
    w, h, depth, ctype, _, _, interlace = hdr
    if depth != 8 or interlace: raise PNGError("%s: only 8-bit, non-interlaced PNGs (depth %d, interlace %d)" % (path, depth, interlace))
    chans = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(ctype)
    if not chans: raise PNGError("%s: colour type %d" % (path, ctype))
    raw = zlib.decompress(b"".join(idat)); stride = w * chans
    if len(raw) != h * (stride + 1): raise PNGError("%s: image data is %d bytes, expected %d" % (path, len(raw), h * (stride + 1)))
    out, prev = bytearray(), bytearray(stride)
    for y in range(h):
        f = raw[y * (stride + 1)]; line = bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        if f == 1:
            for i in range(chans, stride): line[i] = (line[i] + line[i - chans]) & 255
        elif f == 2:
            for i in range(stride): line[i] = (line[i] + prev[i]) & 255
        elif f == 3:
            for i in range(stride): line[i] = (line[i] + ((line[i - chans] if i >= chans else 0) + prev[i]) // 2) & 255
        elif f == 4:
            for i in range(stride):
                a = line[i - chans] if i >= chans else 0; b = prev[i]; c = prev[i - chans] if i >= chans else 0
                p = a + b - c; pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        elif f != 0: raise PNGError("%s: filter %d on row %d" % (path, f, y))
        out += line; prev = line
    if chans == 4: rgba = bytes(out)
    else:
        rgba = bytearray(w * h * 4)
        for i in range(w * h):
            if ctype == 0: v = out[i]; px = (v, v, v, 255)
            elif ctype == 4: v = out[2 * i]; px = (v, v, v, out[2 * i + 1])
            elif ctype == 2: px = (out[3 * i], out[3 * i + 1], out[3 * i + 2], 255)
            else:
                k = out[i]
                if not plte or 3 * k + 2 >= len(plte): raise PNGError("%s: palette index %d" % (path, k))
                px = (plte[3 * k], plte[3 * k + 1], plte[3 * k + 2], trns[k] if trns and k < len(trns) else 255)
            rgba[4 * i:4 * i + 4] = bytes(px)
        rgba = bytes(rgba)
    return w, h, rgba

def write_png(path, w, h, rgba):
    raw = b"".join(b"\x00" + rgba[y * w * 4:(y + 1) * w * 4] for y in range(h))
    def chunk(k, b): return struct.pack(">I", len(b)) + k + b + struct.pack(">I", zlib.crc32(k + b) & 0xffffffff)
    open(path, "wb").write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
                          + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))

def foreground_overlap(actual, expected, stride, rect):
    """Count high-contrast pixels and their overlap in a flat-background region."""
    x, y, w, h = rect
    start = 4 * (y * stride + x)
    background = expected[start:start + 4]

    def is_foreground(pixel):
        return pixel[3] >= 128 and max(abs(p - b) for p, b in zip(pixel[:3], background[:3])) >= 128

    actual_count = expected_count = intersection = 0
    for row in range(start, start + h * stride * 4, stride * 4):
        for i in range(row, row + w * 4, 4):
            a = is_foreground(actual[i:i + 4])
            e = is_foreground(expected[i:i + 4])
            actual_count += a
            expected_count += e
            intersection += a and e
    union = actual_count + expected_count - intersection
    return {
        "actual": actual_count,
        "expected": expected_count,
        "intersection": intersection,
        "union": union,
        "match": union > 0 and intersection * 100 >= 98 * union,
    }


def compare(actual, expected, tolerance=8, min_fraction=0.99, exact=False, masks=(), mask_top=0, diff=None, foreground=None):
    """Return (match, summary dict). masks: (x, y, w, h) in pixels; mask_top: rows from the top (the status bar)."""
    aw, ah, a = read_png(actual); ew, eh, e = read_png(expected)
    s = {"actual": actual, "expected": expected, "size": [aw, ah], "expected_size": [ew, eh], "rule": "exact" if exact else
         "%.4g%% within %d/255" % (100 * min_fraction, tolerance)}
    if (aw, ah) != (ew, eh):
        s.update(match=False, reason="size differs"); return False, s
    masked = bytearray(aw * ah)
    rects = list(masks) + ([(0, 0, aw, mask_top)] if mask_top else [])
    for x, y, w, h in rects:
        if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > aw or y + h > ah: raise ValueError("mask %d,%d,%d,%d is outside the %dx%d image" % (x, y, w, h, aw, ah))
        for yy in range(y, y + h): masked[yy * aw + x:yy * aw + x + w] = b"\x01" * w
    tol = 0 if exact else tolerance
    compared = within = differ = maxd = 0; box = None
    over = bytearray(aw * ah) if diff else None
    for i in range(aw * ah):
        if masked[i]: continue
        compared += 1
        pa, pe = a[4 * i:4 * i + 4], e[4 * i:4 * i + 4]
        if pa == pe: within += 1; continue
        differ += 1
        d = max(abs(pa[0] - pe[0]), abs(pa[1] - pe[1]), abs(pa[2] - pe[2]), abs(pa[3] - pe[3])); maxd = max(maxd, d)
        if d <= tol: within += 1; continue
        x, y = i % aw, i // aw
        box = [min(box[0], x), min(box[1], y), max(box[2], x), max(box[3], y)] if box else [x, y, x, y]
        if over is not None: over[i] = 1
    frac = within / compared if compared else 1.0
    ok = (differ == 0) if exact else (frac >= min_fraction)
    s.update(match=ok, masked=aw * ah - compared, compared=compared, within=within, fraction=round(frac, 6), differ=differ, max_diff=maxd,
             over_box=box and [box[0], box[1], box[2] - box[0] + 1, box[3] - box[1] + 1])
    if foreground is not None:
        x, y, w, h = foreground
        if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > aw or y + h > ah:
            raise ValueError("foreground region is outside the image")
        if any(any(masked[row * aw + x:row * aw + x + w]) for row in range(y, y + h)):
            raise ValueError("foreground region overlaps a mask")
        s["screen_match"] = ok
        s["foreground"] = foreground_overlap(a, e, aw, foreground)
        ok = s["match"] = ok and s["foreground"]["match"]
    if diff:
        out = bytearray(a)
        for i in range(aw * ah):
            if masked[i]: out[4 * i:4 * i + 3] = bytes(c // 3 for c in a[4 * i:4 * i + 3]); out[4 * i + 3] = 255
            elif over[i]: out[4 * i:4 * i + 4] = b"\xff\x00\x00\xff"
        write_png(diff, aw, ah, bytes(out)); s["diff"] = diff
    return ok, s

def self_test():
    """synthetic images: equal, a difference inside the tolerance, a difference over it, a mask, a size mismatch, a bad file, a palette PNG"""
    import contextlib, io, os, shutil, tempfile
    def run(argv):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()): return main(argv)
    d = tempfile.mkdtemp(prefix="imgcmp-selftest.")
    bad = []
    try:
        w, h = 20, 10
        def img(name, fn):
            write_png(os.path.join(d, name), w, h, b"".join(bytes(fn(i % w, i // w)) for i in range(w * h))); return os.path.join(d, name)
        base = img("a.png", lambda x, y: (x * 10, y * 20, 7, 255))
        near = img("near.png", lambda x, y: (x * 10 + 8, y * 20, 7, 255))     # 8 over: still within the tolerance
        far = img("far.png", lambda x, y: (x * 10 + 9, y * 20, 7, 255))      # 9 over: not within it
        top = img("top.png", lambda x, y: (x * 10 + (50 if y == 0 else 0), y * 20, 7, 255))  # the top row only
        small = os.path.join(d, "small.png"); write_png(small, 2, 2, bytes(16))
        def chk(what, got, want):
            if got != want: bad.append("%s: %r, want %r" % (what, got, want))
        chk("equal", compare(base, base)[0], True)
        chk("equal, exact", compare(base, base, exact=True)[0], True)
        ok, s = compare(near, base); chk("within the tolerance", (ok, s["differ"], s["max_diff"]), (True, w * h, 8))
        chk("within the tolerance, exact", compare(near, base, exact=True)[0], False)
        ok, s = compare(far, base); chk("over the tolerance", (ok, s["within"], s["fraction"]), (False, 0, 0.0))
        chk("over the tolerance, over_box", s["over_box"], [0, 0, w, h])
        ok, s = compare(top, base); chk("one row of ten (90%)", (ok, round(s["fraction"], 2)), (False, 0.9))
        chk("one row of ten, --min-fraction 0.9", compare(top, base, min_fraction=0.9)[0], True)
        ok, s = compare(top, base, mask_top=1); chk("the top row masked", (ok, s["masked"], s["compared"]), (True, w, w * (h - 1)))
        chk("a mask rectangle", compare(top, base, masks=[(0, 0, w, 1)])[0], True)
        try: compare(base, base, masks=[(0, 0, w + 1, 1)]); bad.append("a mask outside the image was accepted")
        except ValueError: pass
        ok, s = compare(small, base); chk("size differs", (ok, s.get("reason")), (False, "size differs"))
        junk = os.path.join(d, "junk.png"); open(junk, "wb").write(b"not a png")
        chk("a bad file", run([junk, base]), 2)
        chk("main: match", run([base, base]), 0)
        chk("main: no match", run([far, base]), 1)
        out = os.path.join(d, "diff.png"); compare(far, base, diff=out)
        chk("the diff image", read_png(out)[:2], (w, h))
        # a palette PNG with tRNS reads as RGBA
        def chunk(k, b): return struct.pack(">I", len(b)) + k + b + struct.pack(">I", zlib.crc32(k + b) & 0xffffffff)
        pal = os.path.join(d, "pal.png")
        open(pal, "wb").write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 1, 8, 3, 0, 0, 0)) + chunk(b"PLTE", bytes([1, 2, 3, 4, 5, 6]))
                              + chunk(b"tRNS", bytes([128])) + chunk(b"IDAT", zlib.compress(b"\x00\x00\x01")) + chunk(b"IEND", b""))
        chk("palette PNG", read_png(pal), (2, 1, bytes([1, 2, 3, 128, 4, 5, 6, 255])))
    finally:
        shutil.rmtree(d, ignore_errors=True)
    for b in bad: print("imgcmp self-test: FAIL " + b)
    print("imgcmp self-test: %s" % ("FAIL" if bad else "ok"))
    return 1 if bad else 0

def main(argv=None):
    if argv is None and sys.argv[1:] == ["--self-test"]: return self_test()
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("actual"); p.add_argument("expected")
    p.add_argument("--exact", action="store_true", help="every unmasked pixel must be equal")
    p.add_argument("--tolerance", type=int, default=8, help="largest channel difference that counts as equal (default 8, of 255)")
    p.add_argument("--min-fraction", type=float, default=0.99, help="fraction of unmasked pixels that must be within the tolerance (default 0.99)")
    p.add_argument("--mask", action="append", default=[], metavar="X,Y,W,H", help="a rectangle in pixels to leave out (repeatable)")
    p.add_argument("--mask-top", type=int, default=0, metavar="ROWS", help="leave out this many pixel rows from the top (the status bar)")
    p.add_argument("--foreground", metavar="X,Y,W,H", help="require 98%% overlap of high-contrast content in this region")
    p.add_argument("--diff", metavar="OUT.png"); p.add_argument("--json", action="store_true")
    o = p.parse_args(argv)
    try:
        masks = [tuple(int(v) for v in m.split(",")) for m in o.mask]
        if any(len(m) != 4 for m in masks): raise ValueError("a mask is X,Y,W,H")
        foreground = tuple(int(v) for v in o.foreground.split(",")) if o.foreground is not None else None
        if foreground is not None and len(foreground) != 4: raise ValueError("a foreground region is X,Y,W,H")
        ok, s = compare(o.actual, o.expected, o.tolerance, o.min_fraction, o.exact, masks, o.mask_top, o.diff, foreground)
    except (OSError, PNGError, ValueError, zlib.error) as e:
        print("imgcmp: %s" % e, file=sys.stderr); return 2
    if o.json: print(json.dumps(s, sort_keys=True))
    elif "reason" in s: print("imgcmp: %s: %s %dx%d, expected %dx%d" % ("FAIL", s["reason"], *s["size"], *s["expected_size"]))
    else:
        print("imgcmp: %s %dx%d (%s): %d of %d compared pixels within tolerance (%.4f%%), %d differ, max %d/255%s%s" % (
            "ok" if s.get("screen_match", ok) else "FAIL", *s["size"], s["rule"], s["within"], s["compared"], 100 * s["fraction"], s["differ"], s["max_diff"],
            ", %d masked" % s["masked"] if s["masked"] else "", ", over tolerance in %s" % ",".join(map(str, s["over_box"])) if s["over_box"] else ""))
        if "foreground" in s:
            f = s["foreground"]
            fraction = f["intersection"] / f["union"] if f["union"] else 0
            print("imgcmp: foreground %s: %d of %d pixels overlap (%.2f%%, need 98%%; actual %d, reference %d)" % (
                "ok" if f["match"] else "FAIL", f["intersection"], f["union"], 100 * fraction, f["actual"], f["expected"]))
    return 0 if ok else 1

if __name__ == "__main__":
    sys.exit(main())
