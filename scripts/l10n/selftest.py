#!/usr/bin/env python3
"""Self-tests and negative tests for l10n.py: python3 -I scripts/l10n/selftest.py"""
import copy, json, os, plistlib, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import l10n
FX = os.path.join(HERE, "..", "..", "examples", "l10n-privacy")
cat = lambda: json.load(open(f"{FX}/catalog/Localizable.xcstrings", encoding="utf-8"))
priv = lambda n: plistlib.load(open(f"{FX}/privacy/{n}.xcprivacy", "rb"))

class Strings(unittest.TestCase):
    def test_parse_escapes_comments(self):
        t = '/* c */ // x\n"a" = "b\\n\\"q\\" \\U00e9";\nplain = v;\n'
        self.assertEqual(l10n.parse_strings(t), [("a", 'b\n"q" é'), ("plain", "v")])
    def test_roundtrip_all_encodings(self):
        d = {"k": 'say "hi"\n', "ar": "مرحبا"}
        for e in ("binary", "UTF-8", "UTF-16"):
            with tempfile.NamedTemporaryFile(suffix=".strings") as f:
                f.write(l10n.dump_strings(d, e)); f.flush(); self.assertEqual(l10n.load_strings(f.name), d, e)
        self.assertTrue(l10n.dump_strings(d).startswith(b"bplist00"))
        self.assertTrue(l10n.dump_strings(d, "UTF-16").startswith(b"\xff\xfe"))
    def test_cf_escape_rules(self):  # CFOldStylePList.c getSlashedChar: unknown escapes keep the character, lowercase u is not unicode, key; means key = key;
        self.assertEqual(l10n.parse_strings('"a" = "\\q\\u0041\\101\\\n";\nb;'), [("a", "qu0041A\n"), ("b", "b")])
    def test_fixtures_parse(self):
        for l in ("en", "fr", "ar", "ja"): self.assertIn("greeting", l10n.load_strings(f"{FX}/legacy/{l}.lproj/Localizable.strings"))
    def test_negative(self):
        for bad in ('"a" = "b"', '"a" "b";', '"a" = "unterminated;', '"a" = "\\', '/* open'):
            with self.assertRaises(l10n.L10nError, msg=bad): l10n.parse_strings(bad)
    def test_duplicate_key(self):
        with tempfile.NamedTemporaryFile("w", suffix=".strings") as f:
            f.write('"a"="1";\n"a"="2";\n'); f.flush()
            with self.assertRaises(l10n.L10nError): l10n.load_strings(f.name)

class Stringsdict(unittest.TestCase):
    def test_fixtures(self):
        for l in ("en", "fr", "ar", "ja"):
            e, w = l10n.validate_stringsdict(plistlib.load(open(f"{FX}/legacy/{l}.lproj/Localizable.stringsdict", "rb")), l)
            self.assertEqual((e, w), ([], []), l)
    def entry(self): return {"k": {"NSStringLocalizedFormatKey": "%#@v@", "v": {"NSStringFormatSpecTypeKey": "NSStringPluralRuleType", "NSStringFormatValueTypeKey": "d", "one": "a", "other": "b"}}}
    def test_bad_plural_key(self):
        d = self.entry(); d["k"]["v"]["several"] = "x"
        e, _ = l10n.validate_stringsdict(d, "en"); self.assertTrue(any("invalid plural key" in x and "several" in x for x in e), e)
    def test_missing_other_and_value_type_and_undefined_var(self):
        d = self.entry(); del d["k"]["v"]["other"]; d["k"]["v"]["NSStringFormatValueTypeKey"] = "zz"
        e, _ = l10n.validate_stringsdict(d); self.assertEqual(len(e), 2, e)
        d = self.entry(); d["k"]["NSStringLocalizedFormatKey"] = "%#@missing@"
        self.assertTrue(l10n.validate_stringsdict(d)[0])
    def test_cldr_warnings(self):
        _, w = l10n.validate_stringsdict(self.entry(), "ar"); self.assertTrue(any("zero" in x for x in w))
        d = self.entry(); d["k"]["v"]["few"] = "x"; _, w = l10n.validate_stringsdict(d, "en"); self.assertTrue(any("never selected" in x for x in w))

class Catalogue(unittest.TestCase):
    def test_compile_fixture(self):
        r = l10n.compile_xcstrings(cat())
        self.assertEqual(set(r), {"en", "fr", "ar", "ja"})
        self.assertEqual(r["en"]["strings"], {"greeting": "Hello", "open_action": "Tap to open"})
        ar = r["ar"]["stringsdict"]["items_count"]["value"]
        self.assertEqual({k for k in ar if not k.startswith("NSString")}, {"zero", "one", "two", "few", "many", "other"})
        self.assertEqual(ar["NSStringFormatValueTypeKey"], "lld")
        self.assertEqual(set(r["ja"]["stringsdict"]["items_count"]["value"]) - {"NSStringFormatSpecTypeKey", "NSStringFormatValueTypeKey"}, {"other"})
        self.assertEqual(r["en"]["stringsdict"]["open_action"]["NSStringDeviceSpecificRuleType"], {"iphone": "Tap to open", "ipad": "Tap to open (iPad)"})
        self.assertEqual(r["en"]["strings"]["open_action"], "Tap to open")  # device 'other' becomes the plain value
        for l, p in r.items(): self.assertEqual(l10n.validate_stringsdict(p["stringsdict"], l)[0], [], l)
    def test_write_binary(self):
        with tempfile.TemporaryDirectory() as d:
            l10n.write_catalogue(f"{FX}/catalog/Localizable.xcstrings", d, "Catalog")
            self.assertEqual(l10n.load_strings(f"{d}/fr.lproj/Catalog.strings")["greeting"], "Bonjour")
            self.assertTrue(open(f"{d}/ar.lproj/Catalog.strings", "rb").read().startswith(b"bplist00"))
    def test_negative(self):
        c = cat(); c["strings"]["items_count"]["localizations"]["en"]["variations"]["plural"]["several"] = {"stringUnit": {"state": "translated", "value": "x"}}
        with self.assertRaisesRegex(l10n.L10nError, "invalid plural key"): l10n.compile_xcstrings(c)
        c = cat(); del c["strings"]["items_count"]["localizations"]["en"]["variations"]["plural"]["other"]
        with self.assertRaisesRegex(l10n.L10nError, "needs 'other'"): l10n.compile_xcstrings(c)
        c = cat(); c["strings"]["open_action"]["localizations"]["en"]["variations"]["device"]["watch"] = {"stringUnit": {"state": "translated", "value": "x"}}
        with self.assertRaisesRegex(l10n.L10nError, "invalid device key"): l10n.compile_xcstrings(c)
        c = cat(); c["version"] = "9"
        with self.assertRaises(l10n.L10nError): l10n.compile_xcstrings(c)

SUBS = os.path.join(FX, "catalog-086", "Substitutions.xcstrings")

class Catalogue086(unittest.TestCase):
    """Shapes taken from byte-identical comparisons with Xcode 15.4 and 26.3 output (docs/research/inix-086-xcstrings-compare.md)."""
    def setUp(self): self.r = l10n.compile_xcstrings(json.load(open(SUBS, encoding="utf-8")))
    def test_substitutions(self):
        e = self.r["en"]["stringsdict"]["copy_files"]
        self.assertEqual(e["NSStringLocalizedFormatKey"], "Copy %#@files@ to %#@side@")
        self.assertEqual((e["files"]["NSStringFormatValueTypeKey"], e["files"]["one"], e["files"]["other"]), ("ld", "%ld file", "%ld files"))  # %arg -> %ld
        self.assertEqual((e["side"]["NSStringFormatValueTypeKey"], "other" in e["side"]), ("lu", False))  # no 'other' required
        self.assertEqual(l10n.validate_stringsdict(self.r["en"]["stringsdict"], "en", strict_other=False)[0], [])
        self.assertTrue(l10n.validate_stringsdict(self.r["en"]["stringsdict"], "en")[0])  # strict mode still wants 'other'
    def test_nested_device_plural(self):
        e = self.r["de"]["stringsdict"]["photos"]["NSStringDeviceSpecificRuleType"]
        self.assertEqual(set(e), {"iphone", "mac"})  # 'other' left the rule
        self.assertEqual(e["iphone"]["NSStringLocalizedFormatKey"], "%#@value@")
        self.assertEqual(e["iphone"]["value"]["zero"], "keine Fotos"); self.assertEqual(e["iphone"]["value"]["NSStringFormatValueTypeKey"], "lld")
        self.assertEqual(self.r["de"]["strings"]["photos"], "%lld Fotos")
        self.assertEqual(l10n.validate_stringsdict(self.r["de"]["stringsdict"], "de", strict_other=False)[0], [])
    def test_emission_rules(self):
        self.assertNotIn("untouched", self.r["en"]["strings"]); self.assertEqual(self.r["en"]["strings"], {})  # nothing for entries without localisations
        self.assertNotIn("pending", self.r["en"]["strings"])  # source-language 'new' is dropped
        self.assertEqual(self.r["de"]["strings"]["pending"], "Pending")  # non-source 'new' with a value is kept
    def test_xml16_bytes(self):
        b = l10n.dump_strings({"b": "x", "a": "y&z"}, "xml16")
        self.assertTrue(b.startswith(b"\xff\xfe<\x00?\x00x\x00m\x00l\x00"))
        t = b.decode("utf-16")
        self.assertTrue(t.startswith('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC') and t.endswith("</dict>\n</plist>\n"))
        self.assertLess(t.index("<key>a</key>"), t.index("<key>b</key>"))  # keys are sorted
        self.assertIn("y&amp;z", t)
    def test_xml16_roundtrip_and_cli(self):
        with tempfile.TemporaryDirectory() as d:
            w = l10n.write_catalogue(SUBS, d, "T", "xml16")
            self.assertEqual(len(w), 3)
            self.assertEqual(l10n.load_strings(f"{d}/de.lproj/T.strings"), self.r["de"]["strings"])
    def test_negative(self):
        c = json.load(open(SUBS)); c["strings"]["copy_files"]["localizations"]["en"]["substitutions"]["ghost"] = c["strings"]["copy_files"]["localizations"]["en"]["substitutions"]["side"]
        with self.assertRaisesRegex(l10n.L10nError, "not referenced"): l10n.compile_xcstrings(c)
        c = json.load(open(SUBS)); c["strings"]["copy_files"]["localizations"]["en"]["substitutions"]["side"]["formatSpecifier"] = "@"
        with self.assertRaisesRegex(l10n.L10nError, "not numeric"): l10n.compile_xcstrings(c)
        c = json.load(open(SUBS)); del c["strings"]["photos"]["localizations"]["de"]["variations"]["device"]["other"]
        with self.assertRaisesRegex(l10n.L10nError, "needs 'other'"): l10n.compile_xcstrings(c)
        c = json.load(open(SUBS)); c["strings"]["photos"]["localizations"]["de"]["variations"]["device"]["mac"] = {"variations": {"device": {}}}
        with self.assertRaisesRegex(l10n.L10nError, "unsupported nested"): l10n.compile_xcstrings(c)

GT = os.environ.get("L10N_GROUND_TRUTH")  # downloads/inix-086 with the Xcode-built apps and their source catalogues (see the research note)
@unittest.skipUnless(GT and os.path.isdir(GT), "set L10N_GROUND_TRUTH to the INIX-086 download directory for the byte comparison")
class XcodeGroundTruth(unittest.TestCase):
    def test_byte_equal_to_xcode(self):
        import compare_ground_truth as g
        for smp in g.SAMPLES:
            r = g.compare(GT, smp)
            self.assertTrue(r["files"], smp[0])
            for f, v in r["files"].items(): self.assertTrue(v["equal"], f"{smp[0]} {f}")
    def test_xcode_16_4_known_difference(self):  # manual entries with only other languages: no source key = key before Xcode 26.5
        import compare_ground_truth as g
        r = g.compare(GT, g.KNOWN_DIFFERENT[0])["files"]
        self.assertFalse(r["en.lproj/Localizable.strings"]["equal"]); self.assertTrue(r["de.lproj/Localizable.strings"]["equal"])

class Privacy(unittest.TestCase):
    def test_fixtures_valid(self):
        for n in ("app", "dep"): self.assertEqual(l10n.validate_privacy(priv(n))[0], [], n)
    def test_aggregate(self):
        g = l10n.aggregate_privacy([priv("app"), priv("dep")])
        self.assertTrue(g["NSPrivacyTracking"]); self.assertEqual(g["NSPrivacyTrackingDomains"], ["tracker.example.com"])
        loc, = g["NSPrivacyCollectedDataTypes"]
        self.assertTrue(loc["NSPrivacyCollectedDataTypeLinked"] and loc["NSPrivacyCollectedDataTypeTracking"])
        self.assertEqual(loc["NSPrivacyCollectedDataTypePurposes"], ["NSPrivacyCollectedDataTypePurposeAnalytics", "NSPrivacyCollectedDataTypePurposeAppFunctionality"])
        apis = {a["NSPrivacyAccessedAPIType"]: a["NSPrivacyAccessedAPITypeReasons"] for a in g["NSPrivacyAccessedAPITypes"]}
        self.assertEqual(apis, {"NSPrivacyAccessedAPICategoryFileTimestamp": ["C617.1"], "NSPrivacyAccessedAPICategoryUserDefaults": ["1C8F.1", "CA92.1"]})
        self.assertEqual(l10n.validate_privacy(g)[0], [])
    def test_negative(self):
        d = priv("app"); d["NSPrivacyAccessedAPITypes"][0]["NSPrivacyAccessedAPITypeReasons"] = ["ZZZZ.9"]
        self.assertTrue(any("not valid" in e for e in l10n.validate_privacy(d)[0]))
        d = priv("app"); d["NSPrivacyTracking"] = "yes"; d["Extra"] = 1; d["NSPrivacyTrackingDomains"] = ["https://x.example"]
        self.assertEqual(len(l10n.validate_privacy(d)[0]), 3)
        d = priv("app"); del d["NSPrivacyCollectedDataTypes"][0]["NSPrivacyCollectedDataTypePurposes"]
        self.assertTrue(l10n.validate_privacy(d)[0])
        with tempfile.NamedTemporaryFile("wb", suffix=".xcprivacy") as f:
            f.write(b"<plist><dict><key>NSPrivacyTracking</key>"); f.flush()
            with self.assertRaisesRegex(l10n.L10nError, "not a property list"): l10n.load_privacy(f.name)
        self.assertTrue(l10n.validate_privacy(["x"])[0])

class Usage(unittest.TestCase):
    def test_missing_and_present(self):
        info = {"NSCameraUsageDescription": "Because."}
        errs = l10n.check_usage(info, [f"{FX}/src"]); self.assertEqual(len(errs), 1); self.assertIn("CLLocationManager", errs[0])
        info["NSLocationWhenInUseUsageDescription"] = "Because."; self.assertEqual(l10n.check_usage(info, [f"{FX}/src"]), [])
        info["NSCameraUsageDescription"] = "  "; self.assertEqual(len(l10n.check_usage(info, [f"{FX}/src"])), 1)  # blank counts as missing
    def test_cli_exit_codes(self):
        self.assertEqual(l10n.main(["stringsdict", f"{FX}/legacy/ar.lproj/Localizable.stringsdict", "--locale", "ar"]), 0)
        self.assertEqual(l10n.main(["stringsdict", f"{FX}/privacy/app.xcprivacy", "--locale", "ar"]), 1)

if __name__ == "__main__": unittest.main(verbosity=1)
