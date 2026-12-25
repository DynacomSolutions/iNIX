#!/usr/bin/env python3
"""14.806 Pass 7: unit tests for simlaunch.py --springboard priority/NCPU defaults and loaded_jobs()."""
import os
import plistlib
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import simlaunch


def _write_plist(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        plistlib.dump(obj, fh)


def _parse_loaded_lines(lines):
    out = {}
    for line in lines:
        cols = line.split("\t")
        label = cols[0]
        env_words = cols[3].split("\x1f") if cols[3] else []
        out[label] = dict(w.split("=", 1) for w in env_words if "=" in w)
    return out


class BootPass7Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="boot-p7-test.")
        self.simroot = os.path.join(self.tmp, "root")
        self.data = os.path.join(self.tmp, "data")
        os.makedirs(self.simroot)
        os.makedirs(self.data)
        angels = os.path.join(self.simroot, "System", "Library", "LaunchAngels")
        daemons = os.path.join(self.simroot, "System", "Library", "LaunchDaemons")

        # Background UIKit LaunchAngels (PosterBoard/InputUI nice 19, AccessibilityUIServer nice 10; NCPU 1)
        for label in ("com.apple.PosterBoard", "com.apple.InputUI", "com.apple.AccessibilityUIServer"):
            job = {
                "Label": label,
                "Program": "/usr/libexec/" + label.rsplit(".", 1)[-1],
                "POSIXSpawnType": "Adaptive",
                "MachServices": {label + ".svc": True},
            }
            if label == "com.apple.InputUI":
                job["EnvironmentVariables"] = {"DXRUN_NICE": "4"}
            _write_plist(os.path.join(angels, label + ".plist"), job)

        # Boot-critical infrastructure LaunchDaemons must stay uncapped at nice 0
        for label in (
            "com.apple.mobile.installd",
            "com.apple.installcoordinationd",
            "com.apple.containermanagerd",
            "com.apple.containermanagerd_system",
            "com.apple.containermanagerd.system",
            "com.apple.lsd",
            "com.apple.systemstatusd",
        ):
            _write_plist(
                os.path.join(daemons, label + ".plist"),
                {
                    "Label": label,
                    "Program": "/usr/libexec/" + label.rsplit(".", 1)[-1],
                    "POSIXSpawnType": "Adaptive",
                    "MachServices": {label + ".svc": True},
                },
            )

        # Critical foreground jobs that must stay uncapped at nice 0
        for label in (
            "com.apple.SpringBoard",
            "com.apple.backboardd",
            "com.apple.runningboardd",
            simlaunch.CFPREFSD,
        ):
            _write_plist(
                os.path.join(daemons, label + ".plist"),
                {
                    "Label": label,
                    "Program": "/usr/libexec/" + label.rsplit(".", 1)[-1],
                    "POSIXSpawnType": "Adaptive",
                    "MachServices": {label + ".svc": True},
                },
            )

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_loaded_jobs_springboard_injects_nice_and_ncpu(self):
        flags = simlaunch.FeatureFlags(self.simroot)
        lines = simlaunch.loaded_jobs(self.simroot, flags, set(), self.data, springboard=True)
        envs = _parse_loaded_lines(lines)

        self.assertEqual(envs["com.apple.PosterBoard"].get("DXRUN_NICE"), "19")
        self.assertEqual(envs["com.apple.PosterBoard"].get("DXRUN_NCPU"), "1")
        self.assertEqual(envs["com.apple.PosterBoard"].get("DXRUN_CPU_PIN"), "last")

        # Pre-existing DXRUN_NICE=4 on com.apple.InputUI is preserved while missing DXRUN_NCPU=1 is added (unpinned).
        self.assertEqual(envs["com.apple.InputUI"].get("DXRUN_NICE"), "4")
        self.assertEqual(envs["com.apple.InputUI"].get("DXRUN_NCPU"), "1")
        self.assertNotIn("DXRUN_CPU_PIN", envs["com.apple.InputUI"])

        # AccessibilityUIServer uses moderate nice 10 + NCPU 1 (unpinned) on normal --springboard.
        self.assertEqual(envs["com.apple.AccessibilityUIServer"].get("DXRUN_NICE"), "10")
        self.assertEqual(envs["com.apple.AccessibilityUIServer"].get("DXRUN_NCPU"), "1")
        self.assertNotIn("DXRUN_CPU_PIN", envs["com.apple.AccessibilityUIServer"])

        # Boot-critical infrastructure and foreground daemons remain uncapped at nice 0 and unpinned.
        for label in (
            "com.apple.mobile.installd",
            "com.apple.installcoordinationd",
            "com.apple.containermanagerd",
            "com.apple.containermanagerd_system",
            "com.apple.containermanagerd.system",
            "com.apple.lsd",
            "com.apple.systemstatusd",
            "com.apple.SpringBoard",
            "com.apple.backboardd",
            "com.apple.runningboardd",
            simlaunch.CFPREFSD,
        ):
            self.assertNotIn("DXRUN_NICE", envs[label], label)
            self.assertNotIn("DXRUN_NCPU", envs[label], label)
            self.assertNotIn("DXRUN_CPU_PIN", envs[label], label)
        # All daemons including SpringBoard stay at QEMU's default TCG TB cache size unless opted in via env.
        for label in (
            "com.apple.SpringBoard",
            "com.apple.PosterBoard",
            "com.apple.InputUI",
            "com.apple.AccessibilityUIServer",
            "com.apple.backboardd",
            "com.apple.runningboardd",
            simlaunch.CFPREFSD,
        ):
            self.assertNotIn("DXRUN_QEMU_TB_SIZE", envs[label], label)

    def test_springboard_no_default_qemu_tb_size(self):
        self.assertEqual(
            simlaunch.springboard_daemon_env_defaults("com.apple.SpringBoard", [], False, environ={}),
            [],
        )
        self.assertEqual(
            simlaunch.springboard_daemon_env_defaults("com.apple.SpringBoard", [], True, environ={}),
            [],
        )
        self.assertEqual(
            simlaunch.springboard_daemon_env_defaults(
                "com.apple.SpringBoard", ["DXRUN_QEMU_TB_SIZE=128"], True, environ={}
            ),
            [],
        )
        self.assertEqual(
            simlaunch.springboard_daemon_env_defaults(
                "com.apple.SpringBoard", [], True, environ={"DXRUN_QEMU_TB_SIZE": "512"}
            ),
            [],
        )

    def test_loaded_jobs_springboard_voiceover_groups_uncaps_ax(self):
        # Direct helper checks: normal --springboard vs --voiceover-groups.
        self.assertEqual(
            simlaunch.springboard_daemon_env_defaults("com.apple.AccessibilityUIServer", [], True),
            ["DXRUN_NICE=10", "DXRUN_NCPU=1"],
        )
        self.assertEqual(
            simlaunch.springboard_daemon_env_defaults(
                "com.apple.AccessibilityUIServer", [], True, voiceover_groups=True
            ),
            [],
        )
        self.assertEqual(
            simlaunch.springboard_daemon_env_defaults("com.apple.PosterBoard", [], True, voiceover_groups=True),
            ["DXRUN_NICE=19", "DXRUN_NCPU=1", "DXRUN_CPU_PIN=last"],
        )
        self.assertEqual(
            simlaunch.springboard_daemon_env_defaults("com.apple.InputUI", [], True, voiceover_groups=True),
            ["DXRUN_NICE=19", "DXRUN_NCPU=1"],
        )

        # loaded_jobs() with voiceover_groups=True leaves AccessibilityUIServer uncapped at nice 0 and unpinned,
        # while PosterBoard (pinned) and InputUI (unpinned) remain deprioritised.
        flags = simlaunch.FeatureFlags(self.simroot)
        lines = simlaunch.loaded_jobs(
            self.simroot, flags, set(), self.data, springboard=True, voiceover_groups=True
        )
        envs = _parse_loaded_lines(lines)

        self.assertNotIn("DXRUN_NICE", envs["com.apple.AccessibilityUIServer"])
        self.assertNotIn("DXRUN_NCPU", envs["com.apple.AccessibilityUIServer"])
        self.assertNotIn("DXRUN_CPU_PIN", envs["com.apple.AccessibilityUIServer"])
        self.assertEqual(envs["com.apple.PosterBoard"].get("DXRUN_NICE"), "19")
        self.assertEqual(envs["com.apple.PosterBoard"].get("DXRUN_NCPU"), "1")
        self.assertEqual(envs["com.apple.PosterBoard"].get("DXRUN_CPU_PIN"), "last")
        self.assertEqual(envs["com.apple.InputUI"].get("DXRUN_NICE"), "4")
        self.assertEqual(envs["com.apple.InputUI"].get("DXRUN_NCPU"), "1")
        self.assertNotIn("DXRUN_CPU_PIN", envs["com.apple.InputUI"])

    def test_loaded_jobs_non_springboard_unchanged(self):
        flags = simlaunch.FeatureFlags(self.simroot)
        lines = simlaunch.loaded_jobs(self.simroot, flags, set(), self.data, springboard=False)
        envs = _parse_loaded_lines(lines)
        for label in (
            "com.apple.PosterBoard",
            "com.apple.AccessibilityUIServer",
            "com.apple.mobile.installd",
            "com.apple.installcoordinationd",
            "com.apple.containermanagerd",
            "com.apple.containermanagerd_system",
            "com.apple.containermanagerd.system",
            "com.apple.lsd",
            "com.apple.systemstatusd",
        ):
            self.assertNotIn("DXRUN_NICE", envs[label], label)
            self.assertNotIn("DXRUN_NCPU", envs[label], label)
        # InputUI keeps only its plist EnvironmentVariables value.
        self.assertEqual(envs["com.apple.InputUI"].get("DXRUN_NICE"), "4")
        self.assertNotIn("DXRUN_NCPU", envs["com.apple.InputUI"])
        self.assertNotIn("DXRUN_QEMU_TB_SIZE", envs["com.apple.SpringBoard"])

    def test_simbridge_and_lowprio_defaults(self):
        # simbridge stays at nice 0 (no default DXRUN_NICE injected).
        self.assertEqual(simlaunch.springboard_bridge_env_defaults([], {}), [])
        self.assertEqual(simlaunch.springboard_bridge_env_defaults(["DXRUN_NICE=7"], {}), [])
        self.assertEqual(simlaunch.springboard_bridge_env_defaults([], {"DXRUN_NICE": "3"}), [])

        env = {}
        simlaunch.springboard_lowprio_default(env, True)
        self.assertEqual(env.get("LSHOST_LOWPRIO_JOBS"), "UIKitApplication:com.apple.chrono.WidgetRenderer-Default")

        env_non_sb = {}
        simlaunch.springboard_lowprio_default(env_non_sb, False)
        self.assertNotIn("LSHOST_LOWPRIO_JOBS", env_non_sb)

        env_existing = {"LSHOST_LOWPRIO_JOBS": "custom.job"}
        simlaunch.springboard_lowprio_default(env_existing, True)
        self.assertEqual(env_existing["LSHOST_LOWPRIO_JOBS"], "custom.job")


if __name__ == "__main__":
    unittest.main()
