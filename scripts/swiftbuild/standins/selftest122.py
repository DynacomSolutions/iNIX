#!/usr/bin/env python3 -I
"""Offline self-test of the Swift symbol files (3.INIX-122): scripts/swiftbuild/standins/symbols.py against the files Xcode 26.0 wrote on the mac-vm-apple runner
(examples/symbols-oracle/oracle, see its README). Stdlib only, no viraptor needed (the symbol files come from the stand-ins' Swift writers)."""
import glob, json, os, plistlib, re, shutil, struct, subprocess, sys, tempfile, unittest, zlib
HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.realpath(os.path.join(HERE, "../../.."))
SO = os.path.join(REPO, "examples/symbols-oracle")
OR = os.path.join(SO, "oracle")
sys.path.insert(0, HERE)
import symbols


def read(p): return open(p, encoding="utf-8", newline="").read()


def run(tool, *args, env=None):
    run_env = os.environ.copy()
    if env is not None:
        for k, v in env.items():
            if v is None: run_env.pop(k, None)
            else: run_env[k] = v
    r = subprocess.run([sys.executable, "-I", os.path.join(HERE, tool + ".py"), *args], capture_output=True, env=run_env)
    return r.returncode, r.stdout.decode(), r.stderr.decode()


def resources_of(text):
    """The assets an oracle file was written for: its doc comments and its collision warnings."""
    r = [(m.group(2), m.group(1)) for m in re.finditer(r'/// The "(.*)" asset catalog (image|color) resource\.', text)]
    return r + [(m.group(2), m.group(1)) for m in re.finditer(r'#warning\("The \\"(.*?)\\" (image|color) asset name resolves', text)]


class T(unittest.TestCase):
    def setUp(self):
        self._mode = os.environ.get("INIX_ACTOOL_XCODE"); os.environ["INIX_ACTOOL_XCODE"] = "26"  # the oracle here is Xcode 26.0; the 27 test sets its own mode
        self.d = tempfile.TemporaryDirectory(); self.t = self.d.name

    def tearDown(self):
        self.d.cleanup()
        if self._mode is None: os.environ.pop("INIX_ACTOOL_XCODE", None)
        else: os.environ["INIX_ACTOOL_XCODE"] = self._mode

    def actool(self, cat, plat, mdt, *extra, ext="NO"):
        out = os.path.join(self.t, "G.swift")
        flags = ["--generate-swift-asset-symbol-extensions", ext] if ext else []
        rc, _, err = run("actool", cat, "--compile", self.t + "/o", "--platform", plat, "--minimum-deployment-target", mdt, "--bundle-identifier", "x.y", *flags, "--generate-swift-asset-symbols", out, *extra)
        return rc, err, read(out) if os.path.exists(out) else None

    # ---- assets: the real catalogue directories through the actool stand-in
    def test_names_catalogue_equals_xcode(self):
        rc, err, got = self.actool(os.path.join(SO, "names.xcassets"), "iphoneos", "17.0")
        self.assertEqual(rc, 0, err); self.assertEqual(got, read(OR + "/sym/names.extno.swift"))

    def test_deployment_target_forms_equal_xcode(self):
        files = sorted(glob.glob(OR + "/sym/mdt-*.extno.swift")); self.assertGreaterEqual(len(files), 15)
        for f in files:
            plat, mdt = re.fullmatch(r"mdt-(\w+)-([\d.]+)\.extno\.swift", os.path.basename(f)).groups()
            with self.subTest(f=os.path.basename(f)):
                if plat in ("watchos", "xros", "appletvos"):  # the stand-in has no symbol files for these platforms (INIX-141, INIX-289, tvOS is rejected): the writer alone
                    self.assertEqual(symbols.asset_symbols_swift([("color", "Tone"), ("image", "Pic")], plat, mdt), read(f)); continue
                rc, err, got = self.actool(os.path.join(SO, "probe2/mdt.xcassets"), plat, mdt)
                self.assertEqual(rc, 0, err); self.assertEqual(got, read(f))

    def test_name_rules_equal_xcode(self):  # the assets Xcode compiled, as written in its doc comments, give its file back
        for f in sorted(glob.glob(OR + "/sym/probe2-*.extno.swift")):
            n = os.path.basename(f)[len("probe2-"):-len(".extno.swift")]
            if n.startswith("conflict"): continue
            text = read(f); res = resources_of(text)
            if n == "namespaces":  # Icons2 is a case-insensitive merge of two folders on the Mac, and the dupns/same pair is a tie of unknown order: both are left out
                text = re.sub(r'    /// The "Icons2" asset catalog resource namespace\.\n    enum Icons2 \{\n.*?\n    \}\n\n', "", text, flags=re.S)
                text = re.sub(r'    /// The "dupns" asset catalog resource namespace\.\n    enum Dupns \{\n.*?\n    \}\n\n', "", text, flags=re.S)
                text = re.sub(r'    /// The "same" asset catalog (?:image|color) resource\.\n    static let same = [^\n]*\n\n', "", text)
                res = [r for r in resources_of(text)] + [("image", "foo bar/x2")]
            with self.subTest(n=n):
                try: got = symbols.asset_symbols_swift(res, "iphoneos", "17.0")
                except symbols.Unsupported as e: self.skipTest(str(e)); continue
                self.assertEqual(got, text)

    def test_asset_rules_spot_checks(self):
        for name, sym in {"Brand": "brand", "AccentColor": "accent", "URLImage": "URL", "my image": "my", "1st colour": "_1StColour", "TITLE CASE": "TITLE_CASE", "A1": "A_1", "HTTPServer": "httpServer",
                          "ABc": "aBc", "foo2bar": "foo2Bar", "Self": "`self`", "Dot.Name": "dotName", "class": "`class`", "open": "open", "Ünder": "ünder"}.items():
            with self.subTest(name): self.assertEqual(symbols.asset_symbol(name), sym)
        for name in ("ABC Def", "A Photo", "Fooimage", '"q"'):
            with self.subTest(name), self.assertRaises(symbols.Unsupported): symbols.asset_symbol(name)

    def test_asset_symbols_only_the_verified_forms(self):
        # 4.INIX-569: a set with entries for some target devices only is the thinnable form, written under YES (and no option, actool's default)
        # and without a symbol under NO (4.INIX-618); without --target-device the thinning is unknown, so it is refused
        c = os.path.join(self.t, "I.xcassets"); os.makedirs(c + "/Pic.imageset"); json.dump({"info": {"version": 1}}, open(c + "/Contents.json", "w"))
        json.dump({"images": [{"idiom": "iphone", "scale": "1x", "filename": "p.png"}], "info": {"version": 1}}, open(c + "/Pic.imageset/Contents.json", "w"))
        import struct, zlib
        chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
        open(c + "/Pic.imageset/p.png", "wb").write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"\0\0\0\0\xff")) + chunk(b"IEND", b""))
        dev = ("--target-device", "iphone", "--target-device", "ipad")
        for ext in ("YES", None, "NO"):
            rc, err, got = self.actool(c, "iphoneos", "17.0", ext=ext)
            self.assertEqual(rc, 1); self.assertIn("were not compared", err); self.assertIsNone(got)
        for ext in ("YES", None):
            rc, err, got = self.actool(c, "iphoneos", "17.0", *dev, ext=ext); self.assertEqual(rc, 0, err)
            self.assertIn('(thinnableName: "Pic"', got); os.remove(os.path.join(self.t, "G.swift"))
        # 4.INIX-618 (c569 y_no_*, Xcode 26.0 and 27.0): under NO a thinnable set has no symbol at all
        rc, err, got = self.actool(c, "iphoneos", "17.0", *dev, ext="NO"); self.assertEqual(rc, 0, err); self.assertNotIn("Pic", got)
        c = os.path.join(self.t, "N.xcassets"); os.makedirs(c + "/ABC Def.imageset"); json.dump({"info": {"version": 1}}, open(c + "/Contents.json", "w"))
        json.dump({"images": [], "info": {"version": 1}}, open(c + "/ABC Def.imageset/Contents.json", "w"))
        rc, err, _ = self.actool(c, "iphoneos", "17.0"); self.assertEqual(rc, 1); self.assertIn("error: unsupported asset symbol generation", err)
        rc, err, _ = self.actool(os.path.join(SO, "names.xcassets"), "maccatalyst", "17.0"); self.assertEqual(rc, 1)

    def test_symbol_extensions_equal_xcode27(self):  # 4.INIX-569: every Xcode 27.0 asset symbol probe, YES and NO forms (scripts/assets/compare_symbols_569.py)
        r = subprocess.run([sys.executable, "-I", os.path.join(REPO, "scripts/assets/compare_symbols_569.py"), "--xcode", "27"], capture_output=True, text=True)
        last = r.stdout.strip().splitlines()[-1]
        self.assertEqual(r.returncode, 0, r.stdout[-2000:]); self.assertIn(" 0 WRONG", last)
        self.assertGreaterEqual(int(last.split(": ")[1].split()[0]), 90, last)

    def test_objc_and_index_equal_xcode_without_viraptor(self):
        """Native Python writers for --generate-objc-asset-symbols and --generate-asset-symbol-index match Xcode 27 without viraptor/actool."""
        ref_root = os.path.join(REPO, "examples/asset-oracle-xcode27/symbols/sym")
        runner = os.environ.get("INIX_MAC_RUNNER_ROOT", "/Users/runner/work/iNIX/iNIX") + "/examples/symbols-oracle"  # where the macOS runner checked the repository out
        for case, cat_name in (("names-ios17", "names.xcassets"), ("collide-ios17", "collide.xcassets")):
            with self.subTest(case=case):
                cat = os.path.join(SO, cat_name)
                h = os.path.join(self.t, case + ".h")
                ix = os.path.join(self.t, case + "-Index.plist")
                sw = os.path.join(self.t, case + ".swift")
                rc, _, err = run(
                    "actool", cat, "--compile", os.path.join(self.t, "o-" + case),
                    "--platform", "iphoneos", "--minimum-deployment-target", "17.0",
                    "--target-device", "iphone", "--bundle-identifier", "com.example.symbols",
                    "--generate-swift-asset-symbols", sw,
                    "--generate-objc-asset-symbols", h,
                    "--generate-asset-symbol-index", ix,
                    env={"INIX_VIRAPTOR_ACTOOL": None, "INIX_ACTOOL_XCODE": "27"},
                )
                self.assertEqual(rc, 0, err)
                self.assertEqual(read(h), read(os.path.join(ref_root, case, "GeneratedAssetSymbols.h")))
                want_ix = read(os.path.join(ref_root, case, "GeneratedAssetSymbols-Index.plist")).replace(
                    f"{runner}/{cat_name}", os.path.abspath(cat)
                )
                self.assertEqual(read(ix), want_ix)

    def test_ios_appicon_image_color_without_viraptor(self):
        """iOS Assets.xcassets with AppIcon, image set, and colour set compiles and generates all symbol files without viraptor/actool."""
        def make_png(w, h):
            chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
            row = b"\x00" + b"\x11\x22\x33\xff" * w
            return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(row * h)) + chunk(b"IEND", b"")

        cat = os.path.join(self.t, "Assets.xcassets")
        shutil.copytree(
            os.path.join(REPO, "examples/asset-fixtures/ios.xcassets/AppIcon-Legacy.appiconset"),
            os.path.join(cat, "AppIcon.appiconset"),
        )
        os.makedirs(os.path.join(cat, "Logo.imageset"))
        os.makedirs(os.path.join(cat, "BrandColor.colorset"))
        with open(os.path.join(cat, "Contents.json"), "w") as f:
            json.dump({"info": {"author": "xcode", "version": 1}}, f)
        with open(os.path.join(cat, "Logo.imageset/logo.png"), "wb") as f:
            f.write(make_png(16, 16))
        with open(os.path.join(cat, "Logo.imageset/Contents.json"), "w") as f:
            json.dump({"images": [{"idiom": "universal", "scale": "1x", "filename": "logo.png"}], "info": {"author": "xcode", "version": 1}}, f)
        with open(os.path.join(cat, "BrandColor.colorset/Contents.json"), "w") as f:
            json.dump({
                "colors": [{"idiom": "universal", "color": {"color-space": "srgb", "components": {"red": "0.100", "green": "0.500", "blue": "0.900", "alpha": "1.000"}}}],
                "info": {"author": "xcode", "version": 1},
            }, f)

        no_viraptor = {"INIX_VIRAPTOR_ACTOOL": None}
        sw = os.path.join(self.t, "GeneratedAssetSymbols.swift")
        h = os.path.join(self.t, "GeneratedAssetSymbols.h")
        ix = os.path.join(self.t, "GeneratedAssetSymbols-Index.plist")
        rc, _, err = run(
            "actool", cat, "--compile", os.path.join(self.t, "sym-out"),
            "--platform", "iphonesimulator", "--minimum-deployment-target", "17.0",
            "--target-device", "iphone", "--target-device", "ipad",
            "--app-icon", "AppIcon", "--bundle-identifier", "dev.example.app",
            "--generate-swift-asset-symbols", sw,
            "--generate-objc-asset-symbols", h,
            "--generate-asset-symbol-index", ix,
            env=no_viraptor,
        )
        self.assertEqual(rc, 0, err)
        sw_txt, h_txt = read(sw), read(h)
        self.assertIn('static let brand = DeveloperToolsSupport.ColorResource(name: "BrandColor"', sw_txt)
        self.assertIn('static let logo = DeveloperToolsSupport.ImageResource(name: "Logo"', sw_txt)
        self.assertIn('#import <Foundation/Foundation.h>', h_txt)
        self.assertIn('static NSString * const ACBundleID AC_SWIFT_PRIVATE = @"dev.example.app";', h_txt)
        self.assertIn('static NSString * const ACColorNameBrandColor AC_SWIFT_PRIVATE = @"BrandColor";', h_txt)
        self.assertIn('static NSString * const ACImageNameLogo AC_SWIFT_PRIVATE = @"Logo";', h_txt)
        self.assertIn('#undef AC_SWIFT_PRIVATE', h_txt)
        ix_data = plistlib.loads(open(ix, "rb").read())
        self.assertEqual(ix_data["colors"], [{
            "catalogPath": os.path.abspath(cat),
            "objcSymbol": "ACColorNameBrandColor",
            "relativePath": "./BrandColor.colorset",
            "swiftSymbol": "brand",
        }])
        self.assertEqual(ix_data["images"], [{
            "catalogPath": os.path.abspath(cat),
            "objcSymbol": "ACImageNameLogo",
            "relativePath": "./Logo.imageset",
            "swiftSymbol": "logo",
        }])
        self.assertEqual(ix_data["symbols"], [])

        comp_out = os.path.join(self.t, "car-out")
        partial = os.path.join(self.t, "partial.plist")
        rc, _, err = run(
            "actool", cat, "--compile", comp_out,
            "--platform", "iphonesimulator", "--minimum-deployment-target", "17.0",
            "--target-device", "iphone", "--target-device", "ipad",
            "--app-icon", "AppIcon", "--output-partial-info-plist", partial,
            env=no_viraptor,
        )
        self.assertEqual(rc, 0, err)
        self.assertTrue(os.path.getsize(os.path.join(comp_out, "Assets.car")) > 0)
        pl = plistlib.loads(open(partial, "rb").read())
        self.assertIn("CFBundleIcons", pl)

    def test_xcode_template_ios_assets_without_viraptor(self):
        """Standard Xcode iOS Assets.xcassets template (empty AccentColor.colorset + unfilled or 1024x1024 AppIcon) works without viraptor/actool."""
        def make_png(w, h):
            chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
            row = b"\x00" + b"\x22\x44\x66\xff" * w
            return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(row * h)) + chunk(b"IEND", b"")

        no_viraptor = {"INIX_VIRAPTOR_ACTOOL": None}

        # Case 1: default empty AccentColor.colorset + unfilled AppIcon.appiconset (+ filled image set)
        cat1 = os.path.join(self.t, "TemplateEmpty.xcassets")
        os.makedirs(os.path.join(cat1, "AccentColor.colorset"))
        os.makedirs(os.path.join(cat1, "AppIcon.appiconset"))
        with open(os.path.join(cat1, "Contents.json"), "w") as f:
            json.dump({"info": {"author": "xcode", "version": 1}}, f)
        with open(os.path.join(cat1, "AccentColor.colorset/Contents.json"), "w") as f:
            json.dump({"colors": [{"idiom": "universal"}], "info": {"author": "xcode", "version": 1}}, f)
        with open(os.path.join(cat1, "AppIcon.appiconset/Contents.json"), "w") as f:
            json.dump({"images": [{"idiom": "universal", "platform": "ios", "size": "1024x1024"}], "info": {"author": "xcode", "version": 1}}, f)

        out1 = os.path.join(self.t, "out1")
        pp1 = os.path.join(self.t, "partial1.plist")
        rc, _, err = run(
            "actool", cat1, "--compile", out1,
            "--platform", "iphonesimulator", "--minimum-deployment-target", "17.0",
            "--target-device", "iphone", "--target-device", "ipad",
            "--app-icon", "AppIcon", "--accent-color", "AccentColor",
            "--output-partial-info-plist", pp1,
            env=no_viraptor,
        )
        self.assertEqual(rc, 0, err)
        self.assertFalse(os.path.exists(os.path.join(out1, "Assets.car")))
        self.assertEqual(plistlib.loads(open(pp1, "rb").read()), {})

        # Case 1b: add a filled image set beside unfilled AppIcon + empty AccentColor (exercises mobile_car watchcar path)
        os.makedirs(os.path.join(cat1, "Badge.imageset"))
        with open(os.path.join(cat1, "Badge.imageset/badge.png"), "wb") as f:
            f.write(make_png(16, 16))
        with open(os.path.join(cat1, "Badge.imageset/Contents.json"), "w") as f:
            json.dump({"images": [{"idiom": "universal", "scale": "1x", "filename": "badge.png"}], "info": {"author": "xcode", "version": 1}}, f)

        out1b = os.path.join(self.t, "out1b")
        pp1b = os.path.join(self.t, "partial1b.plist")
        rc, _, err = run(
            "actool", cat1, "--compile", out1b,
            "--platform", "iphonesimulator", "--minimum-deployment-target", "17.0",
            "--target-device", "iphone", "--target-device", "ipad",
            "--app-icon", "AppIcon", "--accent-color", "AccentColor",
            "--output-partial-info-plist", pp1b,
            env=no_viraptor,
        )
        self.assertEqual(rc, 0, err)
        self.assertTrue(os.path.getsize(os.path.join(out1b, "Assets.car")) > 0)
        self.assertEqual(plistlib.loads(open(pp1b, "rb").read()), {})

        # Case 2: filled single-size 1024x1024 AppIcon + empty AccentColor.colorset (exercises 608 / catalystcar._colorset path)
        cat2 = os.path.join(self.t, "TemplateSingleIcon.xcassets")
        os.makedirs(os.path.join(cat2, "AccentColor.colorset"))
        os.makedirs(os.path.join(cat2, "AppIcon.appiconset"))
        with open(os.path.join(cat2, "Contents.json"), "w") as f:
            json.dump({"info": {"author": "xcode", "version": 1}}, f)
        with open(os.path.join(cat2, "AccentColor.colorset/Contents.json"), "w") as f:
            json.dump({"colors": [{"idiom": "universal"}], "info": {"author": "xcode", "version": 1}}, f)
        with open(os.path.join(cat2, "AppIcon.appiconset/icon.png"), "wb") as f:
            f.write(make_png(1024, 1024))
        with open(os.path.join(cat2, "AppIcon.appiconset/Contents.json"), "w") as f:
            json.dump({"images": [{"idiom": "universal", "platform": "ios", "size": "1024x1024", "filename": "icon.png"}], "info": {"author": "xcode", "version": 1}}, f)

        out2 = os.path.join(self.t, "out2")
        pp2 = os.path.join(self.t, "partial2.plist")
        rc, _, err = run(
            "actool", cat2, "--compile", out2,
            "--platform", "iphonesimulator", "--minimum-deployment-target", "17.0",
            "--target-device", "iphone", "--target-device", "ipad",
            "--app-icon", "AppIcon", "--accent-color", "AccentColor",
            "--output-partial-info-plist", pp2,
            env=no_viraptor,
        )
        self.assertEqual(rc, 0, err)
        self.assertTrue(os.path.getsize(os.path.join(out2, "Assets.car")) > 0)
        pl2 = plistlib.loads(open(pp2, "rb").read())
        self.assertIn("CFBundleIcons", pl2)
        self.assertNotIn("NSAccentColorName", pl2)

        # Case 3: macOS unfilled AppIcon.appiconset + dark image set (exercises mac_car gated app_icon)
        cat3 = os.path.join(self.t, "MacTemplateDark.xcassets")
        os.makedirs(os.path.join(cat3, "AppIcon.appiconset"))
        os.makedirs(os.path.join(cat3, "Logo.imageset"))
        with open(os.path.join(cat3, "Contents.json"), "w") as f:
            json.dump({"info": {"author": "xcode", "version": 1}}, f)
        with open(os.path.join(cat3, "AppIcon.appiconset/Contents.json"), "w") as f:
            json.dump({"images": [{"idiom": "mac", "scale": "1x", "size": "16x16"}], "info": {"author": "xcode", "version": 1}}, f)
        with open(os.path.join(cat3, "Logo.imageset/light.png"), "wb") as f:
            f.write(make_png(16, 16))
        with open(os.path.join(cat3, "Logo.imageset/dark.png"), "wb") as f:
            f.write(make_png(16, 16))
        with open(os.path.join(cat3, "Logo.imageset/Contents.json"), "w") as f:
            json.dump({"images": [
                {"idiom": "universal", "scale": "1x", "filename": "light.png"},
                {"appearances": [{"appearance": "luminosity", "value": "dark"}], "idiom": "universal", "scale": "1x", "filename": "dark.png"},
            ], "info": {"author": "xcode", "version": 1}}, f)

        out3 = os.path.join(self.t, "out3")
        pp3 = os.path.join(self.t, "partial3.plist")
        rc, out3_stdout, err = run(
            "actool", cat3, "--compile", out3,
            "--platform", "macosx", "--minimum-deployment-target", "14.0",
            "--target-device", "mac",
            "--app-icon", "AppIcon",
            "--output-partial-info-plist", pp3,
            env=no_viraptor,
        )
        self.assertEqual(rc, 0, err)
        self.assertTrue(os.path.getsize(os.path.join(out3, "Assets.car")) > 0)
        self.assertFalse(os.path.exists(os.path.join(out3, "AppIcon.icns")))
        self.assertNotIn("com.apple.actool.document.warnings", out3_stdout)
        pl3 = plistlib.loads(open(pp3, "rb").read())
        self.assertNotIn("CFBundleIconName", pl3)

    # ---- strings
    def string_cases(self):
        m = {"catalog--Localizable": "examples/l10n-privacy/catalog/Localizable", "catalog-086--Substitutions": "examples/l10n-privacy/catalog-086/Substitutions"}
        for f in sorted(glob.glob(OR + "/str/*.swift")):
            n = os.path.basename(f)[:-6]; pre, _, table = n.partition("--")
            src = m.get(n) or {"tables": "examples/symbols-oracle/probe2/tables/", "probe2": "examples/symbols-oracle/probe2/", "symbols-oracle": "examples/symbols-oracle/"}[pre] + (table if n not in m else "")
            yield n, table, os.path.join(REPO, src + ".xcstrings"), f

    def test_string_files_equal_xcode(self):
        done = 0
        for n, table, src, f in self.string_cases():
            if n in ("probe2--Names2", "probe2--Order", "probe2--DupAfterSplit"): continue  # see the block and rejection tests
            with self.subTest(n):
                rc, _, err = run("xcstringstool", "generate-symbols", "--language", "swift", "--output-directory", self.t + "/" + n, src)
                if rc: self.assertIn("unsupported string symbol generation", err); continue
                self.assertEqual(read(f"{self.t}/{n}/GeneratedStringSymbols_{table}.swift"), read(f)); done += 1
        self.assertGreaterEqual(done, 10)

    def test_string_files_equal_xcode27(self):  # 4.INIX-513: every Xcode 27.0 file (examples/asset-oracle-xcode27/symbols/str), the 21 that differ from 26.0 by `nonisolated` included
        old = os.environ.get("INIX_ACTOOL_XCODE"); os.environ["INIX_ACTOOL_XCODE"] = "27"
        try:
            done = 0
            for n, table, src, f in self.string_cases():
                if n in ("probe2--Names2", "probe2--Order", "probe2--DupAfterSplit"): continue
                want = os.path.join(REPO, "examples/asset-oracle-xcode27/symbols/str", n, f"GeneratedStringSymbols_{table}.swift")
                with self.subTest(n):
                    rc, _, err = run("xcstringstool", "generate-symbols", "--language", "swift", "--output-directory", self.t + "/27" + n, src)
                    if rc: self.assertIn("unsupported string symbol generation", err); continue
                    self.assertEqual(read(f"{self.t}/27{n}/GeneratedStringSymbols_{table}.swift"), read(want)); done += 1
            self.assertGreaterEqual(done, 10)
        finally:
            if old is None: os.environ.pop("INIX_ACTOOL_XCODE")
            else: os.environ["INIX_ACTOOL_XCODE"] = old

    def test_string_blocks_equal_xcode(self):  # Names2 holds keys Xcode drops or names in ways not reproduced: every key the writer accepts must be Xcode's block, in Xcode's order
        cat = json.load(open(SO + "/probe2/Names2.xcstrings")); exp = read(OR + "/str/probe2--Names2.swift")
        keep = {}
        for k, e in cat["strings"].items():
            try: symbols.string_symbols("Names2", {"sourceLanguage": "en", "strings": {k: e}}); keep[k] = e
            except symbols.Unsupported: pass
        keep.pop("a.b.c")  # collides with the unsupported key aBC, which makes Xcode drop both
        cut = lambda t: [b.rstrip("\n").removesuffix("    }\n}").rstrip("\n") for b in t.split("        /**\n")[1:]]
        for k in ("a", "A", "x"): keep.pop(k)  # 4.INIX-513: Xcode drops a, A and x because of the keys %a and %x, whose specifiers the writer refuses
        ob = cut(symbols.string_symbols("Names2", {"sourceLanguage": "en", "strings": keep}))
        eb = cut(exp)
        self.assertGreater(len(ob), 50)
        idx = [eb.index(b) for b in ob]; self.assertEqual(idx, sorted(idx))

    def test_string_rejections(self):
        for n in ("Names2", "Order"):
            rc, _, err = run("xcstringstool", "generate-symbols", "--language", "swift", "--output-directory", self.t, os.path.join(SO, "probe2", n + ".xcstrings"))
            self.assertEqual(rc, 1); self.assertIn("unsupported string symbol generation", err)
        for key, val in (("k", "%u"), ("k", "%1$@ %1$@"), ("_k", "v")):
            with self.subTest(key=key, val=val), self.assertRaises(symbols.Unsupported):
                symbols.string_symbols("T", {"sourceLanguage": "en", "strings": {key: {"extractionState": "manual", "localizations": {"en": {"stringUnit": {"state": "translated", "value": val}}}}}})
        self.assertEqual(symbols.string_symbols("T", {"strings": {"k": {"localizations": {"en": {"stringUnit": {"value": "v"}}}}}}), "")  # nothing manual: Xcode writes an empty file


if __name__ == "__main__":
    unittest.main()
