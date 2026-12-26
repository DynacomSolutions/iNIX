#!/usr/bin/env python3 -I
"""10.INIX-799: the CgBI form of the loose iOS app icon PNGs (actool --compress-pngs). Offline, stdlib only, no viraptor binary.
Fixtures: examples/cgbi-799 (Tauri template icons and the files Xcode 27.0 wrote for them)."""
import contextlib, io, json, os, shutil, struct, subprocess, sys, tempfile, unittest, warnings, zlib
warnings.simplefilter("ignore", ResourceWarning)
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.realpath(os.path.join(HERE, "../../.."))
FX = os.path.join(ROOT, "examples/cgbi-799")
ACTOOL = os.path.join(HERE, "actool.py")
ASSETS = os.path.join(HERE, "../../assets")  # no "scripts/assets" literal: the runner would then reach every file there
sys.path[:0] = [HERE, ASSETS]
import cgbi


def fx(name): return open(os.path.join(FX, name), "rb").read()
def chunk(k, d): return struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))


def png(w, h, ctype=2, pixel=None, extra=b""):
    """A solid-colour 8-bit PNG (RGB, or RGBA with the given pixel). extra: chunks before the image data."""
    px = pixel or bytes((200, 40, 90, 255)[:3 if ctype == 2 else 4])
    raw = (b"\0" + px * w) * h
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, ctype, 0, 0, 0)) + extra + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


# (idiom, point size, scale): the legacy iOS set 5.INIX-560 accepts (mobile_car path), and the Tauri template set, whose ipad 20 pt 1x and 83.5 pt entries force the viraptor fall-back
SLOTS = [("iphone", 20, 2), ("iphone", 20, 3), ("iphone", 29, 2), ("iphone", 29, 3), ("iphone", 40, 2), ("iphone", 40, 3), ("iphone", 60, 2), ("iphone", 60, 3),
         ("ipad", 20, 2), ("ipad", 29, 2), ("ipad", 40, 2), ("ipad", 76, 2), ("ios-marketing", 1024, 1)]
TAURI_SLOTS = SLOTS[:8] + [("ipad", 20, 1), ("ipad", 20, 2), ("ipad", 29, 1), ("ipad", 29, 2), ("ipad", 40, 1), ("ipad", 40, 2), ("ipad", 76, 1), ("ipad", 76, 2), ("ipad", 83.5, 2), ("ios-marketing", 1024, 1)]
FAKE = """#!/usr/bin/env python3
import json, os, sys
sys.path[:0] = [sys.argv[0] + ".assets"]
import watchcar
a = sys.argv[1:]; cat, out = a[0], a[a.index("--compile") + 1]; os.makedirs(out, exist_ok=True)
d = os.path.join(cat, "AppIcon.appiconset"); res = []
for e in json.load(open(os.path.join(d, "Contents.json")))["images"]:
    for idiom, pt, fn in (("iphone", "60x60", "AppIcon60x60@2x.png"), ("ipad", "76x76", "AppIcon76x76@2x~ipad.png")):
        if e["idiom"] == idiom and e["size"] == pt and e["scale"] == "2x": open(os.path.join(out, fn), "wb").write(open(os.path.join(d, e["filename"]), "rb").read()); res.append(os.path.abspath(os.path.join(out, fn)))
car, _ = watchcar.compile_catalogues([sys.argv[0] + ".cat"], "16.0", None, None, False, "iphoneos")
open(os.path.join(out, "Assets.car"), "wb").write(car); res.append(os.path.abspath(os.path.join(out, "Assets.car")))
print("/* com.apple.actool.compilation-results */"); [print(x) for x in res]
"""


def catalogue(root, slots, real60=None, real76=None, refused=False):
    """An Assets.xcassets with an AppIcon.appiconset of `slots`; the iphone 60 pt 2x and ipad 76 pt 2x files are real60 and real76, the others solid colours. refused: with an image set that the car writers refuse (gAMA 1.0)."""
    cat = os.path.join(root, "Assets.xcassets"); d = os.path.join(cat, "AppIcon.appiconset"); os.makedirs(d); images = []
    for idiom, pt, sc in slots:
        fn = f"{idiom}-{pt}@{sc}x.png"; px = int(round(pt * sc))
        data = real60 if (idiom, pt, sc) == ("iphone", 60, 2) else real76 if (idiom, pt, sc) == ("ipad", 76, 2) else png(px, px)
        open(os.path.join(d, fn), "wb").write(data); images.append({"size": f"{pt}x{pt}", "idiom": idiom, "filename": fn, "scale": f"{sc}x"})
    json.dump({"images": images, "info": {"version": 1, "author": "xcode"}}, open(os.path.join(d, "Contents.json"), "w"))
    json.dump({"info": {"version": 1, "author": "xcode"}}, open(os.path.join(cat, "Contents.json"), "w"))
    if refused:
        d = os.path.join(cat, "Linear.imageset"); os.makedirs(d); open(os.path.join(d, "a.png"), "wb").write(png(4, 4, extra=chunk(b"gAMA", struct.pack(">I", 100000))))
        json.dump({"images": [{"idiom": "universal", "filename": "a.png"}], "info": {"version": 1, "author": "xcode"}}, open(os.path.join(d, "Contents.json"), "w"))
    return cat


def fake_viraptor(root):
    """An executable that does what viraptor/actool does for a legacy iOS icon set: it copies the two loose icons and writes a one-colour Assets.car."""
    exe = os.path.join(root, "fake-viraptor"); open(exe, "w").write(FAKE); os.chmod(exe, 0o755)
    os.symlink(os.path.realpath(ASSETS), exe + ".assets")
    c = exe + ".cat"; os.makedirs(os.path.join(c, "Blue.colorset"))
    json.dump({"info": {"version": 1, "author": "xcode"}}, open(os.path.join(c, "Contents.json"), "w"))
    json.dump({"colors": [{"idiom": "universal", "color": {"color-space": "srgb", "components": {"red": "0.0", "green": "0.0", "blue": "1.0", "alpha": "1.0"}}}], "info": {"version": 1, "author": "xcode"}}, open(os.path.join(c, "Blue.colorset", "Contents.json"), "w"))
    return exe


def run(cat, out, platform, compress, viraptor="/nonexistent", human=False):
    cmd = [sys.executable, "-I", ACTOOL, cat, "--compile", out, "--platform", platform, "--target-device", "iphone", "--target-device", "ipad", "--minimum-deployment-target", "16.0",
           "--app-icon", "AppIcon", "--output-partial-info-plist", out + ".plist"] + (["--output-format", "human-readable-text"] if human else []) + (["--compress-pngs"] if compress else [])
    return subprocess.run(cmd, capture_output=True, text=True, env=dict(os.environ, INIX_VIRAPTOR_ACTOOL=viraptor))


T60, T76 = "tauri-AppIcon-60x60@2x.png", "tauri-AppIcon-76x76@2x.png"
X60, X76 = "xcode27-AppIcon60x60@2x.png", "xcode27-AppIcon76x76@2x~ipad.png"


class T(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="cgbi799-"); self.addCleanup(shutil.rmtree, self.tmp, True); self.n = 0

    def test_a_writer_equals_xcode27(self):
        self.assertEqual(cgbi.cgbi(fx(T60)), fx(X60)); self.assertEqual(cgbi.cgbi(fx(T76)), fx(X76))

    def loose(self, slots, real60, real76, platform, compress, viraptor):
        """Run the stand-in on a fresh catalogue; the two loose files and the stderr."""
        self.n += 1; root = os.path.join(self.tmp, str(self.n)); os.makedirs(root); out = os.path.join(root, "out")
        r = run(catalogue(root, slots, real60, real76, viraptor != "/nonexistent"), out, platform, compress, viraptor, human=viraptor != "/nonexistent")
        self.assertEqual(r.returncode, 0, r.stderr); self.assertTrue(os.path.isfile(os.path.join(out, "Assets.car")), r.stderr)
        return [open(os.path.join(out, f), "rb").read() for f in ("AppIcon60x60@2x.png", "AppIcon76x76@2x~ipad.png")], r.stderr

    def test_b_viraptor_path_compress(self):
        fake = fake_viraptor(self.tmp)
        got, err = self.loose(TAURI_SLOTS, fx(T60), fx(T76), "iphoneos", True, fake)
        self.assertIn("falling back to viraptor", err); self.assertEqual(got, [fx(X60), fx(X76)])

    def test_c_viraptor_path_unchanged(self):
        fake = fake_viraptor(self.tmp); plain = [fx(T60), fx(T76)]
        self.assertEqual(self.loose(TAURI_SLOTS, fx(T60), fx(T76), "iphoneos", False, fake)[0], plain)
        self.assertEqual(self.loose(TAURI_SLOTS, fx(T60), fx(T76), "iphonesimulator", True, fake)[0], plain)  # iphonesimulator was not compared: plain on purpose

    def test_b2_mobile_car_path(self):
        got, err = self.loose(TAURI_SLOTS, fx(T60), fx(T76), "iphoneos", True, "/nonexistent"); self.assertEqual(got, [fx(X60), fx(X76)]); self.assertNotIn("falling back", err)  # mo-u65lcr: the chunks of these files are ignored, as actool does
        s60, s76 = png(120, 120), png(152, 152)
        got, err = self.loose(SLOTS, s60, s76, "iphoneos", True, "/nonexistent"); self.assertNotIn("falling back", err)
        self.assertEqual(got, [cgbi.cgbi(s60), cgbi.cgbi(s76)]); self.assertNotEqual(got, [s60, s76])
        self.assertEqual(self.loose(SLOTS, s60, s76, "iphoneos", False, "/nonexistent")[0], [s60, s76])
        self.assertEqual(self.loose(SLOTS, s60, s76, "iphonesimulator", True, "/nonexistent")[0], [s60, s76])

    def test_g_image_free_catalogue(self):
        cat = os.path.join(self.tmp, "Assets.xcassets"); d = os.path.join(cat, "AppIcon.appiconset"); os.makedirs(d)
        json.dump({"images": [{"size": "60x60", "idiom": "iphone", "scale": "2x"}], "info": {"version": 1, "author": "xcode"}}, open(os.path.join(d, "Contents.json"), "w"))
        json.dump({"info": {"version": 1, "author": "xcode"}}, open(os.path.join(cat, "Contents.json"), "w"))
        res = []
        for flag in (False, True):
            out = os.path.join(self.tmp, f"out{flag}"); r = run(cat, out, "iphonesimulator", flag); self.assertEqual(r.returncode, 0, r.stderr)
            res.append((sorted(os.listdir(out)), open(out + ".plist", "rb").read(), r.stdout.replace(out, "OUT"), r.stderr))
        self.assertEqual(res[0], res[1]); self.assertNotIn("Assets.car", res[1][0])

    def test_d_helper_leaves_other_forms(self):
        import actool
        rgba = png(4, 4, 6, bytes((1, 2, 3, 254))); odd = png(4, 5)
        for name, data, why in (("a.png", rgba, "alpha below 255"), ("b.png", odd, "odd")):
            p = os.path.join(self.tmp, name); open(p, "wb").write(data); err = io.StringIO()
            with contextlib.redirect_stderr(err): actool.cgbi_icons([p], "iphoneos", {"--compress-pngs": []}, "Doc.xcassets")
            self.assertEqual(open(p, "rb").read(), data); self.assertIn(f"Doc.xcassets: warning: {name} left as a plain PNG, not CgBI: ", err.getvalue()); self.assertIn(why, err.getvalue())
            self.assertIn("(10.INIX-799 compared CgBI for 8-bit opaque RGB icons only)", err.getvalue())
        ok = os.path.join(self.tmp, "c.png"); open(ok, "wb").write(png(4, 4, 6)); err = io.StringIO()
        with contextlib.redirect_stderr(err): actool.cgbi_icons([ok], "iphoneos", {}, "Doc"); actool.cgbi_icons([ok], "iphonesimulator", {"--compress-pngs": []}, "Doc")
        self.assertEqual(open(ok, "rb").read(), png(4, 4, 6)); self.assertEqual(err.getvalue(), "")
        actool.cgbi_icons([ok], "iphoneos", {"--compress-pngs": []}, "Doc"); self.assertIn(b"CgBI", open(ok, "rb").read()[:16])

    def test_e_writer_refusals(self):
        z = chunk(b"IDAT", zlib.compress(b"\0" * 8))
        def mk(w, h, d, c, il=0, extra=b""): return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, d, c, 0, 0, il)) + extra + z + chunk(b"IEND", b"")
        for data, why in ((b"nope", "not a PNG"), (cgbi.cgbi(png(2, 2)), "already"), (mk(2, 2, 16, 2), "bit depth"), (mk(2, 2, 8, 3), "colour type"), (mk(2, 2, 8, 2, 1), "interlaced"),
                          (mk(2, 2, 8, 2, 0, chunk(b"eXIf", b"x")), "eXIf"), (png(2, 3), "odd"), (png(2, 1), "odd")):
            with self.assertRaises(cgbi.CgbiError) as c: cgbi.cgbi(data)
            self.assertIn(why, str(c.exception))


if __name__ == "__main__":
    unittest.main()
