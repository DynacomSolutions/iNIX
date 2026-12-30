#!/usr/bin/env python3
"""Offline self-test of the AppKit XIB encoder: python3 -I scripts/ib/selftest_mac.py
Compares the SHA-256 digest of our nib for every document of examples/ib-fixtures/mac-hmukin with the digest that ibtool wrote (mac_record.json)."""
import hashlib, json, os, sys, unittest
import xml.etree.ElementTree as ET
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import appkit, gen_fixtures_mac as gen
FX = gen.OUT


def parse(name=None, text=None):
    return ET.parse(os.path.join(FX, name + ".xib")).getroot() if text is None else ET.fromstring(text)


def build(root):
    return appkit.compile_xib(root, "IBFixtures", "14.0", solved=True)


def digest(b):
    return hashlib.sha256(b).hexdigest()


with open(os.path.join(HERE, "mac_record.json")) as _f: REC = json.load(_f)["documents"]


class Equal(unittest.TestCase):
    def test_every_document_has_ibtools_digest(self):
        self.assertEqual(sorted(REC), sorted(f[:-4] for f in os.listdir(FX) if f.endswith(".xib")))
        for n, want in REC.items():
            with self.subTest(n): self.assertEqual(digest(build(parse(n))), want)

    def test_fixtures_are_what_the_generator_writes(self):
        for n, make in gen.DOCS.items():
            with open(os.path.join(FX, n + ".xib"), encoding="utf-8") as f: self.assertEqual(f.read(), make(), n)


class Sensitive(unittest.TestCase):
    """The comparison must be able to fail."""
    def test_one_byte_changes_digest(self):
        b = bytearray(build(parse("Bare"))); b[-1] ^= 1
        self.assertNotEqual(digest(bytes(b)), REC["Bare"])

    def test_one_attribute_changes_digest(self):
        r = parse("ByteCountFormatters"); r.find(".//byteCountFormatter[@countStyle='file']").set("countStyle", "memory")
        self.assertNotEqual(digest(build(r)), REC["ByteCountFormatters"])

    def test_one_title_changes_digest(self):
        r = parse("Bare"); r.find(".//textFieldCell").set("title", "x")
        self.assertNotEqual(digest(build(r)), REC["Bare"])


class Rounds(unittest.TestCase):
    """What rounds 2 and 3 added: each fixture names one of text view texts, attributed menu titles, named fonts and colours, matrix, popover, page controller, loose menu items, window appearance, content border, switch, circular slider, level, path, tab, secure, search, combo, disabled table, scroll find bar and box titles."""
    def test_added_fixtures_exist(self):
        for n in ("e2-tv-tv2", "e2-mj-mi1-00", "s-ml1-f-Helvetica-12", "e2-mx-mx0", "e2-top-po0", "e2-top-pg0", "e2-wi-ap-aqua", "e2-wi-cb-0", "s-mc1-switch", "s-mc1-circ", "s-mtb1-tb-dis", "s-ms1-sv-find"):
            self.assertIn(n, REC)

    def test_text_view_text_changes_digest(self):
        r = parse("e2-tv-tv2"); r.find(".//fragment").set("content", "Hellp")
        self.assertNotEqual(digest(build(r)), REC["e2-tv-tv2"])

    def test_window_appearance_changes_digest(self):
        r = parse("e2-wi-ap-aqua"); r.find(".//window").set("appearanceType", "darkAqua")
        self.assertNotEqual(digest(build(r)), REC["e2-wi-ap-aqua"])

    def test_web_view_flags_change_digest(self):
        for a in ("allowsBackForwardNavigationGestures", "allowsMagnification"):
            r = parse("e3-wk-def"); r.find(".//wkWebView").set(a, "YES")
            self.assertNotEqual(digest(build(r)), REC["e3-wk-def"], a)

    def test_web_view_preference_changes_digest(self):
        r = parse("e3-wk-def"); r.find(".//wkPreferences").set("javaScriptEnabled", "NO")
        self.assertNotEqual(digest(build(r)), REC["e3-wk-def"])

    def test_added_font_fixtures_exist(self):
        for n in ("e3-f-chan14", "e3-f-user12", "e3-f-palette11", "e3-f-hnb20"): self.assertIn(n, REC)

    def test_switch_hugging_changes_digest(self):
        r = parse("s-mc1-switch"); r.find(".//switch").set("horizontalHuggingPriority", "250")
        self.assertNotEqual(digest(build(r)), REC["s-mc1-switch"])


class Refusals(unittest.TestCase):
    def refused(self, text, *words):
        with self.assertRaises(ValueError) as c: build(parse(text=text))
        for w in words: self.assertIn(w, str(c.exception))

    def test_unknown_attribute_names_element_and_attribute(self):
        t = gen.DOCS["ByteCountFormatters"]().replace('countStyle="file"', 'bogus="1"', 1)
        self.refused(t, "bogus", "byteCountFormatter")

    def test_unmeasured_controller_attribute(self):
        t = gen.DOCS["ObjectController"]().replace("<objectController ", '<objectController initialKey="k" ', 1)
        self.refused(t, "initialKey")

    def test_unknown_element(self):
        t = gen.DOCS["Bare"]().replace("<subviews>", "<subviews><bogusView id=\"zz\"/>", 1)
        self.refused(t, "bogusView")

    def test_web_view_without_preferences_compiles(self):
        with open(os.path.join(FX, "e3-wk-def.xib"), encoding="utf-8") as f:
            t = f.read()
        self.assertEqual(build(parse(text=t.replace('<wkPreferences key="preferences" />', ""))), build(parse("e3-wk-def")))
        import re
        no_cfg = re.sub(r"<wkWebViewConfiguration.*?</wkWebViewConfiguration>", "", t, flags=re.S)
        with self.assertRaisesRegex(ValueError, "configuration"):
            build(parse(text=no_cfg))

    def test_stack_view_with_a_class_compiles(self):
        t = gen.DOCS["Bare"]().replace("<subviews>", '<subviews><stackView customClass="MyStack" alignment="top" id="zz"><rect key="frame" x="0" y="0" width="10" height="10"/></stackView>', 1)
        self.assertIn(b"MyStack", build(parse(text=t)))

    def test_tab_tool_tip_compiles(self):
        r = parse("s-mv1-tab-nolabel") if "s-mv1-tab-nolabel" in REC else None
        self.assertIsNotNone(r); r.find(".//tabViewItem").set("toolTip", "Tip")
        self.assertIn(b"NSToolTipHelpKey", build(r))

    def test_generic_grey_in_unit_range_compiles(self):
        r = parse("s-mc1-switch")
        nib = appkit.Nib(r, "IBFixtures", "14.0")
        c = ET.Element("color", {"key": "x", "white": "0.3", "alpha": "1", "colorSpace": "custom", "customColorSpace": "genericGamma22GrayColorSpace"})
        self.assertIsNotNone(nib.color(c))
        c2 = ET.Element("color", {"key": "x", "white": "1.5", "alpha": "1", "colorSpace": "custom", "customColorSpace": "genericGamma22GrayColorSpace"})
        with self.assertRaises(ValueError): nib.color(c2)

    def test_not_a_macos_xib(self):
        self.refused('<document type="com.apple.InterfaceBuilder3.CocoaTouch.XIB"/>')


if __name__ == "__main__":
    unittest.main()
