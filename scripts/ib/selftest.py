#!/usr/bin/env python3
"""Offline self-test for the NIB reader and the XIB/storyboard compilers: python3 -I scripts/ib/selftest.py
Uses only committed files: real ibtool output (docs/research/artifacts/inix-019/oracle) and examples/ib-fixtures."""
import glob, hashlib, os, plistlib, re, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import nibarchive as nib, xib2nib, macnib, ibcompare as ic, matrix
ROOT = os.path.join(HERE, "..", "..")
ORA = os.path.join(ROOT, "docs/research/artifacts/inix-019/oracle")
FX = os.path.join(ROOT, "examples/ib-fixtures")
NIBS = sorted(glob.glob(f"{ORA}/*/compiled/**/*.nib", recursive=True))


def rd(p):
    with open(p, "rb") as f:
        return f.read()


def rt(p):
    with open(p, encoding="utf-8") as f:
        return f.read()



class Reader(unittest.TestCase):
    def test_reference_files_present(self):
        self.assertGreaterEqual(len(NIBS), 10)

    def test_every_reference_nib_roundtrips_byte_exact(self):
        for p in NIBS:
            b = rd(p); a = nib.parse(b)
            self.assertEqual(nib.write(a["objects"], a["classes"], a["class_extras"], a["keys"], a["tail"]), b, p)

    def test_key_table_order_and_compiled_bytes(self):  # 4.INIX-462/476: ibtool's hash order; every reference key table but one, 546 of 548 compiled nibs (4.INIX-551: 126 corpus-shaped and probe nibs; 3.INIX-570: CollectionMain's 39, CollectionCell, the 47 SbId570 and ProtoOrder570 nibs)
        import ibcompare
        ps = [p for b in (ic.ORA2, ic.ORA3, ic.ORA4) for p in glob.glob(f"{b}/*/compiled/**/*.nib", recursive=True)] + NIBS
        n = sum(nib.key_order(a["objects"]) == a["keys"] for a in (nib.parse(rd(p)) for p in ps))
        self.assertGreaterEqual(n, 0.95 * len(ps), n)
        out = ibcompare.compile_all()
        eq = sorted(k for k, d in out.items() if not k.endswith("Info.plist") and d == ibcompare.rd(ibcompare.ref_path(k)))
        total = [k for k in out if not k.endswith("Info.plist")]
        self.assertEqual((len(eq), len(total)), (2588, 2590))  # the two left: SizeClasses (NSSet order), Window view (two solved frames); 4.INIX-608: +8 ios608; 4.INIX-618: + CollectionMenu and macos618; 4.INIX-623: + macos618d and macos623 at 11 targets; 4.INIX-625: + Pos* (48) and macos625 at 12.0 and 27.0 (106); 4.INIX-626: + 148 macos626
        self.assertEqual(sorted(set(total) - set(eq)), sorted(ic.UNEQUAL_BYTES))

    def test_key_order_small_key_counts_terminate(self):  # 10.INIX-903: 4 keys fitted a final table of 3 slots, so _insert looped for ever
        import signal
        def hung(*_): raise AssertionError('key_order hangs')
        signal.signal(signal.SIGALRM, hung); signal.alarm(20)  # a regression hangs: fail by the alarm, not by the runner limit
        try:
            for n in range(1, 40):
                ks = ["abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNO"[i] * 2 for i in range(n)]
                a = nib.write([{"class": "A", "values": [(k, "int8", 1) for k in ks]}])
                self.assertEqual(sorted(nib.parse(a)["keys"]), sorted(ks), n)
        finally:
            signal.alarm(0)

    def test_xcode27_mode_byte_equal_and_refusal(self):  # 4.INIX-519: INIX_IB_XCODE=27 against docs/research/artifacts/inix-519/oracle-xcode27 (ib-oracle run on Xcode 27.0)
        import subprocess
        code = ("import sys; sys.path.insert(0, %r); import ibcompare as c, xib2nib;" % HERE +
                " o = c.compile_all(); t = [k for k in o if not k.endswith('Info.plist')]; "
                "ne = sorted(k for k in t if o[k] != c.rd(c.ref_path(k))); print(len(t) - len(ne), len(t), [k.split('/')[-1] for k in ne]); "
                "x = open(c.FX + '/ios/TabBar.storyboard').read().replace('width=\"393\" height=\"83\"', 'width=\"393\" height=\"90\"', 1)\n"
                "try: xib2nib.compile_storyboard(x)\nexcept ValueError as e: print('refused', e)")
        r = subprocess.run([sys.executable, "-I", "-c", code], cwd=HERE, env={**os.environ, "INIX_IB_XCODE": "27"}, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-500:])
        self.assertIn("2588 2590 ['WCL-ab-view-WCL-vw.nib', 'WIN-01-vc-view-WIN-01-vw.nib']", r.stdout)  # 4.INIX-608: the 8 ios608 nibs byte-equal on Xcode 27.0 too; NSSet order and the Window view's solved frames, as on Xcode 26.0
        self.assertIn("refused", r.stdout)

    def test_corpus551_refusals(self):  # 4.INIX-551: the corpus-shaped fixtures the compiler refuses (byte-equal or refused), with the reason
        ic.compile_all()
        # 3.INIX-570: CollectionMain and CollectionCell are byte-equal. 4.INIX-618: CollectionMenu (application scene, show segues, solved button frames, the
        # constraint group order of round 3) too. 4.INIX-623: deployment targets 14.0 to 27.0 byte-equal. 4.INIX-625: every window position mask (PosPartial, PosRight, macos625)
        self.assertEqual(sorted(ic.REFUSED551), ["macos626/FUserFixed", "macos626/G03", "macos626/G04"])  # 4.INIX-626: see test_font_metrics_626
        for bad in ('leftStrut="NO"', 'leftStrut="YES" widthSizable="YES"'):
            x = rt(f"{FX}/macos625/SbL.storyboard").replace('leftStrut="YES"', bad)
            with self.assertRaisesRegex(ValueError, "four struts only"):
                macnib.compile_storyboard(x, {"minimum_target": "12.0"})
            with self.assertRaisesRegex(ValueError, "four struts only"):
                macnib.compile_xib(rt(f"{FX}/macos625/XibL.xib").replace('leftStrut="YES"', bad))
        x = rt(f"{FX}/macos618/ShowOne.storyboard")
        with self.assertRaisesRegex(ValueError, "measured up to 27.0 only"):
            macnib.compile_storyboard(x, {"minimum_target": "28.0"})

    def test_font_metrics_626(self):  # 4.INIX-626: per-font widths against both oracle lanes (every measured title equal or refused), the archived fonts, the refusals
        import gzip, math
        for lane in ("oracle", "oracle-xcode27"):
            got = {"equal": 0, "refused": 0, "WRONG": 0}
            with gzip.open(os.path.join(ROOT, f"docs/research/artifacts/inix-626/{lane}/fontmetrics626.txt.gz"), "rt", encoding="utf-8") as fh:
                for line in fh:
                    if not line.startswith("C\t"): continue
                    p = line.rstrip("\n").split("\t")
                    want = float(p[6]) - (24.0 if p[2] == "button" else 0.0)
                    try: w = macnib.text_width(bytes.fromhex(p[3]).decode(), f"{p[4]}@{p[5]}")
                    except ValueError: got["refused"] += 1; continue
                    got["equal" if math.ceil(w) == want else "WRONG"] += 1
            self.assertEqual(got, {"equal": 1038, "refused": 24, "WRONG": 0}, lane)
        self.assertEqual(len(macnib.metrics()["specs"]), 56)
        self.assertEqual(macnib.text_width("OK 中"), macnib.text_width("OK ") + macnib.text_width("中"))  # Han after a space: sampled kind, additive
        for title, why in (("😀", "outside the measured repertoire"), ("e\u0301", "outside the measured repertoire"), ("ひらがな", "was not measured"), ("Tab\tX", "outside")):
            with self.assertRaisesRegex(ValueError, why): macnib.text_width(title)
        with self.assertRaisesRegex(ValueError, "was not measured"): macnib.text_width("Привет", ".AppleSystemUIFont@16.0")
        x = rt(f"{FX}/macos626/FHelvetica.storyboard")
        with self.assertRaisesRegex(ValueError, "Papyrus"):
            macnib.compile_storyboard(x.replace('name="Helvetica"', 'name="Papyrus"'), {"minimum_target": "12.0"})
        with self.assertRaisesRegex(ValueError, "font name is required"):
            macnib.Storyboard(rt(f"{FX}/macos626/FUserFixed.storyboard"))

    def test_watchkit_storyboards(self):  # 4.INIX-618, 4.INIX-624: watch618 and watch624 against Xcode 26.0 and 27.0, compile and link: equal or refused, never wrong
        import watchsb, cfplist
        res = watchsb.compare()
        self.assertFalse([k for k, v in res.items() if v.startswith("WRONG")], res)
        # keys that share a hash bucket: equal once written in the reference's order, which ibtool does not repeat (eight fresh and eight daemon runs each)
        self.assertEqual(sorted(k for k, v in res.items() if v == "equal-order"), ["watch618/FirstNoId", "watch618/Id02", "watch618/Id03", "watch618/Id04", "watch618/Id07",
                                                                                  "watch618/Id09", "watch618/Id13", "watch618/Id16", "watch618/Id20", "watch618/Id32", "watch624/Id03Rev"])
        self.assertEqual(sorted(k for k, v in res.items() if v.startswith("refused")), ["watch624/NotifyImage", "watch624/NotifyNoCategory", "watch624/NotifyNoOutlet"])
        self.assertEqual(sum(v == "equal" for v in res.values()), 36)
        runs = watchsb.compare_runs()
        self.assertFalse([k for k, v in runs.items() if v.startswith("WRONG")])
        self.assertEqual(len(runs), 648)
        # a reference order that no linear-probed table can hold is refused, not written
        t = watchsb.rd(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../examples/ib-fixtures/watch618/Id32.storyboard"), True)
        keys = watchsb.controller_order(watchsb.compile_interface(t, "WatchExt"))
        bad = keys[::-1]
        self.assertFalse(cfplist.is_table_order(bad))
        with self.assertRaisesRegex(ValueError, "not a layout"):
            watchsb.compile_interface(t, "WatchExt", bad)

    def test_top_level_cells_608(self):  # 4.INIX-608: top-level cell, reusable view and tap recogniser XIBs; byte-equal (counted above) or refused with the reason
        ic.compile_all()
        self.assertEqual(sorted(ic.REFUSED608), ["ios608/CellCheck608"])  # selectionStyle none + checkmark: a background configuration, one sample
        self.assertIn("disclosure indicator", ic.REFUSED608["ios608/CellCheck608"])
        x = rt(f"{FX}/ios608/CellCheck608.xib").replace(' accessoryType="checkmark"', "")
        with self.assertRaisesRegex(ValueError, "selection style"):
            xib2nib.compile_xib(x)
        pk = rt(f"{FX}/ios608/CellPicker608.xib")
        for old, new, why in (('constant="8" symbolic="YES"', 'constant="8" symbolic="YES" priority="999"', "symbolic"),
                              ('constant="20" symbolic="YES"', 'constant="16" symbolic="YES"', "symbolic"),
                              ('minY="0.0" maxX="0.0"', 'minY="0.0" maxX="4"', "separator inset"),
                              ('selectionStyle="default"', 'selectionStyle="blue"', "selection style"),
                              ("</tableViewCell>", '</tableViewCell><tapGestureRecognizer id="PK8-tg-001"/>', "top-level objects"),
                              ('destination="PK8-lb-001" id="PK8-o2-001"', 'destination="PK8-c4-001" id="PK8-o2-001"', "PK8-c4-001")):
            self.assertIn(old, pk, old)
            with self.assertRaisesRegex((ValueError, KeyError), why, msg=new):
                xib2nib.compile_xib(pk.replace(old, new, 1))
        vt = rt(f"{FX}/ios608/ViewTap608.xib")
        for old, new in (('property="titleLabel"', 'property="aLabel"'),  # outlet now sorts before the collection: the two fitted orders differ
                         ('selector="didTap:" destination="VT8-vw-001"', 'selector="didTap:" destination="-1"'),
                         ('<tapGestureRecognizer id="VT8-tg-001">', '<tapGestureRecognizer numberOfTapsRequired="2" id="VT8-tg-001">')):
            self.assertIn(old, vt, old)
            with self.assertRaises(ValueError, msg=new):
                xib2nib.compile_xib(vt.replace(old, new, 1))
        g = lambda t: nib.graph(nib.parse(xib2nib.compile_xib(t)[0]))
        self.assertNotEqual(g(pk), g(pk.replace('minX="50"', 'minX="60"')))  # the inset and the separator frame are read from the document

    def test_unreachable_scenes_are_not_compiled(self):  # 4.INIX-551: ibtool compiles the entry point and what segues lead to, nothing else
        import xib2nib
        x = rd(f"{ic.FX}/ios551/ConstraintOrder551V00.storyboard").decode()
        two = x.replace("</scenes>", x.split("<scenes>")[1].split("</scenes>")[0].replace("V00-", "V99-") + "</scenes>")
        self.assertEqual(sorted(xib2nib.compile_storyboard(two)), sorted(xib2nib.compile_storyboard(x)))

    def test_table_view_tiling_model(self):  # 4.INIX-462: fitted to 57 ibtool samples (4.INIX-475); 4.INIX-519: height and origin do not matter, the 440 [426] sample was ibtool's cold start
        import tiling
        for w, xml, cols, tw, shown, pct in tiling.SAMPLES:
            t = tiling.tile(w, xml, cold=pct == 0.9563)
            self.assertEqual((t["columns"], t["table_width"], t["scroller_shown"], t["percent"]), (cols, tw, shown, pct), (w, xml))

    def test_object_refs_in_range(self):
        for p in NIBS:
            a = nib.parse(rd(p)); n = len(a["objects"])
            for o in a["objects"]:
                for k, t, v in o["values"]:
                    if t == "object": self.assertLess(v, n, p)

    def test_known_content(self):
        a = nib.parse(rd(f"{ORA}/ios/compiled/BadgeView.nib"))
        self.assertEqual(len(a["objects"]), 42)
        self.assertEqual(a["objects"][0]["class"], "NSObject")
        self.assertIn("UIRuntimeOutletConnection", a["classes"])

    def test_linked_equals_compiled(self):  # ibtool --link of one compiled input is a copy
        for line in rt(f"{ORA}/linked.sha256").splitlines():
            h, path = line.split()
            self.assertEqual(hashlib.sha256(rd(f"{ORA}/{path.replace('/linked/', '/compiled/', 1)}")).hexdigest(), h)

    def test_negative(self):
        good = rd(f"{ORA}/ios/compiled/BadgeView.nib")
        for bad in (b"", b"NIBArchiv", b"XIBArchive" + good[10:], good[:10] + b"\x02\0\0\0" + good[14:], good[:200]):
            with self.assertRaises((ValueError, IndexError, Exception), msg=bad[:12]):
                nib.parse(bad)


MATRIX_COUNTS = (34, 33, 33, 31, 1)  # rows, parsed, compiled, equal, unsupported


class Compiler(unittest.TestCase):
    base = None

    @classmethod
    def setUpClass(cls):
        cls.compiled = ic.compile_all()
        cls.base = ic.compare(cls.compiled)

    def test_compiled_names_equal_reference_names(self):  # .storyboardc assembly: Info.plist + per-scene nibs under the linked names
        refused = tuple(f"{k}." for k in list(ic.REFUSED551) + list(ic.REFUSED608))  # 4.INIX-551: a refused corpus-shaped fixture has no output to compare
        self.assertEqual(sorted(self.compiled), [n for n in ic.reference_names() if not n.startswith(ic.NOT_COMPILED + refused)])

    def test_graph_equals_ibtool(self):  # class names, key sets, value types and values, object order: all in nib.graph
        for case, diff in self.base.items():
            if case not in ic.RESIDUAL:
                self.assertEqual(diff, [], case)

    def test_residual_is_exactly_the_two_solved_frames(self):
        case = ic.WIN_VIEW
        ours = nib.graph(nib.parse(self.compiled[case])); ref = nib.graph(nib.parse(rd(ic.ref_path(case))))
        bad = {a["i"]: bytes.fromhex(b["values"][0][2]).decode() for a, b in zip(ours, ref) if a != b}
        self.assertEqual(bad, ic.RESIDUAL[case])  # reference values of the two frames
        for g, r in zip(ours, ref):  # everything else is identical object for object
            if g["i"] not in bad:
                self.assertEqual(g, r)
        self.assertEqual(len(ours), len(ref))

    def test_matrix_counts_are_computed_not_claimed(self):
        rs = matrix.rows()
        self.assertEqual((len(rs), sum(r[2] for r in rs), sum(r[3] for r in rs), sum(r[4] for r in rs), sum(r[5] for r in rs)),
                         MATRIX_COUNTS)

    def test_macos_uuid_is_random_but_consistent_between_plist_and_nib(self):
        a = macnib.compile_storyboard(rt(f"{FX}/macos/Window.storyboard"), {"stale_frames": True})
        b = macnib.compile_storyboard(rt(f"{FX}/macos/Window.storyboard"), {"stale_frames": True})
        ua = a["Info.plist"]["NSViewControllerIdentifiersToUUIDs"]["NSViewController-WIN-01-vc"]
        ub = b["Info.plist"]["NSViewControllerIdentifiersToUUIDs"]["NSViewController-WIN-01-vc"]
        self.assertNotEqual(ua, ub)
        self.assertRegex(ua, r"^[0-9A-F]{8}(-[0-9A-F]{4}){3}-[0-9A-F]{12}$")
        strings = [bytes(v) for o in nib.parse(a["NSViewController-WIN-01-vc.nib"])["objects"] for k, t, v in o["values"] if k == "NS.bytes"]
        self.assertIn(ua.encode(), strings)
        self.assertNotIn(ub.encode(), strings)

    def test_assembled_storyboardc_directory(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as td:
            # 4.INIX-618: the hand-written Window fixture is refused on this path: ibtool re-solves its frames (a stale button width next to a text field without metrics)
            for sb, sub, ora in (("ios/Main", "ios/Main.storyboardc", ic.ORA), ("ios/LaunchScreen", "ios/LaunchScreen.storyboardc", ic.ORA), ("macos618/AppShow", "macos618/AppShow.storyboardc", ic.ORA10)):
                out = os.path.join(td, os.path.basename(sub))
                p = subprocess.run([sys.executable, "-I", f"{HERE}/xib2nib.py", f"{FX}/{sb}.storyboard", out], capture_output=True, text=True)
                self.assertEqual(p.returncode, 0, p.stderr)
                ref = os.path.join(ora, sub.split("/")[0], "compiled", os.path.basename(sub))
                self.assertEqual(sorted(os.listdir(out)), sorted(os.listdir(ref)))
                for fn in os.listdir(out):
                    if fn == "Info.plist":
                        got, want = plistlib.loads(rd(f"{out}/{fn}")), plistlib.loads(rd(f"{ref}/{fn}"))
                        if "NSViewControllerIdentifiersToUUIDs" in want:  # random per run
                            got.pop("NSViewControllerIdentifiersToUUIDs"); want.pop("NSViewControllerIdentifiersToUUIDs")
                        self.assertEqual(got, want, sub)
                    else:
                        nib.parse(rd(f"{out}/{fn}"))  # a valid archive
            p = subprocess.run([sys.executable, "-I", f"{HERE}/xib2nib.py", f"{FX}/macos/MainMenu.xib", f"{td}/MainMenu.nib"], capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(nib.diff(nib.graph(nib.parse(rd(f"{td}/MainMenu.nib"))), nib.graph(nib.parse(rd(f"{ic.ORA}/macos/compiled/MainMenu.nib")))), [])

    def test_compare_is_order_and_value_sensitive(self):  # the comparison is not vacuous
        ref = nib.graph(nib.parse(rd(ic.ref_path("ios/Main.storyboardc/DET-01-ab-view-DET-01-vw.nib"))))
        swapped = [dict(g) for g in ref]
        swapped[40], swapped[52] = dict(ref[52], i=40), dict(ref[40], i=52)
        self.assertNotEqual(nib.diff(swapped, ref), [])
        tweaked = [dict(g) for g in ref]
        tweaked[9] = dict(ref[9], values=ref[9]["values"][:-1])
        self.assertNotEqual(nib.diff(tweaked, ref), [])
        self.assertNotEqual(nib.diff(ref[:-1], ref), [])

    # (fixture, old, new, cases whose graph must change); every other case must keep its baseline result
    MN, MD = "ios/Main.storyboardc/", "macos/Window.storyboardc/"
    SC, SG = "ios/SizeClasses.storyboardc/WCL-ab-view-WCL-vw.nib", "ios/Segues.storyboardc/"
    NAV, LST, DET = MN + "UINavigationController-NAV-01-ab.nib", MN + "LST-01-ab-view-LST-01-tv.nib", MN + "DET-01-ab-view-DET-01-vw.nib"
    MUTATIONS = [
        ("ios/BadgeView.xib", 'constant="8"', 'constant="9"', {"ios/BadgeView.nib"}),
        ("ios/BadgeView.xib", 'text="Caption"', 'text="Other"', {"ios/BadgeView.nib"}),
        ("ios/BadgeView.xib", 'width="200"', 'width="300"', {"ios/BadgeView.nib"}),
        ("ios/Main.storyboard", 'title="Items"', 'title="Other"', {NAV}),
        ("ios/Main.storyboard", 'selector="refresh:"', 'selector="reload:"', {NAV}),
        ("ios/Main.storyboard", 'systemItem="refresh"', 'systemItem="add"', {NAV}),
        ("ios/Main.storyboard", 'identifier="showDetail"', 'identifier="showOther"', {NAV}),
        ("ios/Main.storyboard", 'constant="20" id="DET-01-c1"', 'constant="21" id="DET-01-c1"', {DET}),
        ("ios/Main.storyboard", '<variation key="heightClass=compact" constant="8"/>', '<variation key="heightClass=compact" constant="9"/>', {DET}),
        ("ios/Main.storyboard", 'heightClass=compact', 'heightClass=regular', {DET}),
        ("ios/Main.storyboard", 'eventType="touchUpInside"', 'eventType="touchDown"', {DET}),
        ("ios/Main.storyboard", 'title="Action"', 'title="Actionx"', {DET}),
        ("ios/Main.storyboard", 'x="20" y="79" width="353"', 'x="20" y="79" width="352"', {DET}),
        ("ios/Main.storyboard", 'selector="didTapAction:"', 'selector="didTapActionx:"', {DET}),
        ("ios/Main.storyboard", 'firstAttribute="top" secondItem="DET-01-sa" secondAttribute="top" constant="60"',
         'firstAttribute="bottom" secondItem="DET-01-sa" secondAttribute="bottom" constant="60"', {DET}),
        ("ios/Main.storyboard", 'text="Header"', 'text="Heade"', {LST}),
        ("ios/Main.storyboard", 'text="Item"', 'text="Itex"', {LST}),  # inside the nested prototype archive
        ("ios/Main.storyboard", 'reuseIdentifier="ItemCell"', 'reuseIdentifier="ItemCelx"', {LST}),
        ("ios/Main.storyboard", 'destination="LST-01-ab" id="LST-01-ds"', 'destination="LST-01-ab" id="LST-01-dx"', set()),  # an id is not output
        ("ios/Main.storyboard", 'customClass="DetailViewController"', 'customClass="DetailViewControllex"', {MN + "UIViewController-DET-01-ab.nib"}),
        ("ios/LaunchScreen.storyboard", 'text="IBFixtures"', 'text="IBFixture"', {"ios/LaunchScreen.storyboardc/01J-lp-oVM-view-Ze5-6b-2t3.nib"}),
        ("ios/LaunchScreen.storyboard", 'pointSize="18"', 'pointSize="19"', {"ios/LaunchScreen.storyboardc/01J-lp-oVM-view-Ze5-6b-2t3.nib"}),
        ("ios/LaunchScreen.storyboard", ' launchScreen="YES"', '', set()),  # the key follows the controller shape, not this flag (4.INIX-119)
        ("capacitor/Main.storyboard", 'customClass="CAPBridgeViewController"', 'customClass="CAPBridgeViewControlle"', {"capacitor/Main.storyboardc/UIViewController-BYZ-38-t0r.nib"}),
        ("ios/SizeClasses.storyboard", '<variation key="widthClass=regular" constant="60"/>', '<variation key="widthClass=regular" constant="61"/>', {SC}),
        ("ios/Segues.storyboard", 'identifier="sheet"', 'identifier="sheex"', {SG + "UIViewController-SEG-ab.nib"}),
        ("ios/FontsColors.storyboard", 'family="Georgia" pointSize="20"', 'family="Georgia" pointSize="21"', {"ios/FontsColors.storyboardc/FNT-ab-view-FNT-vw.nib"}),
        ("ios/Cells.storyboard", 'reuseIdentifier="CellB"', 'reuseIdentifier="CellC"', {"ios/Cells.storyboardc/CEL-ab-view-CEL-tv.nib"}),
        ("macos/MenuBar.xib", 'keyEquivalent="S"', 'keyEquivalent="T"', {"macos/MenuBar.nib"}),
        ("macos/Controls.storyboard", 'title="Enabled"', 'title="Enablex"', {"macos/Controls.storyboardc/CTL-01-vc-view-CTL-01-vw.nib"}),
        ("macos/MainMenu.xib", 'keyEquivalent="q"', 'keyEquivalent="w"', {"macos/MainMenu.nib"}),
        ("macos/MainMenu.xib", 'selector="terminate:"', 'selector="terminate"', {"macos/MainMenu.nib"}),
        ("macos/MainMenu.xib", 'title="Quit IBFixtures"', 'title="Quit"', {"macos/MainMenu.nib"}),
        ("macos/MainMenu.xib", 'x="196"', 'x="197"', {"macos/MainMenu.nib"}),
        ("macos/MainMenu.xib", 'isSeparatorItem="YES"', 'title="-"', {"macos/MainMenu.nib"}),
        ("macos/Window.storyboard", 'selector="run:"', 'selector="runx:"', {ic.WIN_VIEW}),
        ("macos/Window.storyboard", 'title="Status"', 'title="Statux"', {ic.WIN_VIEW}),
        ("macos/Window.storyboard", 'constant="20" id="WIN-01-c1"', 'constant="21" id="WIN-01-c1"', {ic.WIN_VIEW}),
        ("macos/Window.storyboard", 'property="statusField"', 'property="statusFiel"', {ic.WIN_VIEW}),
        ("macos/Window.storyboard", 'customClass="WindowViewController"', 'customClass="WindowViewControllex"', {MD + "NSViewController-WIN-01-vc.nib"}),
    ]

    def test_mutated_input_changes_exactly_the_expected_graphs(self):
        for i, (fixture, old, new, expect) in enumerate(self.MUTATIONS):
            if SLICE and i % SLICE[1] != SLICE[0] - 1:  # 13.INIX-905: a CI cell runs one slice (see main below)
                continue
            path = os.path.normpath(f"{FX}/{fixture}")
            text = rt(path)
            self.assertIn(old, text, (fixture, old))
            res = ic.compare(ic.compile_all(text=lambda p: text.replace(old, new) if os.path.normpath(p) == path else rt(p), targets623=False))  # 4.INIX-623: the target copies add no coverage here
            changed = {c for c in res if res[c] != self.base[c]}
            self.assertEqual(changed, expect, (fixture, old, new))

    # inputs outside the observed shapes must be rejected, never guessed
    REJECT = [
        ("ios/Main.storyboard", 'kind="show"', 'kind="presentation"'),
        ("ios/Main.storyboard", 'key="heightClass=compact"', 'key="orientation=compact"'),
        ("ios/Main.storyboard", 'kind="show"', 'kind="popover"'),
        ("ios/Buttons.storyboard", 'style="plain"', 'style="borderless"'),
        ("ios/FontsColors.storyboard", 'UICTFontTextStyleBody', 'UICTFontTextStyleLargeTitle'),
        ("ios/FontsColors.storyboard", 'systemColor="systemRedColor"', 'systemColor="systemPinkColor"'),
        ("ios/Segues.storyboard", 'modalPresentationStyle="fullScreen"', 'modalPresentationStyle="popover"'),
        ("ios/ConstraintKinds.storyboard", 'multiplier="0.5"', 'multiplier="0.5" relation="greaterThanOrEqual"'),
        ("tvos/Main.storyboard", 'buttonType="system"', 'buttonType="custom"'),
        ("tvos/Main.storyboard", 'targetRuntime="AppleTV"', 'targetRuntime="iOS.CocoaTouch"'),
        ("ios/TabBar.storyboard", '<tabBarItem key="tabBarItem" title="First"', '<tabBarItem key="tabBarItem" badgeValue="1" title="First"'),
        ("macos/Controls.storyboard", 'state="on" inset="2" id="CTL-01-kc"', 'state="off" inset="2" id="CTL-01-kc"'),
        ("macos/MenuBar.xib", 'systemMenu="recentDocuments"', 'systemMenu="services"'),
        ("ios/Main.storyboard", 'style="filled"', 'style="glass"'),
        ("ios/Main.storyboard", 'buttonType="system"', 'buttonType="custom"'),
        ("ios/Main.storyboard", 'systemItem="refresh"', 'systemItem="nonsense"'),
        ("ios/Main.storyboard", 'eventType="touchUpInside"', 'eventType="swipe"'),
        ("ios/Main.storyboard", '<constraint firstItem="DET-01-bt" firstAttribute="centerX"', '<constraint orientation="x" firstItem="DET-01-bt" firstAttribute="centerX"'),
        ("ios/Main.storyboard", 'lineBreakMode="tailTruncation" baselineAdjustment="alignBaselines" adjustsFontSizeToFit="NO" translatesAutoresizingMaskIntoConstraints="NO" id="DET-01-lb"',
         'lineBreakMode="wordWrap" baselineAdjustment="alignBaselines" adjustsFontSizeToFit="NO" translatesAutoresizingMaskIntoConstraints="NO" id="DET-01-lb"'),
        ("ios/Main.storyboard", 'tableViewController', 'collectionViewController'),
        ("ios/BadgeView.xib", '<constraint firstItem="BDG-01-im" firstAttribute="leading"', '<constraint orientation="x" firstItem="BDG-01-im" firstAttribute="leading"'),
        ("capacitor/Main.storyboard", '<viewController', '<tableViewController'),
        ("macos/MainMenu.xib", 'systemMenu="apple"', 'systemMenu="window"'),
        ("macos/MainMenu.xib", 'animationBehavior="default"', 'animationBehavior="none"'),
        ("macos/Window.storyboard", 'metaFont="system"', 'metaFont="message" size="16"'),
        ("macos/Window.storyboard", 'name="labelColor"', 'name="windowFrameColor"'),
        ("macos/Window.storyboard", 'bezelStyle="rounded"', 'bezelStyle="regularSquare"'),
    ]

    def test_unsupported_input_is_rejected(self):
        for fixture, old, new in self.REJECT:
            text = rt(f"{FX}/{fixture}")
            self.assertIn(old, text, (fixture, old))
            with self.assertRaises(ValueError, msg=(fixture, old)):
                ic.compile_all(text=lambda p: text.replace(old, new) if os.path.normpath(p) == os.path.normpath(f"{FX}/{fixture}") else rt(p))
        for fn, src in ((xib2nib.compile_xib, "macos/MainMenu.xib"),
                        (macnib.compile_xib, "ios/BadgeView.xib"), (macnib.compile_storyboard, "ios/Main.storyboard")):
            with self.assertRaises(ValueError, msg=src):
                fn(rt(f"{FX}/{src}"))

    def test_storyboard_info_plist(self):
        for n in ("Main", "LaunchScreen"):
            got = xib2nib.storyboard_info(rt(f"{FX}/ios/{n}.storyboard"))
            self.assertEqual(got, plistlib.loads(rd(f"{ORA}/ios/compiled/{n}.storyboardc/Info.plist")), n)

    def test_unreachable_macos_controller_is_skipped_with_a_warning(self):  # the reference: no nib for the window controller
        sb = macnib.Storyboard(rt(f"{FX}/macos/Window.storyboard"))
        self.assertEqual([c.get("id") for c in sb.reachable()], ["WIN-01-vc"])
        self.assertTrue(any("WIN-01-wc" in w for w in sb.warnings))

    def test_fixtures_are_well_formed(self):
        import xml.etree.ElementTree as ET
        for p in glob.glob(f"{FX}/*/*.storyboard") + glob.glob(f"{FX}/*/*.xib"): ET.parse(p)


SLICE = None  # (K, N): the mutation test runs mutations K, K+N, K+2N, ... only (--mutations K/N)
MUTATION_TEST = "test_mutated_input_changes_exactly_the_expected_graphs"


def _tests(suite):
    for t in suite:
        yield from _tests(t) if isinstance(t, unittest.TestSuite) else [t]


if __name__ == "__main__":
    # 13.INIX-905: the mutation test is about 70% of the run time. CI runs it as N cells, `--mutations K/N` for K in 1..N, and every other test
    # as one more cell, `--skip-mutations`. No argument runs every test as before. The cells together run every test and every mutation once.
    a = sys.argv[1:]
    if len(a) == 2 and a[0] == "--mutations" and re.fullmatch(r"[1-9]\d*/[1-9]\d*", a[1]) and int(a[1].split("/")[0]) <= int(a[1].split("/")[1]):
        SLICE = tuple(int(x) for x in a[1].split("/"))
        if not Compiler.MUTATIONS[SLICE[0] - 1::SLICE[1]]: sys.exit(f"--mutations {a[1]}: no mutation in this slice ({len(Compiler.MUTATIONS)} mutations)")  # an empty slice would pass with no test
        unittest.main(argv=[sys.argv[0], "Compiler." + MUTATION_TEST])
    elif a == ["--skip-mutations"]:
        suite = unittest.TestSuite(t for t in _tests(unittest.defaultTestLoader.loadTestsFromModule(sys.modules["__main__"])) if not t.id().endswith("." + MUTATION_TEST))
        sys.exit(0 if unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful() else 1)
    elif a:
        sys.exit("usage: selftest.py [--mutations K/N | --skip-mutations]")
    else:
        unittest.main()
