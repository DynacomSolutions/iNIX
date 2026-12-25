#!/usr/bin/env python3
"""mo-hmukin: offline test of aktile.py (what an AppKit scroll view does by itself), without Apple files.
python3 -I scripts/ib/selftest_mac_tile.py [-v]
Each document of examples/ib-fixtures/mac-tile-hmukin holds scroll views with fixed frames. record.json holds the geometry that ibtool 27.0 wrote for them (the new size of the scroll view,
and the frame of every view inside it and the width of every column). The tests tile every scroll view, compare the result with the record, prove that the comparison can fail and that unmeasured input is refused."""
import json, os, sys, unittest, xml.etree.ElementTree as ET
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import aktile

FIX = os.path.join(HERE, "..", "..", "examples", "ib-fixtures", "mac-tile-hmukin")
with open(os.path.join(FIX, "record.json"), encoding="utf-8") as _fh: REC = json.load(_fh)


def load(name): return ET.parse(os.path.join(FIX, name + ".xib")).getroot()


def scrolls(name):
    root = load(name); return {s.get("id"): s for s in root.iter("scrollView")}


def diff(name, sid, tile=aktile.tile):
    """the differences between aktile and the record for one scroll view: [] when equal; ValueError when refused"""
    s = scrolls(name)[sid]; ref = REC[name][sid]; frames, cols = tile(s, tuple(ref["new"]), tuple(ref["old"])); bad = []
    for e, f in frames.items():
        want = ref["frames"].get(e.get("id"))
        if want is None or any(abs(a - b) > 1e-6 for a, b in zip(f, want)): bad.append((e.get("id"), list(f), want))
    for e, w in cols.items():
        if w != ref["cols"][e.get("id")]: bad.append((e.get("id"), w, ref["cols"][e.get("id")]))
    return bad


def all_views():
    for name in sorted(REC):
        for sid in sorted(REC[name]): yield name, sid


class Record(unittest.TestCase):
    def test_every_document_has_a_record(self):
        self.assertEqual(sorted(REC), sorted(f[:-4] for f in os.listdir(FIX) if f.endswith(".xib")))

    def test_geometry(self):
        """Every scroll view is equal to ibtool's, or refused; most are equal. The first item of a tab view is the one that is tiled (tl-s003: the second keeps its column widths)."""
        eq, refused, bad = 0, 0, []
        for name, sid in all_views():
            if name.startswith("tl-s") and sid == "sb": continue
            try: d = diff(name, sid)
            except ValueError: refused += 1; continue
            if d: bad.append((name, sid, d[:2]))
            else: eq += 1
        self.assertEqual(bad, [])
        self.assertGreater(eq, 600); self.assertLess(refused, 100)

    def test_second_tab_item_is_not_tiled(self):
        """ibtool keeps the .5 widths of a table in the second item of a tab view; the rule is the caller's: aktile would round them"""
        sb = scrolls("tl-s003")["sb"]; ref = REC["tl-s003"]["sb"]
        self.assertEqual(sorted(ref["cols"].values()), [83.5, 120.5])
        self.assertEqual(sorted(aktile.tile(sb, tuple(ref["new"]))[1].values()), [84.0, 121.0])


class Cells(unittest.TestCase):
    def test_cell_views_are_returned_and_checked(self):
        s = scrolls("tl-t000")["s0"]; ref = REC["tl-t000"]["s0"]; f, _ = aktile.tile(s, tuple(ref["new"]), tuple(ref["old"]))
        cells = [e for e in f if e.tag == "tableCellView"]; self.assertEqual(len(cells), 2)
        self.assertEqual([f[e][0] for e in cells], [11.0, 6 + 150 + 3 + 0])
        e = cells[0]; f[e] = (f[e][0] + 1,) + f[e][1:]
        with self.assertRaises(AssertionError): self.assertEqual(f[e], tuple(ref["frames"][e.get("id")]))

    def test_refuses_cell_without_width_mask(self):
        s = scrolls("tl-t000")["s0"]; m = s.find(".//prototypeCellViews/*/autoresizingMask"); m.set("widthSizable", "NO")
        with self.assertRaises(ValueError): aktile.tile(s, (402, 100))


class Kinds(unittest.TestCase):
    def test_text_and_plain_views_are_checked(self):
        kinds = {}
        for name, sid in all_views():
            if name.startswith("tl-s") and sid == "sb": continue
            d = scrolls(name)[sid].find("clipView/subviews/*").tag
            try: bad = diff(name, sid)
            except ValueError: continue
            self.assertEqual(bad, [], (name, sid)); kinds[d] = kinds.get(d, 0) + 1
        for k in ("textView", "customView", "view", "tableView", "outlineView"): self.assertGreater(kinds.get(k, 0), 5, k)

    def test_constraint_laid_out_view_is_refused_with_its_owner(self):
        s = scrolls("tl-ag000")["s0"]; s.find("clipView/subviews/*").set("translatesAutoresizingMaskIntoConstraints", "NO")
        with self.assertRaisesRegex(ValueError, "layout solver"): aktile.tile(s, (402, 540), (402, 100))

    def test_small_scrollers_and_size_change_of_a_text_view(self):
        n = "tl-ab000"; s = scrolls(n)["s0"]; ref = REC[n]["s0"]; f, _ = aktile.tile(s, tuple(ref["new"]), tuple(ref["old"]))
        self.assertEqual(f[s.find("clipView")], (1.0, 1.0, 387.0, 525.0))


class CanFail(unittest.TestCase):
    """the comparison is not empty: wrong rules and wrong records are found"""

    def test_wrong_rule_is_found(self):
        def wrong(s, new, old=None):
            f, c = aktile.tile(s, new, old); return {e: (x + 1, y, w, h) for e, (x, y, w, h) in f.items()}, c
        self.assertTrue(any(diff(n, i, wrong) for n, i in list(all_views())[:20]))

    def test_wrong_columns_are_found(self):
        def wrong(s, new, old=None):
            f, c = aktile.tile(s, new, old); return f, {e: w + 1 for e, w in c.items()}
        self.assertTrue(any(diff(n, i, wrong) for n, i in all_views() if not n.startswith("tl-s")))

    def test_changed_record_is_found(self):
        name, sid = next(iter(all_views())); ref = REC[name][sid]; key = next(iter(ref["frames"])); old = ref["frames"][key][2]
        ref["frames"][key][2] += 1
        try: self.assertTrue(diff(name, sid))
        finally: ref["frames"][key][2] = old
        self.assertEqual(diff(name, sid), [])

    def test_changed_document_is_found(self):
        """a table style other than the one that was measured gives other geometry than the record"""
        hits = 0
        for name, sid in all_views():
            s = scrolls(name)[sid]; t = s.find("clipView/subviews/tableView")
            if t is None or t.get("tableStyle") == "inset": continue
            t.set("tableStyle", "inset"); ref = REC[name][sid]
            try: got = aktile.tile(s, tuple(ref["new"]), tuple(ref["old"]))
            except ValueError: continue
            hits += bool(diff(name, sid, lambda *_: got))
        self.assertGreater(hits, 10)


class Refusals(unittest.TestCase):
    def one(self):
        name = "tl-a000"; sid = sorted(scrolls(name))[0]; return scrolls(name)[sid], tuple(REC[name][sid]["new"])

    def test_refuses(self):
        for what, edit in {
            "magnification": lambda s, t: s.set("magnification", "2"),
            "style": lambda s, t: t.set("tableStyle", "glass"),
            "highlight": lambda s, t: t.set("selectionHighlightStyle", "other"),
            "hidden column": lambda s, t: t.find("tableColumns/tableColumn").set("hidden", "YES"),
            "autoresizing": lambda s, t: t.set("columnAutoresizingStyle", "diagonal"),
            "no columns": lambda s, t: [t.find("tableColumns").remove(c) for c in list(t.find("tableColumns"))],
            "border": lambda s, t: s.set("borderType", "shadow"),
        }.items():
            s, new = self.one(); edit(s, s.find("clipView/subviews/tableView"))
            with self.subTest(what), self.assertRaises(ValueError): aktile.tile(s, new)

    def test_refuses_other_documents(self):
        s, new = self.one(); s.find("clipView").find("subviews").clear()
        with self.assertRaises(ValueError): aktile.tile(s, new)
        with self.assertRaises(ValueError): aktile.tile(ET.fromstring("<view/>"), new)

    def test_changes_nothing(self):
        s, new = self.one(); before = ET.tostring(s); aktile.tile(s, new); self.assertEqual(ET.tostring(s), before)


class Nibs(unittest.TestCase):
    """the whole way (layout, tiling, encoder) gives ibtool's bytes: nibs.json holds the SHA-256 of ibtool's nib for the fixtures where we write the same"""
    NIBS = json.load(open(os.path.join(FIX, "nibs.json"), encoding="utf-8"))

    def build(self, name, edit=None):
        import appkit, hashlib
        root = load(name)
        if edit: edit(root)
        return hashlib.sha256(appkit.compile_xib(root, "IBFixtures", "14.0")).hexdigest()

    def test_digests(self):
        self.assertGreater(len(self.NIBS), 40)
        for n, want in sorted(self.NIBS.items()):
            with self.subTest(n): self.assertEqual(self.build(n), want)

    def test_hidden_scroller_percent_is_checked(self):
        """tl-aj000: a borderless automatic table that fits only after its scroll view grew keeps the NSPercent of its first layout"""
        def wider(root): [c.set("width", str(float(c.get("width")) - 30)) for c in root.iter("tableColumn")]
        self.assertNotEqual(self.build("tl-aj000", wider), self.NIBS["tl-aj000"])


class Rules(unittest.TestCase):
    def table(self, name, sid): return scrolls(name)[sid], tuple(REC[name][sid]["new"]), tuple(REC[name][sid]["old"])

    def test_scroller_without_a_frame(self):
        """an old document leaves out the frame of a scroller that was never placed: ibtool writes it as {0, 0}; when the scroll view would place it, it is refused"""
        s, new, old = self.table("tl-a000", "s0"); v = next(b for b in s.findall("scroller") if b.get("horizontal") != "YES"); v.remove(v.find("rect"))
        f, _ = aktile.tile(s, new, old); self.assertNotIn(v, f)
        s, new, old = self.table("tl-a000", "s0"); h = next(b for b in s.findall("scroller") if b.get("horizontal") == "YES"); h.remove(h.find("rect"))
        with self.assertRaises(ValueError): aktile.tile(s, new, old)

    def test_column_at_its_limit_in_a_shared_change(self):
        """a change that uniform resizing shares among columns, one of which is at its minimum, was not measured (c033 is shared in another rule)"""
        import copy
        s, new, old = self.table("tl-a000", "s0"); t = s.find("clipView/subviews/tableView"); box = t.find("tableColumns"); c0 = box.find("tableColumn"); c1 = copy.deepcopy(c0); c1.set("id", "x1"); box.append(c1)
        for c in (c0, c1): c.set("width", "194"); c.set("maxWidth", "1000"); c.find("tableColumnResizingMask").set("resizeWithTable", "YES")
        t.set("columnAutoresizingStyle", "uniform"); aktile.tile(s, (new[0] + 50, new[1]), old)
        c0.set("minWidth", "194")
        with self.assertRaises(ValueError): aktile.tile(s, (new[0] + 50, new[1]), old)

    def test_hidden_scroller_place_depends_on_the_style(self):
        """tl-g012 and tl-g019: a full width table places the hidden scroller only under a slack of 10, a plain one only without slack"""
        for name in ("tl-g012", "tl-g019", "tl-f031"):
            for sid in sorted(REC[name]):
                with self.subTest(name + "/" + sid): self.assertEqual(diff(name, sid), [])


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]] + [a for a in sys.argv[1:] if a != "-v"] + (["-v"] if "-v" in sys.argv else []))
