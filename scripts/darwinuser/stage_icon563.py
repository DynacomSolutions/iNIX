#!/usr/bin/env python3
"""Stage Xcode 27.1 first-launch frameworks for the dxrun icon fixture."""

import argparse
import errno
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sdk"))
from sdkextract import pbzx

DEVELOPER = Path("Library/Developer/PrivateFrameworks")
SYSTEM = Path("System/Library/PrivateFrameworks")
APPLE = Path("Library/Apple") / SYSTEM
CORESIM = Path("CoreSimulator.framework/Versions/A")
XCODE_IMAGES = (
    CORESIM / "CoreSimulator",
    *(CORESIM / "Frameworks" / f"{name}.framework/Versions/A/{name}"
      for name in ("CoreSimDeviceIO", "CoreSimulatorUtilities", "SimPasteboardPlus")),
    *(Path(f"{name}.framework/Versions/A/{name}")
      for name in ("CoreDevice", "CoreDeviceUtilities", "DVTDownloads", "ROCKit")),
)
MOBILE_IMAGES = (Path("MobileDevice.framework/Versions/A/MobileDevice"),
                 Path("Mercury.framework/Versions/A/Mercury"))


def missing_images(root, groups):
    for directory, images in groups:
        for image in images:
            path = root / directory / image
            if not path.is_file() or path.stat().st_size == 0:
                yield directory / image


def check_destination(root, path):
    for component in (path, *path.parents):
        if component == root:
            break
        if not component.resolve().is_relative_to(root):
            raise ValueError(f"destination {component} resolves outside Darwin root {root}")


def install_file(entry, target):
    if entry.is_symlink():
        target.symlink_to(entry.readlink())
        return
    try:
        os.link(entry, target)
    except OSError as error:
        if error.errno != errno.EXDEV:
            raise
        with tempfile.TemporaryDirectory(prefix=".icon563-", dir=target.parent) as folder:
            copy = Path(folder) / target.name
            shutil.copy2(entry, copy)
            os.link(copy, target)


def plan_files(source, dest, root):
    """Validate package destinations before installation."""
    check_destination(root, dest)
    yield None, dest
    for entry in source.iterdir():
        target = dest / entry.name
        check_destination(root, target)
        if entry.is_dir() and not entry.is_symlink():
            if not target.is_symlink():
                yield from plan_files(entry, target, root)
            continue
        if entry.is_symlink():
            resolved_link = (target.parent.resolve() / entry.readlink()).resolve()
            if not resolved_link.is_relative_to(root):
                raise ValueError(f"link {target} points outside Darwin root {root}")
        yield entry, target


def add_files(plan, repairs):
    """Fill missing files and preserve valid installed files and links."""
    for entry, target in plan:
        if entry is None:
            target.mkdir(parents=True, exist_ok=True)
            continue
        try:
            install_file(entry, target)
        except FileExistsError:
            if target not in repairs:
                continue
            # Earlier installs can make a symlink marked for repair resolve.
            if not target.is_symlink() and (not target.is_file() or target.stat().st_size != 0):
                continue
            with tempfile.TemporaryDirectory(prefix=".icon563-", dir=target.parent) as folder:
                replacement = Path(folder) / target.name
                install_file(entry, replacement)
                replacement.replace(target)


def extract_package(package, staging):
    with tempfile.TemporaryFile(dir=staging, buffering=0) as payload:
        subprocess.run(["bsdtar", "-xOf", package, "Payload"], stdout=payload, check=True)
        payload.seek(0)
        compressed = payload.read(4) == b"pbzx"
        payload.seek(0)
        command = ["bsdtar", "-xf", "-", "-C", staging]
        if compressed:
            with tempfile.TemporaryFile(dir=staging, buffering=0) as decoded:
                pbzx(payload, decoded)
                decoded.seek(0)
                subprocess.run(command, stdin=decoded, check=True)
        else:
            subprocess.run(command, stdin=payload, check=True)


def stage(root, packages):
    root = root.resolve()
    groups = ((DEVELOPER, XCODE_IMAGES), (SYSTEM, MOBILE_IMAGES), (APPLE, MOBILE_IMAGES))
    for directory, images in groups:
        for image in images:
            check_destination(root, root / directory / image)
    repairs = {root / path for path in missing_images(root, groups)}
    if not repairs:
        return

    scratch = Path(tempfile.gettempdir()).resolve()
    if scratch.is_relative_to(root):
        scratch = root.parent
    with tempfile.TemporaryDirectory(prefix=".icon563-", dir=scratch) as folder:
        plan = []
        for name, directory, images in (
            ("XcodeSystemResources.pkg", DEVELOPER, XCODE_IMAGES),
            ("MobileDevice.pkg", SYSTEM, MOBILE_IMAGES),
        ):
            destinations = (SYSTEM, APPLE) if directory == SYSTEM else (DEVELOPER,)
            if repairs.isdisjoint(root / dest / image for dest in destinations for image in images):
                continue
            package = packages / name
            if not package.is_file():
                raise FileNotFoundError(f"stage the matching Xcode package at {package}")
            staging = Path(folder) / name
            staging.mkdir()
            extract_package(package, staging)
            absent = list(missing_images(staging, ((directory, images),)))
            if absent:
                raise ValueError(f"{name} lacks {', '.join(map(str, absent))}")
            for dest in destinations:
                plan.extend(plan_files(staging / directory, root / dest, root))
        add_files(plan, repairs)

    absent = list(missing_images(root, groups))
    if absent:
        raise ValueError(f"Darwin root lacks {', '.join(map(str, absent))}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("packages", type=Path)
    args = parser.parse_args()
    try:
        stage(args.root, args.packages)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(2, f"icon563: {error}\n")
