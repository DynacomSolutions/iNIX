#!/usr/bin/env python3
"""mo-hmukin: offline test of akcolor.py (custom colours as ibtool 27.0 writes them), without Apple files.
python3 -I scripts/ib/selftest_mac_color.py [-v]
mac_color_record.json holds colours that ibtool 27.0 compiled in probe documents of our own: the colour space, the components as written in
the XIB, and what the nib holds (NSRGB, NSLinearExposure), The tests compare akcolor with every
record, prove that the comparison can fail, and that unmeasured input is refused."""
import json, math, os, sys, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import akcolor

with open(os.path.join(HERE, "mac_color_record.json"), encoding="utf-8") as _fh: REC = json.load(_fh)


def rgb_text(c): return akcolor.nsrgb(*c[:4])


def exposure(r): return akcolor.exposure(r["components"], r["space"])


def proven(): return [r for r in REC["colours"] if r["space"] == "sRGB" and r["proven"]]


class Record(unittest.TestCase):
    def test_size(self):
        self.assertGreaterEqual(len(REC["colours"]), 500); self.assertGreaterEqual(len(proven()), 300);

    def test_exposure_of_every_colour(self):
        bad = [(r["space"], r["components"], exposure(r), r["exposure"]) for r in REC["colours"] if exposure(r) != r["exposure"]]
        self.assertEqual(bad, [])

    def test_generic_rgb_where_proven(self):
        bad = [(r["components"], rgb_text(r["components"]), r["NSRGB"]) for r in proven() if rgb_text(r["components"]) != r["NSRGB"]]
        self.assertEqual(bad, [])

    def test_refused_where_not_proven(self):
        for r in REC["colours"]:
            if r["space"] == "sRGB" and not r["proven"]:
                with self.assertRaises(ValueError, msg=r["components"]): akcolor.generic_rgb(*r["components"][:3])


class CanFail(unittest.TestCase):
    def test_a_changed_component_changes_the_exposure(self):
        r = next(r for r in REC["colours"] if r["space"] == "sRGB" and r["exposure"] == "1" and len(set(r["components"][:3])) > 1)
        c = list(r["components"]); c[0] = repr(math.nextafter(float(c[0]), 2.0 if float(c[0]) < 1 else 0.0))
        self.assertNotEqual(akcolor.exposure(c, "sRGB"), r["exposure"])

    def test_a_changed_matrix_entry_changes_the_result(self):
        r = max(proven(), key=lambda r: float(r["components"][0])); keep = akcolor.M[0][0]
        try:
            akcolor.M[0][0] = akcolor._next(keep, 1)
            self.assertNotEqual(rgb_text(r["components"]), r["NSRGB"])
        finally: akcolor.M[0][0] = keep


class Refused(unittest.TestCase):
    def test_unmeasured_input(self):
        for args in (("1.5", "0", "0"), ("-0.1", "0", "0"), ("0.5", "0.2", "0.1")):
            with self.assertRaises(ValueError): akcolor.generic_rgb(*args)
        with self.assertRaises(ValueError): akcolor.exposure(("0.5", "0.5", "0.5", "1"), "genericCMYK")
        with self.assertRaises(ValueError): akcolor.exposure(("0.5", "1", "1"), "grey")

    def test_limit_of_the_short_fraction(self):
        for p, want in ((16777215, "1"), (16777217, "0")): self.assertEqual(akcolor.exposure((repr(p / (100 * 2 ** 20)), "1"), "grey"), want)


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]] + sys.argv[1:])
