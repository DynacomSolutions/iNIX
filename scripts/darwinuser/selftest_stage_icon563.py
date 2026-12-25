#!/usr/bin/env python3
"""Test Icon Composer staging and launch setup without Xcode."""

import lzma
import os
from pathlib import Path
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
import warnings

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "bundle")]
from archive import cpio_odc, tree, xar_write
from stage_icon563 import APPLE, CORESIM, DEVELOPER, MOBILE_IMAGES, SYSTEM, XCODE_IMAGES, stage


def write_package(package, source, directory, images, compressed=False):
    for image in images:
        path = source / directory / image
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(image.name.encode())
        path.chmod(0o755)
    framework = source / directory / images[0].parents[2]
    (framework / "Versions/Current").symlink_to("A")
    (framework / images[0].name).symlink_to(f"Versions/Current/{images[0].name}")
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=ResourceWarning, module="archive")
        payload = cpio_odc(tree(source))
    if compressed:
        chunk = lzma.compress(payload)
        payload = struct.pack(">4sQQQ", b"pbzx", 1 << 20, len(payload), len(chunk)) + chunk
    package.write_bytes(xar_write({"Payload": payload}))


class IconLaunchTest(unittest.TestCase):
    def test_passes_catalogue_paths_as_separate_actool_inputs(self):
        work = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        timeout = work / "timeout"
        timeout.write_text(
            '#!/bin/sh\n'
            'set -eu\n'
            'printf "%s\\n" "$@" > arguments.txt\n'
            'printf fake > Assets.car\n'
        )
        timeout.chmod(0o755)
        env = {
            "PATH": f"{work}:{os.environ['PATH']}",
            "DXROOT": str(work / "root"),
            "LSHOST": "unused",
        }
        catalogues = ["/fixtures/ios.xcassets", "/fixtures/More Assets.xcassets"]
        result = subprocess.run(
            ["sh", HERE / "icon563.sh", "probe", "/out", "15", *catalogues],
            cwd=work, env=env, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        args = (work / "root/out/arguments.txt").read_text().splitlines()
        self.assertEqual(args[0], "55")
        self.assertEqual(args[-3:], [*catalogues, "/Users/runner/w563/p/probe/AppIcon.icon"])

    def test_relative_iosurf_is_readable_from_the_output_directory(self):
        work = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        dylib = work / "iosurf.dylib"
        dylib.touch()
        timeout = work / "timeout"
        timeout.write_text(
            '#!/bin/sh\n'
            'set -eu\n'
            'test "$PWD" = "$DXROOT/out"\n'
            'test "${DXRUN_CHILD_ENV##*DYLD_INSERT_LIBRARIES=}" = "$EXPECTED_IOSURF"\n'
            'test -r "$EXPECTED_IOSURF"\n'
            'printf fake > Assets.car\n'
        )
        timeout.chmod(0o755)
        env = {
            "PATH": f"{work}:{os.environ['PATH']}",
            "TMPDIR": str(work),
            "DXROOT": str(work / "root"),
            "LSHOST": "unused",
            "IOSURF": "./iosurf.dylib",
            "EXPECTED_IOSURF": str(dylib),
        }
        result = subprocess.run(["sh", HERE / "icon563.sh", "probe", "/out"],
                                cwd=work, env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((work / "root/out/Assets.car").read_bytes(), b"fake")


class StageIconTest(unittest.TestCase):
    def setUp(self):
        work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = work / "root"
        self.root.mkdir()
        self.packages = work / "packages"
        self.packages.mkdir()
        write_package(self.packages / "XcodeSystemResources.pkg", work / "developer",
                      DEVELOPER, XCODE_IMAGES, compressed=True)
        self.mobile = self.packages / "MobileDevice.pkg"
        write_package(self.mobile, work / "mobile", SYSTEM, MOBILE_IMAGES)

    def test_stage_sparse_root_and_repeat_without_packages(self):
        resources = self.root / DEVELOPER / CORESIM / "Resources"
        resources.mkdir(parents=True)
        (resources / "existing").write_bytes(b"platform resource")
        mobile_image = self.root / SYSTEM / MOBILE_IMAGES[0]
        mobile_image.parent.mkdir(parents=True)
        mobile_image.write_bytes(b"installed image")

        stage(self.root, self.packages)
        for directory, images in ((DEVELOPER, XCODE_IMAGES), (SYSTEM, MOBILE_IMAGES),
                                  (APPLE, MOBILE_IMAGES)):
            for image in images:
                path = self.root / directory / image
                if path == mobile_image:
                    self.assertEqual(path.read_bytes(), b"installed image")
                else:
                    self.assertEqual(path.read_bytes(), image.name.encode())
                    self.assertTrue(path.stat().st_mode & stat.S_IXUSR)
            first = images[0]
            framework = self.root / directory / first.parents[2]
            self.assertEqual((framework / first.name).resolve(), self.root / directory / first)
        self.assertEqual((resources / "existing").read_bytes(), b"platform resource")

        stage(self.root, self.packages / "absent")
        self.assertFalse(list(self.root.glob(".icon563-*")))

    def test_rejects_symlinked_parent_outside_root(self):
        outside = self.root.parent / "outside"
        outside.mkdir()
        (self.root / "Library").symlink_to(outside, target_is_directory=True)

        with self.assertRaisesRegex(ValueError, "outside Darwin root"):
            stage(self.root, self.packages)

        self.assertEqual(list(outside.iterdir()), [])
        self.assertFalse(list(self.root.glob(".icon563-*")))

    def test_rejects_nonrequired_destination_before_installing_any_package(self):
        outside = self.root.parent / "outside"
        outside.mkdir()
        link = self.root / APPLE / MOBILE_IMAGES[0].parents[1] / "Current"
        link.parent.mkdir(parents=True)
        link.symlink_to(outside, target_is_directory=True)
        original_paths = set(self.root.rglob("*"))
        root_mtime = self.root.stat().st_mtime_ns

        with self.assertRaisesRegex(ValueError, "outside Darwin root"):
            stage(self.root, self.packages)

        self.assertEqual(set(self.root.rglob("*")), original_paths)
        self.assertEqual(self.root.stat().st_mtime_ns, root_mtime)
        self.assertEqual(link.readlink(), outside)
        self.assertEqual(list(outside.iterdir()), [])

    def test_replaces_zero_byte_required_image(self):
        image = XCODE_IMAGES[0]
        target = self.root / DEVELOPER / image
        target.parent.mkdir(parents=True)
        target.touch()

        stage(self.root, self.packages)

        self.assertEqual(target.read_bytes(), image.name.encode())
        self.assertTrue(target.stat().st_mode & stat.S_IXUSR)
        stage(self.root, self.packages / "absent")

    def test_replaces_required_image_links_to_empty_and_missing_files(self):
        empty = self.root / "empty"
        empty.touch()
        missing = self.root / "missing"
        for image, link_target in zip(MOBILE_IMAGES, (empty, missing)):
            target = self.root / SYSTEM / image
            target.parent.mkdir(parents=True)
            target.symlink_to(link_target)

        stage(self.root, self.packages)

        for image in MOBILE_IMAGES:
            target = self.root / SYSTEM / image
            self.assertFalse(target.is_symlink())
            self.assertEqual(target.read_bytes(), image.name.encode())
            self.assertTrue(target.stat().st_mode & stat.S_IXUSR)
        self.assertEqual(empty.read_bytes(), b"")
        self.assertFalse(missing.exists())
        stage(self.root, self.packages / "absent")

    def test_replaces_apple_image_link_to_system_image_staged_in_same_run(self):
        image = MOBILE_IMAGES[0]
        system_image = self.root / SYSTEM / image
        apple_image = self.root / APPLE / image
        apple_image.parent.mkdir(parents=True)
        apple_image.symlink_to(system_image)
        self.assertFalse(apple_image.exists())

        stage(self.root, self.packages)

        self.assertEqual(system_image.read_bytes(), image.name.encode())
        self.assertFalse(apple_image.is_symlink())
        self.assertEqual(apple_image.read_bytes(), image.name.encode())

    def test_missing_package_can_be_retried(self):
        contents = self.mobile.read_bytes()
        self.mobile.unlink()
        with self.assertRaisesRegex(FileNotFoundError, r"MobileDevice\.pkg"):
            stage(self.root, self.packages)
        self.assertFalse(list(self.root.glob(".icon563-*")))

        self.mobile.write_bytes(contents)
        stage(self.root, self.packages)
        self.assertTrue((self.root / SYSTEM / MOBILE_IMAGES[0]).is_file())


if __name__ == "__main__":
    unittest.main()
