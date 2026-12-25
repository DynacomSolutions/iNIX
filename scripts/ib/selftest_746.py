#!/usr/bin/env python3
"""10.INIX-746 self-test: macnib.py against the Mac record of the Safari Web Extension converter's Main.storyboard (real ibtool, Xcode 27.0).

Usage: python3 -I scripts/ib/selftest_746.py     (exit 0 on success)

The record docs/research/artifacts/inix-746/storyboard-record.txt is the log of scripts/safari-ext/oracle746ib.sh. Its input is the TEXT section of
converter-record.txt. This test rebuilds the six variants with the script's own edits (checked against the sha256 in the record's INPUT section),
unpacks every compiled and linked .storyboardc and the XCODE section's app copy with scripts/ib/extract_oracle.py, then compiles each variant on Linux
and compares the bytes of every file. Each ibtool run draws its own random UUIDs and connection order, so the compiler is given the reference run's
(the same step as ibcompare.mac_uuids takes for the older records); everything else must equal byte for byte.
"""
import hashlib, os, re, shutil, sys, tempfile, unittest
from unittest import mock
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import plistlib
import extract_oracle, ibcompare as ic, macnib, nibarchive as nib, xib2nib
ROOT = os.path.join(HERE, "..", "..")
ART = os.path.join(ROOT, "docs/research/artifacts/inix-746")
NAME = "Acorn Browser Connector"
MODULE, TARGET = "Acorn_Browser_Connector", "26.5"
# the variants in the order that the oracle script lists them, nearest to the old compiler first for the report
VARIANTS = ("NOREST_NOWEB_NOOUTLET", "NOWEB_NOOUTLET", "NOREST", "NOWEB", "BASE", "BASE_PLAIN")


def rt(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def section(record):
    """The converter's Main.storyboard: the record section less the blank line that the next marker's echo wrote."""
    lines = rt(record).split("\n")
    i = lines.index(f"=== INIX-746 TEXT {NAME}/{NAME}/Base.lproj/Main.storyboard") + 1
    j = next(k for k in range(i, len(lines)) if lines[k].startswith("=== INIX-746 "))
    return "\n".join(lines[i:j - 1]) + "\n"


def variants(base):
    """The six documents of oracle746ib.sh: the same edits as its sed, awk and perl lines."""
    norest = base.replace(' restorable="NO"', "")
    out_lines, skip = [], False
    for ln in base.split("\n"):  # drop from the <wkWebView line to the </wkWebView> line
        if re.match(r" *<wkWebView ", ln): skip = True
        if not skip: out_lines.append(ln)
        if re.match(r" *</wkWebView>", ln): skip = False
    noweb = "\n".join(out_lines)
    nooutlet = re.sub(r'\n[ \t]*<connections>\n[ \t]*<outlet property="webView"[^\n]*\n[ \t]*</connections>', "", noweb)
    return {"BASE": base, "BASE_PLAIN": base, "NOREST": norest, "NOWEB": noweb, "NOWEB_NOOUTLET": nooutlet,
            "NOREST_NOWEB_NOOUTLET": nooutlet.replace(' restorable="NO"', "")}


class Record(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="selftest746-", dir=os.environ.get("TMPDIR") or None)
        cls.log = rt(os.path.join(ART, "storyboard-record.txt"))
        extract_oracle.extract(cls.log, cls.tmp)
        cls.docs = variants(section(os.path.join(ART, "converter-record.txt")))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def files(self, label):
        d = os.path.join(self.tmp, "746ib", label)
        return {fn: open(os.path.join(d, fn), "rb").read() for fn in sorted(os.listdir(d))}

    def compiled(self, variant, ref):
        """macnib's output for a variant with the UUIDs and orders of the reference run, as bytes per file."""
        xml = self.docs[variant]
        refdir = os.path.join(self.tmp, "746ib", ref)
        with mock.patch.object(ic, "ref_path", lambda case: os.path.join(refdir, case.split("/", 2)[2])):
            uuids = ic.mac_uuids("Main", xml)
        try: files = macnib.compile_storyboard(xml, {**uuids, "minimum_target": TARGET, "module": MODULE, "localizable": True})
        except ValueError as e: self.fail(f"{variant} against {ref}: macnib refuses the document: {e}")  # the stand-in's own refusal
        out = os.path.join(self.tmp, "out", ref)  # the bytes that the ibtool stand-in writes
        xib2nib.write_storyboardc(files, out)
        return {fn: open(os.path.join(out, fn), "rb").read() for fn in sorted(os.listdir(out))}

    def compare(self, variant, ref):
        """Every file byte for byte, Info.plist included (ibtool's own binary layout, see macnib.plist_bytes)."""
        want = self.files(ref)
        got = self.compiled(variant, ref)
        self.assertEqual(sorted(got), sorted(want), f"{variant} against {ref}: files")
        for fn in want:
            if got[fn] != want[fn]:
                why = f"plist {plistlib.loads(got[fn])} != {plistlib.loads(want[fn])}" if fn.endswith(".plist") else "; ".join(nib.diff(nib.graph(nib.parse(got[fn])), nib.graph(nib.parse(want[fn])))[:3]) or "same graph, other bytes"
                self.fail(f"{variant} against {ref}: {fn} differs ({len(got[fn])} bytes, record {len(want[fn])}): {why}")

    def test_input_sha256_matches_record(self):  # the variants rebuilt here are the documents that the Mac compiled
        want = dict(re.findall(r"^(\w+) \d+ bytes \d+ lines sha256 (\w{64})$", self.log, re.M))
        self.assertEqual(sorted(want), sorted(VARIANTS))
        for v in VARIANTS:
            self.assertEqual(hashlib.sha256(self.docs[v].encode()).hexdigest(), want[v], v)

    def test_linking_copies_the_compiled_files(self):  # ibtool --link leaves every byte as compiled (the stand-in copies the folder)
        for v in VARIANTS:
            self.assertEqual(self.files(f"{v}/linked"), self.files(f"{v}/compiled"), v)

    def test_plist_layout_of_every_committed_macos_reference(self):  # the binary layout rule of macnib.plist_bytes, given each file's own dictionary order
        import glob, re
        n = 0
        for p in glob.glob(os.path.join(ART, "..", "**", "Info.plist"), recursive=True) + glob.glob(os.path.join(self.tmp, "746ib", "*", "*", "Info.plist")):
            b = open(p, "rb").read()
            if not b.startswith(b"bplist00") or b"NSViewControllerIdentifiersToNibNames" not in b: continue
            d = plistlib.loads(b)  # plistlib keeps the order of the file
            names = {k for k in d["NSViewControllerIdentifiersToNibNames"] if not re.match(r"NS(Window|View)Controller-", k)}  # a storyboard identifier is not a generated name
            self.assertEqual(macnib.plist_bytes(d, names), b, p); n += 1
        self.assertGreaterEqual(n, 1)

    def test_variants_byte_equal_to_ibtool(self):  # nearest to the old compiler first
        for v in VARIANTS:
            for stage in ("compiled", "linked"):
                with self.subTest(variant=v, stage=stage):
                    self.compare(v, f"{v}/{stage}")

    def test_ibtool_standin_in_base_lproj(self):  # the stand-in's compile and link steps with Swift Build's flags (the XCODE section's command lines)
        import subprocess
        tool = os.path.join(ROOT, "scripts/swiftbuild/standins/ibtool.py")
        want = self.files("XCODE/app")
        for lproj, localized in (("Base.lproj", True), ("other", False)):
            d = os.path.join(self.tmp, "standin", lproj)
            os.makedirs(os.path.join(d, "in", lproj)); src = os.path.join(d, "in", lproj, "Main.storyboard")
            open(src, "w", encoding="utf-8").write(self.docs["BASE"])
            common = ["python3", "-I", tool, "--errors", "--warnings", "--notices", "--module", MODULE, "--target-device", "mac", "--minimum-deployment-target", TARGET]
            r = subprocess.run(common + ["--auto-activate-custom-fonts", "--output-partial-info-plist", os.path.join(d, "SBPartialInfo.plist"), "--output-format", "human-readable-text",
                                         src, "--compilation-directory", os.path.join(d, "compiled", lproj if localized else "")], capture_output=True, text=True)  # Xcode compiles into <build>/Base.lproj
            self.assertEqual(r.returncode, 0, r.stderr)
            c = os.path.join(d, "compiled", lproj if localized else "", "Main.storyboardc")
            r = subprocess.run(common + ["--output-format", "human-readable-text", "--link", os.path.join(d, "linked"), c], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            got = {fn: open(os.path.join(d, "linked", lproj if lproj == "Base.lproj" else "", "Main.storyboardc", fn), "rb").read() for fn in want}
            self.assertEqual(sorted(got), sorted(want))
            # random UUIDs and connection orders differ between runs; what does not: the files that hold none of them, and their sizes
            self.assertEqual(len(got["MainMenu.nib"]) == len(want["MainMenu.nib"]), localized, lproj)
            self.assertEqual(len(got["NSWindowController-B8D-0N-5wS.nib"]) == len(want["NSWindowController-B8D-0N-5wS.nib"]), localized, lproj)
            self.assertEqual(got["XfG-lQ-9wD-view-m2S-Jp-Qdl.nib"], want["XfG-lQ-9wD-view-m2S-Jp-Qdl.nib"])  # no UUID, no title
            self.assertEqual(len(got["Info.plist"]), len(want["Info.plist"]))

    def test_refusals(self):  # what the record does not show stays refused
        base = self.docs["BASE"]
        for what, xml, why in (
                ("a restorable window", base.replace('restorable="NO"', 'restorable="YES"'), "restorable"),
                ("a web view with a preference", base.replace('<wkPreferences key="preferences"/>', '<wkPreferences key="preferences" javaScriptEnabled="NO"/>'), "web view configuration"),
                ("a web view off the origin", base.replace('<rect key="frame" x="0.0" y="0.0" width="425" height="325"/>\n                                <autoresizingMask key="autoresizingMask" widthSizable',
                                                           '<rect key="frame" x="5.0" y="0.0" width="425" height="325"/>\n                                <autoresizingMask key="autoresizingMask" widthSizable'), "origin"),
                ("a button in Base.lproj", base.replace("</subviews>", '<button id="abc-de-fgh"/></subviews>'), "has no reference output"),
                ("another presentation style", base.replace('showSeguePresentationStyle="single"', 'showSeguePresentationStyle="sheet"'), "single")):
            with self.subTest(what), self.assertRaisesRegex(ValueError, why):
                macnib.compile_storyboard(xml, {"minimum_target": TARGET, "module": MODULE, "localizable": True})
        for what, opts, why in (("another deployment target", {"minimum_target": "15.0", "localizable": True}, "26.5 only"), ("no target", {"module": MODULE}, "collection behaviour")):
            with self.subTest(what), self.assertRaisesRegex(ValueError, why):
                macnib.compile_storyboard(base, opts)

    def test_info_plist_with_many_controllers(self):  # more than 255 objects need wider references in the bplist00 (a storyboard of about 62 controllers)
        for n in (100, 300):
            names = [f"NSViewController-c{i:04d}" for i in range(n)]
            ip = macnib.InfoPlist({"AMPlistVersion": 1, "NSViewControllerIdentifiersToNibNames": {x: x for x in names},
                                   "NSViewControllerIdentifiersToUUIDs": {x: "%08X-0000-0000-0000-%012X" % (i, i) for i, x in enumerate(names)}})
            with self.subTest(controllers=n):
                self.assertEqual(plistlib.loads(ip.binary()), dict(ip))

    def test_xcode_app_copy_byte_equal(self):  # what the app build must produce: Xcode's own storyboardc in the converter project's .app
        with self.subTest(variant="BASE", stage="XCODE"):
            self.compare("BASE", "XCODE/app")


if __name__ == "__main__":
    unittest.main(verbosity=2, warnings="ignore")  # extract_oracle.py leaves its files to the garbage collector
