#!/usr/bin/env python3
"""Offline self-test for the Icon Composer `.icon` output of the iOS writer (4.INIX-503): python3 -I scripts/assets/selftest_icon503.py
INIX_ACTOOL_XCODE=27 runs it against actool 25098 (examples/asset-oracle-xcode27), the default against actool 24127 (examples/asset-oracle).
Two kinds of oracle: the committed whole-catalogue run `ios-whole-iconcomposer` (fixture bundle examples/asset-fixtures/icon/AppIcon.icon) and the probe runs of scope icon503
(make_icons_503.py bundles, packed by make_evidence_503.py). The three flattened 1024 px icon images are not Apple's render; every other rendition must equal actool's byte for byte."""
import hashlib, json, os, plistlib, shutil, struct, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import car, iconcar, make_evidence_503, make_icons_503, watchcar
ROOT_ = os.path.join(HERE, "..", "..")
ORACLE = watchcar.oracle_root(ROOT_)
FX = os.path.join(ROOT_, "examples", "asset-fixtures")
rb = lambda p: open(p, "rb").read()
PLAIN = {k: b"x" for k in ("light", "dark", "tinted", "light-p3")}  # the probe test replaces flat_csi (below): encoding the real stand-in render takes seconds per image
FLAT = "AppIcon1024x1024_"  # the file names of the flattened icon images carry random parts

def renditions(data):
    """[(parsed key without zero attributes and dimension1, rendition name, CSI bytes)] of a car, in tree order."""
    b = car.Bom(data); kf = b.block(b.vars["KEYFORMAT"]); n, = struct.unpack("<I", kf[8:12]); toks = struct.unpack(f"<{n}I", kf[12:12 + 4 * n]); out = []
    for kb, vb in b.tree("RENDITIONS"):
        k, c = b.block(kb), b.block(vb); a = {car.ATTR[t]: v for t, v in zip(toks, struct.unpack(f"<{n}H", k[:2 * n])) if v and car.ATTR[t] != "dimension1"}
        out.append((tuple(sorted(a.items())), c[40:168].split(b"\0")[0].decode("latin1"), c))
    return out

def facets(data):
    b = car.Bom(data); return {b.block(k).decode(): b.block(v) for k, v in b.tree("FACETKEYS")}

def flat_pixels(csi):
    """(name, RGBA bytes) of a flattened icon image rendition written by actool."""
    name = csi[40:168].split(b"\0")[0].decode()
    if csi[24:28] == watchcar.GA8:
        raw = watchcar.ga8_bytes(csi); return name, b"".join(bytes((raw[i], raw[i], raw[i], raw[i + 1])) for i in range(0, len(raw), 2))
    w, h, rows = watchcar.csi_pixels(csi); return name, b"".join(bytes((r[i + 2], r[i + 1], r[i], r[i + 3])) for r in rows for i in range(0, len(r), 4))

def mine(folder, **kw):
    cat = watchcar.Cat(True); iconcar.compile_icon(cat, folder, "AppIcon", **kw); return watchcar.write_car(cat, "26.0", "iphoneos")

def fixture_bundle():
    t = tempfile.mkdtemp(); shutil.copytree(os.path.join(FX, "icon", "AppIcon.icon"), os.path.join(t, "AppIcon.icon")); return t

class Fixture(unittest.TestCase):
    """The committed whole-catalogue oracle run: fixture bundle against the AppIcon renditions of ios-whole-iconcomposer."""
    @classmethod
    def setUpClass(cls):
        cls.ref = rb(f"{ORACLE}/ios-whole-iconcomposer/car/Assets.car"); cls.t = fixture_bundle(); cls.addClassCleanup(shutil.rmtree, cls.t, True)
        cls.oracle = [r for r in renditions(cls.ref) if r[1].startswith(("AppIcon", "IconGroup", "image.png"))]
        cls.flats = {}
        for key, name, c in cls.oracle:
            if name.startswith(FLAT):
                ap = dict(key).get("appearance", 0); cls.flats.setdefault({0: "light", 1: "dark", 10: "tinted"}[ap], flat_pixels(c))
        f = {k: v[1] for k, v in cls.flats.items()}; n = {k: v[0] for k, v in cls.flats.items()}
        cls.car = mine(os.path.join(cls.t, "AppIcon.icon"), flats=f, names=n)
    def test_every_rendition_is_byte_equal_when_given_actools_pixels_and_names(self):
        """100 renditions in the oracle car, 20 of them are the icon (the rest are the other catalogue items): rendition set, keys, layouts and every byte equal."""
        a = sorted(renditions(self.car)); b = sorted(self.oracle)
        self.assertEqual(len(b), 20); self.assertEqual([x[:2] for x in a], [x[:2] for x in b])
        for x, y in zip(a, b): self.assertEqual(x[2], y[2], x[1])
    def test_facets_equal(self):
        ref = {k: v for k, v in facets(self.ref).items() if k.startswith("AppIcon")}; got = facets(self.car)
        self.assertEqual(sorted(got), sorted(ref)); self.assertEqual({k: v for k, v in got.items() if k != "AppIcon"}, {k: v for k, v in ref.items() if k != "AppIcon"})
        self.assertEqual(struct.unpack("<HH", got["AppIcon"][6:10]), (1, 85))  # element; the part of the AppIcon facet is 245 or 220 in actool, run to run
    def test_stand_in_pixels_have_the_oracle_pixel_format_layout_and_key(self):
        """Without actool's pixels: the flattened images keep key, layout, size and pixel format (ARGB in Xcode 27; GA8 for grey pictures in Xcode 26); only the pixel data differ."""
        got = [r for r in renditions(mine(os.path.join(self.t, "AppIcon.icon"))) if r[1].startswith(FLAT)]; ref = [r for r in self.oracle if r[1].startswith(FLAT)]
        self.assertEqual(sorted(r[0] for r in got), sorted(r[0] for r in ref))
        for r in got: self.assertEqual(struct.unpack("<HII", r[2][36:38] + r[2][12:20]), (12, 1024, 1024)); self.assertIn(r[2][24:28], (b"BGRA", watchcar.GA8))
    def test_partial_plist_equals_actool(self):
        d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d, True)
        _, partial = watchcar.compile_catalogues([os.path.join(self.t, "AppIcon.icon")], app_icon="AppIcon", platform="iphoneos")  # slow: renders the three images; checked here once
        p = f"{ORACLE}/ios-whole-iconcomposer/partial.plist"; ref = plistlib.loads(rb(p)) if os.path.exists(p) else plistlib.loads(make_evidence_503.load(os.path.join(ORACLE, "icon503", "probes.json.gz"))["base"]["partial"].encode())
        self.assertEqual(partial, ref)

    def test_loose_icon_files_have_actools_names_dimensions_and_chunks(self):
        """4.INIX-509: AppIcon60x60@2x.png (120 px) and AppIcon76x76@2x~ipad.png (152 px): the PNG chunks (IHDR, sRGB, eXIf) equal actool's; the IDAT differs (other pixels and deflate)."""
        files = iconcar.loose_pngs("AppIcon", b"\x10\x20\x30\xff" * 1024 * 1024); self.assertEqual(sorted(files), ["AppIcon60x60@2x.png", "AppIcon76x76@2x~ipad.png"])
        def chunks(b):
            p, o = 8, []
            while p < len(b): n, t = struct.unpack(">I4s", b[p:p + 8]); o.append((t, b[p + 8:p + 8 + n] if t != b"IDAT" else None)); p += 12 + n
            return o
        for fn, ref in files.items(): self.assertEqual(chunks(ref), chunks(rb(f"{ORACLE}/ios-whole-iconcomposer/car/{fn}")))

class ColourPipeline(unittest.TestCase):
    """4.INIX-527: the layerless light picture of solid fills against 500 fills measured on the Mac (examples/asset-oracle*/icon527/colours.txt: six pixels per fill)."""
    PTS = [(512, 512), (300, 300), (512, 0), (512, 5), (512, 12), (5, 512)]
    def test_light_picture_of_a_solid_fill_against_the_measured_pixels(self):
        rows = [list(map(int, l.split()[1:])) for l in open(os.path.join(ORACLE, "icon527", "colours.txt")) if l.startswith("COLOUR")]; self.assertEqual(len(rows), 500)
        band, _, _, _ = iconcar.tables(27 if watchcar.XCODE == 27 else 26); pos = {i: k for k, i in enumerate(band)}; lv = iconcar.levels(27 if watchcar.XCODE == 27 else 26)
        ok = tot = grey_ok = grey_tot = 0
        for r in rows:
            for pi, (y, x) in enumerate(self.PTS):
                for ch in range(3):
                    i = y * 1024 + x; c = r[ch]; got = r[3 + pi * 3 + ch]
                    pred = (sum(lv[1][pos[i] * 256:pos[i] * 256 + c + 1]) & 255) if lv and i in pos else c
                    ok += pred == got; tot += 1
        self.assertGreaterEqual(ok / tot, 0.70 if watchcar.XCODE != 27 else 0.55); print(f"\nmode {watchcar.XCODE}: {ok}/{tot} measured pixels equal ({ok / tot:.3f})")

class RimModel(unittest.TestCase):
    """4.INIX-542: rbcpu.py (the CPU port of RenderBox's rim passes) against the measured pictures of Xcode 26: the 256 level table of the layerless light picture and the 500 fills."""
    @classmethod
    def setUpClass(cls):
        if watchcar.XCODE != 26: raise unittest.SkipTest("the model is Xcode 26's; Xcode 27 uses the tables")
        try: import numpy, rbcpu
        except ImportError: raise unittest.SkipTest("numpy")
        cls.np, cls.rb = numpy, rbcpu
    def test_squircle_matches_ictool_silhouette(self):
        """The continuous corner (three Beziers, extent 1.528665 r) against the anti-aliased silhouette of ictool's own PNG (r = 266.24): below one pixel."""
        from PIL import Image
        np = self.np; im = np.array(Image.open(os.path.join(ROOT_, "docs", "research", "artifacts", "inix-542", "ictool26-fillonly-blue.png")).convert("RGBA")).astype(float)
        D = self.rb.inner_distance(266.24); a = im[:, :, 3] / 255.
        for y in range(20, 330, 12):
            edge = (1 - a[y, :512]).sum(); k = np.flatnonzero(D[y, :512] > 0)[0]; cross = k - .5 + (-D[y, k - 1]) / (D[y, k] - D[y, k - 1]) if k else 0.; self.assertLess(abs(edge - cross), 1.5, y)
    def test_rim_of_grey_fills_against_the_level_table(self):
        np = self.np; band, _, _, _ = iconcar.tables(26); n, lv = iconcar.levels(26); band = np.array(band)
        V = np.cumsum(np.frombuffer(lv, np.uint8).reshape(n, 256), axis=1, dtype=np.int64) & 255; y, x = band // 1024, band % 1024
        for c in (0, 64, 128, 192, 224):
            e = np.abs(self.rb.rim_light(np.full((1024, 1, 3), float(c)), 26)[y, x, 0].astype(int) - V[:, c]); self.assertGreater(np.mean(e <= 1), 0.99, c); self.assertLess(np.mean(e), 0.2, c)
    def test_colour_residue_against_the_500_fills(self):
        np = self.np; rows = np.array([list(map(int, l.split()[1:])) for l in open(os.path.join(ORACLE, "icon527", "colours.txt")) if l.startswith("COLOUR")]); c, o = rows[:, :3], rows[:, 3:].reshape(-1, 6, 3)
        for pi, (y, x) in enumerate(ColourPipeline.PTS):
            e = np.array([self.rb.rim_pixel(r, y, x) if min(r) < 252 else o[k, pi] for k, r in enumerate(c)]) - o[:, pi]
            self.assertGreater(np.mean(np.abs(e) <= 1), 0.97, (y, x)); self.assertGreater(np.mean(e == 0), 0.60, (y, x))

class Probes(unittest.TestCase):
    """Every probe bundle of make_icons_503.py against its actool run: the renditions other than the flattened images are byte equal."""
    @classmethod
    def setUpClass(cls):
        p = os.path.join(ORACLE, "icon503", "probes.json.gz"); cls.ev = make_evidence_503.load(p) if os.path.exists(p) else {}
        cls.t = tempfile.mkdtemp(); cls.addClassCleanup(shutil.rmtree, cls.t, True); make_icons_503.write(os.path.join(cls.t, "p"))
    def test_probe_runs_are_committed(self): self.assertGreaterEqual(len(self.ev), 90)
    def test_all_rendition_bytes_except_the_flattened_images_equal_actool(self):
        n, msgs, refused = 0, [], []
        for name, e in sorted(self.ev.items()):
            real, iconcar.flat_csi = iconcar.flat_csi, lambda nm, rgba, space=1: (b"ISTC" + bytes(36) + nm.encode()).ljust(300, b"\0")  # a placeholder: the flattened images are left out of the comparison
            try: cat = watchcar.Cat(True); iconcar.compile_icon(cat, os.path.join(self.t, "p", name, "AppIcon.icon"), "AppIcon", flats=PLAIN); data = watchcar.write_car(cat, "26.0", "iphoneos")
            except watchcar.CarError as ex: refused.append(name); continue
            finally: iconcar.flat_csi = real
            b = car.Bom(data); got = {}; flatkeys = []
            for kb, vb in b.tree("RENDITIONS"):
                c = b.block(vb)
                if c[40:40 + len(FLAT)] == FLAT.encode(): flatkeys.append(b.block(kb).hex()); continue
                tl, = struct.unpack("<I", c[168:172]); got[b.block(kb).hex()] = (c[:184].hex(), c[184:184 + tl].hex(), len(c) - 184 - tl, hashlib.sha256(c[184 + tl:]).hexdigest())
            ref = {l["key"]: (l["csi"], l["tlv"], l["len"], l["sha256"]) for l in e["dump"] if "csi" in l and not bytes.fromhex(l["csi"])[40:168].split(b"\0")[0].decode("latin1").startswith(FLAT)}
            n += 1; rk = sorted(l["key"] for l in e["dump"] if "csi" in l and bytes.fromhex(l["csi"])[40:168].split(b"\0")[0].decode("latin1").startswith(FLAT))
            if sorted(flatkeys) != rk: msgs.append((name, "flattened picture keys", sorted(set(flatkeys) ^ set(rk))[:2]))  # the pictures themselves are compared in the layerless test
            if got != ref: msgs.append((name, sorted(set(got) ^ set(ref))[:2], [k for k in got if k in ref and got[k] != ref[k]][:2]))
        self.assertEqual(msgs, [], msgs[:5]); self.assertEqual(refused, sorted([k for k, e in self.ev.items() if not e["dump"]] + list(self.UNMODELLED))); self.assertGreaterEqual(n, 70)
    def test_dark_and_tinted_pictures_of_an_icon_without_layers_equal_actool(self):
        """4.INIX-509: the layerless dark and tinted pictures come from the measured tables; rendition header, TLVs and payload hash equal actool's for every layerless probe."""
        n = 0; real = iconcar.flat_csi
        for name, e in sorted(self.ev.items()):
            folder = os.path.join(self.t, "p", name, "AppIcon.icon")
            if not e["dump"] or json.load(open(os.path.join(folder, "icon.json"))).get("groups") != []: continue
            ref = {}
            for l in e["dump"]:
                if "csi" in l:
                    c = bytes.fromhex(l["csi"]); nm = c[40:168].split(b"\0")[0].decode()
                    if nm.startswith(FLAT) and l["key"][:2] in ("01", "0a"): ref[l["key"][:2]] = (nm, l["csi"], l["tlv"], l["len"], l["sha256"])
            cat = watchcar.Cat(True); names = {"dark": ref["01"][0], "tinted": ref["0a"][0]}
            iconcar.flat_csi = lambda nm, rgba, space=1: real(nm, rgba, space) if "UIAppearanceDark" in nm or "ISAppearance" in nm else b"ISTC" + bytes(300)
            try: iconcar.compile_icon(cat, folder, "AppIcon", flats={"light": b"x", "p3": b"x"}, names=names)
            finally: iconcar.flat_csi = real
            for k, aid in (("01", 1), ("0a", 10)):
                c = [c for kk, c in cat.rend if kk[0] == aid and kk[8] == 220][0]; tl, = struct.unpack("<I", c[168:172])
                self.assertEqual((c[:184].hex(), c[184:184 + tl].hex(), len(c) - 184 - tl, hashlib.sha256(c[184 + tl:]).hexdigest()), ref[k][1:], (name, k))
            n += 1
        self.assertGreaterEqual(n, 10)
    UNMODELLED = ()

class Unsupported(unittest.TestCase):
    def test_keys_that_were_not_measured_are_refused(self):
        t = fixture_bundle(); self.addCleanup(shutil.rmtree, t, True); p = os.path.join(t, "AppIcon.icon", "icon.json"); j = json.load(open(p)); j["bogus-key"] = []; json.dump(j, open(p, "w"))
        with self.assertRaises(watchcar.CarError): mine(os.path.join(t, "AppIcon.icon"), flat=False)
    def test_svg_layer_is_drawn_into_the_pictures(self):
        """mo-u65lcr: an SVG layer (a disc of 300 px with a white square of 100 px, in the middle) is in the flattened pictures; until then it was refused (4.INIX-527)."""
        t = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, t, True); make_icons_503.write(os.path.join(t, "p")); f = os.path.join(t, "p", "svg", "AppIcon.icon"); icon = iconcar.load_icon(f)
        for look in ("light", "dark"):
            px = iconcar.render(icon, f, look); at = lambda x: tuple(px[4 * (1024 * 512 + x):][:3]); white, disc, fill = at(512), at(612), at(900)
            self.assertEqual(at(412), disc); self.assertEqual(len({white, disc, fill}), 3)
            if look == "dark": self.assertEqual((white, disc), ((255, 255, 255), (0xe0, 0x60, 0x30)))  # the light picture has the translucency of the layer model (rbcpu.compose_layers) when numpy is there
    def test_deterministic(self):
        t = fixture_bundle(); self.addCleanup(shutil.rmtree, t, True)
        a = mine(os.path.join(t, "AppIcon.icon"), flat=False); self.assertEqual(a, mine(os.path.join(t, "AppIcon.icon"), flat=False)); car.parse(a)

if __name__ == "__main__": unittest.main(warnings="ignore")
