#!/usr/bin/env python3
"""Offline self-test for the watchOS atlas packing (4.INIX-184) and the deepmap2 / FSE payloads (4.INIX-234): python3 -I scripts/assets/selftest_atlas.py
The packer, the member selection and the cut between atlases are checked against the actool 24127 cars committed in examples/asset-oracle (watchOS, iOS, macOS, tvOS, visionOS);
the sheet pixels are decoded with the pure-Python LZFSE decoder and compared with actool's."""
import glob, json, os, shutil, struct, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import atlas_probe, car, colourdm2, lzfse, make_fixtures, parity141, selftest, watchcar
ROOT_ = os.path.join(HERE, "..", "..")
ORACLE = watchcar.oracle_root(os.path.join(HERE, "..", ".."))  # INIX_ACTOOL_XCODE=27: the Xcode 27.0 oracle (4.INIX-498)
FX = os.path.join(HERE, "..", "..", "examples", "asset-fixtures")
rb = lambda p: open(p, "rb").read()

def oracle_atlases(path): return car.atlases(rb(path))

ORACLE_CARS = sorted(glob.glob(f"{ORACLE}/*-whole*/car/Assets.car")) + sorted(glob.glob(f"{ORACLE}/w141-*/car/Assets.car"))
# Atlases that also hold actool's internal ZZZZFlattenedImage and ZZZZRadiosityImage renditions (tvOS and visionOS app icon stacks): not reproducible from the members alone.
INTERNAL = {("tvos-whole", (1, 6, 0, 0, 0)), ("tvos-whole", (1, 6, 0, 0, 2)), ("visionos-whole", (2, 8, 0, 0, 0))}

class Packer(unittest.TestCase):
    def test_growing_packer_reproduces_every_actool_atlas(self):
        n = 0
        for f in ORACLE_CARS:
            cid = f.split(os.sep)[-3]
            for sk, ((W, H, name), ms) in oracle_atlases(f).items():
                if (cid, sk) in INTERNAL: continue
                order = sorted(ms, key=lambda m: -m[2] * m[3]); w, h, pos = watchcar.grow_pack([(m[2], m[3]) for m in order])
                self.assertEqual(((w, h), sorted((x, y, m[2], m[3]) for (x, y), m in zip(pos, order))), ((W, H), sorted(ms)), (cid, sk, name)); n += 1
        self.assertGreaterEqual(n, 50)
    def test_cut_between_atlases_matches_actool(self):
        """The members of one scale, idiom, subtype and opacity class, largest first, split into the atlases actool wrote."""
        seen = 0
        for f in ORACLE_CARS:
            cid, groups = f.split(os.sep)[-3], {}
            for sk, ((W, H, name), ms) in oracle_atlases(f).items():
                if (cid, sk) not in INTERNAL: groups.setdefault((sk[:4], name.split("-")[1][2:]), []).append((sk[4], ms))
            for g, atl in groups.items():
                allm = sorted((m for _, ms in sorted(atl) for m in ms), key=lambda m: -m[2] * m[3])
                self.assertEqual([len(p) for p in watchcar.atlas_partition([(m[2], m[3]) for m in allm], g[0][0])], [len(ms) for _, ms in sorted(atl)], (cid, g)); seen += len(atl) > 1
        self.assertGreaterEqual(seen, 3)  # iOS 3x iPhone icons, the watch complications with and without the image set
    def test_area_bracket_and_classes_from_the_inix_233_probes(self):
        """actool probe run 39595501022 and 39201351831 (4.INIX-233): a bitmap packs up to 36099 px (256x141 and 189x191 = 36099 pack, 190x190 = 36100 does not, each beside a smaller mate), and the four classes number 2.0.0, 2.0.1, 2.1.0, 2.1.1."""
        def item(i, w, h, a=255, gray=False):
            px = watchcar.Rgba(bytes((40 + i, 50, 60, a)) * (w * h)); px.gray = gray
            return ((i,), f"p{i}", 0, w, h, 2, px, ("k",))
        def sheets(*dims): return watchcar.pack_bitmaps([item(i, w, h) for i, (w, h) in enumerate(dims)])
        for dims in ((256, 141), (189, 191), (191, 189), (188, 192), (400, 90), (128, 281)): self.assertEqual(sorted(sheets(dims, (20, 20))[0]), [0, 1], dims)
        for dims in ((400, 92), (128, 289), (200, 185), (256, 145)): self.assertEqual(sheets(dims, (20, 20)), ({}, []), dims)  # over the limit: the 20 px member is alone in its class, not packed either
        for dims in ((190, 190), (361, 100)): self.assertEqual(sorted(sheets(dims, (20, 20))[0]), [1], dims)  # exactly the limit: only the mate packs, alone (sq190, over*-mate)
        self.assertEqual(sorted(sheets((190, 190), (361, 100))[0]), [0, 1])  # two members of exactly the limit pack together
        self.assertEqual(sheets((141, 256), (141, 256))[1][0][2:4], (288, 260))  # pair141x256 in the probe run
        classes = [(255, False), (128, False), (255, True), (128, True)]  # opaque RGB, translucent RGBA, opaque G8, translucent GA8
        placed, sh = watchcar.pack_bitmaps([item(i * 2 + j, 30, 30, a, g) for i, (a, g) in enumerate(classes) for j in range(2)])
        self.assertEqual([(d, n) for d, n, *_ in sh], [(0, "ZZZZPackedAsset-2.0.0-gamut0"), (1, "ZZZZPackedAsset-2.0.1-gamut0"), (2, "ZZZZPackedAsset-2.1.0-gamut0"), (3, "ZZZZPackedAsset-2.1.1-gamut0")])
        self.assertEqual({i: placed[i][0] for i in placed}, {2: 0, 3: 0, 6: 1, 7: 1, 0: 2, 1: 2, 4: 3, 5: 3})
        self.assertEqual({(w, h) for _, _, w, h, *_ in sh}, {(66, 34)})  # every class sheet of the probe class-all4
    def test_png_decode_remembers_grey_sources(self):
        self.assertEqual([watchcar.png_decode(atlas_probe.png(2, 2, k, 1))[2].gray for k in ("rgb", "rgba", "g", "ga")], [False, False, True, True])
    def test_cut_between_atlases_equals_actool_on_the_inix_383_probes(self):
        """docs/research/artifacts/inix-383-atlas-cut.json: 968 probe catalogues of solid and noise bitmaps at 1x, 2x and 3x (watchOS, tvOS, iOS, visionOS; a-many included) compiled with actool.
        The sheets of every probe equal the writer's (4.INIX-405: the 36 random catalogues of 4.INIX-383 and 90 more included), and pack_bitmaps reproduces the 60 oversize probes (bitmaps of exactly the limit pack as pair or lone mate, bigger ones never)."""
        ev = json.load(open(os.path.join(HERE, "..", "..", "docs", "research", "artifacts", "inix-383-atlas-cut.json")))
        miss = sorted(p["probe"] for p in ev["probes"] if [len(x) for x in watchcar.atlas_partition([(w, h) for w, h, n in p["members"] for _ in range(n)], p["scale"])] != p["sheets"])
        self.assertEqual(miss, [])
        self.assertEqual(sum(p["probe"].startswith("rand") for p in ev["probes"]), 126)
        for o in ev["oversize"]:
            items = []
            for i, (w, h, kind) in enumerate(o["members"]):
                px = watchcar.Rgba(bytes((40 + i, 50, 60, 255 if kind == "rgb" else 128)) * (w * h)); px.gray = False; items.append(((i,), f"p{i}", 0, w, h, o["scale"], px, ("k",)))
            placed, sh = watchcar.pack_bitmaps(items)
            self.assertEqual(sorted([n.split("-")[1][2:], sum(v[0] == d for v in placed.values())] for d, n, *_ in sh), o["sheets"], o["probe"])
        self.assertGreaterEqual(len(ev["probes"]), 800)
        for a in ev["area"]: self.assertEqual(a["area"] < ev["area_per_scale"] * a["scale"], a["packed"], a)  # a bitmap packs under 18050 px per scale step (1x 18049, 2x 36099, 3x 54149)
    def test_cut_rule_cases(self):
        part = lambda sizes, scale=2: [len(p) for p in watchcar.atlas_partition(sizes, scale)]
        self.assertEqual(part([(20, 20)] * 95), [91, 4])  # a-many of 7.INIX-311: 90 * 400 = 36000 < 36100 <= 36400
        self.assertEqual(part([(189, 191), (1, 1), (1, 1)]), [2, 1]); self.assertEqual(part([(180, 100), (180, 100), (20, 20)]), [3])  # 36099 + 1 = 36100 cuts; 36000 + 400 joins
        self.assertEqual(part([(20, 20)] * 60, 1), [46, 14]); self.assertEqual(part([(100, 100)] * 8, 3), [6, 2])  # 18050 and 54150 px per sheet
        self.assertEqual(part([(100, 100)] * 8), [4, 4]); self.assertEqual(part([(1, 1)] * 5), [5])
        # the block: 150x200 and 9x9 reach 36100 px at the 77th member, 4 after the last growth of the sheet; 5 more join when all 5 are left
        self.assertEqual(part([(150, 200)] + [(9, 9)] * 81), [82]); self.assertEqual(part([(150, 200)] + [(9, 9)] * 82), [82, 1]); self.assertEqual(part([(150, 200)] + [(9, 9)] * 78), [77, 2])
        self.assertEqual(watchcar.grow_pack([(10, 10)]), (14, 14, [(2, 2)]))
        self.assertEqual(watchcar.grow_pack([(15, 15), (15, 15)])[:2], (36, 18))  # the odd height 19 rounds down to 18, as the 306x272 sheet of iOS 3x icons does

def renditions(data, layout):
    """{key block: CSI} of the renditions of one layout in a car."""
    b = car.Bom(data); return {b.block(k): b.block(v) for k, v in b.tree("RENDITIONS") if struct.unpack("<H", b.block(v)[36:38])[0] == layout}

def payload(c):
    tl, = struct.unpack("<I", c[168:172]); return c[184 + tl:]

def deepmap2_palette(c):
    """(width, height, palette entries) of a deepmap2 rendition with a BGRA palette, else None."""
    d = payload(c)
    if d[:4] != b"MLEC" or struct.unpack("<I", d[8:12])[0] != 11 or d[32:36] != b"dmp2" or d[36] != 4: return None
    w, h, n = struct.unpack("<HHH", d[40:46]); return w, h, [d[48 + 4 * i:52 + 4 * i] for i in range(n)]

class Payload(unittest.TestCase):
    """4.INIX-234: deepmap2 palette planes and LZFSE streams with FSE ('bvx2') blocks, read and written without Apple's library."""
    def test_grey_deepmap2_second_form_equals_every_actool_payload(self):
        """4.INIX-415: the 14 payloads of actool's second grey deepmap2 form (header 2 1 10 2; opaque and colour-free grey sheets) decode to GA8, and ga8_dm2 re-creates the decoded actool stream byte for byte."""
        n = 0
        for f in watchcar.oracle_glob(ROOT_, "*/car/Assets.car"):
            b = car.Bom(rb(f))
            for _, vb in b.tree("RENDITIONS"):
                c = b.block(vb)
                if c[:4] != b"ISTC" or c[24:28] != watchcar.GA8: continue
                w, h = struct.unpack("<II", c[12:20]); d = c[184 + struct.unpack("<I", c[168:172])[0]:]
                if d[:4] != b"MLEC" or d[8] != 11 or d[36:40] != bytes((2, 1, 10, 2)): continue
                sl, = struct.unpack("<I", d[44:48]); z = d[48:48 + sl]; raw = watchcar.lzfse.lzvn_decode(z, 3 * w * h + h + 15) if len(z) < 4096 and z[:4] != b"bvx2" else lzfse.decode(z)
                self.assertEqual(watchcar.ga8_dm2(watchcar.ga8_bytes(c), w, h), raw, (f, w, h)); n += 1
        self.assertEqual(n, 18)  # the same 18 in both modes (5.INIX-566 adds one from the tvOS and visionOS per-asset cars to the 17 of 5.INIX-560: the per-asset iOS cars ios--AppIcon-DarkTinted and ios--Image-Appearances add 3 to the 14 of 4.INIX-415; the Xcode 27 Icon Composer car holds 3 of those as the Xcode 26.0 one, docs/research/inix-498-actool-xcode27-mode.md)
        ga = bytes(v for i in range(12) for v in (100 if i % 4 == 1 else 0, 255)); self.assertEqual(watchcar.ga8_undm2(watchcar.ga8_dm2(ga, 4, 3), 4, 3), ga)  # round trip
        ga = bytes((0, 255, 200, 255)) * 2; self.assertEqual(watchcar.ga8_undm2(watchcar.ga8_dm2(ga, 4, 1), 4, 1), ga)  # 7.INIX-473: a step beyond +-127 goes into the high bytes
    def test_colour_deepmap2_second_form_equals_every_actool_payload(self):
        """7.INIX-440: the four payloads of actool's second colour form (header 2 1 10 4; the 1024 px Back layer of v149-lab, v149-one, v149-two, v311-i-mixed) decode, band by band, to the very streams colourdm2 writes
        for the layer's PNG, and the residual planes decode back to the lossy (y, s1, s2) triples of the pixels."""
        src = watchcar.png_decode(rb(f"{ROOT_}/examples/visionos-lab/Assets.xcassets/AppIcon.solidimagestack/Back.solidimagestacklayer/Content.imageset/layer.png"))[2]
        pix, stride = watchcar.pixels_bgra(src, 1024, 1024); want = colourdm2.pixel_streams(pix, 1024, 1024, stride); n = 0
        self.assertEqual([len(s) for s in want], [2086192] * 3 + [1082528])
        for f in watchcar.oracle_glob(ROOT_, "*/car/Assets.car"):
            for c in renditions(rb(f), 12).values():
                got = colourdm2.streams(c)
                if got is None: continue
                self.assertEqual(got, want, f); n += 1
        self.assertEqual(n, 6 if watchcar.XCODE == 27 else 4)  # 4.INIX-513: Xcode 27 writes the second colour form for two more cars (v311-i-mixed, v311-i-opaque2: 1 MB visionOS layers)
        a, modes, rows = colourdm2.stream_triples(want[3], 1024, 151)
        for y in (0, 11, 150): self.assertEqual(rows[y], [colourdm2.triple(pix[((873 + y) * 1024 + x) * 4 + 2], pix[((873 + y) * 1024 + x) * 4 + 1], pix[((873 + y) * 1024 + x) * 4]) for x in range(1024)], y)
        self.assertEqual(set(modes), {1, 2, 3})
    def test_colour_deepmap2_equals_every_vision440_probe_payload(self):
        """7.INIX-440: the 12 payloads of the four probe cars (docs/research/artifacts/inix-440, from the actool-oracle scope vision440: gx-slow, gxy, noise-rows, tr-grad) in the 2 1 10 4 form. The nine of the first
        three cars (Back, the alpha 128 Middle and the rotated Front, premultiplied as actool does) decode to the very band streams colourdm2 writes. The translucent ramp tr-grad (10 of 1024 row modes differed before 7.INIX-482) is exact too."""
        import make_evidence_440
        n = exact = 0
        for f in sorted(glob.glob(f"{HERE}/../../docs/research/artifacts/inix-440/*.car")):
            name = os.path.basename(f)[:-4]; want = {lay: colourdm2.pixel_streams(px, 1024, 1024, 4096) for lay, px in make_evidence_440.layers(name).items()}; seen = []
            for c in renditions(rb(f), 12).values():
                got = colourdm2.streams(c)
                if got is None: continue
                n += 1
                hits = [lay for lay, ss in want.items() if ss == got]; self.assertEqual(len(hits), 1, (name, hits)); seen.append(hits[0]); exact += 1
            self.assertEqual(sorted(seen), ["Back"] if name == "tr-grad" else ["Back", "Front", "Middle"], name)
        self.assertEqual((n, exact), (10, 10))
    def test_colour_deepmap2_round_trip_and_limits(self):
        def img(f, h=300):
            r = [b"".join(bytes((f(x, y)[2], f(x, y)[1], f(x, y)[0], 255)) for x in range(1024)) for y in range(h)]; return b"".join(r), 4096
        for f in (lambda x, y: (x // 4, y & 255, 200 - x // 8), lambda x, y: ((x * 7 + y * 13) & 255, (x * y) & 255, (x ^ y) & 255), lambda x, y: (255 * (x > 500), 0, 255)):
            pix, stride = img(f); ss = colourdm2.pixel_streams(pix, 300, 1024, stride)
            if ss is None: continue
            a, modes, rows = colourdm2.stream_triples(ss[0], 1024, 291)
            self.assertEqual(rows[290], [colourdm2.triple(*f(x, 290)) for x in range(1024)])
        pix, stride = img(lambda x, y: (x // 4, y & 255, 200 - x // 8)); c = watchcar.mlec(pix, 300, 1024, stride, None, True); self.assertEqual(c[4:12], struct.pack("<II", 2, 11)); self.assertEqual(c[36:40], bytes((2, 1, 10, 4)))
        self.assertEqual(len(colourdm2.pixel_streams(pix[:4000 * 20], 20, 1000, 4000)), 1)  # other widths since 7.INIX-445
        t = bytearray(pix); t[3] = 254; self.assertEqual(watchcar.mlec(bytes(t), 300, 1024, stride, None, True)[4:8], struct.pack('<I', 0))  # a translucent pixel clears the opaque bit of the version word
    def test_decoded_sheets_equal_actool_and_are_no_larger(self):
        """The ZZZZPackedAsset sheets of the six parity141 cases: our decoded pixels equal actool's decoded pixels, same MLEC version, size and palette; the payload is not larger."""
        n = 0
        for cid, (cat, orc, opts) in parity141.CASES.items():
            kw = {"app_icon": opts[opts.index("--app-icon") + 1]} if "--app-icon" in opts else {}
            if "--complication" in opts: kw["comp"] = opts[opts.index("--complication") + 1]
            mine = renditions(watchcar.compile_catalogues([os.path.join(FX, cat)], **kw)[0], 1004); ref = renditions(rb(f"{ORACLE}/{orc}/car/Assets.car"), 1004); self.assertEqual(set(mine), set(ref), cid)
            for k, c in mine.items():
                o = ref[k]; self.assertEqual(watchcar.csi_pixels(c), watchcar.csi_pixels(o), (cid, k.hex()))
                self.assertEqual(payload(c)[4:12], payload(o)[4:12], cid); self.assertEqual(deepmap2_palette(c), deepmap2_palette(o), cid)
                self.assertLessEqual(len(payload(c)), len(payload(o)), (cid, k.hex())); n += 1
        self.assertEqual(n, 8)
    def test_every_actool_bitmap_payload_decodes(self):
        """All bitmap renditions of the committed oracle cars that use deepmap2 with a palette (13 + 24 kinds, from watchOS to visionOS) decode, and since 7.INIX-473 the raw, lossy and chunked colour forms as well."""
        ok = other = 0
        for f in watchcar.oracle_glob(ROOT_, "*/car/Assets.car"):
            for layout in (12, 1004):
                for c in renditions(rb(f), layout).values():
                    if c[24:28] != b"BGRA": continue
                    pal = deepmap2_palette(c)
                    if pal is None and struct.unpack("<I", payload(c)[8:12])[0] == 11: other += 1  # 7.INIX-473: the raw, lossy and chunked colour forms decode too
                    w, h, rows = watchcar.csi_pixels(c); self.assertEqual((len(rows), {len(r) for r in rows}), (h, {4 * w})); ok += 1
                    if pal: flat = b"".join(rows); self.assertLessEqual({flat[i:i + 4] for i in range(0, len(flat), 4)}, set(pal[2]))
        self.assertGreaterEqual(ok, 100); self.assertGreaterEqual(other, 1)
    def test_palette_order_matches_actool(self):
        """7.INIX-445, 470: the values ascending, sorted by the XOR of the four bytes of the BGRA value with the libc qsort (watchcar.bsd_qsort): reproduces the palette of every actool payload (the two gradient images of v149 included)."""
        bad, n = set(), 0
        for f in watchcar.oracle_glob(ROOT_, "*/car/Assets.car"):
            if "/v311-" in f: continue  # 7.INIX-311 probe sheets: the palette order of their many equal-count solid members is not modelled, as for the tvOS sheets above
            for layout in (12, 1004):
                for c in renditions(rb(f), layout).values():
                    pal = deepmap2_palette(c)
                    if not pal: continue
                    w, h, rows = watchcar.csi_pixels(c); again = deepmap2_palette(payload(c) and c[:184 + struct.unpack("<I", c[168:172])[0]] + watchcar.deepmap2(rows, w, h)); n += 1
                    if again[2] != pal[2]: bad.add((f.split(os.sep)[-3], w, h))
        self.assertGreaterEqual(n, 38); self.assertEqual(sorted(bad), [])
    def test_streams_of_actool_decode_and_ours_decode_again(self):
        """Apple's bvx2 and raw LZVN streams decode; the planes re-encoded by lzfse.encode decode to the same bytes."""
        n = lz = 0
        for f in watchcar.oracle_glob(ROOT_, "*/car/Assets.car"):
            for c in renditions(rb(f), 1004).values():
                pal = deepmap2_palette(c)
                if not pal: continue
                w, h, rows = watchcar.csi_pixels(c); idx = {p: i for i, p in enumerate(pal[2])}; plane = b"".join(bytes(idx[r[i:i + 4]] for i in range(0, 4 * w, 4)) for r in rows)
                self.assertEqual(lzfse.decode(lzfse.encode(plane)), plane); n += 1
        self.assertGreaterEqual(n, 20)
    def test_version_word_marks_opaque_pixels(self):
        """4.INIX-234, found on the macOS runner: CoreUI drops the alpha channel of a bitmap whose MLEC version word has bit 1 set (opaque), so translucent LZFSE bitmaps get 0 (one stream) or 1 (chunked)."""
        import random; r = random.Random(1)
        def pix(w, h, alpha):
            rows = [b"".join(bytes((r.randrange(256), r.randrange(256), r.randrange(256), alpha)) for _ in range(w)) for _ in range(h)]; stride = (w * 4 + 31) // 32 * 32
            return b"".join(x + bytes(stride - len(x)) for x in rows), stride
        # under 4096 bytes: row runs (1) or raw rows (0), whatever is smaller (mo-u65lcr); from there on LZFSE (4), in chunks from 4096 pixels on
        for w, h, alpha, want in ((20, 20, 255, (2, 1)), (20, 20, 128, (0, 1)), (24, 24, 255, (2, 0)), (24, 24, 128, (0, 0)), (40, 40, 255, (2, 4)), (40, 40, 128, (0, 4)), (80, 80, 255, (3, 4)), (80, 80, 128, (1, 4))):
            p, stride = pix(w, h, alpha); d = watchcar.mlec(p, h, w, stride)
            self.assertEqual(struct.unpack("<II", d[4:12]), want, (w, alpha))
            self.assertEqual(watchcar.csi_pixels(watchcar.csi(12, "t", 0, w, h, 100, b"BGRA", b"", d))[2], [p[y * stride:y * stride + 4 * w] for y in range(h)])
        self.assertEqual(struct.unpack("<I", watchcar.mlec(*pix(30, 30, 255)[:1], 30)[4:8])[0], 2)  # no width: counted as opaque, as before
    def test_deepmap2_round_trip_and_limits(self):
        def rows(w, h, f): return [b"".join(struct.pack("<I", f(x, y)) for x in range(w)) for y in range(h)]
        for w, h, f in ((1, 1, lambda x, y: 0xFF102030), (7, 5, lambda x, y: (x * y) % 3 * 0x01010101), (64, 64, lambda x, y: 0xFF000000 | (x // 8) * 0x20 | (y // 8) * 0x2000), (130, 130, lambda x, y: 0x80402010 if (x ^ y) & 4 else 0)):
            r = rows(w, h, f); d = watchcar.deepmap2(r, w, h); self.assertIsNotNone(d)
            c = watchcar.csi(12, "t", 0, w, h, 100, b"BGRA", b"", d); self.assertEqual(watchcar.csi_pixels(c), (w, h, r))
        self.assertIsNone(watchcar.deepmap2(rows(20, 20, lambda x, y: x + 20 * y), 20, 20))  # 400 colours: no palette form
        c = watchcar.csi(12, "t", 0, 40, 40, 100, b"BGRA", b"", watchcar.mlec(b"".join(rows(40, 40, lambda x, y: x + 40 * y)), 40, 40, 160)); self.assertEqual(payload(c)[4:12], struct.pack("<II", 0, 4))  # LZFSE path; alpha 0, so no opaque bit
        good = watchcar.deepmap2(rows(64, 64, lambda x, y: x // 32), 64, 64); c = watchcar.csi(12, "t", 0, 64, 64, 100, b"BGRA", b"", good)
        for bad in (good[:-9], good[:32] + b"dmp9" + good[36:], good[:44] + struct.pack("<H", 1) + good[46:]):  # truncated stream, wrong magic, wrong palette size
            with self.assertRaises((ValueError, struct.error)): watchcar.csi_pixels(watchcar.csi(12, "t", 0, 64, 64, 100, b"BGRA", b"", bad))

class WatchAtlas(unittest.TestCase):
    def test_atlas_members_and_sheets_equal_actool_except_the_payload(self):
        """Every layout 1003 and 1004 rendition of the six parity141 cases: same keys, sheet sizes, member rectangles and atlas keys; dimension1 appears exactly where actool puts it."""
        n = 0
        for cid, (cat, orc, opts) in parity141.CASES.items():
            kw = {"app_icon": opts[opts.index("--app-icon") + 1]} if "--app-icon" in opts else {}
            if "--complication" in opts: kw["comp"] = opts[opts.index("--complication") + 1]
            data, _ = watchcar.compile_catalogues([os.path.join(FX, cat)], **kw); ref = rb(f"{ORACLE}/{orc}/car/Assets.car")
            a, b = parity141.atlas_parts(data), parity141.atlas_parts(ref); self.assertEqual(a, b, cid); n += len(b)
            self.assertEqual(car.parse(data)["keyformat"], car.parse(ref)["keyformat"], cid)
            ka, kb = car.Bom(data), car.Bom(ref); self.assertEqual([ka.block(v) for _, v in ka.tree("BITMAPKEYS")], [kb.block(v) for _, v in kb.tree("BITMAPKEYS")], cid)
        self.assertEqual(n, 29)
    def test_sheet_pixels_hold_the_members_with_a_one_pixel_bleed(self):
        data, _ = watchcar.compile_catalogues([os.path.join(FX, "watchos-icons.xcassets")], app_icon="AppIcon-Legacy-Full"); b, sheets = car.Bom(data), {}
        for _, v in b.tree("RENDITIONS"):
            c = b.block(v)
            if struct.unpack("<H", c[36:38])[0] == 1004: sheets[struct.unpack("<II", c[12:20])] = selftest.decode(c)
        self.assertEqual(set(sheets), {(144, 84), (174, 106), (226, 176)})
        W, H = 144, 84; px = sheets[(W, H)]; stride = len(px) // H; opaque = bytes((160, 90, 30, 255))  # BGRA
        at = lambda x, y: px[y * stride + x * 4:y * stride + x * 4 + 4]  # x from the left, y from the top
        self.assertEqual((len(px), stride), (stride * H, 576))
        # the 80 px member sits at x 2..81 and the 58 px member at x 84..141; the bleed adds one pixel on every side
        self.assertEqual([at(0, 0), at(W - 1, H - 1), at(83, 83), at(143, 60)], [bytes(4)] * 4); self.assertEqual([at(1, 1), at(82, 82), at(83, 40), at(142, 23)], [opaque] * 4)
        self.assertEqual(sum(1 for y in range(H) for x in range(W) if at(x, y)[3]), 82 * 82 + 60 * 60)
    def variant(self, edit):
        t = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, t, True); d = os.path.join(t, "W.xcassets"); shutil.copytree(os.path.join(FX, "watchos.xcassets"), d); edit(d); return d
    def layouts(self, data):
        b = car.Bom(data); out = {}
        for kb, vb in b.tree("RENDITIONS"):
            c = b.block(vb); out.setdefault(struct.unpack("<H", c[36:38])[0], []).append(c[40:168].split(b"\0")[0].decode())
        return out
    def test_lone_and_oversize_bitmaps_stay_layout_12(self):
        data, _ = watchcar.compile_catalogues([os.path.join(FX, "watchos.xcassets")]); self.assertEqual(self.layouts(data), {12: ["w.png"]})  # one small bitmap alone is not packed
        data, _ = watchcar.compile_catalogues([os.path.join(FX, "watchos.xcassets")], comp="Complication"); lay = self.layouts(data)
        self.assertEqual(sorted(lay), [12, 1003, 1004]); self.assertEqual(len(lay[12]), 1)  # the 203x203 extra-large complication (41209 px) is over the limit
    def test_translucent_bitmaps_form_their_own_atlas_and_come_first(self):
        """Extrapolation of the measured rule (iOS vectors and symbols against opaque bitmaps): the atlases of one key number translucent before opaque, and a cut starts the next number."""
        def edit(d):
            for n, px in (("Modular", 58), ("Utilitarian", 44)): open(f"{d}/Complication.complicationset/{n}.imageset/2.png", "wb").write(make_fixtures.png(px, px, (200, 60, 40, 128)))
        c = car.parse(watchcar.compile_catalogues([self.variant(edit)], comp="Complication")[0])
        self.assertEqual({(r["name"], r["key"].get("dimension1", 0)): (r["width"], r["height"]) for r in c["renditions"] if r["layout"] == 1004},
                         {("ZZZZPackedAsset-2.0.0-gamut0", 0): (108, 62), ("ZZZZPackedAsset-2.1.0-gamut0", 1): (304, 184), ("ZZZZPackedAsset-2.1.0-gamut0", 2): (82, 78)})
        self.assertIn("dimension1", c["keyformat"])
    def test_ios_single_size_icon_equals_the_oracle_renditions(self):
        """3.INIX-351: the iOS single-size icon (phone and pad icon images plus multi-size renditions) has the oracle's idiom, scale, dimension2, part, layout and facet; other shapes are refused."""
        t = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, t, True); d = os.path.join(t, "I.xcassets"); os.mkdir(d)
        shutil.copytree(os.path.join(FX, "ios.xcassets", "AppIcon-Single.appiconset"), os.path.join(d, "AppIcon-Single.appiconset"))
        data, partial = watchcar.compile_catalogues([d], app_icon="AppIcon-Single", platform="iphoneos"); mine, ref = car.parse(data), car.parse(rb(f"{ORACLE}/ios-whole-single/car/Assets.car"))
        sel = lambda c: sorted((r["key"]["idiom"], r["key"]["scale"], r["key"]["dimension2"], r["key"]["part"], r["layout"]) for r in c["renditions"] if r["facet"] == "AppIcon-Single")
        self.assertEqual(sel(mine), sel(ref)); self.assertEqual(len(sel(mine)), 4); self.assertEqual(mine["facets"]["AppIcon-Single"], ref["facets"]["AppIcon-Single"])
        self.assertEqual(partial["CFBundleIcons"]["CFBundlePrimaryIcon"]["CFBundleIconName"], "AppIcon-Single")
        # 4.INIX-608: the dark and tinted variants are written; every icon rendition is byte-equal to ios-whole-darktinted (the GA8 tinted icon too); high contrast is refused
        shutil.rmtree(os.path.join(d, "AppIcon-Single.appiconset")); shutil.copytree(os.path.join(FX, "ios.xcassets", "AppIcon-DarkTinted.appiconset"), os.path.join(d, "AppIcon-DarkTinted.appiconset"))
        watchcar.FORM[0] = "560"  # the 5.INIX-560 writer of the same icon
        try:
            data, _ = watchcar.compile_catalogues([d], app_icon="AppIcon-DarkTinted", platform="iphoneos"); mine, ref = car.parse(data), car.parse(rb(f"{ORACLE}/ios-whole-darktinted/car/Assets.car"))  # 5.INIX-560: the any, dark and tinted icon is written now
            self.assertEqual(sorted((r["key"]["appearance"], r["key"]["idiom"], r["layout"]) for r in mine["renditions"] if r["facet"] == "AppIcon-DarkTinted"),
                             sorted((r["key"]["appearance"], r["key"]["idiom"], r["layout"]) for r in ref["renditions"] if r["facet"] == "AppIcon-DarkTinted"))
        finally: watchcar.FORM[0] = "608"
        data, _ = watchcar.compile_catalogues([d], "18.0", app_icon="AppIcon-DarkTinted", platform="iphoneos")
        def blobs(c):
            b, p = car.Bom(c), car.parse(c)
            return {(r["key"].get("appearance", 0), r["key"]["idiom"], r["layout"]): b.block(v) for (_, v), r in zip(b.tree("RENDITIONS"), p["renditions"]) if r["facet"] == "AppIcon-DarkTinted"}
        mine, ref = blobs(data), blobs(rb(f"{ORACLE}/ios-whole-darktinted/car/Assets.car")); self.assertEqual(len(ref), 8); self.assertEqual(mine, ref)
        self.assertEqual(car.parse(data)["appearances"], {"ISAppearanceTintable": 10, "UIAppearanceAny": 0, "UIAppearanceDark": 1})
        j = os.path.join(d, "AppIcon-DarkTinted.appiconset", "Contents.json"); c = json.load(open(j)); c["images"][1]["appearances"] = [{"appearance": "contrast", "value": "high"}]; json.dump(c, open(j, "w"))
        with self.assertRaises(watchcar.CarError): watchcar.compile_catalogues([d], app_icon="AppIcon-DarkTinted", platform="iphoneos")
    def test_deterministic_and_parseable(self):
        a = watchcar.compile_catalogues([os.path.join(FX, "watchos-icons.xcassets")], app_icon="AppIcon-Legacy-Full", comp="Complication-Circular"); self.assertEqual(a, watchcar.compile_catalogues([os.path.join(FX, "watchos-icons.xcassets")], app_icon="AppIcon-Legacy-Full", comp="Complication-Circular"))
        for bad in (a[0][:len(a[0]) // 2], a[0][:12] + b"\xff" * 20 + a[0][32:]):
            with self.assertRaises(car.CarError): car.parse(bad)

A445 = os.path.join(HERE, "..", "..", "docs", "research", "artifacts", "inix-445")
def payloads445(path, layouts=(12,)):
    """{rendition name: [(w, h, MLEC bytes)]} of the bitmap renditions of a car."""
    b = car.Bom(rb(path)); out = {}
    for kb, vb in b.tree("RENDITIONS"):
        c = b.block(vb)
        if c[:4] != b"ISTC" or struct.unpack("<H", c[36:38])[0] not in layouts: continue
        tl, = struct.unpack("<I", c[168:172]); w, h = struct.unpack("<II", c[12:20])
        out.setdefault(c[40:168].split(b"\0")[0].decode(), []).append((w, h, c[184 + tl:]))
    return out

class Gaps445(unittest.TestCase):
    """7.INIX-445: Apple's LZVN and LZFSE encoders, the three deepmap2 forms, the row-run form of tiny flattened tvOS images (cars from the actool-oracle scope vision440)."""
    def test_lzvn_equals_every_actool_index_plane(self):
        n = 0; seen = set()
        for f in watchcar.oracle_glob(ROOT_, "*/car/Assets.car") + watchcar.oracle_glob(ROOT_, "tvos-p430/*/car/Assets.car"):
            for name, l in payloads445(f, (12, 1004)).items():
                for w, h, d in l:
                    body = d[32:]
                    if d[8:12] != struct.pack("<I", 11) or body[4:8] != bytes((4, 1, 10, 4)): continue
                    w2, h2, cnt = struct.unpack("<HHH", body[8:14]); q = 16 + 4 * cnt; sl, = struct.unpack("<I", body[q:q + 4]); z = body[q + 4:q + 4 + sl]
                    if w2 * h2 >= 4096 or z in seen: continue
                    seen.add(z); self.assertEqual(lzfse.lzvn_encode(lzfse.lzvn_decode(z, w2 * h2)), z, (f, name)); n += 1
        self.assertGreaterEqual(n, 15)
    def test_lzfse_equals_actool_bands(self):
        n = 0
        for f in sorted(glob.glob(f"{HERE}/../../docs/research/artifacts/inix-440/gx-slow.car")) + [f"{A445}/wid-1024x292.car"]:
            for name, l in payloads445(f).items():
                for w, h, d in l:
                    if d[36:40] != bytes((2, 1, 10, 4)): continue
                    body = d[32:16 + struct.unpack("<I", d[12:16])[0]]; ww, bh, ln = struct.unpack("<HHI", body[8:16]); z = body[16:16 + ln]
                    self.assertEqual(lzfse.encode(lzfse.decode(z)), z, (f, name)); n += 1
        self.assertGreaterEqual(n, 3)
    def test_small_images_take_the_smallest_deepmap2_form(self):
        import make_oracle_445 as M
        for name, form in (("lz-u9x8", "03010a04"), ("lz-u12x12", "04010a04"), ("lz-bands4", "02010a04"), ("lz-step", "02010a04"), ("lz-halfy", "04010a04")):
            w, h, f = M.LZ[name]; pix, stride = watchcar.pixels_bgra(f(), w, h); mine = watchcar.mlec(pix, h, w, stride, None, True)
            (_, _, want), = payloads445(f"{A445}/{name}.car")["i.png"]; self.assertEqual(mine, want, name); self.assertEqual(want[36:40].hex(), form)
    def test_colour_form_at_other_widths(self):
        import make_oracle_445 as M
        for name in ("wid-small64x64", "wid-512x583", "wid-1024x292"):
            w, h = M.WID[name]; pix, stride = watchcar.pixels_bgra(M.grad(w, h), w, h); mine = watchcar.mlec(pix, h, w, stride, None, True)
            (_, _, want), = payloads445(f"{A445}/{name}.car")["i.png"]; self.assertEqual(mine, want, name)
        self.assertEqual([colourdm2.band_rows(w) for w in (16, 32, 100, 512, 1000, 1024, 2048, 4096)], [16384, 8738, 2978, 582, 299, 291, 146, 73])
    def test_row_run_form_of_tiny_flattened_images(self):
        import tvcar
        n = 0
        for f in sorted(glob.glob(f"{A445}/tv-*.car")):
            name = os.path.basename(f)[:-4]; data = {k: v for k, v in payloads445(f, (0,)).items() if k.startswith("ZZZZFlattenedImage-1.1.0")}
            theirs = [(w, h, d) for k, l in data.items() for w, h, d in l if (w, h) != (400, 240)][0]; w, h, d = theirs
            rows = watchcar._pixels(None, d, w, h)[2]; stride = (w * 4 + 31) // 32 * 32; pix = b"".join(r + bytes(stride - len(r)) for r in rows)
            self.assertEqual(watchcar.mlec_flat(pix, h, w, stride), d, name); n += 1
            mine = [x for k, l in payloads445(f"{A445}/ours-{name}.car", (0,)).items() if k.startswith("ZZZZFlattenedImage-1.1.0") for x in l if (x[0], x[1]) == (w, h)][0]
            self.assertEqual(mine[2], d, name)  # the car tvcar.py wrote holds actool's bytes
        self.assertGreaterEqual(n, 6)
        self.assertEqual(struct.unpack("<3I", [d for k, l in payloads445(f"{A445}/tv-c20x12-dot.car", (0,)).items() if k.startswith("ZZZZFlattenedImage-1.1.0") for w, h, d in l if w == 20][0][16:28]), (4, 20, 12))

class RowTie465(unittest.TestCase):
    """7.INIX-465: tie of row modes 3 and 1 (identical codes) in the 16 and 32 px wide gradients."""
    def test_tie_rows_take_mode_1_when_dense_after_sparse(self):
        import make_oracle_445 as M
        for name in ("wid-16", "wid-32"):
            w, h = M.WID[name]; pix, stride = watchcar.pixels_bgra(M.grad(w, h), w, h); n = 400
            rows = [pix[r * stride:r * stride + 4 * w] for r in range(n)]
            (_, _, d), = payloads445(f"{A445}/{name}.car", (12, 1004))["i.png"]
            s = colourdm2.band_streams(d[32:16 + struct.unpack("<I", d[12:16])[0]])[2][0]; bh = colourdm2.band_rows(w); theirs = s[w * bh:w * bh + n]
            mine = colourdm2.band_stream(rows, w); self.assertEqual(mine[w * n:w * n + n], theirs, name)
            self.assertIn(1, theirs)  # the first rows 167 / 84 are mode 1

A470 = os.path.join(HERE, "..", "..", "docs", "research", "artifacts", "inix-470")
class Tie470(unittest.TestCase):
    """7.INIX-470: the order of palette entries of one hash slot is the order the macOS libc qsort leaves them in (actool-oracle scope deepmap470: 8 image sets of 256 colours of one slot, 6 tvOS layers of 181 to 256 colours)."""
    def test_palette_equals_every_probe(self):
        n = 0
        for f in sorted(glob.glob(f"{A470}/*.car")):
            for layout in (12, 1004):
                for c in renditions(rb(f), layout).values():
                    pal = deepmap2_palette(c)
                    if not pal or len(pal[2]) < 100: continue
                    w, h, rows = watchcar.csi_pixels(c); again = deepmap2_palette(c[:184 + struct.unpack("<I", c[168:172])[0]] + watchcar.deepmap2(rows, w, h)); self.assertEqual(again[2], pal[2], f); n += 1
        self.assertGreaterEqual(n, 13)

A482 = os.path.join(HERE, "..", "..", "docs", "research", "artifacts", "inix-482")
class Rc482(unittest.TestCase):
    """7.INIX-482: colour deepmap2 rows. The 5 vi-rc probe cars (256 x 400, actool-oracle scope deepmap470; the other 19 of the 24 are equal too) hold the very band stream colourdm2 writes: mode 1 takes the neighbour on the
    side of the smaller y gradient (not the median edge predictor) and the row mode cost is the sum of log2(1 + |d|) over all three planes (9600 of 9600 rows)."""
    def test_vi_rc_streams_equal(self):
        import make_oracle_470 as M; n = 0
        for f in sorted(glob.glob(f"{A482}/*.car")):
            name = os.path.basename(f)[:-4]; px = M.rc_pixels(name); out = bytearray()
            for i in range(0, len(px), 4):
                r, g, b, a = px[i:i + 4]; pm = (lambda v: (v * a + 127) // 255) if a < 255 else (lambda v: v); out += bytes((pm(b), pm(g), pm(r), a))
            got = [colourdm2.streams(c) for c in renditions(rb(f), 12).values()]; got = [g for g in got if g]
            self.assertEqual(got, [colourdm2.pixel_streams(bytes(out), 400, 256, 1024)], name); n += 1
        self.assertEqual(n, 5)

A465 = os.path.join(HERE, "..", "..", "docs", "research", "artifacts", "inix-465")
class Lzfse465(unittest.TestCase):
    """7.INIX-465: where actool ends an LZFSE block inside a long run of literals (first four blocks of a 1 MiB noise plane, car noise-low of run 40193652768)."""
    def test_block_cut_in_literal_runs(self):
        z = rb(f"{A465}/noise-blocks.lzfse"); ends, p = [], 0
        while z[p:p + 4] == b"bvx2":
            p0, p1, p2 = struct.unpack("<QQQ", z[p + 8:p + 32]); p += 32 + ((p2 & 0xffffffff) - 32) + (p0 >> 20 & 0xfffff) + (p1 >> 40 & 0xfffff); ends.append(p)
        self.assertEqual(len(ends), 4)
        mine = lzfse.encode(lzfse.decode(z))
        self.assertEqual(mine[:ends[2]], z[:ends[2]])  # the third block ends one literal piece earlier than liblzfse's rule gives (39284 literals)

class Lzfse493(unittest.TestCase):
    """7.INIX-493: the 1396736 byte band of the v149-lab layer (705223 bytes of stream, plain LZFSE) equals actool's: a pending 4 or 5 byte match is dropped when a good match follows within 315 bytes."""
    def test_v149_two_band(self):
        b = car.Bom(rb(f"{ORACLE}/v149-lab/car/Assets.car")); n = 0
        for kb, vb in b.tree("RENDITIONS"):
            c = b.block(vb); d = payload(c) if c[:4] == b"ISTC" else b""
            i = d.find(b"bvx2")
            while i >= 0 and i < len(d):
                try: z = d[i:d.index(b"bvx$", i) + 4]; raw = lzfse.decode(z)
                except Exception: i = d.find(b"bvx2", i + 4); continue
                if len(raw) == 1396736 and len(z) == 705223: self.assertEqual(lzfse.encode(raw, True), z); n += 1
                i = d.find(b"bvx2", i + len(z))
        self.assertEqual(n, 1)

class Qsort493(unittest.TestCase):
    """7.INIX-493: watchcar.bsd_qsort against the macOS 26 libc qsort itself (420 arrays of 2 to 300 records with many equal keys, run on a Darwin runner of INIX-596 from the dyld cache of the public image)."""
    def test_equals_the_libc_on_every_recorded_array(self):
        d = json.load(open(os.path.join(HERE, "..", "..", "docs", "research", "artifacts", "inix-493", "qsort-macos26.json")))
        self.assertGreaterEqual(len(d["cases"]), 400)
        for c in d["cases"]:
            a = [(k, i) for i, k in enumerate(c["keys"])]; watchcar.bsd_qsort(a, lambda t: t[0]); self.assertEqual([i for _, i in a], c["order"], c["keys"])

class RowCost493(unittest.TestCase):
    """7.INIX-493: the row mode of the colour deepmap2 form is the least float32 sum of logf(1 + |d|) in vImage's order of addition (t240_I_rgba, the 198 px sheet, row 1: modes 2 and 1 differ by one float32 step)."""
    def test_t240_i_rgba_sheet_modes_equal_actool(self):
        n = 0
        for kb, vb in (b := car.Bom(rb(f"{ORACLE}/tvos-valid/t240_I_rgba/Assets.car"))).tree("RENDITIONS"):
            c = b.block(vb); ss = colourdm2.streams(c) if c[:4] == b"ISTC" else None
            if not ss: continue
            w, h, rows = watchcar.csi_pixels(c); stride = w * 4
            mine = colourdm2.pixel_streams(b"".join(rows), h, w, stride)
            self.assertEqual(mine, ss, (w, h)); n += 1
        self.assertGreaterEqual(n, 3)
    def test_cost_is_the_float32_sum(self):
        self.assertEqual(colourdm2.row_cost([2, 4, 6, 8], 2), colourdm2.row_cost([2, 4, 6, 8], 0))
        self.assertNotEqual(colourdm2.row_cost([2 * v for v in range(1, 61)], 1), colourdm2.row_cost([2 * v for v in range(1, 61)], 2))

class Vimage513(unittest.TestCase):
    """4.INIX-513: the Mac outputs of scripts/assets/vimage389.c (examples/asset-oracle-xcode27/vimage389, actool-oracle scope vimage389 on Xcode 27) against the summation model of vtexture._dot."""
    def test_taps_and_summation_order_at_the_modelled_phase_equal_the_mac(self):
        import io, contextlib, compare_vimage_513
        d = os.path.join(ROOT_, "examples", "asset-oracle-xcode27", "vimage389")
        if not os.path.isdir(d): self.skipTest("no Xcode 27 vimage389 oracle")
        with contextlib.redirect_stdout(io.StringIO()) as out: rc = compare_vimage_513.main(d, 300, (0, 4))
        self.assertEqual(rc, 0, out.getvalue())

if __name__ == "__main__": unittest.main()
