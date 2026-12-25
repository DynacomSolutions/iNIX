#!/usr/bin/env python3
"""14.INIX-806: unit tests of scripts/darwinuser/imgcmp.py.  python3 -I scripts/render/test_imgcmp.py"""
import os, struct, sys, tempfile, unittest, zlib

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(here, "..", "darwinuser"))
import imgcmp

data = os.path.join(here, "testdata")

def png(path, w, h, pixels, ctype=6, filt=0, plte=None):
    """write an 8-bit PNG; pixels are bytes in the colour type's channel layout; every row gets filter FILT"""
    ch = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]; stride = w * ch; rows = []
    for y in range(h):
        line = pixels[y * stride:(y + 1) * stride]; prev = pixels[(y - 1) * stride:y * stride] if y else bytes(stride)
        if filt == 0: enc = line
        elif filt == 1: enc = bytes((line[i] - (line[i - ch] if i >= ch else 0)) & 255 for i in range(stride))
        elif filt == 2: enc = bytes((line[i] - prev[i]) & 255 for i in range(stride))
        elif filt == 3: enc = bytes((line[i] - ((line[i - ch] if i >= ch else 0) + prev[i]) // 2) & 255 for i in range(stride))
        else:
            out = bytearray()
            for i in range(stride):
                a = line[i - ch] if i >= ch else 0; b = prev[i]; c = prev[i - ch] if i >= ch else 0
                p = a + b - c; pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                out.append((line[i] - (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255)
            enc = bytes(out)
        rows.append(bytes([filt]) + enc)
    def chunk(k, b): return struct.pack(">I", len(b)) + k + b + struct.pack(">I", zlib.crc32(k + b) & 0xffffffff)
    body = chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, ctype, 0, 0, 0)) + (chunk(b"PLTE", plte) if plte else b"")
    open(path, "wb").write(b"\x89PNG\r\n\x1a\n" + body + chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b""))

class Tests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.n = 0
    def img(self, w, h, rgba):
        self.n += 1; p = os.path.join(self.d, "%d.png" % self.n); png(p, w, h, bytes(rgba)); return p
    def flat(self, w, h, px): return self.img(w, h, bytes(px) * (w * h))

    def test_filters_and_colour_types_decode_alike(self):
        w, h = 7, 5
        rgba = bytes((x * 37 + y * 11 + k * 59) & 255 for y in range(h) for x in range(w) for k in range(4))
        ref = None
        for f in range(5):
            p = os.path.join(self.d, "f%d.png" % f); png(p, w, h, rgba, filt=f)
            got = imgcmp.read_png(p)
            ref = ref or got
            self.assertEqual(got, (w, h, rgba), "filter %d" % f)
        rgb = bytes(v for i, v in enumerate(rgba) if i % 4 != 3); p = os.path.join(self.d, "rgb.png"); png(p, w, h, rgb, ctype=2, filt=4)
        self.assertEqual(imgcmp.read_png(p)[2], bytes(v if i % 4 != 3 else 255 for i, v in enumerate(rgba)))
        grey = bytes(range(w * h)); p = os.path.join(self.d, "g.png"); png(p, w, h, grey, ctype=0, filt=2)
        self.assertEqual(imgcmp.read_png(p)[2], b"".join(bytes((v, v, v, 255)) for v in grey))
        pal = bytes([0, 0, 0, 255, 0, 0]); p = os.path.join(self.d, "p.png"); png(p, 2, 1, bytes([1, 0]), ctype=3, plte=pal)
        self.assertEqual(imgcmp.read_png(p)[2], bytes([255, 0, 0, 255, 0, 0, 0, 255]))

    def test_size_differs(self):
        ok, s = imgcmp.compare(self.flat(4, 4, (1, 2, 3, 255)), self.flat(4, 5, (1, 2, 3, 255)))
        self.assertFalse(ok); self.assertEqual(s["reason"], "size differs")

    def test_tolerance_and_fraction(self):
        w, h = 10, 10
        base = bytearray(bytes((100, 100, 100, 255)) * (w * h))
        e = self.img(w, h, base)
        near = bytearray(base); near[0:4] = bytes((108, 92, 100, 255))            # 8/255: within
        ok, s = imgcmp.compare(self.img(w, h, near), e)
        self.assertTrue(ok); self.assertEqual((s["differ"], s["within"], s["max_diff"]), (1, 100, 8))
        one = bytearray(base); one[0:4] = bytes((109, 100, 100, 255))             # 9/255 on 1 of 100 pixels: 99 % still within
        ok, s = imgcmp.compare(self.img(w, h, one), e)
        self.assertTrue(ok); self.assertEqual(s["fraction"], 0.99); self.assertEqual(s["over_box"], [0, 0, 1, 1])
        two = bytearray(one); two[4 * 55:4 * 55 + 4] = bytes((100, 100, 100, 200))  # alpha counts too: 2 of 100 over
        ok, s = imgcmp.compare(self.img(w, h, two), e)
        self.assertFalse(ok); self.assertEqual(s["fraction"], 0.98); self.assertEqual(s["over_box"], [0, 0, 6, 6])

    def test_exact(self):
        w, h = 3, 3
        base = bytes((10, 20, 30, 255)) * 9; e = self.img(w, h, base)
        self.assertTrue(imgcmp.compare(self.img(w, h, base), e, exact=True)[0])
        off = bytearray(base); off[8] ^= 1
        ok, s = imgcmp.compare(self.img(w, h, off), e, exact=True)
        self.assertFalse(ok); self.assertEqual((s["differ"], s["max_diff"]), (1, 1))

    def test_masks(self):
        w, h = 10, 10
        base = bytearray(bytes((0, 0, 0, 255)) * (w * h)); e = self.img(w, h, base)
        bar = bytearray(base)
        for i in range(2 * w): bar[4 * i:4 * i + 3] = b"\xff\xff\xff"          # the top 2 rows differ: a status bar
        self.assertFalse(imgcmp.compare(self.img(w, h, bar), e)[0])
        ok, s = imgcmp.compare(self.img(w, h, bar), e, mask_top=2)
        self.assertTrue(ok); self.assertEqual((s["masked"], s["compared"], s["differ"]), (20, 80, 0))
        ok, s = imgcmp.compare(self.img(w, h, bar), e, exact=True, masks=[(0, 0, 10, 1), (0, 1, 10, 1)])
        self.assertTrue(ok)
        with self.assertRaises(ValueError): imgcmp.compare(self.img(w, h, bar), e, masks=[(5, 5, 6, 1)])

    def test_diff_image(self):
        w, h = 4, 2
        base = bytes((50, 50, 50, 255)) * 8; e = self.img(w, h, base)
        a = bytearray(base); a[4 * 5:4 * 5 + 3] = b"\xc8\xc8\xc8"
        out = os.path.join(self.d, "diff.png")
        imgcmp.compare(self.img(w, h, a), e, mask_top=1, diff=out)
        _, _, d = imgcmp.read_png(out)
        self.assertEqual(d[4 * 5:4 * 5 + 4], b"\xff\x00\x00\xff")                 # over the tolerance: red
        self.assertEqual(d[0:4], bytes((16, 16, 16, 255)))                          # masked: darkened
        self.assertEqual(d[4 * 6:4 * 6 + 4], bytes((50, 50, 50, 255)))              # equal: unchanged

    def test_cli_exit_status(self):
        same = os.path.join(data, "mac-43565053599-mac-cache.png")
        self.assertEqual(imgcmp.main([os.path.join(data, "linux-mac-cache.png"), same, "--exact"]), 0)
        self.assertEqual(imgcmp.main([os.path.join(data, "linux-sim-scale1.png"), os.path.join(data, "mac-43565053599-sim.png")]), 1)
        self.assertEqual(imgcmp.main([same, same, "--mask", "1,2,3"]), 2)
        bad = os.path.join(self.d, "bad.png"); open(bad, "wb").write(b"not a png")
        self.assertEqual(imgcmp.main([bad, same]), 2)

    def test_fixtures(self):
        """R1's captures: AppKit's CPU render equals the Mac's; UIKit's at scale 1 (no display) is 835 pixels off the Mac's scale-3 render"""
        ok, s = imgcmp.compare(os.path.join(data, "linux-mac-cache.png"), os.path.join(data, "mac-43565053599-mac-cache.png"), exact=True)
        self.assertTrue(ok); self.assertEqual(s["compared"], 240 * 120)
        ok, s = imgcmp.compare(os.path.join(data, "linux-sim-scale1.png"), os.path.join(data, "mac-43565053599-sim.png"))
        self.assertFalse(ok); self.assertEqual((s["differ"], s["within"]), (835, 28135))

if __name__ == "__main__":
    unittest.main()
