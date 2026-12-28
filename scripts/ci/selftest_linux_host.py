#!/usr/bin/env python3
"""Exercise host selection and cache isolation offline, including on an x86-64 runner."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
RECIPES = ("xcode", "lld", "ld64", "x1", "xcodegen", "xcode-macros", "swbuild",
           "swiftpm-driver", "rust", "protobuf", "tauri", "cocoapods", "dxqemu")


class HostSelection(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        uname = self.root / "uname"
        uname.write_text('#!/bin/sh\ncase "$1" in -m) echo "$MACHINE";; -s) echo Linux;; *) exit 1;; esac\n')
        uname.chmod(0o755)

    def shell(self, machine, *command, check=True):
        env = {"MACHINE": machine, "HOME": str(self.root), "REPO": str(REPO),
               "PATH": str(self.root) + os.pathsep + os.environ["PATH"]}
        return subprocess.run(["sh", *command], cwd=HERE, env=env, capture_output=True,
                              text=True, check=check)

    def test_pins_and_aliases(self):
        names = ("SWIFT", "LLVM", "RCS", "OAM", "GO", "NCURSES", "TINFO", "SQLITE", "ORAS")
        body = ". ./linux-host.sh; . ./common-transport.sh; " + "\n".join(
            f'echo "${name}_URL ${name}_SHA"' for name in names)
        for arch, alias, deb, llvm in (("x86_64", "amd64", "amd64", "X64"),
                                       ("aarch64", "arm64", "arm64", "ARM64")):
            output = self.shell(arch, "-ec", body).stdout
            self.assertEqual(output, self.shell(alias, "-ec", body).stdout)
            pins = dict(zip(names, output.splitlines()))
            for name, expected in zip(names, ("ubuntu24.04" + ("-aarch64" if arch == "aarch64" else "")
                                                + ".tar.gz", "Linux-" + llvm, arch, arch, deb,
                                                deb, deb, deb, deb)):
                url, digest = pins[name].split()
                self.assertTrue(url.startswith("https://"))
                self.assertIn(expected, url)
                self.assertRegex(digest, "^[a-f0-9]{64}$")
        self.assertNotEqual(self.shell("riscv64", "-ec", body, check=False).returncode, 0)

    def test_separate_host_bundles(self):
        for name in RECIPES:
            with self.subTest(recipe=name):
                keys = []
                for machine in ("x86_64", "aarch64"):
                    result = self.shell(machine, name + "-inputs.sh", "key")
                    self.assertEqual(result.stderr, "")
                    self.assertRegex(result.stdout, "^[0-9a-f]{32}\\n$")
                    keys.append(result.stdout)
                self.assertNotEqual(*keys)

    def test_mounted_tools(self):
        # Exercise the layout consumed by the pod, SDK bundle and public image.
        for machine, llvm, swift in (("aarch64", "ARM64", "-aarch64"), ("x86_64", "X64", "")):
            dl = self.root / machine
            self.shell(machine, "-ec", """
              . "$REPO/scripts/xcodeproj-ingest/developer_root.sh"
              dr_link_downloads "$1" /sdk /swift/usr /llvm/bin /tools/rcodesign
              linux_download_links "$1"
            """, "test", dl)
            for suffix in {swift, ""}:
                self.assertEqual((dl / f"swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04{suffix}/usr").resolve(),
                                 Path("/swift/usr"))
            for suffix in {llvm, "X64"}:
                self.assertEqual((dl / f"llvm-23.1.3/LLVM-23.1.3-Linux-{suffix}/bin").resolve(),
                                 Path("/llvm/bin"))
        old = self.root / "aarch64/llvm-23.1.3/LLVM-23.1.3-Linux-X64"
        old.unlink()
        old.mkdir()
        result = self.shell("arm64", "-ec", '. ./linux-host.sh; linux_download_links "$1"',
                            "test", self.root / "aarch64", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(old.is_dir())

    def test_wheels(self):
        requirements = (HERE / "numpy-requirements.txt").read_text()
        seen = {}
        for line in (HERE / "numpy-wheels.txt").read_text().splitlines():
            if not line or line.startswith("#"):
                continue
            tag, arch, digest, url = line.split()
            self.assertIn(f"-{tag}-{tag}-", url)
            self.assertTrue(url.endswith(f"_{arch}.whl"))
            self.assertIn("sha256:" + digest, requirements)
            self.assertNotIn(arch, seen.setdefault(tag, set()))
            seen[tag].add(arch)
        self.assertTrue(seen)
        for pair in seen.values():
            self.assertEqual(pair, {"x86_64", "aarch64"})


if __name__ == "__main__":
    unittest.main()
