#!/usr/bin/env python3
"""Deterministic offline Linux regression tests for actool parity items (mo-7tz9pq).

Covers:
  1. heic_stickers: .xcstickers (committed fixture + synthetic HEIC passthrough),
     HEIC .imageset compilation via unicar with a deterministic decoder stub,
     HEIC .dataset UTI inference (public.heic), and invalid HEIC refusal.
  2. actool_vector: committed PDF/SVG fixtures (including preserved vectors and
     dark variants), strict-mode acceptance of exact straight-edged vectors,
     strict-mode refusal of curves, and refusal of unsupported text/filter/CMYK.
  3. actool_icons: committed iOS app icon fixtures (Single, Legacy, DarkTinted),
     iOS 7.0+ launch image compilation (sorted UILaunchImages, missing Retina
     4-inch warning, wrong-size warning, deprecation warning), and iOS 6 legacy
     launch image compilation (UILaunchImageFile).

Offline, Python 3 standard library only:
  python3 -I scripts/assets/selftest_actool_parity.py
"""
import json
import os
import plistlib
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from unittest import mock

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.realpath(os.path.join(HERE, "..", ".."))
ACTOOL = os.path.join(ROOT, "scripts", "swiftbuild", "standins", "actool.py")
FX = os.path.join(ROOT, "examples", "asset-fixtures")

if HERE not in sys.path:
    sys.path.insert(0, HERE)

import car as carmod  # noqa: E402
import heicfile  # noqa: E402
import unicar  # noqa: E402
import watchcar  # noqa: E402


def _solid_png(w, h, rgba=(10, 80, 160, 255)):
    """Build a valid 8-bit RGBA PNG of exact pixel dimensions."""
    row = b"\x00" + bytes(rgba) * w
    raw = row * h

    def chunk(ctype, data):
        return (
            struct.pack(">I", len(data))
            + ctype
            + data
            + struct.pack(">I", zlib.crc32(ctype + data) & 0xFFFFFFFF)
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 1))
        + chunk(b"IEND", b"")
    )


def _run_actool(*args, strict=False):
    env = dict(os.environ)
    env["INIX_VIRAPTOR_ACTOOL"] = ""
    if strict:
        env["INIX_ACTOOL_STRICT"] = "1"
    else:
        env.pop("INIX_ACTOOL_STRICT", None)
    r = subprocess.run(
        [sys.executable, "-I", ACTOOL, *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    return r.returncode, r.stdout, r.stderr


def _write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f)


def _write_bytes(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def _read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def _read_plist(path):
    with open(path, "rb") as f:
        return plistlib.load(f)


def _make_pdf(ops, width=8, height=8):
    stream = ops.encode("ascii")
    return (
        f"%PDF-1.4\n"
        f"1 0 obj\n<</Type/Catalog/Pages 2 0 R>>\nendobj\n"
        f"2 0 obj\n<</Type/Pages/Kids[3 0 R]/Count 1>>\nendobj\n"
        f"3 0 obj\n<</Type/Page/Parent 2 0 R/MediaBox[0 0 {width} {height}]/Contents 4 0 R>>\nendobj\n"
        f"4 0 obj\n<</Length {len(stream)}>>\nstream\n"
    ).encode("ascii") + stream + b"\nendstream\nendobj\ntrailer\n<</Root 1 0 R>>\n"


def _make_svg(body, width=8, height=8):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">{body}</svg>'
    ).encode("utf-8")


INFO = {"author": "xcode", "version": 1}


class ActoolParityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="inix-actool-parity-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _subset_ios_cat(self, name, dest_name=None):
        cat = os.path.join(self.tmp, dest_name or f"{name}.xcassets")
        os.makedirs(cat, exist_ok=True)
        _write_json(os.path.join(cat, "Contents.json"), {"info": INFO})
        shutil.copytree(
            os.path.join(FX, "ios.xcassets", name),
            os.path.join(cat, name),
        )
        return cat

    # ---- 1. heic_stickers ----

    def test_stickers_fixture_iphoneos_and_simulator(self):
        fixture = os.path.join(FX, "stickers.xcstickers")
        for plat in ("iphoneos", "iphonesimulator"):
            out = os.path.join(self.tmp, f"stickers-{plat}")
            pp = os.path.join(self.tmp, f"stickers-{plat}.plist")
            rc, so, err = _run_actool(
                fixture,
                "--compile", out,
                "--platform", plat,
                "--output-partial-info-plist", pp,
            )
            self.assertEqual(rc, 0, f"{plat}: {err}")
            self.assertTrue(os.path.isfile(os.path.join(out, "Sticker Pack.stickerpack", "Info.plist")))
            self.assertTrue(os.path.isfile(os.path.join(out, "Sticker Pack.stickerpack", "a.png")))
            self.assertEqual(_read_plist(pp)["NSStickerPacks"], ["Sticker-Pack"])
            self.assertIn("/* com.apple.actool.compilation-results */", so)

    def test_stickers_heic_lossless_passthrough(self):
        cat = os.path.join(self.tmp, "HeicStickers.xcstickers")
        pack = os.path.join(cat, "Photos.stickerpack")
        st = os.path.join(pack, "sunset.sticker")
        heic_bytes = heicfile.make_synthetic_heic(240, 240, brand=b"heic", has_alpha=True)
        _write_json(os.path.join(cat, "Contents.json"), {"info": INFO})
        _write_json(
            os.path.join(pack, "Contents.json"),
            {"info": INFO, "properties": {"grid-size": "small"}, "stickers": [{"filename": "sunset.sticker"}]},
        )
        _write_json(
            os.path.join(st, "Contents.json"),
            {"info": INFO, "properties": {"filename": "sunset.heic", "accessibility-label": "Sunset"}},
        )
        _write_bytes(os.path.join(st, "sunset.heic"), heic_bytes)

        out = os.path.join(self.tmp, "heic-stickers-out")
        pp = os.path.join(self.tmp, "heic-stickers.plist")
        rc, _, err = _run_actool(
            cat,
            "--compile", out,
            "--platform", "iphoneos",
            "--sticker-pack-identifier-prefix", "com.example.",
            "--output-partial-info-plist", pp,
        )
        self.assertEqual(rc, 0, err)
        self.assertEqual(_read_bytes(os.path.join(out, "Photos.stickerpack", "sunset.heic")), heic_bytes)
        self.assertEqual(_read_plist(pp)["NSStickerPacks"], ["com.example.Photos"])
        pack_plist = _read_plist(os.path.join(out, "Photos.stickerpack", "Info.plist"))
        self.assertEqual(pack_plist["CFBundleIdentifier"], "com.example.Photos")
        self.assertEqual(pack_plist["CFBundleDisplayName"], "Photos")

    def test_heic_imageset_with_decoder_stub_and_corrupt_refusal(self):
        cat = os.path.join(self.tmp, "HeicImg.xcassets")
        imgdir = os.path.join(cat, "Photo.imageset")
        heic_bytes = heicfile.make_synthetic_heic(4, 4, brand=b"heic")
        _write_json(os.path.join(cat, "Contents.json"), {"info": INFO})
        _write_json(
            os.path.join(imgdir, "Contents.json"),
            {"info": INFO, "images": [{"idiom": "universal", "filename": "p.heic", "scale": "1x"}]},
        )
        _write_bytes(os.path.join(imgdir, "p.heic"), heic_bytes)

        def fake_decode(data, path):
            heicfile.heic_size(data, path)
            px = watchcar.Rgba(bytes((20, 40, 200, 255)) * 16)
            px.gray = False
            px.alpha = False
            px.turn = 1
            return 4, 4, px

        with mock.patch.object(heicfile, "decode_rgba", side_effect=fake_decode):
            car_bytes, partial, _ = unicar.compile_catalogues([cat], "15.0", "iphoneos")
        self.assertIsNotNone(car_bytes)
        parsed = carmod.parse(car_bytes)
        self.assertIn("Photo", parsed["facets"])
        self.assertGreaterEqual(len(parsed["renditions"]), 1)
        self.assertEqual(partial, {})

        # Truncated/invalid HEIC container must raise CarError cleanly.
        _write_bytes(os.path.join(imgdir, "p.heic"), b"not-a-valid-heic")
        with self.assertRaises(unicar.CarError):
            unicar.compile_catalogues([cat], "15.0", "iphoneos")

    def test_heic_dataset_uti_inference(self):
        cat = os.path.join(self.tmp, "HeicData.xcassets")
        dsdir = os.path.join(cat, "RawHeic.dataset")
        heic_bytes = heicfile.make_synthetic_heic(8, 8, brand=b"heic")
        _write_json(os.path.join(cat, "Contents.json"), {"info": INFO})
        _write_json(
            os.path.join(dsdir, "Contents.json"),
            {"info": INFO, "data": [{"idiom": "universal", "filename": "clip.heic"}]},
        )
        _write_bytes(os.path.join(dsdir, "clip.heic"), heic_bytes)

        car_bytes, _, got = unicar.compile_catalogues([cat], "15.0", "iphoneos")
        self.assertIsNotNone(car_bytes)
        self.assertIn("RawHeic", carmod.parse(car_bytes)["facets"])
        self.assertIn(b"public.heic", car_bytes)
        self.assertTrue(any("public.heic" in msg for _, msg in got.doubts()))

    # ---- 2. actool_vector ----

    def test_vector_fixtures_compile_with_expected_containers(self):
        cases = (
            ("Vector-PDF.imageset", b" FDP"),
            ("Vector-PDF-Preserve.imageset", b" FDP"),
            ("Vector-SVG.imageset", b" GVS"),
            ("Vector-SVG-Dark.imageset", b" GVS"),
        )
        for name, expected_tag in cases:
            with self.subTest(fixture=name):
                cat = self._subset_ios_cat(name)
                out = os.path.join(self.tmp, f"out-{name}")
                rc, _, err = _run_actool(
                    cat,
                    "--compile", out,
                    "--platform", "iphoneos",
                    "--minimum-deployment-target", "15.0",
                )
                self.assertEqual(rc, 0, err)
                car_bytes = _read_bytes(os.path.join(out, "Assets.car"))
                parsed = carmod.parse(car_bytes)
                self.assertIn(name.split(".", 1)[0], parsed["facets"])
                self.assertIn(expected_tag, car_bytes)

    def test_vector_strict_mode_exact_vs_curved(self):
        # Exact straight-edged SVG succeeds in strict mode.
        exact_cat = os.path.join(self.tmp, "ExactSvg.xcassets")
        exact_dir = os.path.join(exact_cat, "Box.imageset")
        _write_json(os.path.join(exact_cat, "Contents.json"), {"info": INFO})
        _write_json(
            os.path.join(exact_dir, "Contents.json"),
            {
                "info": INFO,
                "images": [{"idiom": "universal", "filename": "box.svg"}],
                "properties": {"preserves-vector-representation": True},
            },
        )
        _write_bytes(os.path.join(exact_dir, "box.svg"), _make_svg('<rect x="1" y="1" width="6" height="6" fill="#224488"/>'))
        out_ok = os.path.join(self.tmp, "exact-svg-out")
        rc, _, err = _run_actool(exact_cat, "--compile", out_ok, "--platform", "iphoneos", strict=True)
        self.assertEqual(rc, 0, err)
        self.assertTrue(os.path.isfile(os.path.join(out_ok, "Assets.car")))

        # Slanted/curved SVG is noted in normal mode and refused in strict mode.
        curve_cat = os.path.join(self.tmp, "CurveSvg.xcassets")
        curve_dir = os.path.join(curve_cat, "Slope.imageset")
        _write_json(os.path.join(curve_cat, "Contents.json"), {"info": INFO})
        _write_json(
            os.path.join(curve_dir, "Contents.json"),
            {"info": INFO, "images": [{"idiom": "universal", "filename": "slope.svg"}]},
        )
        _write_bytes(os.path.join(curve_dir, "slope.svg"), _make_svg('<path d="M1 1L7 2L3 7Z" fill="#000000"/>'))
        out_norm = os.path.join(self.tmp, "curve-svg-norm")
        rc, _, err = _run_actool(curve_cat, "--compile", out_norm, "--platform", "iphoneos", strict=False)
        self.assertEqual(rc, 0, err)
        self.assertIn("single pixels", err)
        self.assertTrue(os.path.isfile(os.path.join(out_norm, "Assets.car")))

        out_strict = os.path.join(self.tmp, "curve-svg-strict")
        rc, _, err = _run_actool(curve_cat, "--compile", out_strict, "--platform", "iphoneos", strict=True)
        self.assertEqual(rc, 1)
        self.assertIn("INIX_ACTOOL_STRICT=1", err)
        self.assertFalse(os.path.exists(os.path.join(out_strict, "Assets.car")))

    def test_vector_unsupported_constructs_refused(self):
        # Features implemented on Linux compile in non-strict mode and are refused in strict mode.
        noted_cases = (
            ("svg-text", "a.svg", _make_svg('<text x="0" y="7" font-size="7">Hi</text>'), "single pixels"),
            ("svg-filter", "a.svg", _make_svg('<defs><filter id="f"><feGaussianBlur stdDeviation="1"/></filter></defs><rect width="4" height="4" filter="url(#f)"/>'), "single pixels"),
            ("pdf-text", "a.pdf", _make_pdf("BT /F1 12 Tf (a) Tj ET"), "built-in glyph outlines"),
            ("pdf-cmyk", "a.pdf", _make_pdf("1 0 0 0 k 0 0 4 4 re f"), "CMYK"),
        )
        for tag, fn, data, needle in noted_cases:
            with self.subTest(case=tag):
                cat = os.path.join(self.tmp, f"{tag}.xcassets")
                img = os.path.join(cat, "Note.imageset")
                _write_json(os.path.join(cat, "Contents.json"), {"info": INFO})
                _write_json(os.path.join(img, "Contents.json"), {"info": INFO, "images": [{"idiom": "universal", "filename": fn}]})
                _write_bytes(os.path.join(img, fn), data)
                out_norm = os.path.join(self.tmp, f"out-{tag}-norm")
                rc, _, err = _run_actool(cat, "--compile", out_norm, "--platform", "iphoneos", strict=False)
                self.assertEqual(rc, 0, err)
                self.assertIn(needle, err)
                self.assertTrue(os.path.isfile(os.path.join(out_norm, "Assets.car")))

                out_strict = os.path.join(self.tmp, f"out-{tag}-strict")
                rc, _, err = _run_actool(cat, "--compile", out_strict, "--platform", "iphoneos", strict=True)
                self.assertEqual(rc, 1)
                self.assertIn("INIX_ACTOOL_STRICT=1", err)
                self.assertFalse(os.path.exists(os.path.join(out_strict, "Assets.car")))

        # Missing filters and unimplemented filter primitives are still refused.
        bad_cases = (
            ("svg-filter-missing", "a.svg", _make_svg('<rect width="4" height="4" filter="url(#f)"/>'), "filter"),
            ("svg-filter-unimpl", "a.svg", _make_svg('<defs><filter id="f"><feTurbulence baseFrequency="0.05"/></filter></defs><rect width="4" height="4" filter="url(#f)"/>'), "feTurbulence"),
        )
        for tag, fn, data, needle in bad_cases:
            with self.subTest(case=tag):
                cat = os.path.join(self.tmp, f"{tag}.xcassets")
                img = os.path.join(cat, "Bad.imageset")
                _write_json(os.path.join(cat, "Contents.json"), {"info": INFO})
                _write_json(os.path.join(img, "Contents.json"), {"info": INFO, "images": [{"idiom": "universal", "filename": fn}]})
                _write_bytes(os.path.join(img, fn), data)
                out = os.path.join(self.tmp, f"out-{tag}")
                rc, _, err = _run_actool(cat, "--compile", out, "--platform", "iphoneos")
                self.assertEqual(rc, 1)
                self.assertIn(needle, err)
                self.assertFalse(os.path.exists(os.path.join(out, "Assets.car")))

    # ---- 3. actool_icons ----

    def test_appicon_fixtures_compile_with_loose_pngs_and_plist(self):
        for name in ("AppIcon-Single.appiconset", "AppIcon-Legacy.appiconset", "AppIcon-DarkTinted.appiconset"):
            with self.subTest(fixture=name):
                stem = name[: -len(".appiconset")]
                cat = self._subset_ios_cat(name)
                out = os.path.join(self.tmp, f"out-{stem}")
                pp = os.path.join(self.tmp, f"pp-{stem}.plist")
                rc, _, err = _run_actool(
                    cat,
                    "--compile", out,
                    "--platform", "iphoneos",
                    "--minimum-deployment-target", "15.0",
                    "--app-icon", stem,
                    "--output-partial-info-plist", pp,
                )
                self.assertEqual(rc, 0, err)
                self.assertTrue(os.path.isfile(os.path.join(out, "Assets.car")))
                self.assertTrue(os.path.isfile(os.path.join(out, f"{stem}60x60@2x.png")))
                self.assertTrue(os.path.isfile(os.path.join(out, f"{stem}76x76@2x~ipad.png")))
                plist = _read_plist(pp)
                self.assertEqual(plist["CFBundleIcons"]["CFBundlePrimaryIcon"]["CFBundleIconName"], stem)

    def test_ios7_launchimage_compilation_and_warnings(self):
        cat = os.path.join(self.tmp, "Launch7.xcassets")
        li = os.path.join(cat, "LaunchImage.launchimage")
        _write_json(os.path.join(cat, "Contents.json"), {"info": INFO})
        _write_bytes(os.path.join(li, "r4.png"), _solid_png(640, 1136))
        _write_bytes(os.path.join(li, "ipad.png"), _solid_png(768, 1024))
        _write_bytes(os.path.join(li, "bad.png"), _solid_png(100, 100))
        _write_json(
            os.path.join(li, "Contents.json"),
            {
                "info": INFO,
                "images": [
                    {
                        "idiom": "iphone",
                        "subtype": "retina4",
                        "orientation": "portrait",
                        "extent": "full-screen",
                        "scale": "2x",
                        "minimum-system-version": "7.0",
                        "filename": "r4.png",
                    },
                    {
                        "idiom": "ipad",
                        "orientation": "portrait",
                        "extent": "full-screen",
                        "scale": "1x",
                        "minimum-system-version": "7.0",
                        "filename": "ipad.png",
                    },
                    {
                        "idiom": "iphone",
                        "subtype": "667h",
                        "orientation": "portrait",
                        "extent": "full-screen",
                        "scale": "2x",
                        "minimum-system-version": "8.0",
                        "filename": "bad.png",
                    },
                ],
            },
        )
        out = os.path.join(self.tmp, "launch7-out")
        pp = os.path.join(self.tmp, "launch7.plist")
        rc, so, err = _run_actool(
            cat,
            "--compile", out,
            "--platform", "iphonesimulator",
            "--minimum-deployment-target", "15.0",
            "--launch-image", "LaunchImage",
            "--output-partial-info-plist", pp,
        )
        self.assertEqual(rc, 0, err)
        self.assertTrue(os.path.isfile(os.path.join(out, "LaunchImage-700-568h@2x.png")))
        self.assertTrue(os.path.isfile(os.path.join(out, "LaunchImage-700-Portrait~ipad.png")))
        self.assertIn("Launch images are deprecated in iOS 13.0", so)
        self.assertNotIn("Retina (4-inch) launch image for iOS 7.0 and later is required", so)
        self.assertIn("bad.png is 100x100 but should be 750x1334", so)
        entries = _read_plist(pp)["UILaunchImages"]
        self.assertEqual(len(entries), 2)
        self.assertEqual({e["UILaunchImageName"] for e in entries}, {"LaunchImage-700-568h", "LaunchImage-700-Portrait"})

    def test_ios7_launchimage_missing_retina4_warns(self):
        cat = os.path.join(self.tmp, "LaunchNoR4.xcassets")
        li = os.path.join(cat, "LaunchImage.launchimage")
        _write_json(os.path.join(cat, "Contents.json"), {"info": INFO})
        _write_bytes(os.path.join(li, "p8.png"), _solid_png(750, 1334))
        _write_json(
            os.path.join(li, "Contents.json"),
            {
                "info": INFO,
                "images": [
                    {
                        "idiom": "iphone",
                        "subtype": "667h",
                        "orientation": "portrait",
                        "extent": "full-screen",
                        "scale": "2x",
                        "minimum-system-version": "8.0",
                        "filename": "p8.png",
                    },
                ],
            },
        )
        out = os.path.join(self.tmp, "launch-nor4-out")
        pp = os.path.join(self.tmp, "launch-nor4.plist")
        rc, so, err = _run_actool(
            cat,
            "--compile", out,
            "--platform", "iphonesimulator",
            "--minimum-deployment-target", "15.0",
            "--launch-image", "LaunchImage",
            "--output-partial-info-plist", pp,
        )
        self.assertEqual(rc, 0, err)
        self.assertIn("An iPhone Retina (4-inch) launch image for iOS 7.0 and later is required.", so)
        self.assertTrue(os.path.isfile(os.path.join(out, "LaunchImage-800-667h@2x.png")))

    def test_ios6_legacy_launchimage(self):
        cat = os.path.join(self.tmp, "Launch6.xcassets")
        li = os.path.join(cat, "LegacyLaunch.launchimage")
        png_data = _solid_png(640, 960)
        _write_json(os.path.join(cat, "Contents.json"), {"info": INFO})
        _write_bytes(os.path.join(li, "legacy.png"), png_data)
        _write_json(
            os.path.join(li, "Contents.json"),
            {
                "info": INFO,
                "images": [
                    {
                        "idiom": "iphone",
                        "orientation": "portrait",
                        "extent": "full-screen",
                        "scale": "2x",
                        "filename": "legacy.png",
                    },
                ],
            },
        )
        out = os.path.join(self.tmp, "launch6-out")
        pp = os.path.join(self.tmp, "launch6.plist")
        rc, so, err = _run_actool(
            cat,
            "--compile", out,
            "--platform", "iphonesimulator",
            "--minimum-deployment-target", "12.0",
            "--launch-image", "LegacyLaunch",
            "--output-partial-info-plist", pp,
        )
        self.assertEqual(rc, 0, err)
        self.assertEqual(_read_bytes(os.path.join(out, "LegacyLaunch@2x.png")), png_data)
        self.assertEqual(_read_plist(pp)["UILaunchImageFile"], "LegacyLaunch")
        self.assertIn("Launch images are deprecated in iOS 13.0", so)

    def test_xcode_27_3_stamp_and_colorset(self):
        orig_xcode, orig_rel = watchcar.XCODE, watchcar.RELEASE
        try:
            watchcar.set_xcode(27)
            watchcar.set_release("27.3")
            self.assertEqual(
                watchcar.x27_author(),
                "Xcode 27.3 (27C47) via AssetCatalogAgent-AssetRuntime",
            )
            hdr = bytearray(256)
            meta = bytearray(1024)
            watchcar.stamp(hdr, meta, 969, "old", "old", "old")
            self.assertEqual(struct.unpack_from("<I", hdr, 4)[0], 1011)
            self.assertIn(b"PROJECT:CoreUI-1011.5 [LAR]", hdr[20:148])
            self.assertIn(b"Xcode 27.3 (27C47) via AssetCatalogAgent-AssetRuntime", hdr[148:256])
            self.assertIn(b"PROJECT:CoreThemeDefinition-664 [LAR] [IIO-2851.2.5][LAR] AppleJPEG[1][32]  CMPhoto[1][225]] [IR-120(hw)]", meta[772:])
        finally:
            watchcar.set_xcode(orig_xcode)
            watchcar.set_release(orig_rel)

        cat = os.path.join(self.tmp, "Fixture.xcassets")
        _write_json(os.path.join(cat, "Contents.json"), {"info": INFO})
        _write_json(
            os.path.join(cat, "Colors.colorset", "Contents.json"),
            {
                "colors": [
                    {
                        "idiom": "universal",
                        "color": {
                            "color-space": "srgb",
                            "components": {"alpha": "1.0", "blue": "0.5", "green": "0.5", "red": "0.5"},
                        },
                    }
                ],
                "info": INFO,
            },
        )
        out = os.path.join(self.tmp, "maccar-27-3-out")
        os.makedirs(out, exist_ok=True)
        env = dict(os.environ, INIX_ACTOOL_XCODE="27", INIX_ACTOOL_XCODE_RELEASE="27.3")
        r = subprocess.run(
            [
                sys.executable, "-I", os.path.join(HERE, "maccar.py"),
                cat, "--compile", out, "--minimum-deployment-target", "14.0",
            ],
            capture_output=True, text=True, env=env,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        import hashlib
        car_bytes = _read_bytes(os.path.join(out, "Assets.car"))
        h = hashlib.sha256()
        h.update(b"Assets.car\x00")
        h.update(car_bytes)
        self.assertEqual(
            h.hexdigest(),
            "0443cf048e6de3cc56949e92c0267527393a706c2ff70f31f22e2217fc9269bd",
        )


if __name__ == "__main__":
    unittest.main(verbosity=1)
