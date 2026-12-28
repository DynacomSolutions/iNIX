#!/usr/bin/env python3
"""Exercise the real setup and launcher on simulated hosts, without Apple inputs."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[2]
SETUP = REPO / ".github/actions/setup/setup.sh"
RUN = REPO / "scripts/darwinuser/run.sh"


def executable(path, body):
    path.write_text("#!/bin/sh\nset -eu\n" + body + "\n")
    path.chmod(0o755)
    return str(path)


class Dispatch(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        work = Path(d.name)
        self.root = work / "Apple root"
        self.home = work / "install"
        self.dxroot = self.root / "dxroot"
        self.dxroot.mkdir(parents=True)
        executable(work / "uname", 'case "$1" in -m) echo "$MACHINE";; -s) echo Linux;; *) exit 2;; esac')
        probe = """printf '%s\\n' "$0" "${DXRUN_QEMU:-}" "${DXRUN_QEMU_PLUGIN:-}" "${DXRUN_NOPATCH:-}" "$@"
exit 43"""
        self.dxrun = executable(work / "mock dxrun", probe)
        self.qemu = executable(work / "qemu-aarch64", probe)
        self.plugin = work / "dxtrap.so"
        self.plugin.touch()
        self.env = {
            "PATH": f"{work}:{os.environ['PATH']}", "HOME": str(work),
            "DXRUN": self.dxrun, "DXROOT": str(self.dxroot), "DXRUN_NO_SCOPE": "1",
            "INIX_ROOT": str(self.root), "INIX_HOME": str(self.home), "INIX_COMPONENTS": "dxrun", "INIX_SIMULATOR": "false",
            "QEMU": str(work / "missing"), "MACHINE": "aarch64",
        }
        self.args = ["-r", str(self.dxroot), "/bin/test tool", "", "*", "-v"]

    def run_probe(self, script=RUN, **options):
        return subprocess.run(["sh", script, "0", *self.args[2:]], env={**self.env, **options},
                              capture_output=True, text=True, timeout=10)

    def check_launch(self, expected, **options):
        proc = self.run_probe(**options)
        self.assertEqual(proc.returncode, 43, proc.stderr)
        self.assertEqual(proc.stdout.splitlines(), expected + self.args)

    def test_native(self):
        for arch in ("aarch64", "arm64"):
            with self.subTest(arch=arch):
                self.check_launch([self.dxrun, "", "", ""], MACHINE=arch, DXRUN_QEMU="stale",
                                  DXRUN_QEMU_PLUGIN="stale", INIX_DXTRAP=str(self.plugin))

    def test_fallback(self):
        self.check_launch([self.qemu, self.qemu, "", "", "-cpu", "cpu-test", self.dxrun],
                          MACHINE="x86_64", QEMU=self.qemu, DXRUN_QEMU_CPU="cpu-test")
        missing = self.run_probe(MACHINE="x86_64")
        self.assertEqual(missing.returncode, 127)
        self.assertIn("qemu-aarch64", missing.stderr)

    def test_explicit_plugin(self):
        path = str(self.plugin)
        self.check_launch([self.qemu, self.qemu, path, "1", "-cpu", "cpu-test", "-plugin", path, self.dxrun],
                          DXTRAP=path, DXRUN_QEMU_CPU="cpu-test", QEMU="qemu-aarch64")

    def install(self, arch, **extra):
        return subprocess.run(["sh", SETUP, "install"], text=True, capture_output=True, timeout=30,
                              env={**self.env, "MACHINE": arch, "QEMU": "", **extra})

    def test_local_install(self):
        for arch in ("aarch64", "arm64"):
            with self.subTest(arch=arch):
                proc = self.install(arch, DXRUN="", INIX_DXRUN=self.dxrun)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertIn(f"DXRUN={self.dxrun}\n", proc.stdout)
                self.assertNotIn("QEMU=", proc.stdout)
                self.check_launch([self.dxrun, "", "", ""], script=self.home / "bin/darwin-run", MACHINE=arch)

        missing = self.install("x86_64")
        self.assertEqual(missing.returncode, 2)
        self.assertIn("QEMU", missing.stderr)
        proc = self.install("x86_64", QEMU=self.qemu, INIX_DXTRAP=str(self.plugin))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(f"QEMU={self.qemu}\n", proc.stdout)


if __name__ == "__main__":
    unittest.main()
