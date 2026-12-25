#!/usr/bin/env python3 -I
"""Offline self-test for the 5.INIX-025 validators (no SDK, no Swift): python3 -I scripts/ui-probes/selftest.py"""
import copy, json, os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import assert_app, validate_keys  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(HERE))
CAT = json.load(open(f"{ROOT}/examples/ui-probes/resources/Localizable.xcstrings", encoding="utf-8"))
KEYS = validate_keys.used_keys(f"{ROOT}/examples/ui-probes/probes")


class Keys(unittest.TestCase):
    def want(self, cat, text):
        errs = validate_keys.validate(cat, KEYS)
        self.assertTrue(any(text in e for e in errs), errs)

    def test_committed_catalogue_is_clean(self):
        self.assertEqual(validate_keys.validate(CAT, KEYS), [])

    def test_interpolation_becomes_format_specifier(self):
        self.assertIn("probe.items %lld", KEYS)

    def test_missing_key(self):
        c = copy.deepcopy(CAT); del c["strings"]["probe.greeting"]
        self.want(c, "key 'probe.greeting' used in")

    def test_missing_locale(self):
        c = copy.deepcopy(CAT); del c["strings"]["probe.title"]["localizations"]["ar"]
        self.want(c, "has no ar localisation")

    def test_missing_plural_form(self):
        c = copy.deepcopy(CAT); del c["strings"]["probe.items %lld"]["localizations"]["ar"]["variations"]["plural"]["few"]
        self.want(c, "plural categories")

    def test_untranslated_value(self):
        c = copy.deepcopy(CAT); c["strings"]["probe.title"]["localizations"]["fr"]["stringUnit"]["state"] = "new"
        self.want(c, "not translated")

    def test_unused_catalogue_key(self):
        c = copy.deepcopy(CAT); c["strings"]["probe.orphan"] = copy.deepcopy(c["strings"]["probe.title"])
        self.want(c, "not used by any probe")


class Info(unittest.TestCase):
    GOOD = {"CFBundleDevelopmentRegion": "en", "CFBundleSupportedPlatforms": ["iPhoneOS"], "CFBundleLocalizations": ["ar", "en", "fr", "ja"]}

    def test_good(self):
        self.assertTrue(all(assert_app.check_info(self.GOOD, "ios", True).values()))

    def bad(self, **kw):
        i = dict(self.GOOD, **kw)
        self.assertFalse(all(assert_app.check_info(i, "ios", True).values()), kw)

    def test_mutants(self):
        self.bad(UIUserInterfaceStyle="Light")
        self.bad(CFBundleDevelopmentRegion="fr")
        self.bad(CFBundleLocalizations=["en"])
        self.bad(CFBundleSupportedPlatforms=["AppleTVOS"])


if __name__ == "__main__":
    unittest.main()
