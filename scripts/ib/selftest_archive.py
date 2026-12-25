#!/usr/bin/env python3
"""Self-test for ibarchive.py, the reader of XIB archives from before Xcode 5.

Usage: INIX_IB_XCODE=27 python3 -I scripts/ib/selftest_archive.py     (exit 0 on success)

Each fixture in examples/ib-fixtures/archive27 is an archive written for this test. archive_record.json holds the sha256 of the nib that
ibtool 27.0 wrote for it. The test compiles every fixture and compares the digest. It needs no network and no Apple tool.
The negative cases change a fixture and expect a ValueError that names the key.
"""
import hashlib, json, os, sys, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
if os.environ.get("INIX_IB_XCODE") != "27":
    print("set INIX_IB_XCODE=27: the record is the output of ibtool 27.0"); sys.exit(2)
import xml.etree.ElementTree as ET
import ibarchive, xib2nib

FX = os.path.join(HERE, "..", "..", "examples", "ib-fixtures", "archive27")
RECORD = os.path.join(HERE, "archive_record.json")


def text(name):
    with open(os.path.join(FX, name + ".xib"), encoding="utf-8") as f:
        return f.read()


def compile_text(xml):
    xib2nib.MODULE[0] = "IBFixtures"; xib2nib.TARGET[0] = "17.0"
    return xib2nib.xib_files(xml)[""]


def record():
    with open(RECORD, encoding="utf-8") as f:
        return json.load(f)


class Fixtures(unittest.TestCase):
    def test_every_fixture_equals_ibtool(self):
        rec = record()
        names = sorted(n[:-4] for n in os.listdir(FX) if n.endswith(".xib"))
        self.assertEqual(names, sorted(rec))
        for name in names:
            with self.subTest(fixture=name):
                got = xib2nib.plain(compile_text(text(name))) if hasattr(xib2nib, "plain") else compile_text(text(name))
                got = got.binary() if hasattr(got, "binary") else got
                self.assertEqual(hashlib.sha256(got).hexdigest(), rec[name])

    def test_every_class_is_covered(self):
        seen = set()
        for n in os.listdir(FX):
            seen |= {o.get("class") for o in ET.parse(os.path.join(FX, n)).getroot().iter("object")}
        for cls in ("IBUIView", "IBUITableView", "IBUILabel", "IBUIButton", "IBUIImageView", "IBUIWindow", "IBUIViewController", "IBUICustomObject",
                    "IBUINavigationBar", "IBUINavigationItem", "IBUISlider", "IBUIBarButtonItem", "IBUIToolbar", "IBUITextView", "IBUITextField",
                    "IBUISwitch", "IBUIPageControl", "IBUISimulatedStatusBarMetrics", "IBUISimulatedNavigationBarMetrics"):
            self.assertIn(cls, seen)

    def test_document_is_modern(self):
        doc = ibarchive.document(ET.fromstring(text("lb0")))
        self.assertEqual(doc.tag, "document")
        self.assertIsNone(doc.get("colorMatched"))  # the old colour conversion applies
        self.assertLess(int(doc.get("toolsVersion")), 11022)


class Refusals(unittest.TestCase):
    def refuse(self, name, old, new, key):
        xml = text(name)
        self.assertIn(old, xml)
        with self.assertRaises(ValueError) as c:
            compile_text(xml.replace(old, new, 1))
        self.assertIn(key, str(c.exception))

    def test_unknown_class(self):
        self.refuse("lb0", 'class="IBUILabel"', 'class="IBUIMadeUp"', "IBUIMadeUp")

    def test_unknown_property(self):
        self.refuse("lb0", '<int key="IBUITextAlignment">', '<int key="IBUIMadeUpKey">', "IBUIMadeUpKey")

    def test_unknown_view_flags(self):
        self.refuse("lb0", '<int key="NSvFlags">292</int>', '<int key="NSvFlags">4388</int>', "NSvFlags")

    def test_unknown_archive_type(self):
        self.refuse("lb0", "com.apple.InterfaceBuilder3.CocoaTouch.XIB", "com.apple.InterfaceBuilder3.Other.XIB", "archive type")

    def test_unknown_archive_version(self):
        self.refuse("lb0", 'version="8.00"', 'version="9.00"', "version")

    def test_unknown_colour_space(self):
        self.refuse("view0", '<int key="NSColorSpace">3</int>', '<int key="NSColorSpace">9</int>', "colour space")

    def test_missing_reference_target(self):
        self.refuse("view0", 'key="NSSuperview" ref=', 'key="NSSuperview" ref="99999999" x=', "99999999")

    def test_unknown_document_key(self):
        self.refuse("view0", '<int key="IBDocument.localizationMode">', '<int key="IBDocument.MadeUp">', "IBDocument.MadeUp")


if __name__ == "__main__":
    unittest.main(verbosity=2, warnings="ignore")
