#!/usr/bin/env python3
"""mo-v3vqcw: print "true" when VERSION is a full release and origin has no tag of a newer full release, else "false". Standard library only.

  python3 -I scripts/release/newest.py VERSION

`latest` of the image and of the GitHub releases (the installer reads that one) must not move back when an older line gets a fix, or when the job of an
old release runs again. Every error is a failure."""
import re, subprocess, sys

FULL = re.compile(r"(\d+)\.(\d+)\.(\d+)(?:\+[0-9A-Za-z.-]+)?")


def key(version):
    m = FULL.fullmatch(version)
    return m and tuple(map(int, m.groups()))


def main(argv):
    if len(argv) != 1: sys.exit(__doc__)
    r = subprocess.run(["git", "ls-remote", "--tags", "--refs", "origin", "refs/tags/v*"], capture_output=True, text=True)
    if r.returncode: sys.exit(f"cannot read the tags of origin (git ls-remote: {r.returncode}): {r.stderr.strip()}")
    tags = [k for line in r.stdout.splitlines() if (k := key(line.split("refs/tags/v", 1)[1]))]
    mine = key(argv[0])
    print("true" if mine and all(mine >= k for k in tags) else "false")


if __name__ == "__main__": main(sys.argv[1:])
