#!/usr/bin/env python3 -I
"""Offline self-test of the 3.INIX-078 stand-ins on committed files. Stdlib only. Tests that need the viraptor/actool binary run only when
INIX_VIRAPTOR_ACTOOL points to it (CI does not build it); everything else, including every rejection path, runs without it."""
import json, os, plistlib, re, shutil, subprocess, sys, tempfile, unittest, warnings
warnings.simplefilter("ignore", ResourceWarning)
HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.realpath(os.path.join(HERE, "../../.."))
FIX = os.path.join(REPO, "examples/swiftpm-resources/Sources/ResApp/Resources")
AF = os.path.join(REPO, "examples/asset-fixtures/ios.xcassets")
sys.path.insert(0, HERE)
from common import dependency_info


def run(tool, *args, env=None):
    e = {k: v for k, v in os.environ.items() if k != "INIX_RCODESIGN"}  # a host that sets it (the toolchain runner) must not change what the stand-ins check; tests pass it explicitly
    e.update(env or {})
    r = subprocess.run([sys.executable, "-I", os.path.join(HERE, tool + ".py"), *args], capture_output=True, env=e)
    return r.returncode, r.stdout, r.stderr.decode()


def parse_depinfo(b):  # independent re-implementation of SWBUtil/DependencyInfo.swift
    recs, i = [], 0
    while i < len(b):
        j = b.index(b"\0", i + 1); recs.append((b[i], b[i + 1:j].decode())); i = j + 1
    return recs


VISION_PLATS = ("xros", "xrsimulator")  # test_actool_visionos is 80% of the run time: --visionos=PLAT runs it for one platform only
VISION_TEST = "test_actool_visionos"


def _tests(suite):
    for t in suite:
        yield from _tests(t) if isinstance(t, unittest.TestSuite) else [t]


class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")); self.t = self.d.name
        self.viraptor = os.environ.get("INIX_VIRAPTOR_ACTOOL")

    def tearDown(self): self.d.cleanup()

    def cat(self, *assets):
        c = os.path.join(self.t, "A.xcassets"); os.makedirs(c, exist_ok=True)
        shutil.copy(os.path.join(AF, "Contents.json"), c)
        for a in assets: shutil.copytree(os.path.join(AF, a), os.path.join(c, a))
        return c

    def need_viraptor(self):
        if not (self.viraptor and os.access(self.viraptor, os.X_OK)): self.skipTest("INIX_VIRAPTOR_ACTOOL not set")

    # ---- actool
    def test_version(self):
        rc, out, _ = run("ibtool", "--version", "--output-format", "xml1")
        self.assertEqual(rc, 0); self.assertEqual(plistlib.loads(out)["com.apple.ibtool.version"]["short-bundle-version"], "27.0")
        old = os.environ.get("INIX_ACTOOL_XCODE")
        try:  # 4.INIX-569: actool answers as the Xcode in use (examples/asset-oracle{,-xcode27}/c552/actool-version.txt)
            for mode, short, bundle in (("26", "26.0", "24127"), ("27", "27.0", "25098")):
                os.environ["INIX_ACTOOL_XCODE"] = mode
                rc, out, _ = run("actool", "--version", "--output-format", "xml1")
                self.assertEqual(rc, 0); self.assertEqual(plistlib.loads(out)["com.apple.actool.version"], {"bundle-version": bundle, "short-bundle-version": short})
        finally:
            if old is None: os.environ.pop("INIX_ACTOOL_XCODE", None)
            else: os.environ["INIX_ACTOOL_XCODE"] = old

    def test_actool_compiles_every_asset_kind(self):
        """mo-u65lcr: the kinds that the stand-in refused before are compiled without the viraptor binary. The cell assets-unified-selftest compares the bytes."""
        sys.path.insert(0, os.path.join(REPO, "scripts/assets")); import car
        for asset in ("Data-JSON.dataset", "Symbol-Custom.symbolset", "Vector-PDF.imageset", "Vector-SVG.imageset", "Colour-System.colorset", "Colour-HighContrast.colorset", "Image-Appearances.imageset", "Variant-SizeClass.imageset"):
            with self.subTest(asset):
                out = os.path.join(self.t, "o-" + asset); c = self.cat(asset)
                rc, so, err = run("actool", c, "--compile", out, "--platform", "iphoneos", env={"INIX_VIRAPTOR_ACTOOL": "/nonexistent", "INIX_ACTOOL_STRICT": ""})
                self.assertEqual(rc, 0, err); self.assertIn(os.path.join(out, "Assets.car"), so.decode())
                self.assertEqual(sorted(car.parse(open(os.path.join(out, "Assets.car"), "rb").read())["facets"]), [asset.partition(".")[0]])
                shutil.rmtree(c)

    def test_actool_strict_mode_refuses_a_doubtful_drawing(self):
        """The curves of this symbol can differ from actool's drawing in single pixels: a note, or a refusal with INIX_ACTOOL_STRICT=1."""
        c = self.cat("Symbol-Custom.symbolset")
        for strict, code, kind in (("", 0, "note"), ("1", 1, "error")):
            out = os.path.join(self.t, "s" + strict); rc, _, err = run("actool", c, "--compile", out, "--platform", "iphoneos", env={"INIX_VIRAPTOR_ACTOOL": "/nonexistent", "INIX_ACTOOL_STRICT": strict})
            self.assertEqual(rc, code, err); self.assertIn(kind + ": the picture can differ", err); self.assertEqual(os.path.exists(os.path.join(out, "Assets.car")), not strict)

    def test_actool_missing_app_icon(self):
        """actool reports a missing app icon of iOS as an error and still writes the car (mo-u65lcr: live run y-noicon-ios)."""
        out = os.path.join(self.t, "o"); rc, so, err = run("actool", self.cat("Colour-SRGB.colorset"), "--compile", out, "--platform", "iphoneos", "--app-icon", "X", env={"INIX_VIRAPTOR_ACTOOL": "/nonexistent"})
        self.assertEqual(rc, 1, err); self.assertIn('error: None of the input catalogs contained a matching stickers icon set, app icon set, or icon stack named  "X".', so.decode()); self.assertTrue(os.path.exists(os.path.join(out, "Assets.car")))

    def test_actool_ios_single_size_icon(self):
        """3.INIX-351, 4.INIX-635: the compile of a selected single-size iOS icon writes the car, the two scaled PNGs (iconscale.py, byte-equal on c569 n_* and the 608 fixtures) and
        CFBundleIconFiles, all listed sorted; its symbol files are written."""
        if os.environ.get("INIX_PYDEPS"): sys.path.insert(0, os.environ["INIX_PYDEPS"])
        try: import numpy  # noqa: F401
        except ImportError:
            if os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS"): self.fail("python3 numpy is not installed in CI (iconscale.py needs it)")
            self.skipTest("python3 numpy is not installed (iconscale.py needs it)")
        out = os.path.join(self.t, "o"); pp = os.path.join(self.t, "pp"); env = {"INIX_VIRAPTOR_ACTOOL": "/nonexistent"}
        rc, so, err = run("actool", self.cat("AppIcon-Single.appiconset"), "--compile", out, "--platform", "iphoneos", "--app-icon", "AppIcon-Single", "--output-partial-info-plist", pp, env=env)
        self.assertEqual(rc, 0, err); names = ["AppIcon-Single60x60@2x.png", "AppIcon-Single76x76@2x~ipad.png", "Assets.car"]
        self.assertEqual(sorted(os.listdir(out)), names)
        so = so.decode() if isinstance(so, bytes) else so; self.assertEqual(so.splitlines()[1:], sorted([pp] + [os.path.join(out, n) for n in names]) + [""])
        p = plistlib.load(open(pp, "rb")); self.assertEqual(p["CFBundleIcons~ipad"]["CFBundlePrimaryIcon"]["CFBundleIconFiles"], ["AppIcon-Single60x60", "AppIcon-Single76x76"])
        sw = os.path.join(self.t, "S.swift")
        rc, _, err = run("actool", os.path.join(self.t, "A.xcassets"), "--compile", out, "--platform", "iphoneos", "--minimum-deployment-target", "17.0", "--generate-swift-asset-symbols", sw, env=env)
        self.assertEqual(rc, 0, err); self.assertIn("extension UIKit.UIImage", open(sw).read())

    def test_actool_texture_sets(self):
        """7.INIX-460: a catalogue of texture sets is compiled by scripts/assets/texturecar.py on every platform (no viraptor binary); image sets and colour sets may join them (7.INIX-467, 7.INIX-471). A texture set gets no symbol (mo-u65lcr: live runs g6-tex-*)."""
        if os.environ.get("INIX_PYDEPS"): sys.path.insert(0, os.environ["INIX_PYDEPS"])
        try: import numpy  # noqa: F401
        except ImportError:
            if os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS"): self.fail("python3 numpy is not installed in CI (7.INIX-472)")  # no silent loss of coverage
            self.skipTest("python3 numpy is not installed (texturecar.py needs it)")
        sys.path.insert(0, os.path.join(REPO, "scripts/assets")); import make_oracle_460, car as carmod
        env = {"INIX_VIRAPTOR_ACTOOL": "/nonexistent"}; make_oracle_460.write(self.t, ["sizes", "mixed"])
        for plat, classes in (("macosx", 1), ("iphoneos", 3), ("watchos", 1), ("xros", 3)):
            out = os.path.join(self.t, "t-" + plat); pp = out + ".plist"
            rc, so, err = run("actool", os.path.join(self.t, "sizes.xcassets"), "--compile", out, "--platform", plat, "--output-partial-info-plist", pp, env=env)
            self.assertEqual(rc, 0, err); self.assertIn(os.path.join(out, "Assets.car"), so.decode()); self.assertEqual(plistlib.load(open(pp, "rb")), {})
            c = carmod.parse(open(os.path.join(out, "Assets.car"), "rb").read()); self.assertIn("S33x17", c["facets"])
            self.assertEqual(sum(1 for r in c["renditions"] if r["facet"] == "S33x17" and r["layout"] == 1007), classes)
        for plat in ("macosx", "iphoneos", "watchos", "xros"):  # 7.INIX-471: image sets and colour sets join texture sets on every platform
            rc, _, err = run("actool", os.path.join(self.t, "mixed.xcassets"), "--compile", out, "--platform", plat, env=env)
            self.assertEqual(rc, 0, err); c = carmod.parse(open(os.path.join(out, "Assets.car"), "rb").read())
            self.assertEqual(sorted(c["facets"]), ["Pic", "Tint", "Wall"])
        for cat, names in (("sizes", []), ("mixed", ["Pic", "Tint"])):
            sw = os.path.join(self.t, cat + ".swift"); rc, _, err = run("actool", os.path.join(self.t, cat + ".xcassets"), "--compile", out, "--platform", "iphoneos", "--minimum-deployment-target", "18.0", "--generate-swift-asset-symbols", sw, env=env)
            self.assertEqual(rc, 0, err); self.assertEqual(sorted(re.findall(r'Resource\(name: "(\w+)"', open(sw).read())), names)

    # ---- actool, watchOS (INIX-141): no viraptor binary needed
    def watch(self, cat, *args, plat="watchos"):
        out = os.path.join(self.t, "w-" + str(len(os.listdir(self.t))))
        rc, so, err = run("actool", os.path.join(REPO, "examples/asset-fixtures", cat), "--compile", out, "--platform", plat, "--minimum-deployment-target", "10.0", "--target-device", "watch",
                          "--output-partial-info-plist", out + ".plist", "--export-dependency-info", out + ".d", *args)
        return rc, so.decode(), err, out

    def test_actool_watchos_icon_and_complication(self):
        for plat in ("watchos", "watchsimulator"):
            rc, so, err, out = self.watch("watchos.xcassets", "--app-icon", "AppIcon", "--complication", "Complication", plat=plat)
            self.assertEqual(rc, 0, err); self.assertIn(os.path.join(out, "Assets.car"), so)
            sys.path.insert(0, os.path.join(REPO, "scripts/assets")); import car
            c = car.parse(open(os.path.join(out, "Assets.car"), "rb").read()); self.assertIn("Complication/Modular", c["facets"]); self.assertEqual(c["facets"]["AppIcon"]["part"], 220)
            self.assertEqual(plistlib.load(open(out + ".plist", "rb")), {"CFBundleIcons": {"CFBundlePrimaryIcon": {"CFBundleIconName": "AppIcon"}}, "CLKComplicationDefaultImagesAssetName": "Complication"})
            self.assertIn((0x40, os.path.join(out, "Assets.car")), parse_depinfo(open(out + ".d", "rb").read()))

    def test_actool_watchos_names_and_options(self):
        warning = "warning: A 1024x1024 App Store icon is required for watchOS apps"  # mo-u65lcr: live run zu-legnomk-watch
        rc, so, err, out = self.watch("watchos-icons.xcassets", "--app-icon", "AppIcon-Legacy-NoMarketing"); self.assertEqual(rc, 0, err); self.assertIn(warning, so); self.assertTrue(os.path.exists(os.path.join(out, "Assets.car")))
        sw = os.path.join(self.t, "s.swift"); rc, _, err, _ = self.watch("watchos.xcassets", "--app-icon", "AppIcon", "--generate-swift-asset-symbols", sw); self.assertEqual(rc, 0, err); self.assertIn('Resource(name: "Image-Watch"', open(sw).read())
        rc, _, err = run("actool", AF.replace("ios.xcassets", "macos.xcassets"), "--compile", self.t + "/m", "--platform", "macosx", "--complication", "C"); self.assertEqual(rc, 1); self.assertIn("--complication outside watchOS", err)
        rc, so, err, out = self.watch("watchos.xcassets", "--complication", "Missing"); self.assertEqual(rc, 0, err); self.assertIn('warning: The asset catalog does not contain a complication named "Missing".', so)  # y-nocomp-watch
        self.assertEqual(plistlib.load(open(out + ".plist", "rb")), {})

    # ---- actool, visionOS (7.INIX-289): image sets and colour sets with and without the solid image stack icon; no viraptor binary needed
    def test_actool_visionos(self):
        sys.path.insert(0, os.path.join(REPO, "scripts/assets")); import car
        for plat in VISION_PLATS:
            for cat, icon in (("examples/asset-fixtures/visionos.xcassets", False), ("examples/asset-fixtures-vision/two.xcassets", True)):
                out = os.path.join(self.t, f"v-{plat}-{icon}")
                src = os.path.join(self.t, f"V-{plat}-{icon}.xcassets"); shutil.copytree(os.path.join(REPO, cat), src)
                if icon: [shutil.copytree(os.path.join(REPO, "examples/asset-fixtures/visionos.xcassets", n), os.path.join(src, n)) for n in ("Colour-Vision.colorset", "Image-Vision.imageset")]
                else: shutil.rmtree(os.path.join(src, "AppIcon.solidimagestack"))
                rc, so, err = run("actool", src, "--compile", out, "--platform", plat, "--minimum-deployment-target", "1.0", "--target-device", "vision", *(["--app-icon", "AppIcon"] if icon else []),
                                  "--output-partial-info-plist", out + ".plist", "--export-dependency-info", out + ".d")
                self.assertEqual(rc, 0, err); self.assertIn(os.path.join(out, "Assets.car"), so.decode())
                c = car.parse(open(os.path.join(out, "Assets.car"), "rb").read())
                self.assertIn("Colour-Vision", c["facets"]); self.assertIn("Image-Vision", c["facets"]); self.assertEqual("AppIcon" in c["facets"], icon)
                self.assertEqual(plistlib.load(open(out + ".plist", "rb")), {"CFBundleIcons": {"CFBundlePrimaryIcon": "AppIcon"}} if icon else {})
                self.assertIn((0x40, os.path.join(out, "Assets.car")), parse_depinfo(open(out + ".d", "rb").read()))

    def test_actool_visionos_names_and_options(self):
        v = os.path.join(REPO, "examples/asset-fixtures/visionos.xcassets"); sw = os.path.join(self.t, "s.swift"); xros = ("--compile", self.t + "/vo", "--platform", "xros", "--minimum-deployment-target", "2.0")
        rc, _, err = run("actool", v, *xros, "--complication", "C"); self.assertEqual(rc, 1); self.assertIn("--complication outside watchOS", err); self.assertFalse(os.path.exists(os.path.join(self.t, "vo", "Assets.car")))
        rc, _, err = run("actool", v, *xros, "--generate-swift-asset-symbols", sw); self.assertEqual(rc, 0, err); self.assertIn('Resource(name: "Colour-Vision"', open(sw).read())
        for args in (["--include-all-app-icons"], ["--app-icon", "Missing"]):  # actool says nothing about a missing icon here (mo-u65lcr: y-noicon-vision)
            pp = os.path.join(self.t, "v.plist"); rc, _, err = run("actool", v, *xros, "--output-partial-info-plist", pp, *args); self.assertEqual(rc, 0, err); self.assertEqual(plistlib.load(open(pp, "rb")), {})
        rc, _, err = run("actool", self.cat("Colour-SRGB.colorset"), *xros); self.assertEqual(rc, 0, err)

    def test_actool_rejects_inputs_and_options(self):
        c = self.cat("Colour-SRGB.colorset"); env = {"INIX_VIRAPTOR_ACTOOL": "/nonexistent"}
        tagged = os.path.join(self.t, "Tagged.xcassets"); shutil.copytree(c, tagged); p = os.path.join(tagged, "Colour-SRGB.colorset", "Contents.json"); d = json.load(open(p)); d["properties"] = {"on-demand-resource-tags": ["level1"]}; json.dump(d, open(p, "w"))
        rc, _, err = run("actool", tagged, "--compile", self.t + "/o", "--platform", "iphoneos", "--enable-on-demand-resources", "YES", env=env); self.assertEqual(rc, 1); self.assertIn("on-demand-resource-tags", err)
        rc, _, err = run("actool", c, "--compile", self.t + "/tv", "--platform", "appletvos", "--enable-on-demand-resources", "YES", env=env); self.assertEqual(rc, 0, err)  # no tag: the option changes nothing (mo-u65lcr)
        for args, why in ((["--launch-image", "L"], "--launch-image"), (["--platform", "driverkit"], "unsupported platform"), (["--frobnicate"], "unsupported option --frobnicate")):
            rc, _, err = run("actool", c, "--compile", self.t + "/o", *args, env=env)
            self.assertEqual(rc, 1); self.assertIn(why, err)
        rc, _, err = run("actool", os.path.join(self.t, "S.xcstickers"), "--compile", self.t + "/o"); self.assertEqual(rc, 1)
        st_cat = os.path.join(self.t, "S.xcstickers"); pack = os.path.join(st_cat, "Pack.stickerpack"); st = os.path.join(pack, "a.sticker")
        os.makedirs(st)
        json.dump({"info": {"author": "xcode", "version": 1}}, open(os.path.join(st_cat, "Contents.json"), "w"))
        json.dump({"info": {"author": "xcode", "version": 1}, "properties": {"grid-size": "regular"}, "stickers": [{"filename": "a.sticker"}]}, open(os.path.join(pack, "Contents.json"), "w"))
        json.dump({"info": {"author": "xcode", "version": 1}, "properties": {"filename": "a.png"}}, open(os.path.join(st, "Contents.json"), "w"))
        sys.path.insert(0, os.path.join(REPO, "scripts/assets")); import stickercar
        open(os.path.join(st, "a.png"), "wb").write(stickercar._tiny_png(16, 16))
        out_s = os.path.join(self.t, "o-stickers"); pp_s = os.path.join(self.t, "s-partial.plist")
        rc, _, err = run("actool", st_cat, "--compile", out_s, "--platform", "iphoneos", "--output-partial-info-plist", pp_s, "--sticker-pack-identifier-prefix", "com.example.")
        self.assertEqual(rc, 0, err)
        self.assertTrue(os.path.isfile(os.path.join(out_s, "Pack.stickerpack", "Info.plist")))
        self.assertTrue(os.path.isfile(os.path.join(out_s, "Pack.stickerpack", "a.png")))
        self.assertEqual(plistlib.load(open(pp_s, "rb"))["NSStickerPacks"], ["com.example.Pack"])

        # Mixed .xcstickers + .xcassets run: partial plist merges NSStickerPacks and dep info records sticker outputs/inputs.
        out_m = os.path.join(self.t, "o-mixed"); pp_m = os.path.join(self.t, "m-partial.plist"); dep_m = os.path.join(self.t, "m-dep")
        rc, _, err = run("actool", st_cat, c, "--compile", out_m, "--platform", "iphoneos",
                         "--output-partial-info-plist", pp_m, "--export-dependency-info", dep_m,
                         "--sticker-pack-identifier-prefix", "com.example.")
        self.assertEqual(rc, 0, err)
        self.assertTrue(os.path.isfile(os.path.join(out_m, "Assets.car")))
        self.assertTrue(os.path.isfile(os.path.join(out_m, "Pack.stickerpack", "Info.plist")))
        self.assertEqual(plistlib.load(open(pp_m, "rb"))["NSStickerPacks"], ["com.example.Pack"])
        dep_bytes = open(dep_m, "rb").read()
        self.assertIn(b"\x40" + os.path.abspath(os.path.join(out_m, "Pack.stickerpack", "a.png")).encode() + b"\0", dep_bytes)
        self.assertIn(b"\x10" + os.path.abspath(st_cat).encode() + b"\0", dep_bytes)

        # .stickerpack inside .xcassets with --app-icon keeps loose pack files and honours --sticker-pack-identifier-prefix.
        mix_cat = os.path.join(self.t, "Mix.xcassets")
        shutil.copytree(os.path.join(FIX, "Assets.xcassets"), mix_cat)
        shutil.copytree(pack, os.path.join(mix_cat, "Pack.stickerpack"))
        out_mi = os.path.join(self.t, "o-mix-icon"); pp_mi = os.path.join(self.t, "mi-partial.plist")
        rc, _, err = run("actool", mix_cat, "--compile", out_mi, "--platform", "iphoneos", "--app-icon", "AppIcon",
                         "--output-partial-info-plist", pp_mi, "--sticker-pack-identifier-prefix", "com.mix.")
        self.assertEqual(rc, 0, err)
        self.assertTrue(os.path.isfile(os.path.join(out_mi, "Pack.stickerpack", "Info.plist")))
        self.assertTrue(os.path.isfile(os.path.join(out_mi, "Pack.stickerpack", "a.png")))
        self.assertEqual(plistlib.load(open(pp_mi, "rb"))["NSStickerPacks"], ["com.mix.Pack"])

        # Item 7: .stickersiconset inside .xcassets must not overwrite --app-icon CFBundlePrimaryIcon.
        si_dir = os.path.join(mix_cat, "StickerIcon.stickersiconset")
        os.makedirs(si_dir)
        open(os.path.join(si_dir, "si.png"), "wb").write(stickercar._tiny_png(60, 45))
        json.dump({"info": {"author": "xcode", "version": 1}, "images": [{"idiom": "iphone", "size": "60x45", "scale": "1x", "filename": "si.png"}]}, open(os.path.join(si_dir, "Contents.json"), "w"))
        out_si = os.path.join(self.t, "o-mix-sicon"); pp_si = os.path.join(self.t, "si-partial.plist")
        rc, _, err = run("actool", mix_cat, "--compile", out_si, "--platform", "iphoneos", "--app-icon", "AppIcon",
                         "--output-partial-info-plist", pp_si, "--sticker-pack-identifier-prefix", "com.mix.")
        self.assertEqual(rc, 0, err)
        si_plist = plistlib.load(open(pp_si, "rb"))
        self.assertEqual(si_plist["CFBundleIcons"]["CFBundlePrimaryIcon"]["CFBundleIconName"], "AppIcon")

        # Item 4: deliver refuses symlink inside output dir for .xcassets .stickerpack writes.
        out_sym = os.path.join(self.t, "o-sym")
        os.makedirs(os.path.join(out_sym, "real"))
        os.symlink(os.path.join(out_sym, "real"), os.path.join(out_sym, "Pack.stickerpack"))
        rc, _, err = run("actool", mix_cat, "--compile", out_sym, "--platform", "iphoneos", "--app-icon", "AppIcon")
        self.assertEqual(rc, 1)
        self.assertIn("symlink", err)

        # Item 2: mixed .xcstickers + .xcassets viraptor_car fallback still writes stickers, merges partial plist, and records deps.
        fb_cat = self.cat("Image-Scales.imageset")
        fb_json_p = os.path.join(fb_cat, "Image-Scales.imageset", "Contents.json")
        fb_d = json.load(open(fb_json_p)); fb_d["properties"] = {"compression-type": "gpu-optimized-best"}; json.dump(fb_d, open(fb_json_p, "w"))
        fake_v = os.path.join(self.t, "fake-viraptor")
        open(fake_v, "w").write(
            "#!/usr/bin/env python3\nimport os, sys, plistlib\n"
            "args = sys.argv[1:]\n"
            "out = args[args.index('--compile') + 1]\n"
            "os.makedirs(out, exist_ok=True)\n"
            "open(os.path.join(out, 'Assets.car'), 'wb').write(b'fake')\n"
            "pp = args[args.index('--output-partial-info-plist') + 1]\n"
            "open(pp, 'wb').write(plistlib.dumps({'NSAccentColorName': 'Accent'}))\n"
        )
        os.chmod(fake_v, 0o755)
        out_fb = os.path.join(self.t, "o-fb"); pp_fb = os.path.join(self.t, "fb.plist"); dep_fb = os.path.join(self.t, "fb.d")
        # Pass --compile without triggering the empty car check (Image-Scales has assets, so fake car fails carmod.parse);
        # call viraptor_car directly to test mixed fallback output preservation cleanly.
        sys.path.insert(0, os.path.join(REPO, "scripts/swiftbuild/standins"))
        import actool as actool_mod
        class _EmptyGate:
            assets = set(); icons = set()
        os.makedirs(out_fb, exist_ok=True)
        env_old = os.environ.get("INIX_VIRAPTOR_ACTOOL")
        os.environ["INIX_VIRAPTOR_ACTOOL"] = fake_v
        try:
            rc_fb = actool_mod.viraptor_car(
                {"--compile": [out_fb], "--platform": ["iphoneos"], "--output-partial-info-plist": [pp_fb], "--export-dependency-info": [dep_fb]},
                [fb_cat], "iphoneos", lambda k: {"--compile": out_fb, "--platform": "iphoneos", "--output-partial-info-plist": pp_fb, "--export-dependency-info": dep_fb}.get(k),
                _EmptyGate(),
                extra_files={"Pack.stickerpack/Info.plist": b"<plist/>", "Pack.stickerpack/a.png": stickercar._tiny_png(4, 4)},
                extra_partial={"NSStickerPacks": ["com.fb.Pack"]},
                all_docs=[st_cat, fb_cat],
            )
        finally:
            if env_old is None: os.environ.pop("INIX_VIRAPTOR_ACTOOL", None)
            else: os.environ["INIX_VIRAPTOR_ACTOOL"] = env_old
        self.assertEqual(rc_fb, 0)
        self.assertTrue(os.path.isfile(os.path.join(out_fb, "Pack.stickerpack", "Info.plist")))
        fb_plist = plistlib.load(open(pp_fb, "rb"))
        self.assertEqual(fb_plist["NSAccentColorName"], "Accent")
        self.assertEqual(fb_plist["NSStickerPacks"], ["com.fb.Pack"])
        fb_dep = open(dep_fb, "rb").read()
        self.assertIn(b"\x10" + os.path.abspath(st_cat).encode() + b"\0", fb_dep)
        self.assertIn(b"\x40" + os.path.abspath(os.path.join(out_fb, "Pack.stickerpack", "a.png")).encode() + b"\0", fb_dep)

        # R3 item 1: duplicate .stickerpack inside .xcassets rejected.
        dup_asset_cat = os.path.join(self.t, "DupPack.xcassets")
        shutil.copytree(pack, os.path.join(dup_asset_cat, "Pack.stickerpack"))
        shutil.copytree(pack, os.path.join(dup_asset_cat, "Sub", "Pack.stickerpack"))
        rc, _, err = run("actool", dup_asset_cat, "--compile", os.path.join(self.t, "o-dupa"), "--platform", "iphoneos")
        self.assertEqual(rc, 1)
        self.assertIn("duplicate sticker pack", err)

        # R3 item 1: duplicate .stickerpack across .xcstickers and .xcassets rejected.
        rc, _, err = run("actool", st_cat, mix_cat, "--compile", os.path.join(self.t, "o-dupm"), "--platform", "iphoneos")
        self.assertEqual(rc, 1)
        self.assertIn("duplicate sticker pack", err)

    def test_actool_leaves_out_the_images_of_other_platforms(self):  # 3.INIX-122, mo-u65lcr: one of the images is for the platform, actool warns about the others
        sys.path.insert(0, os.path.join(REPO, "scripts/assets")); import car; c = self.cat("Variant-Platforms.imageset")
        for plat in ("iphoneos", "macosx"):
            out = os.path.join(self.t, "o-" + plat); rc, so, err = run("actool", c, "--compile", out, "--platform", plat, env={"INIX_VIRAPTOR_ACTOOL": ""}); self.assertEqual(rc, 0, err); self.assertIn("unassigned children", so.decode())
            self.assertEqual(sum(r["layout"] != 1004 for r in car.parse(open(os.path.join(out, "Assets.car"), "rb").read())["renditions"]), 1)

    def test_actool_fallback_never_trusts_an_empty_car(self):
        """What the car writers refuse goes to viraptor/actool when there is one, outside strict mode, with a warning."""
        c = self.cat("Image-Scales.imageset"); p = os.path.join(c, "Image-Scales.imageset", "Contents.json"); d = json.load(open(p)); d["properties"] = {"compression-type": "gpu-optimized-best"}; json.dump(d, open(p, "w")); why = "unsupported compression type 'gpu-optimized-best'"
        fake = os.path.join(self.t, "fake"); open(fake, "w").write("#!/bin/sh\nexit 0\n"); os.chmod(fake, 0o755)  # exits 0, writes nothing
        for tool, strict, words in (("", "", why), (fake, "1", why), (fake, "", "falling back to viraptor/actool"), (fake, "", "no usable Assets.car")):
            rc, _, err = run("actool", c, "--compile", self.t + "/o", "--platform", "iphoneos", env={"INIX_VIRAPTOR_ACTOOL": tool, "INIX_ACTOOL_STRICT": strict}); self.assertEqual(rc, 1); self.assertIn(words, err); self.assertEqual("falling back" in err, bool(tool) and not strict)

    def test_actool_swift_symbols_without_the_compiler(self):
        c = os.path.join(self.t, "B.xcassets"); shutil.copytree(os.path.join(FIX, "Assets.xcassets"), c)
        sw = os.path.join(self.t, "d/GeneratedAssetSymbols.swift")
        rc, out, err = run("actool", c, "--compile", self.t + "/o", "--platform", "iphoneos", "--minimum-deployment-target", "17.0", "--generate-swift-asset-symbol-extensions", "NO", "--generate-swift-asset-symbols", sw, "--bundle-identifier", "x")
        self.assertEqual(rc, 0, err); s = open(sw).read()
        self.assertIn('static let brand = DeveloperToolsSupport.ColorResource(name: "Brand"', s); self.assertIn('static let logo = DeveloperToolsSupport.ImageResource(name: "Logo"', s)
        self.assertNotIn("AppIcon", s); self.assertFalse(os.path.exists(self.t + "/o/Assets.car"))

    def test_actool_with_viraptor(self):
        self.need_viraptor()
        sys.path.insert(0, os.path.join(REPO, "scripts/assets")); import car
        c = os.path.join(self.t, "B.xcassets"); shutil.copytree(os.path.join(FIX, "Assets.xcassets"), c)
        o, dep, pl = self.t + "/o", self.t + "/dep", self.t + "/p.plist"
        rc, _, err = run("actool", c, "--compile", o, "--platform", "iphoneos", "--minimum-deployment-target", "17.0", "--target-device", "iphone", "--app-icon", "AppIcon",
                         "--export-dependency-info", dep, "--output-partial-info-plist", pl, env={"INIX_VIRAPTOR_ACTOOL": self.viraptor})
        self.assertEqual(rc, 0, err)
        names = {r["facet"] or r["name"] for r in car.parse(open(o + "/Assets.car", "rb").read())["renditions"]}
        self.assertTrue({"Brand", "Logo"} <= names, names)
        recs = parse_depinfo(open(dep, "rb").read()); self.assertEqual(recs[0][0], 0); self.assertTrue(any(op == 0x10 and p.endswith("B.xcassets") for op, p in recs))
        self.assertIn("CFBundleIcons", plistlib.load(open(pl, "rb")))
        # symbols-only invocation writes the Objective-C header and the index and none of the link step's files
        h, ix = self.t + "/s/G.h", self.t + "/s/G.plist"
        rc, _, err = run("actool", c, "--compile", self.t + "/o2", "--platform", "iphoneos", "--bundle-identifier", "x.y", "--generate-objc-asset-symbols", h,
                         "--generate-asset-symbol-index", ix, "--export-dependency-info", self.t + "/dep2", env={"INIX_VIRAPTOR_ACTOOL": self.viraptor})
        self.assertEqual(rc, 0, err); self.assertTrue(os.path.getsize(h) > 0 and os.path.getsize(ix) > 0); self.assertFalse(os.path.exists(self.t + "/dep2"))
        # an app icon that is not selected must not demand a car; an empty catalogue compiles to nothing
        e = os.path.join(self.t, "E.xcassets"); os.mkdir(e); shutil.copy(os.path.join(AF, "Contents.json"), e)
        rc, _, err = run("actool", e, "--compile", self.t + "/o3", "--platform", "iphoneos", env={"INIX_VIRAPTOR_ACTOOL": self.viraptor}); self.assertEqual(rc, 0, err)

    def test_actool_image_free_complication_set(self):  # 3.INIX-567: the watchOS template catalogues compile to no car (oracle567.sh section D)
        sys.path.insert(0, os.path.join(REPO, "scripts/xcodeproj-ingest")); import probes567
        probes567.catalogues(os.path.join(self.t, "cat")); ext = os.path.join(self.t, "cat", "ext")
        for plat in ("watchsimulator", "watchos"):
            o, pl = os.path.join(self.t, "o-" + plat), os.path.join(self.t, plat + ".plist")
            rc, out, err = run("actool", os.path.join(ext, "Preview Assets.xcassets"), os.path.join(ext, "Assets.xcassets"), "--compile", o, "--platform", plat,
                               "--complication", "Complication", "--minimum-deployment-target", "6.0", "--target-device", "watch", "--output-partial-info-plist", pl)
            self.assertEqual(rc, 0, err); self.assertEqual(os.listdir(o), []); self.assertEqual(plistlib.load(open(pl, "rb")), {})
        # an image file that no entry names adds nothing to the car: actool warns about it (mo-u65lcr)
        open(os.path.join(ext, "Assets.xcassets", "Complication.complicationset", "Modular.imageset", "x.png"), "wb").write(b"")
        rc, out, err = run("actool", os.path.join(ext, "Assets.xcassets"), "--compile", self.t + "/o4", "--platform", "watchsimulator", "--complication", "Complication", "--minimum-deployment-target", "6.0")
        self.assertEqual(rc, 0, err); self.assertIn('warning: The image set "Modular" has an unassigned child.', out.decode()); self.assertFalse(os.path.exists(self.t + "/o4/Assets.car"))

    def test_dependency_info_format(self):
        recs = parse_depinfo(dependency_info("actool-1", ["/a.xcassets"], ["/o/Assets.car"]))
        self.assertEqual(recs, [(0, "actool-1"), (0x10, "/a.xcassets"), (0x40, "/o/Assets.car")])

    # ---- xcstringstool
    def test_xcstringstool(self):
        src = os.path.join(FIX, "Localizable.xcstrings"); o, ref = self.t + "/o", self.t + "/ref"
        sys.path.insert(0, os.path.join(REPO, "scripts/l10n")); import l10n
        expected = sorted(os.path.join(o, os.path.relpath(p, ref)) for p in l10n.write_catalogue(src, ref, "Localizable", "UTF-8"))
        rc, out, err = run("xcstringstool", "compile", "--dry-run", "--output-directory", o, src)
        self.assertEqual((rc, out.decode().split()), (0, expected)); self.assertFalse(os.path.exists(o))
        rc, _, err = run("xcstringstool", "compile", "-l", "en", "-l", "fr", "--force-build-all-strings", "--output-directory", o, src); self.assertEqual(rc, 0, err)
        got = sorted(os.path.relpath(os.path.join(d, f), o) for d, _, fs in os.walk(o) for f in fs)
        self.assertEqual(got, ["en.lproj/Localizable.strings", "en.lproj/Localizable.stringsdict", "fr.lproj/Localizable.strings", "fr.lproj/Localizable.stringsdict"])
        for g in got: self.assertEqual(open(f"{o}/{g}", "rb").read(), open(f"{ref}/{g}", "rb").read())
        rc, _, err = run("xcstringstool", "generate-symbols", "--language", "swift", "--output-directory", self.t + "/g", src); self.assertEqual(rc, 0, err)
        s = open(self.t + "/g/GeneratedStringSymbols_Localizable.swift").read(); self.assertIn("static var greeting: LocalizedStringResource", s); self.assertNotIn("items_count", s)  # only manual keys (INIX-122)

    def test_xcstringstool_errors(self):
        bad = os.path.join(self.t, "Bad.xcstrings"); json.dump({"sourceLanguage": "en", "version": "9.9", "strings": {}}, open(bad, "w"))
        rc, _, err = run("xcstringstool", "compile", "--dry-run", "--output-directory", self.t + "/o", bad)
        self.assertEqual(rc, 1); self.assertRegex(err, r"Bad\.xcstrings: error: unsupported catalogue version")
        open(bad, "w").write("{"); self.assertEqual(run("xcstringstool", "compile", "--output-directory", self.t + "/o", bad)[0], 1)
        self.assertEqual(run("xcstringstool", "generate-symbols", "--language", "objc", "--output-directory", self.t, bad)[0], 1)
        self.assertEqual(run("xcstringstool", "frobnicate")[0], 1)

    # ---- ibtool
    def test_ibtool(self):
        xib = os.path.join(REPO, "examples/ib-fixtures/ios/BadgeView.xib"); out = self.t + "/o/B.nib"
        rc, _, err = run("ibtool", "--errors", "--warnings", "--notices", "--auto-activate-custom-fonts", "--module", "IBFixtures", "--target-device", "iphone", "--minimum-deployment-target", "17.0",
                         "--platform", "iphoneos", "--output-partial-info-plist", self.t + "/pp", "--output-format", "human-readable-text", "--compile", out, xib)
        self.assertEqual(rc, 0, err)
        subprocess.run([sys.executable, "-I", os.path.join(REPO, "scripts/ib/xib2nib.py"), xib, self.t + "/ref.nib"], check=True, env={**os.environ, "INIX_IB_XCODE": "27"})
        self.assertEqual(open(out, "rb").read(), open(self.t + "/ref.nib", "rb").read()); self.assertEqual(plistlib.load(open(self.t + "/pp", "rb")), {})
        rc, _, err = run("ibtool", "--module", "Other", "--compile", out, xib); self.assertEqual(rc, 0, err)  # customModuleProvider="target" takes the module of the run (mo-hmukin)
        self.assertIn(b"_TtC5Other9BadgeView", open(out, "rb").read())

    def test_ibtool_files(self):
        """The developer directory gets every module that the ibtool stand-in can import, with the data files beside it that those modules name (mo-hmukin).
        ibcompare.py and the fixture generators are left out: watchsb.py imports them to compare itself with the record, which no build does."""
        import ast
        sys.path.insert(0, os.path.join(REPO, "scripts/swiftbuild")); from make_developer_dir import STANDIN_FILES
        ib = os.path.dirname(os.path.join(REPO, "scripts/ib/xib2nib.py")); need, todo = set(), [os.path.join(HERE, "ibtool.py")]
        while todo:
            for n in ast.walk(ast.parse(open(todo.pop(), encoding="utf-8").read())):
                for name in [a.name + ".py" for a in n.names] if isinstance(n, ast.Import) else [f"{n.module}.py"] if isinstance(n, ast.ImportFrom) else [n.value] if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.endswith((".json", ".gz")) else []:
                    if name not in need and "/" not in name and name != "ibcompare.py" and not name.startswith("gen_fixtures") and os.path.exists(os.path.join(ib, name)): need.add(name); todo += [os.path.join(ib, name)] if name.endswith(".py") else []
        self.assertLessEqual({"xib2nib.py", "appkit.py", "aksb.py", "aklayout.py", "macnib.py", "watchsb.py", "nibarchive.py", "ibarchive.py"}, need)
        self.assertEqual(sorted("ib/" + f for f in need if "ib/" + f not in STANDIN_FILES), [])

    def test_ibtool_rejects(self):
        for doc in ("ios/Main.storyboard", "ios/LaunchScreen.storyboard", "macos/Window.storyboard"):
            out = self.t + "/o/x.nib"
            rc, _, err = run("ibtool", "--compile", out, os.path.join(REPO, "examples/ib-fixtures", doc))
            self.assertEqual(rc, 1, doc); self.assertIn("error:", err); self.assertFalse(os.path.exists(out), doc)
        rc, _, err = run("ibtool", "--compile", self.t + "/o/x.storyboardc", "--platform", "macosx", os.path.join(REPO, "examples/ib-fixtures/ios/LaunchScreen.storyboard"))
        self.assertEqual(rc, 1); self.assertIn("platform", err)
        self.assertEqual(run("ibtool", "--link", self.t + "/x", "y")[0], 1)

    def test_ibtool_hardening_followups(self):  # mo-da3j1v: bounded rect Fraction parsing, RecursionError in compile_watch, struct.error in ibtool
        huge = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<document type="com.apple.InterfaceBuilder3.CocoaTouch.XIB" version="3.0" toolsVersion="24100" targetRuntime="iOS.CocoaTouch" variant="6xAndEarlier">'
            '<dependencies><deployment identifier="iOS"/></dependencies>'
            '<objects><placeholder placeholderIdentifier="IBFilesOwner" id="-1" userLabel="File\'s Owner"/>'
            '<placeholder placeholderIdentifier="IBFirstResponder" id="-2" customClass="UIResponder"/>'
            '<view contentMode="scaleToFill" id="v1"><rect key="frame" x="0" y="0" width="1e99999999" height="100"/></view>'
            '</objects></document>'
        )
        p_huge = os.path.join(self.t, "huge.xib"); open(p_huge, "w").write(huge)
        rc, _, err = run("ibtool", "--platform", "iphoneos", "--compile", self.t + "/huge.nib", p_huge)
        self.assertEqual(rc, 1); self.assertIn("error:", err); self.assertNotIn("Traceback", err)
        self.assertIn("out of range", err)

        pri = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<document type="com.apple.InterfaceBuilder3.CocoaTouch.XIB" version="3.0" toolsVersion="24100" targetRuntime="iOS.CocoaTouch" useAutolayout="YES">'
            '<dependencies><deployment identifier="iOS"/></dependencies>'
            '<objects><placeholder placeholderIdentifier="IBFilesOwner" id="-1" userLabel="File\'s Owner"/>'
            '<placeholder placeholderIdentifier="IBFirstResponder" id="-2" customClass="UIResponder"/>'
            '<view contentMode="scaleToFill" id="v1"><rect key="frame" x="0" y="0" width="100" height="100"/>'
            '<constraints><constraint firstAttribute="width" constant="50" priority="1e308" id="c1"/></constraints></view>'
            '</objects></document>'
        )
        p_pri = os.path.join(self.t, "pri.xib"); open(p_pri, "w").write(pri)
        rc, _, err = run("ibtool", "--platform", "iphoneos", "--compile", self.t + "/pri.nib", p_pri)
        self.assertEqual(rc, 1); self.assertIn("error:", err); self.assertNotIn("Traceback", err)

        # Direct compile_watch RecursionError -> clean die() message (no Python traceback)
        import io, contextlib, unittest.mock
        sys.path.insert(0, HERE); import ibtool, watchsb
        p_w = os.path.join(self.t, "w.storyboard")
        open(p_w, "w").write('<document type="com.apple.InterfaceBuilder.WatchKit.Storyboard"/>')
        stderr = io.StringIO()
        with unittest.mock.patch.object(watchsb, "compile_storyboard", side_effect=RecursionError("deep")), contextlib.redirect_stderr(stderr):
            with self.assertRaises(SystemExit) as cm:
                ibtool.compile_watch(p_w, self.t + "/w.storyboardc", lambda k: None)
        self.assertEqual(cm.exception.code, 1)
        self.assertIn("error:", stderr.getvalue()); self.assertIn("RecursionError", stderr.getvalue())
        self.assertNotIn("Traceback", stderr.getvalue())

    def test_rect_frac_bounds_and_fractions(self):  # mo-da3j1v: B1/B2/N3 regression checks
        from fractions import Fraction
        sys.path.insert(0, os.path.join(REPO, "scripts/ib")); import xib2nib
        self.assertEqual(xib2nib._rect_frac("166/3"), Fraction(166, 3))
        self.assertEqual(xib2nib._rect_frac("5.6843418860808015e-14"), Fraction("5.6843418860808015e-14"))
        self.assertEqual(xib2nib._rect_frac("0"), Fraction(0))
        for bad in ("1e99999999", "1e-99999999", "nan", "inf", "-inf", "1/0", "1/00", "9" * 40 + "/1", None, ""):
            with self.assertRaises(ValueError, msg=f"expected refusal for {bad!r}"):
                xib2nib._rect_frac(bad)
        with self.assertRaises(ValueError) as cm:
            xib2nib._rect_frac(None)
        self.assertIn("missing rect number attribute", str(cm.exception))

        # Combined B1/B2: subnormal/float-noise y in a visionOS storyboard produces an exact intermediate Fraction
        # with a 33-digit denominator during screen()'s two-pass resize; internal exact_vals must preserve it.
        src = open(os.path.join(REPO, "examples/ib-fixtures/uikit27/view-size-clip-768x1024.storyboard")).read()
        mod = src.replace('id="k2"><rect key="frame" x="33.5" y="41"', 'id="k2"><rect key="frame" x="33.5" y="5.6843418860808015e-14"')
        self.assertNotEqual(mod, src)
        p_sb = os.path.join(self.t, "exact-resize.storyboard"); open(p_sb, "w").write(mod)
        out_dir = os.path.join(self.t, "exact-resize-out"); os.makedirs(out_dir)
        rc, _, err = run("ibtool", "--platform", "xros", "--minimum-deployment-target", "2.0", "--module", "M", p_sb, "--compilation-directory", out_dir)
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(os.listdir(os.path.join(out_dir, "exact-resize.storyboardc"))), 3)

    def test_ibtool_storyboard_two_steps(self):  # 3.INIX-537: the --compilation-directory / --link form Swift Build uses
        rc, _, err = run("ibtool", "--module", "M", "--output-partial-info-plist", self.t + "/pp", "--output-format", "human-readable-text",
                         os.path.join(REPO, "examples/ib-fixtures/ios/LaunchScreen.storyboard"), "--compilation-directory", self.t + "/c")
        self.assertEqual(rc, 0, err); self.assertIn("Info.plist", os.listdir(self.t + "/c/LaunchScreen.storyboardc"))
        rc, _, err = run("ibtool", "--module", "M", "--link", self.t + "/app", self.t + "/c/LaunchScreen.storyboardc")
        self.assertEqual(rc, 0, err); self.assertEqual(sorted(os.listdir(self.t + "/app/LaunchScreen.storyboardc")), sorted(os.listdir(self.t + "/c/LaunchScreen.storyboardc")))

    def test_ibtool_link_keeps_lproj(self):  # 10.INIX-746: a storyboard compiled from Base.lproj is linked into Base.lproj of the product (Mac record of the Safari extension app)
        os.makedirs(self.t + "/l/Base.lproj")
        rc, _, err = run("ibtool", "--module", "M", "--output-format", "human-readable-text", os.path.join(REPO, "examples/ib-fixtures/ios/LaunchScreen.storyboard"),
                         "--compilation-directory", self.t + "/l/Base.lproj")
        self.assertEqual(rc, 0, err)
        rc, _, err = run("ibtool", "--module", "M", "--link", self.t + "/lapp", self.t + "/l/Base.lproj/LaunchScreen.storyboardc")
        self.assertEqual(rc, 0, err); self.assertTrue(os.path.isfile(self.t + "/lapp/Base.lproj/LaunchScreen.storyboardc/Info.plist"))
        self.assertFalse(os.path.exists(self.t + "/lapp/LaunchScreen.storyboardc"))

    def test_ibtool_macos_base_lproj(self):  # the texts of an AppKit storyboard in Base.lproj are localisable strings, and nothing else differs (mo-hmukin); selftest_746.py has a Mac's files
        import re
        def tree(root):  # every file with its UUIDs masked: ibtool draws new ones in each run
            out = {}
            for fn in sorted(os.listdir(root)):
                with open(os.path.join(root, fn), "rb") as f: out[fn] = re.sub(rb"[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}", b"UUID", f.read())
            return out
        for target in ("12.0", "26.5"):
            for doc in ("AppShow", "AppDelegate", "AppVisible"):
                got = {}
                for lproj in ("", "Base.lproj"):
                    d = os.path.join(self.t, "bl", target, doc, lproj or "plain"); os.makedirs(os.path.join(d, "in", lproj)); os.makedirs(os.path.join(d, "out"))
                    src = os.path.join(d, "in", lproj, doc + ".storyboard"); shutil.copy(os.path.join(REPO, "examples/ib-fixtures/macos618", doc + ".storyboard"), src)
                    rc, _, err = run("ibtool", "--module", "IBFixtures", "--target-device", "mac", "--minimum-deployment-target", target, "--output-format", "human-readable-text",
                                     src, "--compilation-directory", os.path.join(d, "out"))
                    self.assertEqual(rc, 0, f"{doc} {target} {lproj or 'plain'}: {err}")
                    got[lproj] = tree(os.path.join(d, "out", doc + ".storyboardc"))
                base, plain = got["Base.lproj"], got[""]; self.assertEqual(sorted(base), sorted(plain)); texts = [n for n in base if b"NSLocalizableString" in base[n]]
                self.assertIn("MainMenu.nib", texts); self.assertEqual([n for n in base if base[n] != plain[n]], texts, f"{doc} {target}")
                self.assertFalse([n for n in plain if b"NSLocalizableString" in plain[n]], f"{doc} {target}")

    def test_ibtool_macos(self):  # 4.INIX-618: AppKit documents have compilers of their own, with or without --platform macosx
        for doc, arg in (("macos/MainMenu.xib", ["--compile", self.t + "/m/MainMenu.nib"]), ("macos618/AppShow.storyboard", ["--compilation-directory", self.t + "/m"])):
            rc, _, err = run("ibtool", "--module", "IBFixtures", "--platform", "macosx", "--minimum-deployment-target", "12.0", "--output-format", "human-readable-text", *arg,
                             os.path.join(REPO, "examples/ib-fixtures", doc))
            self.assertEqual(rc, 0, err)
        self.assertEqual(sorted(os.listdir(self.t + "/m/AppShow.storyboardc")), ["Info.plist", "MainMenu.nib", "NSViewController-vc01-aa-001.nib", "NSWindowController-wc00-aa-001.nib",
                                                                                 "vc00-aa-001-view-vw00-aa-001.nib", "vc01-aa-001-view-vw01-aa-001.nib"])
        rc, _, err = run("ibtool", "--link", self.t + "/mapp", self.t + "/m/AppShow.storyboardc"); self.assertEqual(rc, 0, err)
        self.assertTrue(os.path.isfile(self.t + "/mapp/AppShow.storyboardc/MainMenu.nib"))

    def watch_equal(self, doc, folders):
        """The files of both steps against the digests of what ibtool 26.0 and 27.0 wrote (scripts/ib/oracle_record.json.gz)."""
        import gzip
        sys.path.insert(0, os.path.join(REPO, "scripts/ib")); import ibcompare
        with gzip.open(os.path.join(REPO, "scripts/ib/oracle_record.json.gz")) as fh: lanes = json.load(fh)["lanes"]
        for xcode in ("26", "27"):
            for step, folder in folders.items():
                want = lanes[xcode]["watch"][doc][step]; self.assertTrue(want)
                self.assertEqual(ibcompare.digests({n: ibcompare.rd(os.path.join(folder, n)) for n in want}), want, f"{doc} {step} {xcode}")

    def test_ibtool_watchkit(self):  # 4.INIX-618: Swift Build's two steps for a WatchKit storyboard, byte-equal with Xcode 26.0 and 27.0 (watch618/Five)
        os.makedirs(self.t + "/w/Base.lproj"); shutil.copy(os.path.join(REPO, "examples/ib-fixtures/watch618/Five.storyboard"), self.t + "/w/Base.lproj/Interface.storyboard")
        rc, out, err = run("ibtool", "--errors", "--warnings", "--notices", "--target-device", "watch", "--module", "WatchExt", "--output-partial-info-plist", self.t + "/w/p.plist",
                           "--auto-activate-custom-fonts", "--minimum-deployment-target", "9.0", "--output-format", "human-readable-text", self.t + "/w/Base.lproj/Interface.storyboard",
                           "--compilation-directory", self.t + "/w/c/Base.lproj")
        self.assertEqual(rc, 0, err); self.assertIn(b"WatchKit storyboards are deprecated", out)
        rc, _, err = run("ibtool", "--module", "WatchExt", "--link", self.t + "/w/app", self.t + "/w/c/Base.lproj/Interface.storyboardc"); self.assertEqual(rc, 0, err)
        self.watch_equal("watch618/Five", {"compiled": self.t + "/w/c/Base.lproj/Interface.storyboardc", "linked": self.t + "/w/app/Base.lproj"})
        # 4.INIX-624: a notification controller adds Interface-notification.plist to both steps; without its alert label outlet ibtool fails, and so does this
        rc, _, err = run("ibtool", "--module", "WatchExt", "--compilation-directory", self.t + "/w/n", os.path.join(REPO, "examples/ib-fixtures/watch624/NotifyDynamic.storyboard"))
        self.assertEqual(rc, 0, err)
        rc, _, err = run("ibtool", "--module", "WatchExt", "--link", self.t + "/w/napp", self.t + "/w/n/NotifyDynamic.storyboardc"); self.assertEqual(rc, 0, err)
        self.watch_equal("watch624/NotifyDynamic", {"compiled": self.t + "/w/n/NotifyDynamic.storyboardc", "linked": self.t + "/w/napp"})
        rc, _, err = run("ibtool", "--module", "WatchExt", "--compilation-directory", self.t + "/w/x", os.path.join(REPO, "examples/ib-fixtures/watch624/NotifyNoOutlet.storyboard"))
        self.assertEqual(rc, 1); self.assertIn("notificationAlertLabel", err)

    def test_ibtool_storyboard_direct(self):
        fx = os.path.join(REPO, "examples/ib-fixtures/ios/LaunchScreen.storyboard"); out = self.t + "/o/L.storyboardc"
        rc, _, err = run("ibtool", "--compile", out, fx); self.assertEqual(rc, 0, err)
        self.assertIn("Info.plist", os.listdir(out)); self.assertTrue(any(n.endswith(".nib") for n in os.listdir(out)))
        sb = open(fx).read().replace(' launchScreen="YES"', ""); i = sb.index("<viewController"); j = sb.index("</viewController>") + len("</viewController>")
        bare = self.t + "/Bare.storyboard"; open(bare, "w").write(sb[:i] + '<viewController id="01J-lp-oVM" customClass="X" customModule="M" sceneMemberID="viewController"/>' + sb[j:])
        rc, _, err = run("ibtool", "--compile", self.t + "/o/Bare.storyboardc", bare)  # view-less viewController: the Capacitor shape (3.INIX-352)
        self.assertEqual(rc, 0, err); self.assertEqual(sorted(os.listdir(self.t + "/o/Bare.storyboardc")), ["Info.plist", "UIViewController-01J-lp-oVM.nib"])
        open(bare, "w").write(sb[:i] + '<tableViewController id="01J-lp-oVM" sceneMemberID="viewController"/>' + sb[j:])
        rc, _, err = run("ibtool", "--compile", self.t + "/o/Bare2.storyboardc", bare)  # ibtool 27.0 compiles this one too (mo-hmukin)
        self.assertEqual(rc, 0, err); self.assertEqual(sorted(os.listdir(self.t + "/o/Bare2.storyboardc")), ["Info.plist", "UITableViewController-01J-lp-oVM.nib"])

    # ---- codesign
    def test_codesign(self):
        fake = os.path.join(self.t, "rcodesign"); open(fake, "w").write(f'#!/bin/sh\necho "$@" > {self.t}/args\n'); os.chmod(fake, 0o755); open(self.t + "/E.plist", "w").write("x")
        rc, _, err = run("codesign", "--force", "--sign", "-", "--timestamp=none", "--generate-entitlement-der", "--entitlements", self.t + "/E.plist", "--options=runtime", "/p/App", env={"INIX_RCODESIGN": fake})
        self.assertEqual(rc, 0, err); self.assertEqual(open(self.t + "/args").read().strip(), f"sign --code-signature-flags runtime -e {self.t}/E.plist /p/App")
        rc, _, err = run("codesign", "-s", "Apple Development: A", "/p/App", env={"INIX_RCODESIGN": fake}); self.assertEqual(rc, 1); self.assertIn("only the ad-hoc identity", err)

    def test_codesign_p12_identity(self):  # 8.INIX-220: a SHA-1 identity is accepted only when it is the certificate of INIX_CODESIGN_P12; rcodesign gets the p12 and no timestamp
        import subprocess, hashlib
        fake = os.path.join(self.t, "rcodesign"); open(fake, "w").write(f'#!/bin/sh\necho "$@" > {self.t}/args\n'); os.chmod(fake, 0o755); t = self.t
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", t + "/k", "-out", t + "/c", "-days", "2", "-subj", "/CN=T"], check=True, capture_output=True)
        subprocess.run(["openssl", "pkcs12", "-export", "-inkey", t + "/k", "-in", t + "/c", "-out", t + "/i.p12", "-passout", "pass:pw"], check=True, capture_output=True); open(t + "/pw", "w").write("pw")
        sha = hashlib.sha1(subprocess.run(["openssl", "x509", "-in", t + "/c", "-outform", "DER"], capture_output=True).stdout).hexdigest().upper()
        env = {"INIX_RCODESIGN": fake, "INIX_CODESIGN_P12": t + "/i.p12", "INIX_CODESIGN_P12_PASSWORD_FILE": t + "/pw"}
        rc, _, err = run("codesign", "--force", "--sign", sha, "--timestamp=none", "/p/App", env=env); self.assertEqual(rc, 0, err)
        self.assertEqual(open(t + "/args").read().strip(), f"sign --p12-file {t}/i.p12 --p12-password-file {t}/pw --timestamp-url none /p/App")
        rc, _, err = run("codesign", "--sign", "0" * 40, "/p/App", env=env); self.assertEqual(rc, 1); self.assertIn("is not the certificate", err)

    def test_codesign_simulator_entitlements_warning(self):  # 8.INIX-424: a simulator binary signed with entitlements does not launch (LaunchdSimError 162), so the stand-in says so; a device binary and a signature without entitlements stay quiet
        import struct
        fake = os.path.join(self.t, "rcodesign"); open(fake, "w").write("#!/bin/sh\nexit 0\n"); os.chmod(fake, 0o755)
        def macho(platform):  # header plus one LC_BUILD_VERSION (cmd 0x32, 24 bytes)
            return struct.pack("<8I", 0xfeedfacf, 0x0100000C, 0, 2, 1, 24, 0, 0) + struct.pack("<6I", 0x32, 24, platform, 0, 0, 0)
        ent = os.path.join(self.t, "e.plist"); open(ent, "w").write('<?xml version="1.0"?><plist version="1.0"><dict><key>get-task-allow</key><true/></dict></plist>')
        for name, platform, want in (("iossim", 7, True), ("watchsim", 9, True), ("device", 2, False)):
            f = os.path.join(self.t, name); open(f, "wb").write(macho(platform))
            rc, _, err = run("codesign", "--force", "--sign", "-", "--entitlements", ent, f, env={"INIX_RCODESIGN": fake}); self.assertEqual(rc, 0, err)
            self.assertEqual("simulator binary signed with entitlements will not launch" in err, want, name + ": " + err)
        rc, _, err = run("codesign", "--force", "--sign", "-", os.path.join(self.t, "iossim"), env={"INIX_RCODESIGN": fake}); self.assertEqual(rc, 0, err); self.assertNotIn("will not launch", err)

    def test_codesign_dylib_empty_entitlements(self):  # 3.INIX-609: Apple's codesign gives a dylib no entitlements blob for an empty <dict/>; an executable keeps it, and so does a dylib with entitlements
        import struct
        log = os.path.join(self.t, "args"); fake = os.path.join(self.t, "rcodesign")
        open(fake, "w").write(f'#!/bin/sh\n[ "$1" = sign ] && echo "$@" >> {log}\nexit 0\n'); os.chmod(fake, 0o755)
        empty, full = os.path.join(self.t, "e.plist"), os.path.join(self.t, "f.plist")
        plistlib.dump({}, open(empty, "wb")); plistlib.dump({"com.apple.security.application-groups": ["g"]}, open(full, "wb"))
        for name, ftype, ent, want in (("dylib", 6, empty, False), ("exe", 2, empty, True), ("dylib2", 6, full, True)):
            f = os.path.join(self.t, name); open(f, "wb").write(struct.pack("<8I", 0xfeedfacf, 0x0100000C, 0, ftype, 0, 0, 0, 0))
            if os.path.exists(log): os.remove(log)
            rc, _, err = run("codesign", "--force", "--sign", "-", "--entitlements", ent, f, env={"INIX_RCODESIGN": fake}); self.assertEqual(rc, 0, err)
            self.assertEqual(" -e " in open(log).read(), want, name)

    def test_codesign_fat64_and_hidden_arm64(self):  # 3.INIX-355: rcodesign 0.29.0 drops a hidden arm64 entry with exit 0; 3.INIX-387: it cannot read fat64, so the stand-in signs the slices
        import struct, macho_fixtures
        fake = os.path.join(self.t, "rcodesign"); open(fake, "w").write(f'#!/bin/sh\ntouch {self.t}/called\n'); os.chmod(fake, 0o755)
        thin = lambda cpu: struct.pack("<IIIIIIII", 0xfeedfacf, cpu, 0, 6, 0, 0, 0, 0)
        def fat(magic, cpus, size, pad):  # entries (cputype, 0, offset, size, align [, reserved]); the slices follow the table, `pad` bytes later
            e = struct.pack(">II", magic, len(cpus)); first = 8 + size * len(cpus) + pad
            for i, c in enumerate(cpus): e += struct.pack(">IIIII", c, 0, first + 32 * i, 32, 2) if size == 20 else struct.pack(">IIQQII", c, 0, first + 32 * i, 32, 2, 0)
            return e + bytes(pad) + b"".join(thin(c) for c in cpus)
        arm, x86 = 0x0100000C, 0x01000007
        cases = {"hidden": macho_fixtures.hide_arm64(fat(0xCAFEBABE, [arm, x86], 20, 16)), "hidden64": macho_fixtures.hide_arm64(fat(0xCAFEBABF, [arm, x86], 32, 16))}
        for name, data in cases.items():
            f = os.path.join(self.t, name); open(f, "wb").write(data)
            rc, _, err = run("codesign", "--force", "--sign", "-", f, env={"INIX_RCODESIGN": fake})
            self.assertEqual(rc, 1, name); self.assertIn("INIX-355", err); self.assertFalse(os.path.exists(self.t + "/called"), name)
        for name, data in {"fat": fat(0xCAFEBABE, [arm, x86], 20, 16), "fat-no-padding": fat(0xCAFEBABE, [arm, x86], 20, 0), "thin": thin(arm)}.items():
            f = os.path.join(self.t, name); open(f, "wb").write(data)
            rc, _, err = run("codesign", "--force", "--sign", "-", f, env={"INIX_RCODESIGN": fake})
            self.assertEqual(rc, 0, f"{name}: {err}"); self.assertTrue(os.path.exists(self.t + "/called"), name); os.remove(self.t + "/called")
        # fat64: each slice reaches rcodesign as a thin file named like the original, and the fat64 header comes back with the order, alignment and a bigger size
        open(fake, "w").write('#!/bin/sh\n[ "$1" = sign ] || exit 1\nfor a; do p=$a; done\nprintf "SIGNED %s" "$(basename "$p")" >> "$p"\n'); f = os.path.join(self.t, "fat64")
        open(f, "wb").write(fat(0xCAFEBABF, [arm, x86], 32, 16)); os.chmod(f, 0o750)
        rc, _, err = run("codesign", "--force", "--sign", "-", f, env={"INIX_RCODESIGN": fake}); self.assertEqual(rc, 0, err)
        d = open(f, "rb").read(); self.assertEqual(struct.unpack(">III", d[:12]), (0xCAFEBABF, 2, arm)); self.assertEqual(os.stat(f).st_mode & 0o777, 0o750)
        for k, cpu in enumerate((arm, x86)):
            ct, _, o, z, a, _ = struct.unpack(">IIQQII", d[8 + 32 * k:40 + 32 * k]); self.assertEqual((ct, a, o % 4), (cpu, 2, 0))
            self.assertEqual(d[o:o + z], thin(cpu) + b"SIGNED fat64")
        rc, _, err = run("codesign", "--force", "--sign", "-", f, env={"INIX_RCODESIGN": "/bin/false"}); self.assertEqual(rc, 1)  # a failing slice leaves the file alone
        self.assertEqual(open(f, "rb").read(), d)

    def test_codesign_bundle_reseal(self):  # 3.INIX-292: signed as MH_EXECUTE for the DER blob, put back as MH_BUNDLE
        import hashlib, struct, codesign
        cd = bytearray(88 + 32); struct.pack_into(">IIIIII", cd, 0, 0xfade0c02, len(cd), 0x20500, 0, 88, 0); cd[37], cd[39] = 2, 12
        struct.pack_into(">II", cd, 28, 1, 256); struct.pack_into(">Q", cd, 80, 1)  # one page, codeLimit 256, MAIN_BINARY
        d = bytearray(256) + struct.pack(">III", 0xfade0cc0, 20 + len(cd), 1) + struct.pack(">II", 0, 20) + cd
        d[:32] = struct.pack("<IIIIIIII", 0xfeedfacf, 0, 0, 2, 1, 16, 0, 0); d[32:48] = struct.pack("<IIII", 0x1d, 16, 256, len(d) - 256)
        self.assertEqual(codesign.slices(d), [0]); codesign.retype(d, [0], 8); codesign.reseal_bundle(d, [0])
        self.assertEqual(struct.unpack("<I", d[12:16])[0], 8); self.assertEqual(d[256 + 20 + 80:256 + 20 + 88], bytes(8))
        self.assertEqual(bytes(d[256 + 20 + 88:256 + 20 + 120]), hashlib.sha256(d[:256]).digest())

    # ---- derq (3.INIX-121)
    # Reference: the entitlements-DER blob rcodesign 0.29.0 wrote when signing a Mach-O with these entitlements (extract signature-raw, slot 7).
    DER_REF = ("7081b5020101b081af30290c166170706c69636174696f6e2d6964656e7469666965720c0f6f72672e696e69782e72657361707030190c0f636f6d2e6578616d706c652e61727230060c01610c016230240c10636f6d2e6578616d706c652e64696374b01030060c01610101ff30060c017a0c013130160c11636f6d2e6578616d706c652e66616c736501010030140c0f636f6d2e6578616d706c652e696e7402010530130c0e6765742d7461736b2d616c6c6f770101ff")

    def test_derq_equals_rcodesign(self):
        src = os.path.join(self.t, "e.plist")
        plistlib.dump({"get-task-allow": True, "application-identifier": "org.inix.resapp", "com.example.arr": ["a", "b"], "com.example.int": 5,
                       "com.example.false": False, "com.example.dict": {"z": "1", "a": True}}, open(src, "wb"))
        rc, _, err = run("derq", "query", "-f", "xml", "-i", src, "-o", self.t + "/o.der", "--raw")
        self.assertEqual(rc, 0, err); self.assertEqual(open(self.t + "/o.der", "rb").read().hex(), self.DER_REF)

    def test_derq_refuses(self):
        src = os.path.join(self.t, "e.plist"); plistlib.dump({"k": b"data"}, open(src, "wb"))
        rc, _, err = run("derq", "query", "-f", "xml", "-i", src, "-o", self.t + "/o.der", "--raw")
        self.assertEqual(rc, 1); self.assertIn("unsupported entitlement value type bytes", err); self.assertFalse(os.path.exists(self.t + "/o.der"))
        rc, _, err = run("derq", "serialize"); self.assertEqual(rc, 1); self.assertIn("only `query", err)

    # ---- bitcode_strip (3.INIX-150)
    def test_bitcode_strip(self):
        src, dst = self.t + "/lib.dylib", self.t + "/out.dylib"
        open(src, "wb").write(b"\xcf\xfa\xed\xfe" + b"\0" * 64); os.chmod(src, 0o755)
        rc, _, err = run("bitcode_strip", src, "-r", "-o", dst)
        self.assertEqual(rc, 0, err); self.assertEqual(open(dst, "rb").read(), open(src, "rb").read()); self.assertTrue(os.access(dst, os.X_OK))
        open(src, "wb").write(b"\xcf\xfa\xed\xfe" + b"__LLVM\0" + b"\0" * 64); os.remove(dst)
        rc, _, err = run("bitcode_strip", src, "-r", "-o", dst, env={"INIX_BITCODE_STRIP": self.t + "/missing", "PATH": "/nonexistent"})
        self.assertEqual(rc, 1); self.assertIn("INIX_BITCODE_STRIP does not point to llvm-bitcode-strip", err); self.assertFalse(os.path.exists(dst))
        fake = os.path.join(self.t, "llvm-bitcode-strip"); open(fake, "w").write('#!/bin/sh\n[ "$1" = -r ] && [ "$3" = -o ] && echo stripped > "$4"\n'); os.chmod(fake, 0o755)
        rc, _, err = run("bitcode_strip", src, "-r", "-o", dst, env={"INIX_BITCODE_STRIP": fake})
        self.assertEqual(rc, 0, err); self.assertEqual(open(dst).read(), "stripped\n")
        rc, _, err = run("bitcode_strip", src, "-o", dst); self.assertEqual(rc, 1); self.assertIn("only `bitcode_strip SRC -r -o DST`", err)
        rc, _, err = run("bitcode_strip", self.t + "/missing", "-r", "-o", dst); self.assertEqual(rc, 1); self.assertIn("cannot read", err)
        # 3.INIX-655: PbxCp runs it in place after its strip (SRC is DST); without bitcode the file is left alone
        open(src, "wb").write(b"\xcf\xfa\xed\xfe" + b"\0" * 64)
        rc, _, err = run("bitcode_strip", src, "-r", "-o", src); self.assertEqual(rc, 0, err); self.assertEqual(open(src, "rb").read(), b"\xcf\xfa\xed\xfe" + b"\0" * 64)

    # ---- embeddedBinaryValidationUtility (3.INIX-190)
    def test_embedded_binary_validation(self):
        parent = self.t + "/Parent.plist"; plistlib.dump({"CFBundleIdentifier": "org.x.app", "CFBundleVersion": "1", "CFBundleShortVersionString": "1.0"}, open(parent, "wb"))
        b = self.t + "/E.appex"; os.makedirs(b + "/_CodeSignature"); open(b + "/E", "w").write("x"); open(b + "/_CodeSignature/CodeResources", "w").write("x")
        good = {"CFBundleIdentifier": "org.x.app.ext", "CFBundleExecutable": "E", "CFBundleVersion": "1", "CFBundleShortVersionString": "1.0", "NSExtension": {"NSExtensionPointIdentifier": "com.apple.widgetkit-extension"}}
        def go(info, cert="-"):
            plistlib.dump(info, open(b + "/Info.plist", "wb")); return run("embeddedBinaryValidationUtility", b, "-signing-cert", cert, "-info-plist-path", parent)
        rc, _, err = go(good); self.assertEqual(rc, 0, err)
        for bad, msg in (({"CFBundleIdentifier": "org.x.apple"}, "not prefixed"), ({"CFBundleIdentifier": "org.x.app"}, "not prefixed"), ({"CFBundleVersion": "2"}, "CFBundleVersion '2' differs"),
                         ({"CFBundleShortVersionString": "1.1"}, "CFBundleShortVersionString '1.1' differs"), ({"CFBundleExecutable": "Z"}, "CFBundleExecutable 'Z' is missing"),
                         ({"NSExtension": 1}, "no NSExtension"), ({"NSExtension": {}}, "no NSExtension"),
                         ({"NSExtension": {"NSExtensionPointIdentifier": "   "}}, "no NSExtension")):
            rc, _, err = go({**good, **bad}); self.assertEqual(rc, 1, msg); self.assertIn(msg, err)
        rc, _, err = go(good, "Apple Development: A"); self.assertEqual(rc, 1); self.assertIn("only the ad hoc identity", err)
        # 3.INIX-609: a certificate SHA-1 is accepted; with rcodesign, the CMS of the executable must hold it (this bundle has none)
        sha = "A" * 40; rc, _, err = go(good, sha); self.assertEqual(rc, 0, err)
        plistlib.dump(good, open(b + "/Info.plist", "wb")); fake = self.t + "/rcs"; open(fake, "w").write("#!/bin/sh\nexit 0\n"); os.chmod(fake, 0o755)
        rc, _, err = run("embeddedBinaryValidationUtility", b, "-signing-cert", sha, "-info-plist-path", parent, env={"INIX_RCODESIGN": fake}); self.assertEqual(rc, 1); self.assertIn("does not hold certificate", err)
        os.remove(b + "/_CodeSignature/CodeResources"); rc, _, err = go(good); self.assertEqual(rc, 1); self.assertIn("not signed", err)
        rc, _, err = run("embeddedBinaryValidationUtility", b); self.assertEqual(rc, 1); self.assertIn("only `BUNDLE", err)
        # 3.INIX-553: an unsigned build passes no -signing-cert; the Info.plist checks still run, the signature checks do not
        rc, _, err = run("embeddedBinaryValidationUtility", b, "-info-plist-path", parent); self.assertEqual(rc, 0, err)
        plistlib.dump({**good, "CFBundleVersion": "2"}, open(b + "/Info.plist", "wb"))
        rc, _, err = run("embeddedBinaryValidationUtility", b, "-info-plist-path", parent); self.assertEqual(rc, 1); self.assertIn("CFBundleVersion '2' differs", err)
        # macOS layout (3.INIX-189): Contents/ folders, a login item .app without NSExtension
        m = self.t + "/L.app"; os.makedirs(m + "/Contents/MacOS"); os.makedirs(m + "/Contents/_CodeSignature"); open(m + "/Contents/MacOS/L", "w").write("x"); open(m + "/Contents/_CodeSignature/CodeResources", "w").write("x")
        mac = {"CFBundleIdentifier": "org.x.app.li", "CFBundleExecutable": "L", "CFBundleVersion": "1", "CFBundleShortVersionString": "1.0"}
        def gm(info): plistlib.dump(info, open(m + "/Contents/Info.plist", "wb")); return run("embeddedBinaryValidationUtility", m, "-signing-cert", "-", "-info-plist-path", parent)
        rc, _, err = gm(mac); self.assertEqual(rc, 0, err)
        rc, _, err = gm({**mac, "CFBundleIdentifier": "org.y.li"}); self.assertEqual(rc, 1); self.assertIn("not prefixed", err)
        rc, _, err = run("embeddedBinaryValidationUtility", m, "-signing-cert", "-", "-info-plist-path", parent, env={"INIX_RCODESIGN": self.t + "/missing"})  # 3.INIX-224: rcodesign set, signature checked
        self.assertEqual(rc, 1); self.assertIn("the code signature is not valid", err)
        os.remove(m + "/Contents/_CodeSignature/CodeResources"); rc, _, err = gm(mac); self.assertEqual(rc, 1); self.assertIn("not signed", err)

    def test_codesign_missing_rcodesign(self):
        rc, _, err = run("codesign", "--force", "--sign", "-", "/p/App", env={"INIX_RCODESIGN": self.t + "/missing"})
        self.assertEqual(rc, 1); self.assertIn("INIX_RCODESIGN does not point to rcodesign", err)

    def test_actool_asset_tag_combinations(self):
        c = self.cat("Colour-SRGB.colorset")
        rc, out, err = run("actool", "--print-asset-tag-combinations", "--output-format", "xml1", c)
        self.assertEqual(rc, 0, err); self.assertEqual(plistlib.loads(out), {"com.apple.actool.asset-tag-combinations": []})
        cj = os.path.join(c, "Colour-SRGB.colorset/Contents.json"); d = json.load(open(cj)); d["properties"] = {"on-demand-resource-tags": ["t"]}; json.dump(d, open(cj, "w"))
        rc, _, err = run("actool", "--print-asset-tag-combinations", "--output-format", "xml1", c)
        self.assertEqual(rc, 1); self.assertIn("unsupported on-demand-resource-tags", err)


if __name__ == "__main__":
    # 13.INIX-905: CI runs `--visionos=xros`, `--visionos=xrsimulator` and `--skip-visionos` as three cells that together run every test and platform once. No argument runs all.
    a = sys.argv[1:]
    if len(a) == 1 and a[0] in ("--visionos=xros", "--visionos=xrsimulator"):
        VISION_PLATS = (a[0].split("=")[1],)
        unittest.main(argv=[sys.argv[0], "T." + VISION_TEST], verbosity=1)
    elif a == ["--skip-visionos"]:
        suite = unittest.TestSuite(t for t in _tests(unittest.defaultTestLoader.loadTestsFromModule(sys.modules["__main__"])) if not t.id().endswith("." + VISION_TEST))
        sys.exit(0 if unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful() else 1)
    elif a:
        sys.exit("usage: selftest.py [--visionos=xros|xrsimulator | --skip-visionos]")
    else:
        unittest.main(verbosity=1)
