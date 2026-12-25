#!/usr/bin/env python3
"""10.INIX-259: zip a Linux-built, unsigned .app deterministically (sorted names, fixed timestamp, mode bits kept) for examples/runtime-artefacts. Standard library only.

  python3 -I scripts/runner/pack_artefact.py BUNDLE.app OUT.zip

It does not modify any file in the bundle: the deployment target is set when the lab is built (INIX_DEPLOYMENT_TARGET=26.0 for scripts/{tvos,visionos,macos}-lab).
"""
import os, sys, zipfile

EPOCH = (2025, 1, 1, 0, 0, 0)


def pack(root, out):
    root = root.rstrip("/")
    base = os.path.dirname(os.path.abspath(root))
    names = sorted(os.path.join(d, f) for d, _, fs in os.walk(root) for f in fs)
    if not names:
        raise SystemExit(f"{root}: empty bundle")
    with zipfile.ZipFile(out, "w") as z:
        for p in names:
            if os.path.islink(p):
                raise SystemExit(f"{p}: symlinks are not supported")
            zi = zipfile.ZipInfo(os.path.relpath(p, base), EPOCH)
            zi.external_attr = (os.stat(p).st_mode & 0o777) << 16
            zi.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(zi, open(p, "rb").read())
    return len(names)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    print(pack(*sys.argv[1:]), "files")
