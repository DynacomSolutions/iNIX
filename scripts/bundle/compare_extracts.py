#!/usr/bin/env python3
"""Record or compare the contents of extracted release trees."""

import argparse
import json
import os
from pathlib import Path
import stat
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from downloads import sha256_file


def manifest(root):
    if root.is_symlink() or not root.is_dir():
        raise ValueError(f"Expected an extracted directory: {root}")

    root_mode = stat.S_IMODE(root.lstat().st_mode)
    entries = {".": {"type": "directory", "mode": f"{root_mode:04o}"}}

    def walk_error(error):
        raise error

    for directory, dirs, files in os.walk(root, onerror=walk_error):
        for name in dirs + files:
            path = Path(directory) / name
            info = path.lstat()
            mode = f"{stat.S_IMODE(info.st_mode):04o}"
            if stat.S_ISLNK(info.st_mode):
                entry = {"type": "symlink", "target": os.readlink(path)}
            elif stat.S_ISDIR(info.st_mode):
                entry = {"type": "directory", "mode": mode}
            elif stat.S_ISREG(info.st_mode):
                entry = {
                    "type": "file", "mode": mode, "size": info.st_size,
                    "sha256": sha256_file(path),
                }
            else:
                raise ValueError(f"Unsupported entry type: {path}")
            entries[path.relative_to(root).as_posix()] = entry
    if not any(entry["type"] == "file" for entry in entries.values()):
        raise ValueError(f"Extract contains no regular files: {root}")
    return entries


def compare(reference, candidate):
    shared = reference.keys() & candidate.keys()
    changed = {}
    for path in shared:
        before = reference[path]
        after = candidate[path]
        fields = before.keys() | after.keys()
        differences = {
            field: {"reference": before.get(field), "candidate": after.get(field)}
            for field in fields if before.get(field) != after.get(field)
        }
        if differences:
            changed[path] = differences
    return {
        "equal": reference == candidate,
        "reference_entries": len(reference),
        "candidate_entries": len(candidate),
        "missing": sorted(reference.keys() - candidate.keys()),
        "extra": sorted(candidate.keys() - reference.keys()),
        "changed": changed,
    }


def main():
    parser = argparse.ArgumentParser(
        description="Compare extracted paths, permissions (including the root), symlink targets and file bytes."
    )
    parser.add_argument("reference", type=Path)
    parser.add_argument("candidate", type=Path, nargs="?",
                        help="Omit to print the reference inventory.")
    args = parser.parse_args()
    try:
        reference = manifest(args.reference)
        if args.candidate is None:
            print(json.dumps(reference, indent=2, sort_keys=True))
            return 0
        report = compare(reference, manifest(args.candidate))
    except (OSError, ValueError) as error:
        parser.exit(2, f"{error}\n")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["equal"] else 1


if __name__ == "__main__":
    sys.exit(main())
