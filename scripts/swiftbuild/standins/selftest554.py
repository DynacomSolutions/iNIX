#!/usr/bin/env python3 -I
"""Offline self-test of the 4.INIX-554 PlistBuddy stand-in (plistbuddy.py). Stdlib only.

Runs every plistbuddy_oracle.py case against the stand-in and compares with the committed captures of real /usr/libexec/PlistBuddy
(docs/research/artifacts/inix-554-plistbuddy-oracle-*.json, Xcode 26 and Xcode 27 Mac runners), then checks what the oracle does not
cover: the stats `Stats` Run Script end to end, the refusals, and interactive mode."""
import base64, glob, json, os, shutil, subprocess, sys, tempfile, unittest, warnings
warnings.simplefilter("ignore", ResourceWarning)
HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.realpath(os.path.join(HERE, "../../.."))
PB = os.path.join(HERE, "plistbuddy.py")
ORACLES = sorted(glob.glob(os.path.join(REPO, "docs/research/artifacts/inix-554-plistbuddy-oracle-*.json")))
sys.path.insert(0, HERE)
import plistbuddy_oracle  # noqa: E402


def pb(*args, cwd=None, stdin=None):
    r = subprocess.run([sys.executable, "-I", PB, *args], capture_output=True, cwd=cwd, input=stdin, env=dict(os.environ, TZ="UTC"))
    return r.returncode, r.stdout.decode(), r.stderr.decode()


class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")); self.t = self.d.name

    def tearDown(self): self.d.cleanup()

    def test_oracles(self):
        self.assertEqual(len(ORACLES), 2, ORACLES)
        out = os.path.join(self.t, "standin.json")
        plistbuddy_oracle.run("stand-in", out)
        for o in ORACLES:
            with self.subTest(os.path.basename(o)):
                self.assertEqual(plistbuddy_oracle.compare(o, out), 0)

    def test_stats_run_script(self):
        """stats `Stats`: read MARKETING_VERSION out of the pbxproj, write it and CFBundleVersion into the widget Info.plist."""
        shutil.copy(os.path.join(REPO, "examples/xcodeproj-multi/Multi.xcodeproj/project.pbxproj"), os.path.join(self.t, "project.pbxproj"))
        shutil.copy(os.path.join(REPO, "examples/plistbuddy-fixtures/Info.plist"), os.path.join(self.t, "Info.plist"))
        rc, mv, _ = pb("-c", "print :objects:AB0025C00000000000000000:buildSettings:MARKETING_VERSION", "project.pbxproj", cwd=self.t)
        self.assertEqual((rc, mv), (0, "1.0\n"))
        self.assertEqual(pb("-c", "Set :CFBundleShortVersionString " + mv.strip(), "Info.plist", cwd=self.t)[0], 0)
        self.assertEqual(pb("-c", "Print CFBundleShortVersionString", "Info.plist", cwd=self.t)[1], "1.0\n")
        with open(os.path.join(self.t, "project.pbxproj"), "rb") as f: self.assertTrue(f.read().startswith(b"// !$*UTF8*$!"))  # reading never rewrites

    def test_refusals(self):
        for cmd in ("Copy :A :B", "Merge other.plist", "Import :A file", "Clear dict", "Revert"):
            with self.subTest(cmd):
                rc, _, err = pb("-c", cmd, os.path.join(REPO, "examples/plistbuddy-fixtures/Info.plist"))
                self.assertEqual(rc, 1); self.assertIn("unsupported", err)

    def test_interactive(self):
        shutil.copy(os.path.join(REPO, "examples/plistbuddy-fixtures/Info.plist"), os.path.join(self.t, "Info.plist"))
        rc, out, _ = pb("Info.plist", cwd=self.t, stdin=b"Print :CFBundleVersion\nSet :CFBundleVersion 5\nSave\nExit\n")
        self.assertEqual(rc, 0); self.assertIn("851\n", out)
        self.assertEqual(pb("-c", "Print :CFBundleVersion", "Info.plist", cwd=self.t)[1], "5\n")


if __name__ == "__main__":
    unittest.main(verbosity=1)
