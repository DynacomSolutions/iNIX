#!/usr/bin/env python3 -I
"""Native Linux `TextureConverter` stand-in backed by tc27 (`INIX_TC27`) and the format guard of scripts/metal-wine/textures.py."""
import os, subprocess, sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "../../metal-wine"))
import textures


def main(argv):
    why = textures.guard(argv)
    if why:
        print("TextureConverter: error: " + "; ".join(why), file=sys.stderr)
        return 1
    exe = os.environ.get("INIX_TC27")
    if not exe or not os.path.exists(exe):
        print("TextureConverter: error: INIX_TC27 must name a built tc27 (scripts/texture-native/build.sh)", file=sys.stderr)
        return 1
    r = subprocess.run([exe, "--xcode=" + os.environ.get("INIX_TC27_XCODE", "26")] + argv, capture_output=True, text=True, timeout=600)
    sys.stdout.write(r.stdout)
    sys.stderr.write(r.stderr)
    return r.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
