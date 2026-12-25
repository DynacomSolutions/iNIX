#!/usr/bin/env python3
"""Offline self-test for the 4.INIX-018 asset tooling: python3 -I scripts/assets/selftest.py"""
import glob, json, os, plistlib, shutil, struct, sys, tempfile, unittest
rb = lambda p: open(p, "rb").read()
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import car, lzfse, make_fixtures, watchcar
ORACLE = watchcar.oracle_root(os.path.join(HERE, "..", ".."))  # INIX_ACTOOL_XCODE=27 runs everything against actool 25098 (4.INIX-498)
CARS = sorted(glob.glob(f"{ORACLE}/*-whole*/car/Assets.car"))

class Fixtures(unittest.TestCase):
    def test_committed_fixtures_are_current(self):
        self.assertEqual(os.system(f"{sys.executable} -I {HERE}/make_fixtures.py --self-test >/dev/null"), 0)

class Parser(unittest.TestCase):
    def test_actool_cars_match_assetutil(self):
        self.assertGreaterEqual(len(CARS), 5)
        for f in CARS:
            c = car.parse(rb(f)); j = json.loads(rb(os.path.join(os.path.dirname(os.path.dirname(f)), "assetutil.json")))
            self.assertIn(j[0]["CoreUIVersion"], (1010,) if watchcar.XCODE == 27 else (969, 970)); self.assertEqual(c["header"]["storage"], 17)
            if "visionos" not in f: self.assertEqual(len(c["renditions"]), len(j) - 1, f)  # assetutil lists 9 of the 13 visionOS solid-stack renditions
            self.assertTrue({e["Name"] for e in j[1:] if "Name" in e if not e["Name"].startswith("ZZZZ")} <= {r["facet"] or r["name"] for r in c["renditions"]}, f)
    def test_compare(self):
        c = car.parse(rb(CARS[0])); self.assertTrue(car.compare(c, c)["identical"])
        r = car.compare(c, {"renditions": c["renditions"][1:]}, True); self.assertFalse(r["identical"]); self.assertEqual(len(r["only_a"]), 1)
    def test_negative(self):
        good = rb(CARS[0])
        for bad in (b"", b"BOMStore", b"NOTBOM" + good[6:], good[:len(good) // 2], good[:12] + b"\xff" * 20 + good[32:]):
            with self.assertRaises(car.CarError, msg=len(bad)): car.parse(bad)

FX = os.path.join(HERE, "..", "..", "examples", "asset-fixtures")

def compile_watch(cat, **kw):
    return watchcar.compile_catalogues([os.path.join(FX, cat)], **kw)

def lzvn_decode(z, n):
    """Raw LZVN decoder (lzfse.py: all ops, since 7.INIX-445 the writer emits Apple's encoder's literal plus match ops, which the former op subset here did not cover)."""
    return lzfse.lzvn_decode(z, n)

def lzfse_unpack(z):
    """Pixels of an LZFSE stream of one stored ('bvx-'), LZVN ('bvxn') or FSE ('bvx2', decoded by lzfse.py) block."""
    assert z[-4:] == b"bvx$"
    if z[:4] == b"bvx2": return lzfse.decode(z)
    if z[:4] == b"bvx-": n, = struct.unpack("<I", z[4:8]); return z[8:8 + n]
    assert z[:4] == b"bvxn"; n, m = struct.unpack("<II", z[4:12]); assert len(z) == 16 + m; return lzvn_decode(z[12:12 + m], n)

def decode(csi):
    """Pixels of a bitmap rendition (rows padded to 32 bytes, as the writer builds them): LZFSE stored, LZVN and FSE blocks, or deepmap2."""
    w, h, rows = watchcar.csi_pixels(csi); stride = (w * 4 + 31) // 32 * 32
    return b"".join(r + bytes(stride - len(r)) for r in rows)

class WatchCar(unittest.TestCase):
    """4.INIX-141: the Python writer against actool 24127 (Xcode 26.0) output committed in examples/asset-oracle/w141-* and watchos-whole."""
    def oracle(self, name): return car.parse(rb(f"{ORACLE}/{name}/car/Assets.car")), plistlib.loads(rb(f"{ORACLE}/{name}/partial.plist")) if os.path.exists(f"{ORACLE}/{name}/partial.plist") else None
    def check(self, cat, oracle, deep, kf=True, **kw):
        data, partial = compile_watch(cat, **kw); mine, (ref, ref_plist) = car.parse(data), self.oracle(oracle)
        self.assertTrue(not kf or mine["keyformat"] == ref["keyformat"], (mine["keyformat"], ref["keyformat"]))  # dimension1 appears when a second atlas of one scale and idiom exists (4.INIX-184)
        self.assertEqual(mine["appearances"], ref["appearances"]); self.assertEqual(mine["facets"], ref["facets"])
        r = car.compare(mine, ref, deep); self.assertTrue(r["identical"], r)
        self.assertEqual(data, rb(f"{ORACLE}/{oracle}/car/Assets.car"), oracle)  # 4.INIX-502: the whole car is byte-equal to actool's, in both Xcode modes
        if ref_plist is not None: self.assertEqual(partial, ref_plist)
        return mine
    def test_legacy_partial_set_equals_actool_in_keys_layout_and_pixel_format(self): self.check("watchos-icons.xcassets", "w141-icon-partial", True, app_icon="AppIcon-Legacy-Partial")
    def test_legacy_full_set_equals_actool_in_keys_layout_and_pixel_format(self): self.check("watchos-icons.xcassets", "w141-icon-full", True, app_icon="AppIcon-Legacy-Full")  # 4.INIX-184: the atlas members are layout 1003 now
    def test_single_size_icon_with_image_equals_actool(self): self.check("watchos.xcassets", "watchos-whole", True, app_icon="AppIcon")
    def test_complication_family_equals_actool(self): self.check("watchos-icons.xcassets", "w141-comp-circular", True, comp="Complication-Circular")
    def test_all_eight_families_equal_actool_in_keys_and_layout(self):
        m = self.check("watchos.xcassets", "w141-whole-watchos", True, app_icon="AppIcon", comp="Complication")
        self.assertEqual(sorted(n for n in m["facets"] if n.startswith("Complication/")), ["Complication/" + x for x in ("Circular", "Extra Large", "Graphic Bezel", "Graphic Circular", "Graphic Corner", "Graphic Large Rectangular", "Modular", "Utilitarian")])
    def test_icon_and_complication_together(self): self.check("watchos-icons.xcassets", "w141-whole-full", True, app_icon="AppIcon-Legacy-Full", comp="Complication-Circular")
    def test_unselected_assets_are_skipped(self):
        self.assertEqual(compile_watch("watchos.xcassets")[0] is None, False)  # the image set is still compiled
        data, partial = compile_watch("watchos-icons.xcassets"); self.assertIsNone(data); self.assertEqual(partial, {})
    def test_pixels_round_trip(self):
        data, _ = compile_watch("watchos-icons.xcassets", app_icon="AppIcon-Legacy-Partial"); b = car.Bom(data); n = 0
        for k, v in b.tree("RENDITIONS"):
            csi = b.block(v)
            if struct.unpack("<H", csi[36:38])[0] != 12: continue
            name = csi[40:168].split(b"\0")[0].decode(); w, h, rgba = watchcar.png_decode(rb(f"{FX}/watchos-icons.xcassets/AppIcon-Legacy-Partial.appiconset/{name}")); pix, _ = watchcar.pixels_bgra(rgba, w, h)
            self.assertEqual(decode(csi), pix, name); n += 1
        self.assertEqual(n, 3)
    def test_lzfse_round_trip(self):
        import random; r = random.Random(7)
        base = [b"", b"a", bytes(5000), bytes(range(256)) * 20, bytes(r.randrange(256) for _ in range(3000)), b"xyz123" * 400 + b"tail", bytes(70000) + b"Q" + bytes(300)]
        for _ in range(60): base.append(b"".join(r.choice([b"ab", bytes(r.randrange(1, 400)), bytes(r.randrange(256) for _ in range(r.randrange(1, 20)))]) for _ in range(r.randrange(1, 30))))
        for d in base: self.assertEqual(lzfse_unpack(watchcar.lzfse_pack(d)), d, len(d))
        self.assertEqual(watchcar.lzfse_pack(bytes(r.randrange(256) for _ in range(500)))[:4], b"bvx-")  # noise falls back to a stored block
        self.assertEqual([watchcar.lzfse_pack(d)[:4] for d in (bytes(4095), bytes(4096))], [b"bvxn", b"bvx2"])  # Apple's encoder switches from LZVN to FSE blocks at 4096 bytes
    def test_flat_1024_icon_is_small(self):
        """4.INIX-157: a 1024 px icon cost about 4 MB as stored blocks. 4.INIX-234: deepmap2 with an FSE index plane makes the flat icon rendition no larger than actool's (3122 bytes for the oracle icon)."""
        t = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, t, True); d = os.path.join(t, "W.xcassets"); shutil.copytree(os.path.join(FX, "watchos.xcassets"), d)
        open(f"{d}/AppIcon.appiconset/i.png", "wb").write(make_fixtures.png(1024, 1024, (30, 60, 200, 255)))
        data, _ = watchcar.compile_catalogues([d], app_icon="AppIcon"); self.assertLess(len(data), 24 * 1024, len(data)); car.parse(data)
        b = car.Bom(data); rend = [b.block(v) for k, v in b.tree("RENDITIONS") if struct.unpack("<H", b.block(v)[36:38])[0] == 12]
        big = [c for c in rend if struct.unpack("<II", c[12:20]) == (1024, 1024)]; self.assertEqual(len(big), 1); self.assertLessEqual(len(big[0]), 3466 if watchcar.XCODE == 27 else 3122)  # 7.INIX-488: the pass cap of the stream encoder now applies to this 2097152 byte plain LZFSE stream, so the size is actool's 3122 (it was smaller without the cap)
        self.assertIn(1024 * 4096, [len(decode(c)) for c in rend]); self.assertEqual(decode(big[0])[:8], bytes((200, 60, 30, 255)) * 2)  # premultiplied BGRA of the source colour
    def test_deterministic(self): self.assertEqual(compile_watch("watchos.xcassets", app_icon="AppIcon", comp="Complication"), compile_watch("watchos.xcassets", app_icon="AppIcon", comp="Complication"))
    def test_reader_accepts_what_the_writer_wrote_and_rejects_damage(self):
        data, _ = compile_watch("watchos.xcassets", app_icon="AppIcon", comp="Complication")
        for bad in (data[:len(data) // 2], data[:12] + b"\xff" * 20 + data[32:]):
            with self.assertRaises(car.CarError): car.parse(bad)
    # negatives
    def fixture_copy(self, cat, edit):
        t = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, t, True); d = os.path.join(t, "W.xcassets"); shutil.copytree(os.path.join(FX, cat), d); edit(d); return d
    def fails(self, cat, edit, want, **kw):
        d = self.fixture_copy(cat, edit)
        with self.assertRaises(watchcar.CarError) as e: watchcar.compile_catalogues([d], **kw)
        self.assertIn(want, str(e.exception)); self.assertIn(": error: ", str(e.exception))
    def left_out(self, edit, i=0):
        """The car of the legacy watch icon set after edit(folder, its Contents.json) is the one without the entry i."""
        cars, name = [], "AppIcon-Legacy-Full"
        for change in (edit, lambda d, c: c["images"].pop(i)):
            def apply(d, change=change):
                p = f"{d}/{name}.appiconset/Contents.json"; c = json.load(open(p)); change(f"{d}/{name}.appiconset", c); json.dump(c, open(p, "w"))
            cars.append(watchcar.compile_catalogues([self.fixture_copy("watchos-icons.xcassets", apply)], app_icon=name)[0])
        self.assertEqual(*cars); self.assertNotEqual(cars[0], compile_watch("watchos-icons.xcassets", app_icon=name)[0])
    def test_missing_marketing_icon_is_left_out(self):  # mo-u65lcr: actool writes the car and warns about the App Store icon
        data, partial = compile_watch("watchos-icons.xcassets", app_icon="AppIcon-Legacy-NoMarketing"); self.assertEqual(partial, {"CFBundleIcons": {"CFBundlePrimaryIcon": {"CFBundleIconName": "AppIcon-Legacy-NoMarketing"}}})
        b = car.Bom(data); sizes = {struct.unpack("<II", b.block(v)[12:20]) for _, v in b.tree("RENDITIONS")}; self.assertIn((172, 172), sizes); self.assertNotIn((1024, 1024), sizes)
    def test_missing_single_size_image_is_rejected(self):
        self.fails("watchos.xcassets", lambda d: os.remove(f"{d}/AppIcon.appiconset/i.png"), "the required 1024x1024 icon has no image", app_icon="AppIcon")
    def test_an_image_of_the_wrong_size_does_not_count(self):
        self.fails("watchos.xcassets", lambda d: open(f"{d}/AppIcon.appiconset/i.png", "wb").write(make_fixtures.png(512, 512, (1, 2, 3, 255))), "the required 1024x1024 icon has no image", app_icon="AppIcon")
        images = json.load(open(f"{FX}/watchos-icons.xcassets/AppIcon-Legacy-Full.appiconset/Contents.json"))["images"]; i = next(i for i, e in enumerate(images) if e.get("filename") == "quickLook-38mm-172.png")
        self.left_out(lambda d, c: open(f"{d}/quickLook-38mm-172.png", "wb").write(make_fixtures.png(100, 100, (1, 2, 3, 255))), i)  # mo-u65lcr: actool warns and goes on
    def test_unsupported_complication_family_is_rejected(self):
        def edit(d):
            p = f"{d}/Complication-Circular.complicationset/Contents.json"; c = json.load(open(p)); c["assets"][0]["role"] = "graphic-extra-large"; json.dump(c, open(p, "w"))
        self.fails("watchos-icons.xcassets", edit, "unsupported complication family 'graphic-extra-large'", comp="Complication-Circular")
    def test_an_icon_for_an_unknown_watch_is_left_out(self): self.left_out(lambda d, c: c["images"][0].update(subtype="46mm"))  # mo-u65lcr: an unassigned child, as in the size sweeps of 4.INIX-185
    def test_subtype_bitmapkeys_bits_equal_actool_for_each_41_45_49mm_subset(self):  # 4.INIX-378: one- and two-slot sets, measured alone
        want = {"41": 0x800001, "45": 0x1000001, "49": 0x10000001, "41-45": 0x1800001, "41-49": 0x10800001, "45-49": 0x11000001}
        sub = {"41": 430, "45": 484, "49": 502}
        for name, mask in want.items():
            d = rb(f"{ORACLE}/s378-{name}/car/Assets.car"); i = next(i for i in range(0, len(d) - 48, 4) if struct.unpack_from("<2I", d, i) == (1, 0) and struct.unpack_from("<I", d, i + 16)[0] == 0xffffffff and struct.unpack_from("<I", d, i + 8)[0] == 0x28)
            self.assertEqual(struct.unpack_from("<I", d, i + 32)[0], mask, name)
            self.assertEqual(sum(1 << watchcar.SUBTYPE_BIT[sub[m]] for m in name.split("-")) | 1, mask, name)
    def test_small_icon_sets_equal_actool_whole_car_with_descriptor_marker_6(self):  # 4.INIX-403: 2x-only sets write marker 6, sets with a 3x icon 14
        import make_slots_378
        with tempfile.TemporaryDirectory() as d:
            make_slots_378.write(d)
            for n in ("s378-41", "s378-41-45", "s378-45-49", "s403-38", "s403-41-c"):
                data, _ = watchcar.compile_catalogues([f"{d}/{n}.xcassets"], app_icon="AppIcon")
                mine, ref = car.parse(data), car.parse(rb(f"{ORACLE}/{n}/car/Assets.car")); r = car.compare(mine, ref, True)
                self.assertTrue(r["identical"], (n, r)); self.assertEqual(mine["facets"], ref["facets"], n)
                marker = lambda b: next(struct.unpack_from("<I", b, i + 24)[0] for i in range(0, len(b) - 64, 4) if struct.unpack_from("<2I", b, i) == (1, 0) and struct.unpack_from("<2I", b, i + 16) == (0xffffffff, 1))
                self.assertEqual(marker(data), marker(rb(f"{ORACLE}/{n}/car/Assets.car")), n)  # car.compare does not look at the descriptor marker
            if True:  # 4.INIX-513: all 11 slot-set cars byte for byte in both modes (the 40mm appLauncher alone has bit 13 in the descriptor)
                for n in sorted(x for x in os.listdir(ORACLE) if x.startswith(("s378-", "s403-"))):
                    data, _ = watchcar.compile_catalogues([f"{d}/{n}.xcassets"], app_icon="AppIcon"); self.assertEqual(data, rb(f"{ORACLE}/{n}/car/Assets.car"), n)
    def test_icons_without_a_slot_are_left_out(self):  # 4.INIX-185: longLook, 41mm quickLook and 49mm notificationCenter were unassigned in actool size sweeps; mo-u65lcr: so are other sizes and scales (mc-odd-watch)
        for change in ({"role": "longLook", "subtype": "45mm"}, {"role": "quickLook", "subtype": "41mm"}, {"role": "notificationCenter", "subtype": "49mm"}, {"size": "25x25"}, {"scale": "3x"}): self.left_out(lambda d, c: c["images"][0].update(change))
    def test_unsupported_asset_types_and_missing_selection_are_rejected(self):
        self.fails("watchos.xcassets", lambda d: shutil.copytree(f"{FX}/ios.xcassets/Colour-SRGB.colorset", f"{d}/C.colorset"), "unsupported asset type '.colorset'")
        self.fails("watchos.xcassets", lambda d: None, "app icon 'Nope' not found", app_icon="Nope")
        self.fails("watchos.xcassets", lambda d: None, "complication 'Nope' not found", comp="Nope")
    def test_bad_png_is_rejected(self):
        self.fails("watchos.xcassets", lambda d: open(f"{d}/AppIcon.appiconset/i.png", "wb").write(b"not a png"), "not a PNG", app_icon="AppIcon")
        self.fails("watchos.xcassets", lambda d: open(f"{d}/AppIcon.appiconset/i.png", "wb").write(make_fixtures.png(1024, 1024, (1, 2, 3, 255))[:300]), "error", app_icon="AppIcon")
    def test_a_dark_single_icon_has_no_slot(self):  # mo-u65lcr: an unassigned child for actool, and this set has no other icon (id-look-watch)
        def edit(d):
            p = f"{d}/AppIcon.appiconset/Contents.json"; c = json.load(open(p)); c["images"][0]["appearances"] = [{"appearance": "luminosity", "value": "dark"}]; json.dump(c, open(p, "w"))
        self.fails("watchos.xcassets", edit, "app icon holds no sized watch icon", app_icon="AppIcon")

class Release643(unittest.TestCase):
    """9.INIX-643: Apple's Xcode 27.1 actool (25098, run under dxrun) writes the Xcode 27.0 car with only the release named in the authoring string;
    watchcar.stamp in mode 27 with release 27.1 writes exactly those header and metadata blocks."""
    R = os.path.join(HERE, "..", ".."); S = os.path.join(R, "docs/research/evidence/inix-643/dxrun-27.1/cars"); M = os.path.join(R, "docs/research/artifacts/inix-528/oracle-xcode27/probe/actool/out")
    def blocks(self, data):
        sys.path.insert(0, os.path.join(HERE, "..", "darwinuser")); import oracle_eq
        t = tempfile.NamedTemporaryFile(delete=False); t.write(data); t.close()
        try: b, bl, names = oracle_eq.bom(t.name)
        finally: os.remove(t.name)
        return {names[i]: (o, n) for i, (o, n) in enumerate(bl) if i in names}
    def test_release_27_1_stamp(self):
        sys.path.insert(0, os.path.join(HERE, "..", "darwinuser")); import car271
        mode, rel = watchcar.XCODE, watchcar.RELEASE
        try:
            for case, ios in (("control-image-iphoneos", True), ("control-image-macosx", False)):
                apple = rb(f"{self.S}/{case}.car").replace(b"(sw)]", b"(hw)]"); mac = rb(f"{self.M}/{case}/Assets.car")
                self.assertEqual(car271.verdict(f"{self.S}/{case}.car", f"{self.M}/{case}/Assets.car"), "EQ-RELEASE")
                k = self.blocks(mac); (ho, hn), (mo, mn) = k["CARHEADER"], k["EXTENDED_METADATA"]; out = bytearray(mac)
                hdr, meta = bytearray(mac[ho:ho + hn]), bytearray(mac[mo:mo + mn])
                watchcar.set_xcode(27); watchcar.set_release("27.1"); watchcar.stamp(hdr, meta, 0, "", "", "", ios)
                out[ho:ho + hn], out[mo:mo + mn] = hdr, meta
                self.assertEqual(bytes(out), apple, case)  # the 27.1 header and metadata, and nothing else moves
                watchcar.set_release("27.0"); hdr2 = bytearray(mac[ho:ho + hn]); watchcar.stamp(hdr2, bytearray(meta), 0, "", "", "", ios); self.assertEqual(bytes(hdr2), mac[ho:ho + hn])
            with self.assertRaises(ValueError): watchcar.set_release("27.2")
            watchcar.RELEASE = "27.2"
            with self.assertRaises(watchcar.CarError): watchcar.stamp(bytearray(hn), bytearray(mn), 0, "", "", "", True)
        finally: watchcar.XCODE, watchcar.RELEASE = mode, rel
    def test_release_27_1_version(self):
        import subprocess
        at = os.path.join(HERE, "..", "swiftbuild", "standins", "actool.py")
        v = lambda r: subprocess.run([sys.executable, "-I", at, "--version"], capture_output=True, env={**os.environ, "INIX_ACTOOL_XCODE": "27", **({"INIX_ACTOOL_XCODE_RELEASE": r} if r else {})})
        self.assertEqual(plistlib.loads(v("27.1").stdout)["com.apple.actool.version"], {"bundle-version": "25098", "short-bundle-version": "27.1"})  # Apple's 27.1 actool under dxrun
        self.assertEqual(plistlib.loads(v(None).stdout)["com.apple.actool.version"]["short-bundle-version"], "27.0")
        self.assertNotEqual(v("27.2").returncode, 0)

if __name__ == "__main__": unittest.main()
