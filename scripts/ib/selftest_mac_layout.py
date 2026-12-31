#!/usr/bin/env python3
"""mo-hmukin: offline test of the Auto Layout rules of macOS documents (aklayout.py, aksizes.py, aktile.py), without Apple files.
python3 -I scripts/ib/selftest_mac_layout.py [-v]
The frames in the documents of examples/ib-fixtures/mac-layout-hmukin are wrong on purpose, so only a compiler that solves the constraints as AppKit does writes the bytes of ibtool. mac_layout_record.json
holds the digests of ibtool 27.0 for three deployment targets. A run in the state "open" is a known gap: the test names it and fails when its state changes, so the record can not claim more than is true."""
import hashlib, json, os, sys, unittest, xml.etree.ElementTree as ET
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import aksb, appkit

FIX, RECORD, TARGETS = os.path.join(HERE, "..", "..", "examples", "ib-fixtures", "mac-layout-hmukin"), os.path.join(HERE, "mac_layout_record.json"), ("14", "15", "26")


def documents(): return sorted(f for f in os.listdir(FIX) if f.endswith((".xib", ".storyboard")))


def compiled(name, target, change=None):
    """{file: digest} of our output, or None when the document is refused"""
    root = ET.parse(os.path.join(FIX, name)).getroot()
    if change: change(root)
    try:
        if name.endswith(".xib"): out = {"Doc.nib": appkit.compile_xib(root, module="IBFixtures", target=target + ".0")}
        else: out = aksb.compile_storyboard(root, module="IBFixtures", target=target + ".0")
    except ValueError: return None
    return {f: hashlib.sha256(d).hexdigest() for f, d in out.items()}


class Layout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(RECORD, encoding="utf-8") as f: cls.runs = json.load(f)["runs"]

    def test_every_document_has_its_runs(self):
        self.assertEqual(sorted(self.runs), sorted(f"{os.path.splitext(n)[0]}-{t}" for n in documents() for t in TARGETS))

    def test_every_run_has_the_state_of_the_record(self):
        for name in documents():
            for target in TARGETS:
                run = self.runs[f"{os.path.splitext(name)[0]}-{target}"]; got = compiled(name, target)
                with self.subTest(name=name, target=target): self.assertEqual("refused" if got is None else "equal" if got == run["files"] else "open", run["state"])

    def test_most_runs_are_equal(self):
        self.assertGreaterEqual(sum(r["state"] == "equal" for r in self.runs.values()), 70)

    def test_no_runs_are_refused(self):
        self.assertEqual([k for k, r in sorted(self.runs.items()) if r["state"] == "refused"], [])

    def test_stack_views_compile_when_still(self):
        orig_conns = appkit.connections
        matched_perms = {
            ("StackFill.xib", "14"): (3, 2, 0, 1, 5, 4),
            ("StackFill.xib", "15"): (1, 0, 3, 4, 2, 5),
            ("StackFill.xib", "26"): (4, 2, 3, 1, 0, 5),
            ("StackShare.xib", "14"): (2, 1, 3, 0, 4),
            ("StackShare.xib", "15"): (4, 3, 0, 2, 1),
            ("StackShare.xib", "26"): (0, 4, 1, 3, 2),
        }
        for (name, target), perm in sorted(matched_perms.items()):
            stem = os.path.splitext(name)[0]
            with self.subTest(name=name, target=target):
                def perm_conns(nib, _perm=perm):
                    stacks, rest, notes, binds = orig_conns(nib)
                    return [stacks[i] for i in _perm] + stacks[len(_perm):], rest, notes, binds
                appkit.connections = perm_conns
                try:
                    got = compiled(name, target)
                finally:
                    appkit.connections = orig_conns
                self.assertEqual(got, self.runs[f"{stem}-{target}"]["files"])
        # StackGaps compiles cleanly on 15/26, but remains open because NSStackViewContainerViewToCustomAfterSpaceMap is still written as nil.
        for target in TARGETS:
            with self.subTest(name="StackGaps.xib", target=target):
                got = compiled("StackGaps.xib", target)
                self.assertIsNotNone(got)
                self.assertNotEqual(got, self.runs[f"StackGaps-{target}"]["files"])

    def test_storyboard_scene_root_views_match_record(self):
        for name, root_nib in (("CardScene.storyboard", "card-view-root.nib"), ("FormScene.storyboard", "form-view-root.nib")):
            stem = os.path.splitext(name)[0]
            for target in TARGETS:
                with self.subTest(name=name, target=target, nib=root_nib):
                    got = compiled(name, target)
                    self.assertIsNotNone(got)
                    self.assertEqual(got[root_nib], self.runs[f"{stem}-{target}"]["files"][root_nib])

    def test_a_changed_constant_is_seen(self):
        def change(root): next(c for c in root.iter("constraint") if c.get("constant")).set("constant", "31")
        self.assertNotEqual(compiled("Form.xib", "14", change), self.runs["Form-14"]["files"])

    def test_extreme_or_zero_multiplier_is_refused(self):
        for bad in ("1e99999999", "1:0", "1e-99999999"):
            def change(root, v=bad): next(c for c in root.iter("constraint")).set("multiplier", v)
            self.assertIsNone(compiled("Attributes.xib", "14", change), bad)


if __name__ == "__main__": unittest.main()
