#!/usr/bin/env python3
"""mo-hmukin: offline test of aksb.py (macOS storyboards as ibtool 27.0 writes them), without Apple files.
python3 -I scripts/ib/selftest_mac_story.py [-v]
It compiles each document of examples/ib-fixtures/mac-story-hmukin and compares the SHA-256 digest of every file (random UUIDs numbered by first appearance) with scripts/ib/mac_story_record.json,
the digests of ibtool's own output (make_mac_story_record.py). The other tests show that the comparison can fail and that unsupported input is refused."""
import hashlib, json, os, re, subprocess, sys, tempfile, unittest, xml.etree.ElementTree as ET
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import aksb

FIX = os.path.join(HERE, "..", "..", "examples", "ib-fixtures", "mac-story-hmukin")
with open(os.path.join(HERE, "mac_story_record.json"), encoding="utf-8") as _fh: REC = json.load(_fh)
OPEN = set(REC["refused"])
SHAPES = {"unequal": []}


def source(name):
    with open(os.path.join(FIX, name + ".storyboard"), encoding="utf-8") as fh: return fh.read()


def compiled(name, text=None, **uuids):
    files = aksb.compile_storyboard(text or source(name), module="IBFixtures", target="14.0", uuids=uuids, solved=True)
    return files, [w.split(": warning: ", 1) for w in aksb.compile_storyboard.warnings]


def digests(files): return {n: hashlib.sha256(d).hexdigest() for n, d in aksb.normalise(files).items()}


class Record(unittest.TestCase):
    def test_every_document_has_a_record(self):
        self.assertEqual(sorted(REC["docs"]), sorted(f[:-11] for f in os.listdir(FIX) if f.endswith(".storyboard")))

    def test_digests(self):
        """Exact digests; a part that ibtool writes in a random order must equal under one of aksb.CHOICES, or be listed as unordered and equal in its canonical form."""
        bad = []
        for name, ref in sorted(REC["docs"].items()):
            if name in OPEN: continue
            runs = [compiled(name, **c)[0] for c in aksb.CHOICES]; ds = [digests(r) for r in runs]
            for k in sorted(set(ds[0]) | set(ref["files"])):
                if any(d.get(k) == ref["files"].get(k) for d in ds): continue
                if k in REC["unordered"].get(name, {}) and hashlib.sha256(aksb.canonical(aksb.normalise(runs[0])[k]).encode()).hexdigest() == REC["unordered"][name][k]: continue
                if k in REC["different"].get(name, []): continue
                bad.append(f"{name}/{k}")
        self.assertEqual(bad, [])

    def test_known_gaps_stay_visible(self):
        """A file in "different" must still differ, one in "unordered" must still not be equal byte for byte: when ours improves, the record is made again."""
        for name, fs in REC["different"].items():
            ds = [digests(compiled(name, **c)[0]) for c in aksb.CHOICES]
            for k in fs: self.assertFalse(any(d.get(k) == REC["docs"][name]["files"].get(k) for d in ds), f"{name}/{k} is equal now")
        for name, fs in REC["unordered"].items():
            ds = [digests(compiled(name, **c)[0]) for c in aksb.CHOICES]
            for k in fs: self.assertFalse(any(d.get(k) == REC["docs"][name]["files"].get(k) for d in ds), f"{name}/{k} is equal now")

    def test_warnings(self):
        for name, ref in sorted(REC["docs"].items()):
            if name in OPEN: continue
            compiled(name); self.assertEqual(sorted(f"{i}: warning: {m}" for i, m in [w.split(": warning: ", 1) for w in aksb.compile_storyboard.warnings]), sorted(ref["warnings"]), name)

    def test_open_documents_are_refused(self):
        for name in sorted(OPEN):
            with self.assertRaises(ValueError, msg=name): compiled(name)

    def test_count(self):
        self.assertGreaterEqual(len(REC["docs"]) - len(OPEN), 50)


class Fails(unittest.TestCase):
    """The comparison must be able to fail."""
    def first(self): return next(n for n in sorted(REC["docs"]) if n not in OPEN)

    def test_one_byte(self):
        name = self.first(); files, _ = compiled(name); nib = next(k for k in sorted(files) if k.endswith(".nib")); d = bytearray(files[nib]); d[-1] ^= 1
        self.assertNotEqual(digests({**files, nib: bytes(d)})[nib], REC["docs"][name]["files"][nib])

    def test_one_attribute(self):
        name = "a01"; text = source(name); self.assertIn('width="450"', text)
        files, _ = compiled(name, text.replace('width="450"', 'width="451"', 1)); self.assertNotEqual(digests(files), REC["docs"][name]["files"])

    def test_one_identifier(self):
        files, _ = compiled("a02", source("a02").replace('storyboardIdentifier="A"', 'storyboardIdentifier="B"')); self.assertNotEqual(digests(files), REC["docs"]["a02"]["files"])

    def test_uuids_are_numbered(self):
        files, _ = compiled("a02"); again, _ = compiled("a02"); self.assertNotEqual(files["Info.plist"], again["Info.plist"]); self.assertEqual(digests(files), digests(again))

    def test_canonical_form_matches_by_content(self):
        """The "equal as a set" check: the choices of the order of connectors give one form, and one changed value, a missing item or one more connector gives another."""
        base = {aksb.canonical(aksb.normalise(compiled(n, **c)[0])[k]) for c in aksb.CHOICES for n in ("a04",) for k in ["NSWindowController-w1.nib"] if k in aksb.normalise(compiled(n, **c)[0])}
        self.assertLessEqual(len(base), 1)
        for n in ("t17", "t18", "t19", "t20"):
            files = aksb.normalise(compiled(n)[0]); nibs = [k for k in files if k.startswith(("NSTab", "NSSplit"))]
            self.assertEqual(len(nibs), 1); k = nibs[0]; one = aksb.canonical(files[k])
            self.assertEqual(one, aksb.canonical(aksb.normalise(compiled(n)[0])[k]), "the numbering of the random identifiers must not matter")
            of = aksb.normalise(compiled(n, source(n).replace('<autoresizingMask key="autoresizingMask"/><font', '<autoresizingMask key="autoresizingMask" flexibleMaxX="YES"/><font').replace('</tabViewItems><splitView', '</tabViewItems><splitView').replace('<splitView key="splitView" dividerStyle="thin" vertical="YES"', '<splitView key="splitView" dividerStyle="thin" vertical="NO"'))[0]); other = of[k]
            self.assertNotEqual(aksb.canonical(other), one, "one changed value must show")
            with self.assertRaises(ValueError): compiled(n, source(n).replace('<tabViewItem id="c2-t"/>', "").replace('<splitViewItem id="c2-t"/>', ""))  # a missing item is refused, not written

    def test_missing_file(self):
        name = self.first(); files, _ = compiled(name); files.pop("Info.plist"); self.assertNotEqual(digests(files), REC["docs"][name]["files"])


class Refusals(unittest.TestCase):
    def refused(self, text, *words):
        with self.assertRaises(ValueError) as r: aksb.compile_storyboard(text, module="IBFixtures", solved=True)
        for w in words: self.assertIn(w, str(r.exception))

    def test_not_a_storyboard(self): self.refused('<document type="com.apple.InterfaceBuilder3.Cocoa.XIB"><objects/></document>', "storyboard")

    def test_unknown_attribute_on_view(self): self.refused(source("a01").replace('<view key="view"', '<view foo="1" key="view"', 1), "foo", "view")

    def test_unknown_element(self): self.refused(source("a01").replace("<subviews>", "<bogus/><subviews>", 1).replace("</view>", "<bogus/></view>", 1), "bogus")

    def test_unknown_segue_kind(self): self.refused(source("b01").replace('kind="relationship"', 'kind="bogus"', 1), "bogus")

    def test_deployment_before_10_13(self): self.refused(source("a01").replace('<deployment identifier="macosx"/>', '<deployment version="101200" identifier="macosx"/>', 1), "10.13")

    def test_touch_bar_controller_content_compiles(self):
        import nibarchive
        out = aksb.compile_storyboard(source("a01").replace("</viewController>", '<touchBar key="touchBar" id="tb1"><touchBarItems><touchBarItem id="ti1" identifier="x"><viewController key="viewController" id="q1"/></touchBarItem><touchBarPopoverItem id="tp1" identifier="pop"><touchBar key="popoverTouchBar" id="ptb1"/></touchBarPopoverItem><touchBarSpacerItem id="ts1" identifier="sp1" flexibleSpace="YES"/></touchBarItems></touchBar></viewController>', 1), module="IBFixtures", solved=True)
        objs = nibarchive.parse(out["NSViewController-v1.nib"])["objects"]
        classes = [o["class"] for o in objs]
        self.assertIn("NSTouchBar", classes)
        self.assertIn("NSCustomTouchBarItem", classes)
        self.assertIn("NSPopoverTouchBarItem", classes)
        # Spacer with both identifier and flexibleSpace writes NSTouchBarItemIdentifier exactly once
        def _str(idx):
            return dict((k, v) for k, _, v in objs[idx]["values"]).get("NS.bytes")
        spacer_objs = [o for o in objs if o["class"] == "NSTouchBarItem" and any(k == "NSTouchBarItemIdentifier" and _str(v) == b"sp1" for k, _, v in o["values"])]
        self.assertEqual(len(spacer_objs), 1)
        id_keys = [k for k, _, _ in spacer_objs[0]["values"] if k == "NSTouchBarItemIdentifier"]
        self.assertEqual(len(id_keys), 1)
        bad = source("a01").replace("</viewController>", '<touchBar key="touchBar" id="tb1"><touchBarItems><totallyBogus/></touchBarItems></touchBar></viewController>', 1)
        with self.assertRaisesRegex(ValueError, "totallyBogus"):
            aksb.compile_storyboard(bad, module="IBFixtures", solved=True)
        bad_item_child = source("a01").replace("</viewController>", '<touchBar key="touchBar" id="tb1"><touchBarItems><touchBarItem id="ti1" identifier="x"><bogusChild/></touchBarItem></touchBarItems></touchBar></viewController>', 1)
        with self.assertRaisesRegex(ValueError, "bogusChild"):
            aksb.compile_storyboard(bad_item_child, module="IBFixtures", solved=True)
        bad_vc_child = source("a01").replace("</viewController>", '<touchBar key="touchBar" id="tb1"><touchBarItems><touchBarItem id="ti1" identifier="x"><viewController key="viewController" id="q1"><button key="view" id="b9"/></viewController></touchBarItem></touchBarItems></touchBar></viewController>', 1)
        with self.assertRaisesRegex(ValueError, "unsupported children in <viewController>"):
            aksb.compile_storyboard(bad_vc_child, module="IBFixtures", solved=True)
        bad_conn = source("a01").replace("</viewController>", '<touchBar key="touchBar" id="tb1"><connections><outlet property="delegate" destination="v1" id="o1"/></connections></touchBar></viewController>', 1)
        with self.assertRaisesRegex(ValueError, "connections"):
            aksb.compile_storyboard(bad_conn, module="IBFixtures", solved=True)
        # Window controller touchBar is serialized and validates children
        wc_src = source("a06").replace("</windowController>", '<touchBar key="touchBar" id="wtb1"><touchBarItems><touchBarItem id="wti1" identifier="wx"/></touchBarItems></touchBar></windowController>', 1)
        wc_out = aksb.compile_storyboard(wc_src, module="IBFixtures", solved=True)
        wc_classes = [o["class"] for o in nibarchive.parse(wc_out["NSWindowController-w1.nib"])["objects"]]
        self.assertIn("NSTouchBar", wc_classes)
        wc_bad = source("a06").replace("</windowController>", '<touchBar key="touchBar" id="wtb1"><touchBarItems><totallyBogus/></touchBarItems></touchBar></windowController>', 1)
        with self.assertRaisesRegex(ValueError, "totallyBogus"):
            aksb.compile_storyboard(wc_bad, module="IBFixtures", solved=True)
        # Tab/split container window controller touchBar (container_nib) is serialized and validates children
        ct_src = source("t13").replace("</windowController>", '<touchBar key="touchBar" id="ctb1"><touchBarItems><touchBarItem id="cti1" identifier="cx"/></touchBarItems></touchBar></windowController>', 1)
        ct_out = aksb.compile_storyboard(ct_src, module="IBFixtures", solved=True)
        ct_classes = [o["class"] for o in nibarchive.parse(ct_out["NSWindowController-w1.nib"])["objects"]]
        self.assertIn("NSTouchBar", ct_classes)
        ct_bad = source("t13").replace("</windowController>", '<touchBar key="touchBar" id="ctb1"><touchBarItems><totallyBogus/></touchBarItems></touchBar></windowController>', 1)
        with self.assertRaisesRegex(ValueError, "totallyBogus"):
            aksb.compile_storyboard(ct_bad, module="IBFixtures", solved=True)

    def test_unknown_entry_point(self):
        self.refused(source("a01").replace('initialViewController="v1"', 'initialViewController="zz"'), "zz")

    def test_unsafe_storyboard_identifier(self):
        for bad in ("../../other/Victim", "/tmp/Victim", "..", "a\\b"):
            self.refused(source("a02").replace('storyboardIdentifier="A"', f'storyboardIdentifier="{bad}"'), "unsafe nib name")

    def test_cli(self):
        with tempfile.TemporaryDirectory() as t:
            out = os.path.join(t, "Doc.storyboardc"); r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "aksb.py"), os.path.join(FIX, "a01.storyboard"), out], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr); self.assertEqual(sorted(os.listdir(out)), sorted(compiled("a01")[0]))
            r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "aksb.py"), os.path.join(FIX, sorted(REC["refused"])[0] + ".storyboard"), out], capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0); self.assertIn("aksb:", r.stderr)


class Generator(unittest.TestCase):
    def test_fixtures_are_the_generator_output(self):
        r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "gen_fixtures_mac_story.py"), "--check"], capture_output=True, text=True); self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]] + [a for a in sys.argv[1:] if a != "-v"], verbosity=2 if "-v" in sys.argv else 1)
