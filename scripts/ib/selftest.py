#!/usr/bin/env python3
"""Offline self-test for the NIB reader and the XIB/storyboard compilers: python3 -I scripts/ib/selftest.py
Uses only committed files: examples/ib-fixtures and the digests of what real ibtool wrote for them (oracle_record.json.gz, see ibcompare.py)."""
import glob, os, plistlib, re, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import nibarchive as nib, xib2nib, macnib, ibcompare as ic, matrix
ROOT = os.path.join(HERE, "..", "..")
FX = ic.FX


def rd(p):
    with open(p, "rb") as f:
        return f.read()


def rt(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


_ALL = {}


def everything():
    """Every recorded document compiled once: (cases, refusals, comparison with the record). A case that equals ibtool's digest is ibtool's file."""
    if not _ALL:
        out = ic.compile_all(); _ALL.update(out=out, refused=dict(ic.REFUSED), res=ic.compare(out))
    return _ALL["out"], _ALL["refused"], _ALL["res"]


def nibs():
    """Every compiled nib that equals ibtool's file, by case id."""
    out, _, res = everything()
    return {c: d for c, d in out.items() if c.endswith(".nib") and not res[c]}


class Reader(unittest.TestCase):
    def test_record_is_present(self):
        for x, docs, files in (("26", 1050, 3598), ("27", 1051, 3601)):
            r = ic.record(x)
            self.assertEqual((len(r["documents"]), sum(map(len, r["documents"].values())), len(r["watch"])), (docs, files, 374), x)

    def test_every_nib_roundtrips_byte_exact(self):
        for c, b in nibs().items():
            a = nib.parse(b)
            self.assertEqual(nib.write(a["objects"], a["classes"], a["class_extras"], a["keys"], a["tail"]), b, c)

    def test_every_file_equals_ibtools(self):
        out, refused, res = everything()
        self.assertEqual((refused, [c for c, d in res.items() if d]), ({}, []))
        self.assertEqual(sorted(out), ic.reference_names())  # nothing skipped, nothing extra

    def test_size_class_descendant_order_counts(self):
        case = "ios/SizeClasses.storyboardc/WCL-ab-view-WCL-vw.nib"
        files = ic.compile_all(only=ic.split(case)[0])
        self.assertFalse(any(ic.compare(files).values()))
        a = nib.parse(files[case])
        entries, = (o["values"] for o in a["objects"] if o["class"] == "NSSet" and len(o["values"]) > 1)
        first, second = entries[:2]
        entries[:2] = [(*first[:2], second[2]), (*second[:2], first[2])]
        swapped = nib.write(a["objects"], a["classes"], a["class_extras"], a["keys"], a["tail"])
        self.assertEqual(ic.graph_digest(swapped), ic.graph_digest(files[case]))
        self.assertTrue(ic.compare({**files, case: swapped})[case])

    def test_apple_refusals(self):
        rest = ic.not_covered()  # every other fixture is an error of ibtool too, and the compiler refuses it
        self.assertEqual((tuple(rest), all(rest.values())), (ic.NO_OUTPUT, True), rest)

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

    def test_xcode27_mode(self):  # 4.INIX-519: INIX_IB_XCODE=27 against the Xcode 27.0 runs
        r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "ibcompare.py")], env={**os.environ, "INIX_IB_XCODE": "27"}, capture_output=True, text=True)
        lines = r.stdout.splitlines(); rest = [l for l in lines if not l.startswith("equal ")]
        self.assertEqual((r.returncode, len(lines), len(rest)), (0, 3602, 1), r.stderr[-500:] or rest)
        self.assertTrue(rest[0].startswith("refused, as ibtool does macos626/FUserFixed.storyboard"), rest)

    def test_corpus551_struts_and_forward_targets(self):  # 4.INIX-551, mo-2fys2j: accept non-standard struts, sizable flags and deployment targets >= 28.0
        # 4.INIX-623: deployment targets 14.0 to 27.0 byte-equal. 4.INIX-625: every window position mask (PosPartial, PosRight, macos625)
        for ok in ('leftStrut="NO"', 'leftStrut="YES" widthSizable="YES"'):
            x = rt(f"{FX}/macos625/SbL.storyboard").replace('leftStrut="YES"', ok)
            self.assertIn("Info.plist", macnib.compile_storyboard(x, {"minimum_target": "12.0"}))
            self.assertTrue(macnib.compile_xib(rt(f"{FX}/macos625/XibL.xib").replace('leftStrut="YES"', ok)))
        for bad in ('bogusStrut="YES"', 'leftStrut="MAYBE"'):
            x = rt(f"{FX}/macos625/SbL.storyboard").replace('leftStrut="YES"', bad)
            with self.assertRaisesRegex(ValueError, "YES or NO"):
                macnib.compile_storyboard(x, {"minimum_target": "12.0"})
            with self.assertRaisesRegex(ValueError, "YES or NO"):
                macnib.compile_xib(rt(f"{FX}/macos625/XibL.xib").replace('leftStrut="YES"', bad))
        x = rt(f"{FX}/macos618/ShowOne.storyboard")
        self.assertIn("Info.plist", macnib.compile_storyboard(x, {"minimum_target": "28.0"}))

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
            self.assertEqual(got, {"equal": 1062, "refused": 0, "WRONG": 0}, lane)  # mo-hmukin: 24 titles by their whole measured width
        self.assertEqual(len(macnib.metrics()["specs"]), 56)
        self.assertEqual(macnib.text_width("OK 中"), macnib.text_width("OK ") + macnib.text_width("中"))  # Han after a space: sampled kind, additive
        self.assertEqual({k: len(v) for k, v in macnib.metrics()["titles"].items()}, {".AppleSystemUIFont@13.0": 24})
        # a measured title says nothing about its parts or about another font
        for title, why in (("😀😀", "outside the measured repertoire"), ("e\u0301a", "outside the measured repertoire"), ("ひら", "was not measured"), ("Tab\tY", "outside")):
            with self.assertRaisesRegex(ValueError, why): macnib.text_width(title)
        with self.assertRaisesRegex(ValueError, "was not measured"): macnib.text_width("Привет", ".AppleSystemUIFont@16.0")
        with self.assertRaisesRegex(ValueError, "outside the measured repertoire"): macnib.text_width("😀", next(k for k in macnib.metrics()["fonts"] if k != ".AppleSystemUIFont@13.0"))
        x = rt(f"{FX}/macos626/FHelvetica.storyboard")
        with self.assertRaisesRegex(ValueError, "Papyrus"):
            macnib.compile_storyboard(x.replace('name="Helvetica"', 'name="Papyrus"'), {"minimum_target": "12.0"})
        with self.assertRaisesRegex(ValueError, "font name is required"):
            macnib.Storyboard(rt(f"{FX}/macos626/FUserFixed.storyboard"))

    def test_watchkit_storyboards(self):  # 4.INIX-618, 4.INIX-624: watch618 and watch624 against Xcode 26.0 and 27.0, compile and link: equal or refused, never wrong
        import cfplist, gen_fixtures_624, watchsb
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
        self.assertEqual(len(gen_fixtures_624.link_probes()), 58)
        # a changed document or a changed order is WRONG: the check is not vacuous
        run = ic.record("26")["watch"]["watch618/Id32"]; good = watchsb.fixture("watch618/Id32")
        self.assertEqual(watchsb.check(good, run), "equal-order")
        self.assertEqual(watchsb.check(good, {k: v for k, v in run.items() if k != "order"}), "WRONG: compile")
        self.assertEqual(watchsb.check(good, {**run, "linked": run["compiled"]}), "WRONG: link")
        # a reference order that no linear-probed table can hold is refused, not written
        t = watchsb.fixture("watch618/Id32")
        keys = watchsb.controller_order(watchsb.compile_interface(t, "WatchExt"))
        bad = keys[::-1]
        self.assertFalse(cfplist.is_table_order(bad))
        with self.assertRaisesRegex(ValueError, "not a layout"):
            watchsb.compile_interface(t, "WatchExt", bad)

    def test_notification_diagnostics(self):
        # Xcode 26.0 and 27.0, inix-624 compile logs. These are failed
        # compiles on the Mac, including NotifyImage, which has no alert outlet.
        missing = ":cc01-aa-001: error: Static notification controller has no notificationAlertLabel outlet connected. [12]"
        exception = ": error: Exception while running ibtool: *** -[NSArray arrayByAddingObject:]: object cannot be nil"
        tool = os.path.join(ROOT, "scripts/swiftbuild/standins/ibtool.py")
        for name, diagnostic in (("NotifyImage", missing), ("NotifyNoOutlet", missing), ("NotifyNoCategory", exception)):
            src = f"{FX}/watch624/{name}.storyboard"
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                result = subprocess.run([sys.executable, "-I", tool, "--target-device", "watch", "--module", "WatchExt",
                                         "--compile", f"{tmp}/Interface.storyboardc", "--output-partial-info-plist", f"{tmp}/info.plist", src],
                                        capture_output=True)
                self.assertEqual((result.returncode, result.stdout, result.stderr, os.listdir(tmp)),
                                 (1, b"", (src + diagnostic + "\n").encode(), []))

    def test_top_level_cells_608(self):  # 4.INIX-608: top-level cell, reusable view and tap recogniser XIBs; byte-equal (counted above) or refused with the reason
        def check(source, old, new, why=None):
            self.assertIn(old, source)
            changed = source.replace(old, new, 1)
            if ic.LANE == "26":
                with self.assertRaisesRegex((ValueError, KeyError), why or ".*", msg=new):
                    xib2nib.compile_xib(changed)
            else:
                # Xcode 27 accepts these. A symbolic standard spacing
                # constraint discards the constant stored by the editor.
                unchanged = old == 'constant="20" symbolic="YES"'
                self.assertEqual(xib2nib.compile_xib(source)[0] == xib2nib.compile_xib(changed)[0], unchanged, new)

        ck = rt(f"{FX}/ios608/CellCheck608.xib")  # selection style none and a checkmark were measured together only, so each one alone stays refused
        for old, new, why in ((' accessoryType="checkmark"', "", "selection style"), ('selectionStyle="none"', 'selectionStyle="default"', "disclosure indicator"),
                              ('accessoryType="checkmark"', 'accessoryType="detailButton"', "disclosure indicator")):
            check(ck, old, new, why)
        pk = rt(f"{FX}/ios608/CellPicker608.xib")
        for old, new, why in (('constant="8" symbolic="YES"', 'constant="8" symbolic="YES" priority="999"', "symbolic"),
                              ('constant="20" symbolic="YES"', 'constant="16" symbolic="YES"', "symbolic"),
                              ('minY="0.0" maxX="0.0"', 'minY="0.0" maxX="4"', "separator inset"),
                              ('selectionStyle="default"', 'selectionStyle="blue"', "selection style"),
                              ("</tableViewCell>", '</tableViewCell><tapGestureRecognizer id="PK8-tg-001"/>', "top-level objects"),
                              ('destination="PK8-lb-001" id="PK8-o2-001"', 'destination="PK8-c4-001" id="PK8-o2-001"', "PK8-c4-001")):
            check(pk, old, new, why)
        vt = rt(f"{FX}/ios608/ViewTap608.xib")
        for old, new in (('property="titleLabel"', 'property="aLabel"'),  # outlet now sorts before the collection: the two fitted orders differ
                         ('selector="didTap:" destination="VT8-vw-001"', 'selector="didTap:" destination="-1"'),
                         ('<tapGestureRecognizer id="VT8-tg-001">', '<tapGestureRecognizer numberOfTapsRequired="2" id="VT8-tg-001">')):
            check(vt, old, new)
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
        for c, b in nibs().items():
            a = nib.parse(b); n = len(a["objects"])
            for o in a["objects"]:
                for k, t, v in o["values"]:
                    if t == "object": self.assertLess(v, n, c)

    def test_known_content(self):
        a = nib.parse(nibs()["ios/BadgeView.nib"])
        self.assertEqual(len(a["objects"]), 41 if ic.LANE == "27" else 42)
        self.assertEqual(a["objects"][0]["class"], "NSObject")
        self.assertIn("UIRuntimeOutletConnection", a["classes"])

    def test_negative(self):
        good = nibs()["ios/BadgeView.nib"]
        for bad in (b"", b"NIBArchiv", b"XIBArchive" + good[10:], good[:10] + b"\x02\0\0\0" + good[14:], good[:200]):
            with self.assertRaises((ValueError, IndexError, Exception), msg=bad[:12]):
                nib.parse(bad)


MATRIX_COUNTS = (34, 34, 34, 34, 0)  # rows, parsed, compiled, equal, unsupported (mo-hmukin: the two Window rows and the table view row)


class Compiler(unittest.TestCase):
    base = None

    @classmethod
    def setUpClass(cls):
        cls.compiled, _, cls.base = everything()

    def test_the_window_frames_are_solved(self):  # mo-hmukin: the hand-written Window fixture holds stale frames, ibtool solves both
        g = nib.graph(nib.parse(self.compiled[ic.WIN_VIEW]))
        frames = [bytes.fromhex(g[v]["values"][0][2]).decode() for o in g for k, _, v in o["values"] if k == "NSFrame"]
        self.assertEqual(frames, ["{{18, 234}, {444, 16}}", "{{216, 20}, {48, 24}}"])  # the label pinned to both sides, the centred button

    def test_matrix_counts_are_computed_not_claimed(self):
        rs = matrix.rows(self.compiled)
        self.assertEqual((len(rs), sum(r[2] for r in rs), sum(r[3] for r in rs), sum(r[4] for r in rs), sum(r[5] for r in rs)),
                         MATRIX_COUNTS)

    def test_macos_uuid_is_random_but_consistent_between_plist_and_nib(self):
        a = macnib.compile_storyboard(rt(f"{FX}/macos/Window.storyboard"))
        b = macnib.compile_storyboard(rt(f"{FX}/macos/Window.storyboard"))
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
            for doc in ("ios/Main.storyboardc", "ios/LaunchScreen.storyboardc", "macos618/AppShow.storyboardc", "macos/Window.storyboardc"):
                out = os.path.join(td, doc.replace("/", "-"))
                p = subprocess.run([sys.executable, "-I", f"{HERE}/xib2nib.py", ic.source(doc), out], capture_output=True, text=True)
                self.assertEqual(p.returncode, 0, p.stderr)
                files = {fn: rd(f"{out}/{fn}") for fn in os.listdir(out)}
                self.assertEqual(sorted(files), sorted(ic.record()["documents"][doc]))
                if doc.startswith("ios/"): self.assertEqual(ic.digests(files), ic.record()["documents"][doc], doc)
                else: self.assertEqual(ic.digests({"Info.plist": files["Info.plist"]})["Info.plist"], ic.record()["documents"][doc]["Info.plist"], doc)  # the nibs' connections have the run's order
            p = subprocess.run([sys.executable, "-I", f"{HERE}/xib2nib.py", f"{FX}/macos/MainMenu.xib", f"{td}/MainMenu.nib"], capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(ic.digests({"": rd(f"{td}/MainMenu.nib")}), ic.record()["documents"]["macos/MainMenu.nib"])

    def test_compare_is_order_and_value_sensitive(self):  # the comparison is not vacuous
        data = nibs()["ios/Main.storyboardc/DET-01-ab-view-DET-01-vw.nib"]; ref = nib.graph(nib.parse(data))
        swapped = [dict(g) for g in ref]
        swapped[40], swapped[52] = dict(ref[52], i=40), dict(ref[40], i=52)
        self.assertNotEqual(nib.diff(swapped, ref), [])
        tweaked = [dict(g) for g in ref]
        tweaked[9] = dict(ref[9], values=ref[9]["values"][:-1])
        self.assertNotEqual(nib.diff(tweaked, ref), [])
        self.assertNotEqual(nib.diff(ref[:-1], ref), [])
        # the digests: one changed byte, a UUID used twice where ibtool used two, and a missing file each show
        case = "ios/Main.storyboardc/DET-01-ab-view-DET-01-vw.nib"; sb = {c: d for c, d in self.compiled.items() if c.startswith("ios/Main.storyboardc/")}
        self.assertEqual([c for c, d in ic.compare(sb).items() if d], [])
        self.assertEqual([c for c, d in ic.compare({**sb, case: data[:-1] + bytes([data[-1] ^ 1])}).items() if d], [case])
        self.assertEqual([c for c, d in ic.compare({c: d for c, d in sb.items() if c != case}).items() if d], [case])
        u, v = b"01234567-89AB-CDEF-0123-456789ABCDEF", b"11234567-89AB-CDEF-0123-456789ABCDEF"
        self.assertEqual(ic.digests({"a": u + v}), ic.digests({"a": v + u}))
        self.assertNotEqual(ic.digests({"a": u + v}), ic.digests({"a": u + u}))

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
            # everything() already checked the unchanged files. Rebuild every
            # document that uses the edited source, excluding target copies.
            docs = [d for d in ic.record()["documents"] if not d.startswith("macos623-") and os.path.normpath(ic.source(d)) == path]
            self.assertTrue(docs, fixture)
            res = {}
            for doc in docs:
                files = ic.compile_all(text=lambda _: text.replace(old, new), only=doc)
                self.assertFalse(ic.REFUSED, ic.REFUSED)
                res.update(ic.compare(files))
            changed = {c for c in res if res[c] != self.base[c]}
            self.assertEqual(changed, expect, (fixture, old, new))

    # invalid or cross-toolkit inputs must be rejected, never guessed
    REJECT = [
        ("ios/Main.storyboard", 'key="heightClass=compact"', 'key="orientation=compact"'),
        ("tvos/Main.storyboard", 'targetRuntime="AppleTV"', 'targetRuntime="iOS.CocoaTouch"'),
        ("ios/Main.storyboard", 'systemItem="refresh"', 'systemItem="nonsense"'),
        ("ios/Main.storyboard", 'eventType="touchUpInside"', 'eventType="swipe"'),
        ("ios/Main.storyboard", '<constraint firstItem="DET-01-bt" firstAttribute="centerX"', '<constraint orientation="x" firstItem="DET-01-bt" firstAttribute="centerX"'),
        ("ios/BadgeView.xib", '<constraint firstItem="BDG-01-im" firstAttribute="leading"', '<constraint orientation="x" firstItem="BDG-01-im" firstAttribute="leading"'),
    ]
    # real Apple IB features accepted deterministically (mo-2fys2j)
    ACCEPTED = [
        ("ios/Buttons.storyboard", 'style="plain"', 'style="borderless"'),
        ("macos/Controls.storyboard", 'state="on" inset="2" id="CTL-01-kc"', 'state="off" inset="2" id="CTL-01-kc"'),
        ("macos/MenuBar.xib", 'systemMenu="recentDocuments"', 'systemMenu="services"'),
        ("macos/MainMenu.xib", 'systemMenu="apple"', 'systemMenu="window"'),
        ("macos/MainMenu.xib", 'animationBehavior="default"', 'animationBehavior="none"'),
        ("macos/Window.storyboard", 'metaFont="system"', 'metaFont="message" size="16"'),
        ("macos/Window.storyboard", 'name="labelColor"', 'name="windowFrameColor"'),
        ("macos/Window.storyboard", 'bezelStyle="rounded"', 'bezelStyle="regularSquare"'),
    ]
    # Xcode 27 added these UIKit shapes. Each edit must affect the output.
    REJECT_26 = [
        ("ios/Main.storyboard", 'kind="show"', 'kind="presentation"'),
        ("ios/Main.storyboard", 'kind="show"', 'kind="popover"'),
        ("ios/FontsColors.storyboard", 'UICTFontTextStyleBody', 'UICTFontTextStyleLargeTitle'),
        ("ios/FontsColors.storyboard", 'systemColor="systemRedColor"', 'systemColor="systemPinkColor"'),
        ("ios/Segues.storyboard", 'modalPresentationStyle="fullScreen"', 'modalPresentationStyle="popover"'),
        ("ios/ConstraintKinds.storyboard", 'multiplier="0.5"', 'multiplier="0.5" relation="greaterThanOrEqual"'),
        ("tvos/Main.storyboard", 'buttonType="system"', 'buttonType="custom"'),
        ("ios/TabBar.storyboard", '<tabBarItem key="tabBarItem" title="First"', '<tabBarItem key="tabBarItem" badgeValue="1" title="First"'),
        ("ios/Main.storyboard", 'style="filled"', 'style="glass"'),
        ("ios/Main.storyboard", 'buttonType="system"', 'buttonType="custom"'),
        ("ios/Main.storyboard", 'lineBreakMode="tailTruncation" baselineAdjustment="alignBaselines" adjustsFontSizeToFit="NO" translatesAutoresizingMaskIntoConstraints="NO" id="DET-01-lb"',
         'lineBreakMode="wordWrap" baselineAdjustment="alignBaselines" adjustsFontSizeToFit="NO" translatesAutoresizingMaskIntoConstraints="NO" id="DET-01-lb"'),
        ("ios/Main.storyboard", 'tableViewController', 'collectionViewController'),
        ("capacitor/Main.storyboard", '<viewController', '<tableViewController'),
    ]

    def test_unsupported_input_is_rejected(self):
        for fixture, old, new in self.REJECT + self.REJECT_26:
            text = rt(f"{FX}/{fixture}")
            self.assertIn(old, text, (fixture, old))
            doc = os.path.splitext(fixture)[0] + (".storyboardc" if fixture.endswith("storyboard") else ".nib")
            if ic.LANE == "27" and (fixture, old, new) in self.REJECT_26:
                compiled = ic.compile_one(doc, text.replace(old, new))
                self.assertNotEqual(ic.digests({k: ic.plain(v) for k, v in compiled.items()}),
                                    ic.record()["documents"][doc], (fixture, old))
            else:
                with self.assertRaises(ValueError, msg=(fixture, old)): ic.compile_one(doc, text.replace(old, new))
        for fixture, old, new in self.ACCEPTED:
            text = rt(f"{FX}/{fixture}")
            self.assertIn(old, text, (fixture, old))
            doc = os.path.splitext(fixture)[0] + (".storyboardc" if fixture.endswith("storyboard") else ".nib")
            compiled = ic.compile_one(doc, text.replace(old, new))
            self.assertTrue(compiled, (fixture, old))
        # Assert exact decoded fields for newly supported macOS shapes (mo-2fys2j)
        ctrl = ic.compile_one("macos/Controls.storyboardc", rt(f"{FX}/macos/Controls.storyboard").replace('state="on" inset="2" id="CTL-01-kc"', 'state="off" inset="2" id="CTL-01-kc"'))
        btn_cells = [dict((k, v) for k, _, v in o["values"]) for o in nib.parse(ctrl["CTL-01-vc-view-CTL-01-vw.nib"])["objects"] if o["class"] == "NSButtonCell"]
        self.assertIn(67108864, [c.get("NSCellFlags") for c in btn_cells])
        # Missing checkbox state defaults to "off" (67108864)
        ctrl_nostate = ic.compile_one("macos/Controls.storyboardc", rt(f"{FX}/macos/Controls.storyboard").replace('state="on" inset="2" id="CTL-01-kc"', 'inset="2" id="CTL-01-kc"'))
        btn_cells_ns = [dict((k, v) for k, _, v in o["values"]) for o in nib.parse(ctrl_nostate["CTL-01-vc-view-CTL-01-vw.nib"])["objects"] if o["class"] == "NSButtonCell"]
        self.assertIn(67108864, [c.get("NSCellFlags") for c in btn_cells_ns])
        # Sized font on non-measured control (pop-up button) uses measured font table (system@11 -> flags 3100)
        ctrl_f11 = ic.compile_one("macos/Controls.storyboardc", rt(f"{FX}/macos/Controls.storyboard").replace('<font key="font" metaFont="menu"/>', '<font key="font" metaFont="system" size="11"/>', 1))
        f11_objs = nib.parse(ctrl_f11["CTL-01-vc-view-CTL-01-vw.nib"])["objects"]
        f11_flags = [(fv["NSSize"], fv["NSfFlags"]) for o in f11_objs if o["class"] == "NSFont" for fv in [dict((k, v) for k, _, v in o["values"])]]
        self.assertIn((11.0, 3100), f11_flags)
        # menu size="13" keeps flags 1558 and uses its own cache key
        ctrl_m13 = ic.compile_one("macos/Controls.storyboardc", rt(f"{FX}/macos/Controls.storyboard").replace('<font key="font" metaFont="menu"/>', '<font key="font" metaFont="menu" size="13"/>', 1))
        m13_objs = nib.parse(ctrl_m13["CTL-01-vc-view-CTL-01-vw.nib"])["objects"]
        m13_flags = [(fv["NSSize"], fv["NSfFlags"]) for o in m13_objs if o["class"] == "NSFont" for fv in [dict((k, v) for k, _, v in o["values"])]]
        self.assertIn((13.0, 1558), m13_flags)
        for beh, code in (("none", 2), ("documentWindow", 3), ("utilityWindow", 4), ("alertPanel", 5)):
            xib_out = ic.compile_one("macos/MainMenu.nib", rt(f"{FX}/macos/MainMenu.xib").replace('animationBehavior="default"', f'animationBehavior="{beh}"'))
            wins = [dict((k, v) for k, _, v in o["values"]) for o in nib.parse(xib_out[""])["objects"] if o["class"] == "NSWindowTemplate"]
            self.assertEqual([w.get("NSWindowAnimationBehavior") for w in wins], [code], beh)
            sb_out = macnib.compile_storyboard(rt(f"{FX}/macos625/SbL.storyboard").replace('animationBehavior="default"', f'animationBehavior="{beh}"'), {"minimum_target": "12.0"})
            sb_wins = [dict((k, v) for k, _, v in o["values"]) for o in nib.parse(sb_out["NSWindowController-wc00-aa-001.nib"])["objects"] if o["class"] == "NSWindowTemplate"]
            self.assertEqual([w.get("NSWindowAnimationBehavior") for w in sb_wins], [code], beh)
        # Check exact typeface/flags for boldSystem, user, label and reject size="0"
        win_base = rt(f"{FX}/macos/Window.storyboard")
        for attr, want_name, want_size, want_flags in (
            ('metaFont="boldSystem"', b".AppleSystemUIFontBold", 13.0, 2072),
            ('metaFont="user" size="99"', b"Helvetica", 99.0, 273),
            ('metaFont="label" size="99"', b".AppleSystemUIFont", 99.0, 2843),
            ('metaFont="message" size="16"', b".AppleSystemUIFont", 16.0, 1044),
        ):
            out = ic.compile_one("macos/Window.storyboardc", win_base.replace('metaFont="system"', attr))
            objs = nib.parse(out["WIN-01-vc-view-WIN-01-vw.nib"])["objects"]
            got = [(bytes(dict((k, v) for k, _, v in objs[int(fv["NSName"])]["values"])["NS.bytes"]), fv["NSSize"], fv["NSfFlags"])
                   for o in objs if o["class"] == "NSFont" for fv in [dict((k, v) for k, _, v in o["values"])]]
            self.assertIn((want_name, want_size, want_flags), got, attr)
        with self.assertRaises(ValueError):
            ic.compile_one("macos/Window.storyboardc", win_base.replace('metaFont="system"', 'metaFont="system" size="0"'))
        for fn, src in ((xib2nib.compile_xib, "macos/MainMenu.xib"),
                        (macnib.compile_xib, "ios/BadgeView.xib"), (macnib.compile_storyboard, "ios/Main.storyboard")):
            with self.assertRaises(ValueError, msg=src):
                fn(rt(f"{FX}/{src}"))

    def test_storyboard_info_plist(self):
        for n in ("Main", "LaunchScreen"):
            got = xib2nib.storyboard_info(rt(f"{FX}/ios/{n}.storyboard"))
            self.assertEqual(ic.digests({"": got.binary()})[""], ic.record()["documents"][f"ios/{n}.storyboardc"]["Info.plist"], n)

    def test_unreachable_macos_controller_is_skipped_with_a_warning(self):  # the reference: no nib for the window controller
        sb = macnib.Storyboard(rt(f"{FX}/macos/Window.storyboard"))
        self.assertEqual([c.get("id") for c in sb.reachable()], ["WIN-01-vc"])
        self.assertTrue(any("WIN-01-wc" in w for w in sb.warnings))

    def test_fixtures_are_well_formed(self):
        import xml.etree.ElementTree as ET
        broken = {"accessibility-order-lguNone.storyboard"}  # an attribute given twice, on purpose: ibtool refuses it (selftest_uikit.py)
        for p in glob.glob(f"{FX}/*/*.storyboard") + glob.glob(f"{FX}/*/*.xib"):
            if os.path.basename(p) not in broken: ET.parse(p)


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
